"""The `hbridge` template's three expose modes: bare outputs for a control
loop, interlocked forward/reverse switches, and ESPHome's hbridge fan."""
from __future__ import annotations

import pytest

from wirestudio.generate.yaml_gen import render_yaml
from wirestudio.library import default_library
from wirestudio.model import Design


@pytest.fixture
def lib():
    return default_library()


@pytest.mark.parametrize("expose, present, absent", [
    ("none", ["platform: gpio", "id: m_in1"], ["fan:", "switch:"]),
    ("switches", ["interlock:", "name: Motor forward"], ["output:", "fan:"]),
    ("fan", ["platform: ledc", "platform: hbridge", "pin_a: m_in1"], ["switch:"]),
])
def test_hbridge_expose_modes(lib, expose, present, absent):
    design = Design.model_validate({
        "schema_version": "0.1", "id": "t", "name": "t",
        "board": {"library_id": "esp32-devkitc-v4", "mcu": "esp32", "framework": "esp-idf"},
        "power": {"supply": "usb-5v", "rail_voltage_v": 5.0, "budget_ma": 2000},
        "components": [{"id": "m", "library_id": "hbridge", "label": "Motor",
                        "params": {"expose": expose}}],
        "buses": [], "requirements": [], "warnings": [],
        "connections": [
            {"component_id": "m", "pin_role": "IN1", "target": {"kind": "gpio", "pin": "GPIO18"}},
            {"component_id": "m", "pin_role": "IN2", "target": {"kind": "gpio", "pin": "GPIO19"}},
        ],
    })
    text = render_yaml(design, lib)
    for needle in present:
        assert needle in text
    for needle in absent:
        assert needle not in text


def _wired(component, pins, board="esp32-devkitc-v4", **params):
    return {"schema_version": "0.1", "id": "t", "name": "t",
            "board": {"library_id": board, "mcu": "esp8266" if board == "wemos-d1-mini" else "esp32",
                      "framework": "arduino" if board == "wemos-d1-mini" else "esp-idf"},
            "power": {"supply": "usb-5v", "rail_voltage_v": 5.0, "budget_ma": 2000},
            "components": [{"id": "m", "library_id": component, "label": "Motor", "params": params}],
            "buses": [], "requirements": [], "warnings": [],
            "connections": [{"component_id": "m", "pin_role": r, "target": {"kind": "gpio", "pin": p}}
                            for r, p in pins.items()]}


def test_high_voltage_bridges_state_their_datasheet_range(lib):
    rated = {c: (lib.component(c).electrical.vcc_min, lib.component(c).electrical.vcc_max)
             for c in ("hbridge", "drv8871", "l298n")}
    assert rated == {"hbridge": (2.7, 12.0), "drv8871": (6.5, 45.0), "l298n": (4.8, 46.0)}


@pytest.mark.parametrize("expose", ["none", "switches", "fan"])
def test_drv8871_renders_as_the_hbridge_does(lib, expose):
    pins = {"IN1": "GPIO18", "IN2": "GPIO19"}
    texts = [render_yaml(Design.model_validate(_wired(c, pins, expose=expose)), lib) for c in ("hbridge", "drv8871")]
    assert texts[0] == texts[1]


@pytest.mark.parametrize("expose", ["none", "switches", "fan"])
def test_l298n_drives_its_enable_only_when_wired(lib, expose):
    pins = {"IN1": "GPIO18", "IN2": "GPIO19"}
    jumpered = render_yaml(Design.model_validate(_wired("l298n", pins, expose=expose)), lib)
    assert "m_en" not in jumpered
    wired = render_yaml(Design.model_validate(_wired("l298n", {**pins, "EN": "GPIO21"}, expose=expose)), lib)
    assert "id: m_en" in wired
    assert ("enable_pin: m_en" in wired) == (expose == "fan")
    assert ("restore_mode: ALWAYS_ON" in wired) == (expose == "switches")
