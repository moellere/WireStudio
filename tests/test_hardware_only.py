"""Boards and parts no firmware target drives: wiring, schematic and PCB only."""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from wirestudio.api.app import create_app
from wirestudio.csp.compatibility import check_pin_compatibility
from wirestudio.csp.pin_solver import solve_pins
from wirestudio.designs.seed import add_component_with_connections, insert_module
from wirestudio.generate import circuitpython_gen, micropython_gen, render_yaml
from wirestudio.kicad.generator import generate_skidl
from wirestudio.kicad.libs import BUNDLED_DIR
from wirestudio.kicad.symbol_parser import load_symbols, resolve_symbol
from wirestudio.library import default_library
from wirestudio.model import Design
from wirestudio.recommend.recommender import recommend_components
from wirestudio.targets import get_target
from wirestudio.validate import check_hardware_only

LIB = default_library()
EXAMPLES = Path(__file__).resolve().parent.parent / "wirestudio" / "examples"


def _blank(board: str) -> dict:
    return {
        "schema_version": "1.0", "id": "d", "name": "D",
        "board": {"library_id": board, "mcu": LIB.board(board).mcu},
        "power": {"supply": "usb", "rail_voltage_v": 5.0},
        "components": [], "buses": [], "connections": [],
    }


def _with(board: str, *library_ids: str) -> dict:
    design = _blank(board)
    for library_id in library_ids:
        add_component_with_connections(design, LIB, library_id=library_id)
    return solve_pins(design, LIB).design


def _example(name: str) -> Design:
    return Design.model_validate(json.loads((EXAMPLES / f"{name}.json").read_text()))


@pytest.mark.parametrize("name", ["uno-parking-sensor", "mega-radio-logger"])
def test_an_arduino_design_has_wiring_and_no_firmware(name):
    design = _example(name)
    assert set(get_target("esphome").generate(design, LIB)) == {"wiring.txt"}
    assert all(line.startswith("#") for line in render_yaml(design, LIB).splitlines())
    for gen in (micropython_gen, circuitpython_gen):
        result = gen.generate_code(design, LIB)
        assert result["code"] == "" and result["warnings"]
    assert [w.code for w in check_hardware_only(design, LIB)] == ["hardware_only"]


def test_render_endpoint_returns_wiring_without_yaml():
    body = json.loads((EXAMPLES / "uno-parking-sensor.json").read_text())
    r = TestClient(create_app()).post("/design/render", json=body)
    assert r.status_code == 200
    assert r.json()["yaml"] == "" and "Arduino Uno" in r.json()["ascii"]


def test_a_driverless_part_on_an_esp32_is_noted_and_left_out():
    design = Design.model_validate(_with("esp32-devkitc-v4", "nrf24l01"))
    (note,) = check_hardware_only(design, LIB)
    assert note.level == "info" and "nrf24l01" in note.text
    assert "nrf24" not in render_yaml(design, LIB)


def test_the_recommender_leaves_them_out():
    ids = {r.library_id for r in recommend_components(LIB, "ultrasonic distance radio zigbee", limit=50)}
    assert "hc-sr04" in ids
    assert not ids & {c.id for c in LIB.list_components() if c.hardware_only}


@pytest.mark.parametrize("board,part,warns", [
    ("arduino-uno", "xbee_s2", True),
    ("arduino-uno", "bme280", True),
    ("arduino-uno", "nrf24l01", False),
    ("arduino-uno", "nrf24l01_yl105", False),
    ("esp32-devkitc-v4", "xbee_s2", False),
])
def test_five_volt_pins_into_a_low_voltage_part(board, part, warns):
    codes = [w.code for w in check_pin_compatibility(_with(board, part), LIB)]
    assert ("logic_level" in codes) is warns


@pytest.mark.parametrize("module,pins", [
    ("uno-sd-card", {"CS": "D4"}),
    ("uno-usb-host", {"SS": "D10", "INT": "D9"}),
    ("uno-xbee", {"DOUT": "D2", "DIN": "D3"}),
    ("uno-tft-24", {"RD": "A0", "RST": "A4", "D0": "D8", "D1": "D9", "D7": "D7"}),
])
def test_uno_shields_keep_their_pins(module, pins):
    design = _blank("arduino-uno")
    insert_module(design, LIB, LIB.module(module))
    solved = solve_pins(design, LIB).design
    bound = {c["pin_role"]: c["target"].get("pin") for c in solved["connections"]}
    assert {role: bound[role] for role in pins} == pins


def _pads(name: str) -> dict[str, tuple[float, float]]:
    text = (BUNDLED_DIR / "WireStudio.pretty" / f"{name}.kicad_mod").read_text()
    return {n: (float(x), float(y)) for n, x, y in
            re.findall(r'\(pad "(\d+)" \S+ \S+ \(at (\S+) ([^)]+)\)', text)}


def test_mega_takes_an_uno_footprint():
    """The pins a Mega shares with an Uno sit where KiCad's
    Module:Arduino_UNO_R3 has them: NC at the origin, A3, D0 and D13."""
    pads = _pads("Arduino_Mega2560_R3")
    symbols = load_symbols(BUNDLED_DIR / "WireStudio.kicad_sym")
    pins = resolve_symbol(symbols, "Arduino_Mega2560_R3").pins
    assert {number for _, number in pins} == set(pads) and len(pads) == 86
    number = {name: n for name, n in pins}
    x0, y0 = pads[number["NC"]]
    at = {name: (round(pads[number[name]][0] - x0, 2), round(pads[number[name]][1] - y0, 2))
          for name in ("VIN", "A3", "D0", "D13")}
    assert at == {"VIN": (17.78, 0), "A3": (30.48, 0), "D0": (35.56, 48.26), "D13": (1.02, 48.26)}


@pytest.mark.parametrize("name", ["XBee_TH", "XBee-PRO_TH"])
def test_xbee_pins_match_digis_drawing(name):
    pads = _pads(name)
    assert len(pads) == 20
    assert pads["11"][0] - pads["10"][0] == 22 and pads["11"][1] == pads["10"][1]
    assert round(pads["10"][1] - pads["1"][1], 2) == 18 and pads["20"][1] == pads["1"][1]


def test_skidl_finds_the_bundled_library_only_when_used():
    assert 'files("wirestudio.library")' in generate_skidl(_example("mega-radio-logger"), LIB)
    assert 'files("wirestudio.library")' not in generate_skidl(_example("uno-parking-sensor"), LIB)
