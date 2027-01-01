"""IR and RF parts share ESPHome's remote_transmitter / remote_receiver, so
a design with one of each needs both to survive the merge."""
from __future__ import annotations

import pytest

from wirestudio.generate import circuitpython_gen, micropython_gen
from wirestudio.generate.yaml_gen import build_yaml_dict
from wirestudio.library import default_library
from wirestudio.model import Design

LIB = default_library()


def _design(parts) -> Design:
    return Design.model_validate({
        "schema_version": "0.1", "id": "t", "name": "t",
        "board": {"library_id": "esp32-devkitc-v4", "mcu": "esp32", "framework": "esp-idf"},
        "power": {"supply": "usb-5v", "rail_voltage_v": 5.0, "budget_ma": 500},
        "components": [{"id": i, "library_id": lib, "label": i, "params": params} for i, lib, _, _, params in parts],
        "buses": [], "requirements": [], "warnings": [],
        "connections": [{"component_id": i, "pin_role": role, "target": {"kind": "gpio", "pin": pin}}
                        for i, _, role, pin, _ in parts],
    })


def test_ir_and_rf_transmitters_both_render():
    config = build_yaml_dict(_design([
        ("ir", "remote_transmitter", "IR", "GPIO18", {}),
        ("rf", "rf_transmitter", "DATA", "GPIO19", {"codes": [{"name": "Lamp", "code": "0101"}]}),
    ]), LIB)
    assert [(t["id"], t["carrier_duty_percent"]) for t in config["remote_transmitter"]] == [("ir", "50%"), ("rf", "100%")]
    send = config["button"][0]["on_press"][0]["remote_transmitter.transmit_rc_switch_raw"]
    assert (send["transmitter_id"], send["code"]) == ("rf", "0101")


def test_ir_and_rf_receivers_both_render():
    config = build_yaml_dict(_design([
        ("ir", "remote_receiver", "OUT", "GPIO18", {}),
        ("rf", "remote_receiver", "OUT", "GPIO19", {"inverted": False, "dump": "rc_switch"}),
    ]), LIB)
    assert [(r["id"], r["pin"]["inverted"]) for r in config["remote_receiver"]] == [("ir", True), ("rf", False)]


@pytest.mark.parametrize("gen", [circuitpython_gen, micropython_gen])
def test_scripts_send_rc_switch_protocol_1(gen):
    code = gen.generate_code(_design([("rf", "rf_transmitter", "DATA", "GPIO19", {})]), LIB)["code"]
    scope = {}
    line = next(x for x in code.splitlines() if "for high, low in" in x)
    exec("def pulses(code):\n    return " + line.split(" in ", 1)[1].rstrip(":"), scope)
    assert scope["pulses"]("01") == [(1, 31), (1, 3), (3, 1)]


@pytest.mark.parametrize("gen, call", [(circuitpython_gen, "width=64, height=48"), (micropython_gen, "SSD1306_I2C(64, 48")])
def test_scripts_size_the_small_oled(gen, call):
    design = _design([])
    raw = design.model_dump()
    raw["components"] = [{"id": "o", "library_id": "ssd1306", "label": "o", "params": {"model": "SSD1306 64x48"}}]
    raw["buses"] = [{"id": "i2c0", "type": "i2c", "sda": "GPIO21", "scl": "GPIO22"}]
    raw["connections"] = [{"component_id": "o", "pin_role": r, "target": {"kind": "bus", "bus_id": "i2c0"}} for r in ("SDA", "SCL")]
    assert call in gen.generate_code(Design.model_validate(raw), LIB)["code"]
