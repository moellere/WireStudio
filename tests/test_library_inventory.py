"""The inventory parts: where a wrong polarity, pin or supply would read
backwards or damage the board."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from wirestudio.csp.pin_solver import _expander_size_for
from wirestudio.generate import circuitpython_gen, micropython_gen
from wirestudio.generate.yaml_gen import build_yaml_dict
from wirestudio.kicad.generator import header_pin
from wirestudio.kicad.netlist import build_netlist
from wirestudio.library import default_library
from wirestudio.model import Design
from wirestudio.targets.tasmota import TasmotaTarget, build_template

LIB = default_library()
EXAMPLES = Path(__file__).resolve().parent.parent / "wirestudio" / "examples"


def _example(name: str) -> Design:
    return Design.model_validate(json.loads((EXAMPLES / f"{name}.json").read_text()))


def _one(library_id: str, pins: dict, **params) -> Design:
    return Design.model_validate({
        "schema_version": "0.1", "id": "t", "name": "t",
        "board": {"library_id": "esp32-devkitc-v4", "mcu": "esp32", "framework": "esp-idf"},
        "power": {"supply": "usb-5v", "rail_voltage_v": 5.0, "budget_ma": 500},
        "components": [{"id": "x", "library_id": library_id, "label": "X", "params": params}],
        "buses": [], "requirements": [], "warnings": [],
        "connections": [{"component_id": "x", "pin_role": r, "target": {"kind": "gpio", "pin": p}} for r, p in pins.items()],
    })


def test_header_pin_maps_are_honoured_and_never_collide():
    assert header_pin("TACH", LIB.component("pwm_fan")) == "3"
    assert header_pin("VCC", LIB.component("grove-aht20")) == "3"
    assert header_pin("E", LIB.component("lcd_gpio")) == "6"
    for comp in LIB.list_components():
        if comp.kicad and comp.kicad.symbol_lib == "Connector_Generic" and comp.subcircuit is None:
            pins = [n for p in comp.electrical.pins if (n := header_pin(p.role, comp))]
            assert len(pins) == len(set(pins)), comp.id


def test_the_lcd_ties_read_write_to_ground():
    role = next(p for p in LIB.component("lcd_gpio").electrical.pins if p.role == "RW")
    assert role.kind == "ground"


def test_the_lcd_latches_each_nibble_on_enable():
    code = micropython_gen.generate_code(_one("lcd_gpio", dict(zip(
        ("D4", "D5", "D6", "D7", "RS", "E"), ("GPIO25", "GPIO26", "GPIO27", "GPIO14", "GPIO18", "GPIO19")))), LIB)["code"]
    level, latched = {}, []

    def pin(number):
        def write(value):
            if number == 19 and level.get(19) and not value:
                latched.append((level[18], sum(level[n] << i for i, n in enumerate((25, 26, 27, 14)))))
            level[number] = value
        return write

    class Time:
        sleep = sleep_us = staticmethod(lambda _: None)
    lines = code.splitlines()
    start = next(i for i, x in enumerate(lines) if x.startswith("x_cols"))
    stop = next(i for i, x in enumerate(lines) if x.startswith("x_show("))
    pin_class = type("Pin", (), {"OUT": 1, "__new__": lambda cls, n, mode, value=0: pin(n)})
    exec("\n".join(lines[start:stop + 1]), {"Pin": pin_class, "time": Time})
    assert [n for _, n in latched[:4]] == [3, 3, 3, 2]
    assert latched[4:6] == [(0, 2), (0, 8)]  # function set: 4-bit, two lines
    shown = latched[14:]
    assert shown[:4] == [(0, 8), (0, 0), (1, ord("X") >> 4), (1, ord("X") & 15)]


def test_parts_whose_outputs_follow_vcc_can_run_from_3v3():
    for lib_id in ("tcrt5000", "qtr_8a", "pc817_board", "rs485_transceiver", "sx1509", "flex_sensor"):
        elec = LIB.component(lib_id).electrical
        assert elec.vcc_min <= 3.3 <= elec.vcc_max, lib_id


@pytest.mark.parametrize("on_when, inverts", [("reflection", True), ("dark", False)])
def test_tcrt5000_reads_low_as_reflection(on_when, inverts):
    config = build_yaml_dict(_one("tcrt5000", {"DO": "GPIO27"}, on_when=on_when), LIB)
    assert ("filters" in config["binary_sensor"][0]) == inverts
    assert "sensor" not in config


def test_only_wired_channels_render():
    opto = build_yaml_dict(_one("pc817_board", {"OUT2": "GPIO27", "OUT7": "GPIO26"}), LIB)
    assert [b["id"] for b in opto["binary_sensor"]] == ["x_2", "x_7"]
    line = build_yaml_dict(_one("qtr_8a", {"OUT4": "GPIO34"}), LIB)
    assert [s["id"] for s in line["sensor"]] == ["x_4"] and "switch" not in line


def test_rs485_direction_pin_lands_on_the_modbus_flow_net():
    nets = [{(p.component_id, p.pin_role) for p in n.pads} for n in build_netlist(_example("plant-monitor-rs485"), LIB)]
    flow = next(n for n in nets if ("meter_bus", "FLOW") in n)
    assert ("rs485", "DE") in flow


@pytest.mark.parametrize("gen", [circuitpython_gen, micropython_gen])
def test_flex_scripts_match_the_divider(gen):
    code = gen.generate_code(_one("flex_sensor", {"OUT": "GPIO32"}), LIB)["code"]
    lines = code.splitlines()
    at = next(i for i, x in enumerate(lines) if "def x_bend" in x)

    class Adc:
        value = round(65535 * 47000 / (47000 + 75000))
        def read_u16(self):
            return self.value
    scope = {"x": Adc()}
    exec("\n".join(lines[at:at + 3]), scope)
    assert scope["x_bend"]() == pytest.approx(50, abs=0.1)


def test_sx1509_offers_sixteen_pins():
    assert _expander_size_for("x", {"x": LIB.component("sx1509")}) == 16


def test_tasmota_does_not_claim_the_sx1509():
    assert not {"sx1509", "sparkfun_line_array"} & set(TasmotaTarget().component_ids(LIB))
    _, warnings = build_template(_example("sensor-bench"), LIB)
    assert any(w.startswith("bar (sparkfun_line_array)") for w in warnings)
