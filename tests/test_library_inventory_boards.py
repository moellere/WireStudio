"""The ESP8266 boards, Ethernet module and level converter from the inventory."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml

from wirestudio.csp.compatibility import check_pin_compatibility
from wirestudio.csp.pin_solver import solve_pins
from wirestudio.designs.seed import add_component_with_connections
from wirestudio.generate import render_yaml
from wirestudio.kicad.netlist import build_netlist
from wirestudio.library import default_library
from wirestudio.model import Design
from wirestudio.validate import check_platforms

LIB = default_library()
EXAMPLES = Path(__file__).parents[1] / "wirestudio" / "examples"


def _design(*parts: str, board: str) -> dict:
    lib_board = LIB.board(board)
    design = {
        "schema_version": "1.0", "id": "t", "name": "t",
        "board": {"library_id": board, "mcu": lib_board.mcu, "framework": lib_board.framework},
        "power": {"supply": "usb-5v", "rail_voltage_v": 5.0},
        "components": [], "buses": [], "connections": [],
    }
    for n, part in enumerate(parts):
        add_component_with_connections(design, LIB, library_id=part, instance_id_hint=f"p{n}", params={})
    return solve_pins(design, LIB).design


def _yaml(design: dict) -> dict:
    return yaml.load(render_yaml(Design.model_validate(design), LIB), Loader=yaml.BaseLoader)


def _pin(design: dict, component_id: str, role: str) -> str:
    return next(c["target"]["pin"] for c in design["connections"]
                if (c["component_id"], c["pin_role"]) == (component_id, role))


def _codes(design: dict) -> dict[str, str]:
    return {w.code: w.severity for w in check_pin_compatibility(design, LIB)}


def test_nodemcu_v3_header_matches_its_schematic():
    """J2 and J1 of the V3 schematic, numbered from the antenna end."""
    board = LIB.board("nodemcu-v3")
    left, right = board.header_layout.rows
    j2 = {pin: 15 - k for k, pin in enumerate(left) if pin}
    j1 = {pin: 15 - k for k, pin in enumerate(right) if pin}
    assert j2 == {"D0": 1, "D1": 2, "D2": 3, "D3": 4, "D4": 5, "D5": 8, "D6": 9, "D7": 10, "D8": 11,
                  "RX": 12, "TX": 13, "GND": 14, "3V3": 15}
    assert j1 == {"A0": 1, "5V": 3}
    for pin, pad in board.kicad.pin_map.items():
        assert int(pad) == (2 * (16 - j2[pin]) - 1 if pin in j2 else 2 * (16 - j1[pin])), pin


@pytest.mark.parametrize("board, severity", [("esp12e", "warn"), ("nodemcu-v3", "info")])
def test_undivided_adc_warns(board, severity):
    assert _codes(_design("adc", board=board))["voltage_limit"] == severity


def test_bare_module_has_no_5v_and_says_it_needs_a_supply():
    design = _design("bme280", board="esp12e")
    assert {r.name for r in LIB.board("esp12e").rails} == {"3V3", "GND"}
    assert _codes(design)["rail_note"] == "warn"


@pytest.mark.parametrize("part, role", [("dht", "DATA"), ("tcrt5000", "DO")])
def test_pull_up_inputs_avoid_pins_without_one(part, role):
    design = _design(part, board="wemos-d1-mini")
    assert _pin(design, "p0", role) != "D0"
    for c in design["connections"]:
        if c["pin_role"] == role:
            c["target"]["pin"] = "D0"
    assert _codes(design)["function_unsupported"] == "error"


def test_enc28j60_shares_the_spi_bus():
    out = _yaml(_design("enc28j60", "max31855", board="esp32-devkitc-v4"))
    assert out["ethernet"]["type"] == "ENC28J60"
    assert out["ethernet"]["spi_id"] == out["spi"][0]["id"]
    assert "interrupt_pin" in out["ethernet"]
    assert "network" not in out


def test_ethernet_beside_wifi_sets_the_priority():
    design = _design("enc28j60", board="esp32-devkitc-v4")
    design["fleet"] = {"device_name": "t", "secrets_ref": {"wifi_ssid": "!secret wifi_ssid"}}
    assert _yaml(design)["network"]["priority"] == ["ethernet", "wifi"]
    design["esphome_extras"] = {"network": {"priority": ["wifi", "ethernet"]}}
    assert _yaml(design)["network"]["priority"] == ["wifi", "ethernet"]


def test_enc28j60_is_esp32_only():
    warnings = check_platforms(Design.model_validate(_design("enc28j60", board="wemos-d1-mini")), LIB)
    assert [w.code for w in warnings] == ["platform_unsupported"]


def test_level_converter_keeps_the_two_sides_apart():
    design = Design.model_validate(json.loads((EXAMPLES / "wired-pump-controller.json").read_text()))
    nets = {n.name: {(p.component_id, p.part_id, p.pin_role) for p in n.pads} for n in build_netlist(design, LIB)}
    assert nets["shifter_HV1"] == {("pump_plug", None, "P2"), ("shifter", "j_hv", "1")}
    [low] = [pads for pads in nets.values() if ("shifter", "j_lv", "6") in pads]
    assert ("pump", None, "OUT") in low
    assert not any(pid == "j_hv" for _, pid, _ in low)


def test_level_converter_leaves_unused_channels_unassigned():
    design = _design("level_shifter_4ch", board="esp32-devkitc-v4")
    assert all(c["target"]["kind"] != "gpio" for c in design["connections"])


def test_line_out_dac_grounds_its_mode_pins():
    """Floating, the CJMCU-1334's straps mute it or play noise."""
    design = _design("uda1334a", board="esp32-devkitc-v4")
    grounded = {c["pin_role"] for c in design["connections"] if c["target"].get("rail") == "GND"}
    assert grounded == {"GND", "SCLK", "SF1", "MUTE", "SF0", "PLL", "DEEM"}


def test_line_out_reaches_the_connector():
    design = Design.model_validate(json.loads((EXAMPLES / "line-out-player.json").read_text()))
    nets = {n.name: {(p.component_id, p.part_id, p.pin_role) for p in n.pads} for n in build_netlist(design, LIB)}
    for net, pad, position in (("LOUT", "7", "P1"), ("AGND", "8", "P2"), ("ROUT", "9", "P3")):
        assert nets[f"dac_{net}"] == {("dac", "j_audio", pad), ("amp_plug", None, position)}


@pytest.mark.parametrize("part", ["max98357a", "uda1334a"])
def test_media_player_buffer_fits_without_psram(part):
    [player] = _yaml(_design(part, board="esp32-devkitc-v4"))["media_player"]
    assert int(player["buffer_size"]) <= 50000
