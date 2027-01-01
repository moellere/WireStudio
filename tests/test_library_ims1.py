"""IMS-1: what the datasheet makes dangerous stays out of every output."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml

from wirestudio.generate import circuitpython_gen, micropython_gen
from wirestudio.generate.yaml_gen import build_yaml_dict
from wirestudio.kicad.generator import generate_skidl
from wirestudio.library import default_library
from wirestudio.model import Design
from wirestudio.validate import check_electrical

EXAMPLE = Path(__file__).resolve().parent.parent / "wirestudio" / "examples" / "winch-driver.json"
LIB = default_library()


def _design(board: str | None = None, drop: tuple[str, ...] = (), **params) -> Design:
    raw = json.loads(EXAMPLE.read_text())
    raw["components"][0]["params"] = params
    raw["connections"] = [c for c in raw["connections"] if c["pin_role"] not in drop]
    if board == "esp8266":
        raw["board"] = {"library_id": "wemos-d1-mini", "mcu": "esp8266", "framework": "arduino"}
        for c, pin in zip(raw["connections"], ("D1", "D5", "D6", "A0")):
            c["target"]["pin"] = pin
    return Design.model_validate(raw)


@pytest.mark.parametrize("board, platform, hz", [(None, "ledc", "16000 Hz"), ("esp8266", "esp8266_pwm", "1000 Hz")])
def test_the_pwm_input_is_capped_and_decay_is_fast(board, platform, hz):
    config = build_yaml_dict(_design(board, drop=("VT",)), LIB)
    outputs = {o["id"]: o for o in config["output"]}
    assert {o["platform"] for o in outputs.values()} == {platform}
    assert {o["frequency"] for o in outputs.values()} == {hz}
    assert outputs["winch_en"]["max_power"] == "98%"
    fan = config["fan"][0]
    assert (fan["decay_mode"], fan["enable_pin"]) == ("fast", "winch_en")
    # ESPHome drives pin_b for forward, which is RPWM on this board.
    assert (fan["pin_a"], fan["pin_b"]) == ("winch_lpwm", "winch_rpwm")


def test_sense_readings_undo_the_divider_and_the_modules_gain():
    sensors = {s["id"]: s["filters"][0]["multiply"] for s in build_yaml_dict(_design(), LIB)["sensor"]}
    # 12 V supply: 3.741 V at VT, a 22k/10k divider after it. Likewise 20 A.
    assert 12 * 0.311769 / 3.2 * sensors["winch_voltage"] == pytest.approx(12, abs=0.01)
    assert 20 * 0.155 / 3.2 * sensors["winch_current"] == pytest.approx(20, abs=0.01)


def test_sense_pins_are_optional():
    assert "sensor" not in build_yaml_dict(_design(drop=("CT", "VT")), LIB)


def test_a_divider_too_light_for_the_adc_warns():
    assert check_electrical(_design(), LIB) == []
    assert check_electrical(_design(r_top=10000), LIB)


@pytest.mark.parametrize("gen", [circuitpython_gen, micropython_gen])
def test_script_throttles_cap_the_duty(gen):
    out = gen.generate_code(_design(), LIB)
    assert "min(abs(speed), 0.98)" in out["code"]


def test_v_plus_is_never_offered_or_netted():
    comp = LIB.component("ims-1")
    assert not any(p.kind == "power" for p in comp.electrical.pins)
    header = next(p for p in comp.subcircuit.parts if p.id == "j_ctl")
    assert "1" not in header.pins
    assert "pin 1" in comp.notes
    assert yaml.safe_load(EXAMPLE.read_text())["components"][0]["library_id"] == comp.id
    assert generate_skidl(_design(), LIB)
