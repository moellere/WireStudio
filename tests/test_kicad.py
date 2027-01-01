"""Tests for the KiCad SKiDL schematic generator (0.9).

The generator is pure text-out, so we lean on substring assertions +
`compile()` to verify the emitted script is valid Python. Three concerns:

  1. Mapping plumbing: kicad: blocks on the library entries flow into
     Part(...) calls with the right symbol, footprint, value, and
     pin_map applied to the connection lines.
  2. Fallback: components without a kicad: mapping emit a TODO-tagged
     placeholder rather than crashing.
  3. Net derivation: rails / buses / gpio / expander_pin / component
     targets each render as the right SKiDL expression.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from wirestudio.kicad import generate_skidl
from wirestudio.kicad.generator import _py_var
from wirestudio.kicad.netlist import build_netlist
from wirestudio.library import default_library
from wirestudio.model import Design

REPO_ROOT = Path(__file__).resolve().parent.parent
EXAMPLES_DIR = REPO_ROOT / "wirestudio" / "examples"


@pytest.fixture
def lib():
    return default_library()


def _design(name: str) -> Design:
    return Design.model_validate(json.loads((EXAMPLES_DIR / f"{name}.json").read_text()))


# ---------------------------------------------------------------------------
# Compile + structural checks
# ---------------------------------------------------------------------------

def test_emitted_script_compiles(lib):
    """Every bundled example must produce a Python-syntax-valid script."""
    for name in ("garage-motion", "wasserpir", "oled", "bluemotion",
                 "distance-sensor", "rc522", "esp32-audio", "wemosgps",
                 "ttgo-lora32", "multi-temp", "spi-io-node"):
        script = generate_skidl(_design(name), lib)
        compile(script, f"<{name}>", "exec")  # raises SyntaxError if bad


def test_skidl_imports_appear(lib):
    script = generate_skidl(_design("garage-motion"), lib)
    assert "from skidl import" in script
    assert "Part" in script and "Net" in script
    assert "generate_schematic(allow_routing_failure=True, auto_stub=True, rotate_parts=False, seed=0)" in script


def test_design_id_appears_in_docstring(lib):
    script = generate_skidl(_design("garage-motion"), lib)
    assert "garage-motion-v1" in script.splitlines()[0]


# ---------------------------------------------------------------------------
# Mapping flow
# ---------------------------------------------------------------------------

def test_bme280_maps_vcc_role_to_vdd_pin(lib):
    """The BME280's KiCad symbol uses VDD; our role is VCC. The pin_map
    should have rewritten the connection line to address VDD."""
    script = generate_skidl(_design("garage-motion"), lib)
    assert 'c_bme1["VDD"]' in script
    assert 'c_bme1["VCC"]' not in script


def test_board_renders_as_first_part(lib):
    script = generate_skidl(_design("garage-motion"), lib)
    # The board comment + Part call appear before any component.
    board_idx = script.find('Board: ESP32-DevKitC-V4')
    pir_idx = script.find('pir1 (HC-SR501')
    assert board_idx > 0 and pir_idx > 0 and board_idx < pir_idx


def test_known_part_emits_symbol_and_footprint(lib):
    """A component that carries a footprint hint (BME280) should emit it
    in the Part(...) call verbatim. Boards map to the real module symbol
    (the ESP32 DevKitC's onboard ESP32-WROOM-32)."""
    script = generate_skidl(_design("garage-motion"), lib)
    assert 'Part("RF_Module", "ESP32-WROOM-32"' in script
    assert 'Part("Sensor", "BME280"' in script
    assert 'footprint="Package_LGA:Bosch_LGA-8_2.5x2.5mm_P0.65mm_ClockwisePinNumbering"' in script


def test_unmapped_component_falls_back_to_placeholder(lib):
    """Construct a synthetic design referencing a fictional library
    entry and verify the placeholder + TODO comment land in the
    output. We monkeypatch the library to inject an unmapped entry
    rather than relying on a real-but-unmapped one (the latter
    drifts as new mappings land)."""
    from copy import deepcopy
    from wirestudio.library import LibraryComponent
    fake = LibraryComponent(
        id="zz_fake_unmapped",
        name="Fake unmapped component",
        category="sensor",
    )
    # Mutate a deep-copied library so the global default isn't touched.
    lib_local = deepcopy(lib)
    lib_local._components["zz_fake_unmapped"] = fake
    design = {
        "schema_version": "0.1",
        "id": "fallback",
        "name": "Fallback test",
        "board": {"library_id": "wemos-d1-mini", "mcu": "esp8266"},
        "fleet": {"device_name": "fallback", "tags": []},
        "power": {"supply": "usb-5v", "rail_voltage_v": 5.0, "budget_ma": 500},
        "components": [
            {"id": "x1", "library_id": "zz_fake_unmapped", "label": "X", "params": {}},
        ],
        "buses": [],
        "connections": [],
        "requirements": [],
        "warnings": [],
    }
    script = generate_skidl(Design.model_validate(design), lib_local)
    assert "TODO: zz_fake_unmapped" in script
    assert 'Part("Connector_Generic", "Conn_01x04"' in script


def test_every_library_entry_has_a_kicad_block(lib):
    """Going-forward guardrail: every component + board ships with a
    `kicad:` mapping. New library entries that miss the block fall
    through to the TODO placeholder, which still works but is sub-
    optimal -- this test surfaces the gap loudly so the author either
    adds a block or explicitly opts out by deleting this assertion."""
    from pathlib import Path
    unmapped_components = [c.id for c in lib.list_components() if c.kicad is None and "kicad" not in c.unverified]
    unmapped_boards = [
        p.stem for p in Path(__file__).resolve().parent.parent.glob("library/boards/*.yaml")
        if lib.board(p.stem).kicad is None
    ]
    assert unmapped_components == [], (
        f"Components missing a `kicad:` block: {unmapped_components}. "
        f"Add one referencing the matching kicad-symbols entry, or a "
        f"generic Connector_Generic header with the part name as `value:`."
    )
    assert unmapped_boards == [], (
        f"Boards missing a `kicad:` block: {unmapped_boards}."
    )


# ---------------------------------------------------------------------------
# Net derivation
# ---------------------------------------------------------------------------

def test_rail_targets_become_named_nets(lib):
    script = generate_skidl(_design("garage-motion"), lib)
    assert 'GND = Net("GND")' in script
    assert 'NET_PLUS__5V = Net("+5V")' in script
    assert 'NET_PLUS__3V3 = Net("+3V3")' in script


def test_bus_targets_land_on_a_net_per_line(lib):
    """A bus is a net per line: the BME280's SDA and SCL go to i2c0's SDA
    and SCL nets, never one shared net. The symbol's I2C pins are SDI/SCK
    (pin_map rewrites SDA->SDI, SCL->SCK)."""
    script = generate_skidl(_design("garage-motion"), lib)
    assert 'NET_BUS_i2c0_SDA = Net("BUS_i2c0_SDA")' in script
    assert 'NET_BUS_i2c0_SCL = Net("BUS_i2c0_SCL")' in script
    assert 'Net("BUS_i2c0")' not in script
    assert 'c_bme1["SDI"] += NET_BUS_i2c0_SDA' in script
    assert 'c_bme1["SCK"] += NET_BUS_i2c0_SCL' in script


def test_uart_lines_cross_over(lib):
    """A UART part's TX is the MCU's RX line, and its RX the MCU's TX."""
    nets = {n.name: {(p.ref, p.pin_role) for p in n.pads}
            for n in build_netlist(_design("nextion-thermostat"), lib)}
    assert nets["BUS_nextion_uart_RX"] == {("U1", "TX"), ("M1", "IO16")}
    assert nets["BUS_nextion_uart_TX"] == {("U1", "RX"), ("M1", "IO17")}


def test_gpio_targets_share_one_declared_net(lib):
    script = generate_skidl(_design("garage-motion"), lib)
    # PIR's OUT pin is wired to GPIO13. The HC-SR501 maps to a generic
    # connector, so roles bind positionally -- OUT is the 3rd pin. The net
    # is declared once so the board pin below lands on the same one.
    assert 'NET_GPIO_GPIO13 = Net("GPIO_GPIO13")' in script
    assert script.count('Net("GPIO_GPIO13")') == 1
    assert 'c_pir1["3"] += NET_GPIO_GPIO13' in script


def test_board_pins_join_gpio_rail_and_bus_nets(lib):
    """The ESP32-DevKitC maps to the WROOM module symbol: GPIO13 -> IO13,
    the i2c0 bus runs on the board's default SDA/SCL (IO21/IO22), 3V3 is
    the module's VDD, and 5V has no module pin, which the script says."""
    script = generate_skidl(_design("garage-motion"), lib)
    assert 'board["IO13"] += NET_GPIO_GPIO13  # GPIO13' in script
    assert 'board["IO21"] += NET_BUS_i2c0_SDA  # GPIO21' in script
    assert 'board["IO22"] += NET_BUS_i2c0_SCL  # GPIO22' in script
    assert 'board["VDD"] += NET_PLUS__3V3  # 3V3' in script
    assert 'board["GND"] += GND  # GND' in script
    assert "# 5V: no pin on RF_Module:ESP32-WROOM-32" in script


def test_board_pins_use_the_boards_own_role_names(lib):
    """A D1 mini design names pins D1/D2; the pin_map turns them into the
    symbol's SCL/D1 and SDA/D2."""
    script = generate_skidl(_design("room-climate"), lib)
    assert re.search(r'board\["SDA/D2"\] \+= NET_BUS_\w+_SDA ', script)
    assert re.search(r'board\["SCL/D1"\] \+= NET_BUS_\w+_SCL ', script)
    assert 'board["3V3"] += NET_PLUS__3V3' in script


def test_subcircuit_gpio_nodes_reuse_the_board_net(lib):
    """The H-bridge's IN1/IN2 are gpio targets; the subcircuit's nodes must
    bind to the declared handles, not a second Net of the same name."""
    script = generate_skidl(_design("motor-position"), lib)
    assert 'c_bridge_r_base_a["1"] += NET_GPIO_GPIO18' in script
    assert 'board["IO18"] += NET_GPIO_GPIO18  # GPIO18' in script
    assert 'board["IO34"] += NET_GPIO_GPIO34  # GPIO34' in script
    assert script.count('Net("GPIO_GPIO18")') == 1


def test_expander_pin_targets_render(lib):
    """awning-control wires several gpio_input/output components through
    an MCP23008 expander; expander_pin targets should render as
    Net("<expander>_GP<n>") expressions."""
    script = generate_skidl(_design("awning-control"), lib)
    assert 'GP' in script
    assert 'Net("mcp23008_hub_GP' in script


def test_component_target_renders_for_ads1115_channel():
    """Synthesize a design with the ads1115 hub + channel split and
    verify the channel's HUB connection turns into a Net pointing at
    the hub instance."""
    lib_local = default_library()
    design = {
        "schema_version": "0.1",
        "id": "ads-test",
        "name": "ADS test",
        "board": {"library_id": "esp32-devkitc-v4", "mcu": "esp32"},
        "fleet": {"device_name": "ads-test", "tags": []},
        "power": {"supply": "usb-5v", "rail_voltage_v": 5.0, "budget_ma": 500},
        "components": [
            {"id": "adc1", "library_id": "ads1115", "label": "ADC", "params": {}},
            {"id": "bat",  "library_id": "ads1115_channel", "label": "Battery V",
             "params": {"multiplexer": "A0_GND"}},
        ],
        "buses": [{"id": "i2c0", "type": "i2c", "sda": "GPIO21", "scl": "GPIO22"}],
        "connections": [
            {"component_id": "adc1", "pin_role": "VCC", "target": {"kind": "rail", "rail": "3V3"}},
            {"component_id": "adc1", "pin_role": "GND", "target": {"kind": "rail", "rail": "GND"}},
            {"component_id": "adc1", "pin_role": "SDA", "target": {"kind": "bus", "bus_id": "i2c0"}},
            {"component_id": "adc1", "pin_role": "SCL", "target": {"kind": "bus", "bus_id": "i2c0"}},
            {"component_id": "bat",  "pin_role": "HUB", "target": {"kind": "component", "component_id": "adc1"}},
        ],
        "requirements": [],
        "warnings": [],
    }
    script = generate_skidl(Design.model_validate(design), lib_local)
    # ADS1115's VCC role rewrites to VDD via pin_map.
    assert 'c_adc1["VDD"]' in script
    # The channel maps to a generic 1-pin connector, so its HUB role
    # binds positionally to pin "1"; the net points at the hub instance.
    assert 'c_bat["1"] += Net("adc1_HUB")' in script


# ---------------------------------------------------------------------------
# Identifier sanitisation
# ---------------------------------------------------------------------------

def test_py_var_handles_hyphens_and_digits():
    """Component ids contain hyphens, dots, even leading digits in some
    designs. The sanitiser replaces non-identifier chars with `_` and
    prefixes a leading digit."""
    assert _py_var("foo-bar") == "foo_bar"
    assert _py_var("3w") == "_3w"
    assert _py_var("foo.bar.baz") == "foo_bar_baz"
    assert _py_var("ads1115_channel") == "ads1115_channel"


# ---------------------------------------------------------------------------
# Subcircuits
# ---------------------------------------------------------------------------

def test_subcircuit_expands_into_its_parts(lib):
    script = generate_skidl(_design("motor-position"), lib)
    compile(script, "motor-position.skidl.py", "exec")
    assert 'Part("Transistor_FET", "IRF4905", ref="Q1"' in script
    assert 'Part("Connector_Generic", "Conn_01x02", ref="J1", value="Motor"' in script
    assert 'value="MOSFET H-bridge"' not in script


def test_subcircuit_nodes_share_one_net_handle(lib):
    script = generate_skidl(_design("motor-position"), lib)
    assert script.count('Net("bridge_gate_a")') == 1
    for part in ("q_hi_a", "q_lo_a"):
        assert f'c_bridge_{part}["G"] += n_bridge_gate_a' in script
    assert 'c_bridge_q_drv_a["C"] += n_bridge_gate_a' in script


def test_subcircuit_host_roles_join_the_design_connection(lib):
    script = generate_skidl(_design("motor-position"), lib)
    assert 'n_bridge_IN1' not in script
    assert 'c_bridge_r_base_a["1"] += NET_GPIO_GPIO18' in script
    assert 'c_bridge_q_hi_a["S"] += NET_PLUS__5V' in script
    assert 'c_bridge_q_lo_a["S"] += GND' in script


def test_subcircuit_refs_do_not_disturb_other_prefixes(lib):
    from wirestudio.kicad.netlist import assign_refs, part_key
    refs = assign_refs(_design("motor-position"), lib)
    assert "bridge" not in refs
    assert refs[part_key("bridge", "q_hi_a")] == "Q1"
    assert refs[part_key("bridge", "r_gate_a")] == "R1"
    assert refs["feedback"] == "U1"


def test_expander_pads_join_the_expander_pin_net(lib):
    script = generate_skidl(_design("keypad"), lib)
    assert 'Net("kpd_hub_GP0")' in script
    assert 'c_kpd_hub["P0"] += Net.fetch("kpd_hub_GP0")' in script
