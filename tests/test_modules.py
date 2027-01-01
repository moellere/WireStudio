from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from wirestudio.api.app import create_app
from wirestudio.csp.compatibility import check_pin_compatibility
from wirestudio.csp.pin_solver import solve_pins
from wirestudio.designs.seed import insert_module
from wirestudio.generate import render_yaml
from wirestudio.generate.ascii_gen import render_ascii
from wirestudio.library import LibraryModule, default_library
from wirestudio.model import Design


def _base_design() -> dict:
    return {
        "schema_version": "0.1", "id": "t", "name": "t",
        "board": {"library_id": "esp32-devkitc-v4", "mcu": "esp32", "framework": "arduino"},
        "power": {"supply": "usb-5v", "rail_voltage_v": 5.0},
        "components": [], "buses": [], "connections": [],
    }


# --- library ----------------------------------------------------------------

def test_library_loads_module():
    m = default_library().module("oled-knob-13")
    assert len(m.components) == 5
    assert {c.library_id for c in m.components} == {"ssd1306", "rotary_encoder", "gpio_input"}


def test_list_modules_includes_oled_knob():
    assert "oled-knob-13" in {m.id for m in default_library().list_modules()}


def test_unknown_module_raises():
    with pytest.raises(FileNotFoundError):
        default_library().module("nope")


@pytest.mark.parametrize("module_id", [m.id for m in default_library().list_modules()])
@pytest.mark.parametrize("board_id,mcu", [
    ("esp32-devkitc-v4", "esp32"),
    ("wemos-d1-mini", "esp8266"),
])
def test_module_inserts_solves_and_renders(module_id, board_id, mcu):
    """Every bundled module must expand into real components that auto-wire,
    solve to concrete pins with no unresolved connections, and render valid
    ESPHome YAML -- on both an ESP32 and an ESP8266 host."""
    lib = default_library()
    m = lib.module(module_id)
    if module_id == "uno-tft-24" and mcu == "esp8266":
        board_id, mcu = "arduino-uno", "avr"  # 13 signals; a D1 mini has 11 pins
    d = _base_design()
    d["board"] = {"library_id": board_id, "mcu": mcu, "framework": "arduino"}
    d["power"]["budget_ma"] = 1000
    _, d = insert_module(d, lib, m)
    assert len(d["components"]) == len(m.components)
    result = solve_pins(d, lib)
    assert result.unresolved == [], f"{module_id}/{board_id}: {result.unresolved}"
    yaml_out = render_yaml(Design.model_validate(result.design), lib)
    assert yaml_out.strip()


# --- insert_module ----------------------------------------------------------

def test_insert_module_adds_all_components_with_provenance():
    lib = default_library()
    inst, d = insert_module(_base_design(), lib, lib.module("oled-knob-13"))
    assert len(d["components"]) == 5
    assert all(c["module"]["instance"] == inst for c in d["components"])
    assert all(c["module"]["module_id"] == "oled-knob-13" for c in d["components"])
    disp = next(c for c in d["components"] if c["library_id"] == "ssd1306")
    assert disp["params"]["model"] == "SH1106 128x64"
    assert any(b["type"] == "i2c" for b in d["buses"])  # OLED's bus auto-seeded


def test_insert_module_twice_gives_distinct_instances():
    lib = default_library()
    m = lib.module("oled-knob-13")
    d = _base_design()
    inst1, d = insert_module(d, lib, m)
    inst2, d = insert_module(d, lib, m)
    assert inst1 != inst2
    assert len(d["components"]) == 10
    assert {c["module"]["instance"] for c in d["components"]} == {inst1, inst2}


def test_bom_collapses_module_to_one_line():
    lib = default_library()
    _, d = insert_module(_base_design(), lib, lib.module("oled-knob-13"))
    bom = render_ascii(Design.model_validate(d), lib).split("BOM:")[1]
    # one module line; no individual SH1106 / encoder / button part lines
    assert bom.count("OLED + EC11 encoder combo module") == 1
    assert "SSD1306" not in bom
    assert "rotary encoder" not in bom.lower()


# --- API --------------------------------------------------------------------

@pytest.fixture
def client() -> TestClient:
    return TestClient(create_app())


def test_api_list_modules(client):
    r = client.get("/library/modules")
    assert r.status_code == 200
    mods = {m["id"]: m for m in r.json()}
    assert mods["oled-knob-13"]["component_count"] == 5


def test_api_get_module(client):
    r = client.get("/library/modules/oled-knob-13")
    assert r.status_code == 200
    assert len(r.json()["components"]) == 5


def test_api_get_module_404(client):
    assert client.get("/library/modules/nope").status_code == 404


def test_api_insert_module(client):
    r = client.post("/design/insert_module?module_id=oled-knob-13", json=_base_design())
    assert r.status_code == 200
    d = r.json()
    assert len(d["components"]) == 5
    assert all(c["module"]["module_id"] == "oled-knob-13" for c in d["components"])


def test_api_insert_module_unknown_404(client):
    r = client.post("/design/insert_module?module_id=nope", json=_base_design())
    assert r.status_code == 404


# --- shields ------------------------------------------------------------------

def _d1_mini() -> dict:
    d = _base_design()
    d["board"] = {"library_id": "wemos-d1-mini", "mcu": "esp8266", "framework": "arduino"}
    return d


def _pins(design: dict) -> dict[str, str]:
    return {
        f"{c['component_id']}.{c['pin_role']}": c["target"]["pin"]
        for c in design["connections"] if c["target"]["kind"] == "gpio"
    }


@pytest.mark.parametrize("module_id", [m.id for m in default_library().list_modules()])
def test_module_pins_name_real_roles_and_board_pins(module_id):
    lib = default_library()
    m = lib.module(module_id)
    for board_id in m.fits:
        board = lib.board(board_id)
        for mc in m.components:
            roles = {p.role for p in lib.component(mc.library_id).electrical.pins}
            assert set(mc.pins) | set(mc.unconnected) <= roles
            assert set(mc.pins.values()) <= set(board.gpio_capabilities)


def test_module_with_pins_must_name_a_board():
    with pytest.raises(ValueError, match="fits"):
        LibraryModule.model_validate({
            "id": "x", "name": "x",
            "components": [{"id_hint": "b", "library_id": "gpio_input", "pins": {"IN": "D3"}}],
        })


@pytest.mark.parametrize("module_id,pin_of,pin", [
    ("d1-mini-button", "button.IN", "D3"),
    ("d1-mini-rgb-led", "ring.DIN", "D4"),
    ("d1-mini-pir", "pir.OUT", "D3"),
    ("d1-mini-battery", "battery.IN", "A0"),
])
def test_shield_keeps_its_pin_on_the_board_it_fits(module_id, pin_of, pin):
    lib = default_library()
    _, d = insert_module(_d1_mini(), lib, lib.module(module_id))
    assert _pins(solve_pins(d, lib).design)[pin_of] == pin


def test_shield_on_another_board_leaves_pins_to_the_solver():
    lib = default_library()
    _, d = insert_module(_base_design(), lib, lib.module("d1-mini-button"))
    assert "locked_pins" not in d["components"][0]
    assert _pins(solve_pins(d, lib).design)["button.IN"].startswith("GPIO")


def test_two_shields_on_one_pin_conflict():
    lib = default_library()
    d = _d1_mini()
    for m in ("d1-mini-button", "d1-mini-pir"):
        insert_module(d, lib, lib.module(m))
    codes = {w.code for w in solve_pins(d, lib).warnings}
    assert "gpio_conflict" in codes


def test_pir_shield_on_its_shipped_pin_warns_about_boot():
    lib = default_library()
    _, d = insert_module(_d1_mini(), lib, lib.module("d1-mini-pir"))
    warnings = check_pin_compatibility(solve_pins(d, lib).design, lib)
    assert ("boot_strap_driven", "D3") in {(w.code, w.pin) for w in warnings}


def test_power_shield_replaces_the_supply():
    lib = default_library()
    _, d = insert_module(_d1_mini(), lib, lib.module("d1-mini-dc-power"))
    assert d["components"] == []
    assert Design.model_validate(d).power.budget_ma == 1000
    assert d["power"]["supply"] == "dc-7-24v"


def test_battery_reading_undoes_both_dividers():
    lib = default_library()
    _, d = insert_module(_d1_mini(), lib, lib.module("d1-mini-battery"))
    [flt] = d["components"][0]["params"]["filters"]
    assert flt["multiply"] == pytest.approx((130 + 220 + 100) / 100)


def test_oled_shield_does_not_take_a_reset_pin():
    lib = default_library()
    _, d = insert_module(_d1_mini(), lib, lib.module("d1-mini-oled-066"))
    assert _pins(solve_pins(d, lib).design) == {}
    assert (d["buses"][0]["sda"], d["buses"][0]["scl"]) == ("D2", "D1")
