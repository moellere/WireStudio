"""TTGO T-Journal: a camera board with an OLED on its own I2C bus and no PSRAM."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml

from wirestudio.csp.pin_solver import solve_pins
from wirestudio.designs.seed import add_component_with_connections
from wirestudio.generate import render_yaml
from wirestudio.library import default_library
from wirestudio.model import Design
from wirestudio.seed import seed_onboard_components

LIB = default_library()
BOARD = LIB.board("ttgo-t-journal")
EXAMPLES = Path(__file__).parents[1] / "wirestudio" / "examples"


def _seeded() -> dict:
    frag = seed_onboard_components(BOARD, LIB)
    assert frag["warnings"] == []
    return {
        "schema_version": "1.0", "id": "t", "name": "t",
        "board": {"library_id": BOARD.id, "mcu": "esp32", "framework": "esp-idf"},
        "power": {"supply": "usb-5v", "rail_voltage_v": 5.0},
        "components": frag["components"], "buses": frag["buses"], "connections": frag["connections"],
    }


def _yaml(design: dict) -> dict:
    return yaml.load(render_yaml(Design.model_validate(design), LIB), Loader=yaml.BaseLoader)


def test_seeds_camera_oled_and_button():
    out = _yaml(_seeded())
    camera = out["esp32_camera"]
    assert camera["data_pins"] == [f"GPIO{n}" for n in (17, 35, 34, 5, 39, 18, 36, 19)]
    assert camera["reset_pin"] == "GPIO15"
    assert "power_down_pin" not in camera
    assert camera["frame_buffer_location"] == "DRAM"
    assert out["display"][0]["model"] == "SSD1306 128x32"
    assert out["binary_sensor"][0]["pin"] == "GPIO32"


def test_camera_and_oled_get_separate_i2c_buses():
    out = _yaml(_seeded())
    buses = {b["id"]: (b["sda"], b["scl"]) for b in out["i2c"]}
    assert buses[out["esp32_camera"]["i2c_id"]] == ("GPIO25", "GPIO23")
    assert buses[out["display"][0]["i2c_id"]] == ("GPIO14", "GPIO13")
    assert "i2c_pins" not in out["esp32_camera"]


def test_camera_can_share_a_design_bus():
    design = json.loads((EXAMPLES / "esp32cam-wrover.json").read_text())
    design["buses"] = [{"id": "shared", "type": "i2c", "sda": "GPIO13", "scl": "GPIO12"}]
    for conn in design["connections"]:
        if conn["pin_role"] in ("SDA", "SCL"):
            conn["target"] = {"kind": "bus", "bus_id": "shared"}
    out = _yaml(design)
    assert [b["id"] for b in out["i2c"]] == ["shared"]
    assert out["esp32_camera"]["i2c_id"] == "shared"


def test_external_parts_only_get_header_pins():
    design = _seeded()
    for n in range(2):
        add_component_with_connections(design, LIB, library_id="gpio_output", instance_id_hint=f"x{n}", params={})
    solved = solve_pins(design, LIB).design
    added = {c["id"] for c in design["components"][-2:]}
    pins = {c["target"]["pin"] for c in solved["connections"] if c["component_id"] in added}
    assert pins == {"GPIO2", "GPIO4"}


@pytest.mark.parametrize("pin", ["GPIO2", "GPIO4", "GPIO13", "GPIO14"])
def test_every_free_pin_has_a_header_pad(pin):
    assert pin in BOARD.kicad.pin_map
