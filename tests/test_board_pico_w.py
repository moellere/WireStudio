"""The Pico W, the one board whose chip isn't from Espressif."""
from __future__ import annotations

import pytest
import yaml

from wirestudio.csp.compatibility import check_pin_compatibility
from wirestudio.csp.pin_solver import solve_pins
from wirestudio.designs.seed import add_component_with_connections
from wirestudio.generate import render_yaml
from wirestudio.generate.micropython_gen import generate_code
from wirestudio.library import default_library
from wirestudio.model import Design
from wirestudio.validate import check_platforms

LIB = default_library()
BOARD = LIB.board("rpi-pico-w")


def _design(*parts: str | tuple[str, dict], board: str = "rpi-pico-w", buses: list[dict] | None = None) -> dict:
    lib_board = LIB.board(board)
    design = {
        "schema_version": "1.0", "id": "t", "name": "t",
        "board": {"library_id": board, "mcu": lib_board.mcu, "framework": "arduino"},
        "power": {"supply": "usb-5v", "rail_voltage_v": 5.0},
        "components": [], "buses": buses or [], "connections": [],
    }
    for n, part in enumerate(parts):
        library_id, params = part if isinstance(part, tuple) else (part, {})
        add_component_with_connections(design, LIB, library_id=library_id, instance_id_hint=f"p{n}", params=params)
    return solve_pins(design, LIB).design


def _yaml(design: dict) -> dict:
    return yaml.load(render_yaml(Design.model_validate(design), LIB), Loader=yaml.BaseLoader)


def _bind(design: dict, component_id: str, role: str, pin: str) -> None:
    for c in design["connections"]:
        if (c["component_id"], c["pin_role"]) == (component_id, role):
            c["target"] = {"kind": "gpio", "pin": pin}


def _codes(design: dict) -> list[tuple[str, str]]:
    return [(w.code, w.severity) for w in check_pin_compatibility(design, LIB)]


def test_header_matches_the_physical_pin_numbers():
    """Datasheet numbering: 1-20 down the left from USB, 40-21 down the right."""
    left, right = BOARD.header_layout.rows
    assert (len(left), len(right)) == (20, 20)
    number = {pin: k + 1 for k, pin in enumerate(left) if pin}
    number |= {pin: 40 - k for k, pin in enumerate(right) if pin}
    assert number == {
        "GPIO0": 1, "GPIO1": 2, "GND": 3, "GPIO2": 4, "GPIO3": 5, "GPIO4": 6, "GPIO5": 7, "GPIO6": 9,
        "GPIO7": 10, "GPIO8": 11, "GPIO9": 12, "GPIO10": 14, "GPIO11": 15, "GPIO12": 16, "GPIO13": 17,
        "GPIO14": 19, "GPIO15": 20, "GPIO16": 21, "GPIO17": 22, "GPIO18": 24, "GPIO19": 25, "GPIO20": 26,
        "GPIO21": 27, "GPIO22": 29, "GPIO26": 31, "GPIO27": 32, "GPIO28": 34, "3V3": 36, "5V": 40,
    }
    for pin, pad in BOARD.kicad.pin_map.items():
        n = number[pin]
        assert int(pad) == (2 * n - 1 if n <= 20 else 2 * (41 - n)), pin


def test_renders_on_the_rp2_platform():
    out = _yaml(_design("bme280"))
    assert out["rp2"] == {"board": "rpipicow"}
    assert "rp2040" not in out and "esp32" not in out


@pytest.mark.parametrize("part", ["servo", "rtttl", "pwm_fan", "ims-1", ("drv8871", {"expose": "fan"})])
def test_pwm_parts_use_the_rp2040_output(part):
    platforms = {o["platform"] for o in _yaml(_design(part))["output"]}
    assert "rp2040_pwm" in platforms
    assert not platforms & {"ledc", "esp8266_pwm"}


@pytest.mark.parametrize("variant, want", [
    ("WS2812", {"chipset": "WS2812"}), ("SK6812", {"chipset": "SK6812"}),
    ("400KBPS", {"bit0_high": "0.5us", "bit1_high": "1.2us"}),
])
def test_ws2812b_uses_the_pio_driver(variant, want):
    [light] = _yaml(_design(("ws2812b", {"variant": variant, "num_leds": 8})))["light"]
    assert light["platform"] == "rp2040_pio_led_strip"
    assert light["channel_colors"] == "GRB"
    assert want.items() <= light.items()


def test_analog_parts_take_adc_pins_without_attenuation():
    design = _design(("adc", {"attenuation": "12db"}), "ct_clamp")
    pins = {c["target"]["pin"] for c in design["connections"] if c["target"]["kind"] == "gpio"}
    assert pins <= {"GPIO26", "GPIO27", "GPIO28"}
    assert all("attenuation" not in s for s in _yaml(design)["sensor"])


def test_seeded_buses_are_on_one_peripheral():
    design = _design("bme280", "max31855", "uart_gps")
    assert {b["type"] for b in design["buses"]} == {"i2c", "spi", "uart"}
    assert "bus_peripheral" not in dict(_codes(design))


@pytest.mark.parametrize("bus, severity", [
    ({"type": "i2c", "sda": "GPIO4", "scl": "GPIO7"}, "error"),   # I2C0 SDA, I2C1 SCL
    ({"type": "i2c", "sda": "GPIO5", "scl": "GPIO4"}, "error"),   # swapped
    ({"type": "uart", "tx": "GPIO0", "rx": "GPIO5"}, "warn"),
    ({"type": "spi", "clk": "GPIO18", "mosi": "GPIO11"}, "warn"),
])
def test_bus_across_peripherals_is_reported(bus, severity):
    assert ("bus_peripheral", severity) in _codes(_design(buses=[{"id": "b", **bus}]))


def test_two_buses_cannot_share_a_peripheral():
    first = {"id": "a", "type": "i2c", "sda": "GPIO4", "scl": "GPIO5"}
    same = {"id": "b", "type": "i2c", "sda": "GPIO8", "scl": "GPIO9"}
    other = {"id": "b", "type": "i2c", "sda": "GPIO6", "scl": "GPIO7"}
    assert ("bus_peripheral", "error") in _codes(_design(buses=[first, same]))
    assert _codes(_design(buses=[first, other])) == []


def test_esp_boards_are_not_held_to_peripheral_pins():
    bus = {"id": "b", "type": "i2c", "sda": "GPIO4", "scl": "GPIO27"}
    assert "bus_peripheral" not in dict(_codes(_design(board="esp32-devkitc-v4", buses=[bus])))


@pytest.mark.parametrize("parts, pins, want", [
    (("servo", "servo"), ("GPIO0", "GPIO16"), "error"),  # one channel
    (("servo", "pwm_fan"), ("GPIO0", "GPIO1"), "warn"),  # one slice, 50 Hz and 25 kHz
    (("servo", "servo"), ("GPIO0", "GPIO1"), None),      # one slice, both 50 Hz
    (("servo", "pwm_fan"), ("GPIO0", "GPIO2"), None),
])
def test_shared_pwm_hardware_is_reported(parts, pins, want):
    design = _design(*parts)
    for n, pin in enumerate(pins):
        _bind(design, f"p{n}", "PWM", pin)
    assert dict(_codes(design)).get("pwm_shared") == want


@pytest.mark.parametrize("part, board, flagged", [
    ("max98357a", "rpi-pico-w", True), ("max98357a", "esp32-devkitc-v4", False),
    ("esp32_rmt_led_strip", "wemos-d1-mini", True), ("ws2812b", "rpi-pico-w", False),
])
def test_part_without_a_driver_for_the_chip_is_reported(part, board, flagged):
    warnings = check_platforms(Design.model_validate(_design(part, board=board)), LIB)
    assert [w.code for w in warnings] == (["platform_unsupported"] if flagged else [])


def test_micropython_picks_the_uart_the_pins_reach():
    design = _design(buses=[{"id": "b", "type": "uart", "tx": "GPIO0", "rx": "GPIO1", "baud_rate": 9600}])
    add_component_with_connections(design, LIB, library_id="uart_gps", instance_id_hint="gps")
    assert "UART(0, " in generate_code(Design.model_validate(design), LIB)["code"]
