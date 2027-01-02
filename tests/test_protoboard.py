"""Protoboard profiles and the board header layouts placed on them."""
from __future__ import annotations

import json
import math
from itertools import pairwise
from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from wirestudio.library import Library, LibraryProtoboard, default_library
from wirestudio.library.board_check import check_board_yaml

BUNDLED = Path(__file__).resolve().parent.parent / "wirestudio" / "library"
HALF = (BUNDLED / "protoboards" / "adafruit-perma-proto-half.yaml").read_text()
S3 = (BUNDLED / "boards" / "esp32-s3-supermini.yaml").read_text()


@pytest.fixture
def lib(tmp_path):
    return Library(BUNDLED, tmp_path / "user")


def _half(**changes) -> dict:
    data = yaml.safe_load(HALF)
    data.update(changes)
    return data


def test_bundled_protoboards_load(lib):
    boards = {b.id: b for b in lib.list_protoboards()}
    assert set(boards) == {"adafruit-perma-proto-half", "adafruit-perma-proto-full", "gikfun-gk1007"}
    assert len(boards["adafruit-perma-proto-half"].holes()) == 14 * 30
    assert len(boards["adafruit-perma-proto-full"].holes()) == 14 * 60
    assert len(boards["gikfun-gk1007"].holes()) == 10 * 30 + 4 * 28


@pytest.mark.parametrize("board_id", ["adafruit-perma-proto-half", "adafruit-perma-proto-full"])
def test_perma_proto_strips_and_rails(lib, board_id):
    b = lib.protoboard(board_id)
    assert b.node("J16") == b.node("F16") == "16J-F"
    assert b.node("E16") == b.node("A16") == "16E-A"
    assert b.node("F16") != b.node("E16"), "the channel splits a column"
    assert b.node("J16") != b.node("J17")
    assert b.node("TP1") == b.node(f"TP{b.columns}") == "TP"
    assert [(r.name, r.polarity) for r in b.rails] == [
        ("TN", "-"), ("TP", "+"), ("BN", "-"), ("BP", "+")]


def test_gikfun_rails_stop_short_of_the_ends(lib):
    b = lib.protoboard("gikfun-gk1007")
    assert b.node("j16") == b.node("f16") == "16j-f"
    assert b.node("f16") != b.node("e16")
    assert b.columns_of("TP") == (2, 29) and b.columns_of("a") == (1, 30)
    assert b.node("TP2") == b.node("TP29") == "TP"
    with pytest.raises(ValueError, match="TP has columns 2-29"):
        b.hole_xy("TP1")
    # The 41.90 mm the drawing gives between the inner top rail and the upper bottom rail.
    assert b.hole_xy("BN2")[1] - b.hole_xy("TP2")[1] == pytest.approx(41.9)
    assert b.hole_xy("e1")[1] - b.hole_xy("f1")[1] == pytest.approx(7.62)


@pytest.mark.parametrize("board_id", ["adafruit-perma-proto-half", "adafruit-perma-proto-full", "gikfun-gk1007"])
def test_mount_holes_sit_clear_of_every_hole(lib, board_id):
    b = lib.protoboard(board_id)
    for h in b.mount_holes:
        nearest = min(math.dist((h.x_mm, h.y_mm), b.hole_xy(name)) for name in b.holes())
        assert nearest > b.pitch_mm


def test_mount_hole_spacing_matches_the_product_pages(lib):
    half = lib.protoboard("adafruit-perma-proto-half").mount_holes
    assert half[1].x_mm - half[0].x_mm == pytest.approx(73.7, abs=0.1)
    full = lib.protoboard("adafruit-perma-proto-full").mount_holes
    assert [b.x_mm - a.x_mm for a, b in pairwise(full)] == pytest.approx([2.95 * 25.4] * 2, abs=0.05)


def test_hole_positions(lib):
    b = lib.protoboard("adafruit-perma-proto-half")
    assert b.hole_xy("J1") == (3.67, 11.53)
    assert b.hole_xy("A30") == (77.33, 39.47)
    assert b.hole_xy("TN2") == (6.21, 3.91)


@pytest.mark.parametrize("hole, message", [
    ("K1", "no row or rail 'K'"),
    ("J31", "columns 1-30"),
    ("J0", "columns 1-30"),
    ("16J", "not a hole label"),
])
def test_bad_hole_labels(lib, hole, message):
    with pytest.raises(ValueError, match=message):
        lib.protoboard("adafruit-perma-proto-half").parse_hole(hole)


def test_a_row_in_no_strip_is_a_lone_pad():
    b = LibraryProtoboard.model_validate(_half(strips=[["J", "I", "H", "G", "F"]]))
    assert b.node("C4") == "C4"
    assert b.node("J4") == "4J-F"


@pytest.mark.parametrize("changes, message", [
    ({"strips": [["J", "I"], ["I", "H"]]}, "row 'I' is in two strips"),
    ({"strips": [["J", "K"]]}, "strip row 'K' is not one of the rows"),
    ({"rails": [{"name": "J", "y_mm": 3.9, "polarity": "-"}]}, "must be unique"),
    ({"rails": [{"name": "T1", "y_mm": 3.9, "polarity": "-"}]}, "letters only"),
    ({"columns": 40}, "outside the outline"),
    ({"mount_holes": [{"x_mm": 90, "y_mm": 25.5}]}, "outside the outline"),
    ({"rails": [{"name": "TN", "y_mm": 3.9, "polarity": "-", "first_column": 20, "last_column": 10}]},
     "must run within"),
    ({"rails": [{"name": "TN", "y_mm": 3.9, "polarity": "-", "last_column": 31}]}, "must run within"),
])
def test_profile_validation(changes, message):
    with pytest.raises(ValidationError, match=message):
        LibraryProtoboard.model_validate(_half(**changes))


def test_s3_supermini_straddles_the_perma_proto_channel(lib):
    """The module's rows land on rows C and G: one header row per half, so
    each module pin owns a strip."""
    layout = lib.board("esp32-s3-supermini").header_layout
    proto = lib.protoboard("adafruit-perma-proto-half")
    y = {r.name: r.y_mm for r in proto.rows}
    assert [len(row) for row in layout.rows] == [9, 9]
    assert y["C"] - y["G"] == pytest.approx(layout.row_spacing_mm, abs=0.01)
    assert proto.node("G1") != proto.node("C1")


def test_header_layout_passes_board_check(lib):
    report = check_board_yaml(S3, lib)
    assert report.ok, report.errors
    assert "header_layout agrees with kicad.pin_map" in report.verified
    assert any("unreachable on a protoboard" in w and "GPIO48" in w for w in report.warnings)


def test_devkitc_v4_header_order(lib):
    left, right = lib.board("esp32-devkitc-v4").header_layout.rows
    # Espressif's J3 and J2 tables, pin 1 at the antenna end.
    assert left[::-1] == ["GND", "GPIO23", "GPIO22", "GPIO1", "GPIO3", "GPIO21", "GND", "GPIO19", "GPIO18", "GPIO5",
                          "GPIO17", "GPIO16", "GPIO4", "GPIO0", "GPIO2", "GPIO15", None, None, None]
    assert right[::-1] == ["3V3", None, "GPIO36", "GPIO39", "GPIO34", "GPIO35", "GPIO32", "GPIO33", "GPIO25", "GPIO26",
                           "GPIO27", "GPIO14", "GPIO12", "GND", "GPIO13", None, None, None, "5V"]


def test_header_layout_disagreeing_with_pin_map_is_an_error(lib):
    text = S3.replace("- [5V, GND, 3V3, GPIO13,", "- [5V, GND, 3V3, GPIO12,").replace(
        "GPIO13, GPIO12, GPIO11, GPIO10, GPIO9, GPIO8]", "GPIO13, GPIO11, GPIO10, GPIO9, GPIO8]")
    report = check_board_yaml(text, lib)
    assert "header_layout puts GPIO12 on pad 8, but kicad.pin_map says 10" in " | ".join(report.errors)
    assert "header_layout agrees with kicad.pin_map" not in report.verified


def test_header_layout_unknown_and_repeated_pins(lib):
    text = S3.replace("GPIO5, GPIO6, GPIO7]", "GPIO5, GPIO99, GPIO1]")
    errors = " | ".join(check_board_yaml(text, lib).errors)
    assert "GPIO99 is not a GPIO, rail or kicad.pin_map role" in errors
    assert "GPIO1 is already at rows[0][2]" in errors


def test_header_layout_off_the_grid_warns(lib):
    report = check_board_yaml(S3.replace("row_spacing_mm: 15.24", "row_spacing_mm: 16.0"), lib)
    assert any("not a whole number" in w for w in report.warnings)


# --- design.protoboard: placement, connectivity check, build sheet -----------

_FIXTURE = Path(__file__).parent / "fixtures" / "protoboard" / "half-bridge.json"
_GOLDEN = Path(__file__).parent / "golden" / "half-bridge-proto.svg"


def _proto_raw() -> dict:
    return json.loads(_FIXTURE.read_text())


def _codes(raw: dict) -> list[tuple[str, str]]:
    from wirestudio.generate.protoboard_gen import check_protoboard
    from wirestudio.migrate import load_design
    return [(w.code, w.text) for w in check_protoboard(load_design(raw), default_library())]


def test_fixture_matches_netlist():
    assert _codes(_proto_raw()) == []


def test_no_protoboard_block_is_silent():
    from wirestudio.generate.protoboard_gen import check_protoboard
    from wirestudio.migrate import load_design
    raw = _proto_raw()
    del raw["protoboard"]
    assert check_protoboard(load_design(raw), default_library()) == []


def test_unknown_protoboard():
    raw = _proto_raw()
    raw["protoboard"]["board"] = "nope"
    assert [c for c, _ in _codes(raw)] == ["protoboard_unknown_board"]


def test_module_lands_across_the_channel():
    from wirestudio.generate.protoboard_gen import resolve
    from wirestudio.migrate import load_design
    layout = resolve(load_design(_proto_raw()), default_library())
    holes = layout.module.holes
    assert holes["C1"] == "GPIO43" and holes["C9"] == "GPIO7"
    assert holes["G1"] == "5V" and holes["G2"] == "GND" and holes["G9"] == "GPIO8"


def test_module_turned_up_misses_holes():
    raw = _proto_raw()
    raw["protoboard"]["module"]["usb"] = "up"
    assert "protoboard_module_off_board" in [c for c, _ in _codes(raw)]


def test_part_shifted_onto_wrong_strips_shorts_and_splits():
    raw = _proto_raw()
    r3 = next(p for p in raw["protoboard"]["parts"] if p["part"] == "bridge.r_pd_a")
    r3["pins"] = {"1": "E14", "2": "E15"}
    codes = [c for c, _ in _codes(raw)]
    assert codes.count("protoboard_short") == 2
    assert "protoboard_net_split" in codes


def test_missing_jumper_splits_net():
    raw = _proto_raw()
    raw["protoboard"]["wires"] = [w for w in raw["protoboard"]["wires"] if w["holes"] != ["E16", "F16"]]
    assert _codes(raw) == [(
        "protoboard_net_split",
        "bridge_gate_a is in 2 pieces: Q1.G, R1.2 | Q2.G, Q3.C",
    )]


def test_rail_polarity():
    raw = _proto_raw()
    swap = {"TN": "TP", "TP": "TN", "BN": "BP", "BP": "BN"}

    def flip(hole: str) -> str:
        return swap[hole[:2]] + hole[2:] if hole[:2] in swap else hole

    for p in raw["protoboard"]["parts"]:
        p["pins"] = {pin: flip(h) for pin, h in p["pins"].items()}
    for w in raw["protoboard"]["wires"]:
        w["holes"] = [flip(h) for h in w["holes"]]
    assert _codes(raw) == [
        ("protoboard_rail_polarity", "rail TN is marked - but carries +5V"),
        ("protoboard_rail_polarity", "rail TP is marked + but carries GND"),
        ("protoboard_rail_polarity", "rail BN is marked - but carries +5V"),
        ("protoboard_rail_polarity", "rail BP is marked + but carries GND"),
    ]


def test_unused_module_pin_joined_is_a_short():
    raw = _proto_raw()
    raw["protoboard"]["wires"].append({"holes": ["B5", "B13"], "side": "under"})
    texts = [t for c, t in _codes(raw) if c == "protoboard_short"]
    assert texts and "M1 GPIO3 (unconnected)" in texts[0]


def test_under_module_and_mount_hole():
    raw = _proto_raw()
    raw["protoboard"]["module"]["socketed"] = False
    raw["protoboard"]["wires"].append({"holes": ["D4", "D30"]})
    codes = [c for c, _ in _codes(raw)]
    assert "protoboard_mount_hole_covered" in codes
    assert "protoboard_under_module" in codes


def test_hole_reuse_and_bad_input():
    raw = _proto_raw()
    parts = raw["protoboard"]["parts"]
    parts[3]["pins"]["1"] = "J18"
    parts[0]["pins"]["X"] = "J1"
    parts.append({"part": "bridge.nope", "pins": {}})
    parts.append({"part": "bridge.q_hi_a", "pins": {}})
    raw["protoboard"]["wires"].append({"holes": ["Z1", "A1"]})
    codes = [c for c, _ in _codes(raw)]
    for code in ("protoboard_hole_reused", "protoboard_unknown_pin", "protoboard_unknown_part",
                 "protoboard_duplicate_part", "protoboard_bad_hole"):
        assert code in codes, code


def test_unplaced_parts_are_info():
    from wirestudio.generate.protoboard_gen import check_protoboard
    from wirestudio.migrate import load_design
    raw = _proto_raw()
    raw["protoboard"]["parts"] = raw["protoboard"]["parts"][:1]
    del raw["protoboard"]["module"]
    ws = [w for w in check_protoboard(load_design(raw), default_library()) if w.code == "protoboard_unplaced"]
    assert {w.level for w in ws} == {"info"}
    assert "Q2" in ws[0].text and "Q1" not in ws[0].text.split(": ")[1].split(", ")


def test_sheet_golden():
    from wirestudio.generate.protoboard_gen import render_svg
    from wirestudio.migrate import load_design
    svg = render_svg(load_design(_proto_raw()), default_library())
    assert svg == _GOLDEN.read_text(), (
        "regenerate: python -m wirestudio.generate.protoboard_gen "
        "tests/fixtures/protoboard/half-bridge.json -o tests/golden/half-bridge-proto.svg")


def test_validate_endpoint_reports_protoboard():
    from fastapi.testclient import TestClient

    from wirestudio.api.app import create_app
    raw = _proto_raw()
    raw["protoboard"]["wires"] = raw["protoboard"]["wires"][1:]
    body = TestClient(create_app()).post("/design/validate", json=raw).json()
    assert body["ok"] is True
    assert [w["code"] for w in body["warnings"] if w["code"].startswith("protoboard_")] == [
        "protoboard_net_split"]


# --- auto-placement -----------------------------------------------------------

_AUTO = Path(__file__).parent / "fixtures" / "protoboard" / "half-bridge-auto.json"
_AUTO_GOLDEN = Path(__file__).parent / "golden" / "half-bridge-auto.svg"


def _complete(raw: dict):
    from wirestudio.generate.protoboard_place import complete
    from wirestudio.migrate import load_design
    return complete(load_design(raw), default_library())


def test_lead_offsets():
    from wirestudio.generate.protoboard_place import lead_offsets
    assert lead_offsets("Package_TO_SOT_THT:TO-220-3_Vertical", 3) == [(0, 1, 2)]
    assert lead_offsets("TerminalBlock_Phoenix:TerminalBlock_Phoenix_MKDS-1,5-2_1x02_P5.00mm_Horizontal", 2) \
        == [(0, 2)]
    assert lead_offsets("Capacitor_THT:C_Disc_D5.0mm_W2.5mm_P5.00mm", 2)[0] == (0, 2)
    assert lead_offsets("Capacitor_THT:CP_Radial_D8.0mm_P3.50mm", 2)[0] == (0, 1)
    assert (0, 3) in lead_offsets("Resistor_THT:R_Axial_DIN0207_L6.3mm_D2.5mm_P10.16mm_Horizontal", 2)
    assert lead_offsets("Resistor_SMD:R_0805_2012Metric", 2) == []
    assert lead_offsets("Connector_PinHeader_1.27mm:PinHeader_1x05_P1.27mm_Vertical", 5) == []


def test_lead_order():
    from wirestudio.generate.protoboard_place import lead_order
    lib = default_library()
    assert lead_order(lib.component("grove-aht20"), None) == ["SCL", "SDA", "VCC", "GND"]
    assert lead_order(lib.component("potentiometer"), None) == ["VCC", "WIPER", "GND"]
    assert lead_order(lib.component("bh1750"), None) == ["VCC", "GND", "SDA", "SCL", "ADDR"]
    assert lead_order(lib.component("ds18b20"), None) is None


def test_auto_placement_checks_clean():
    assert _codes(json.loads(_AUTO.read_text())) == []


def test_auto_placement_is_complete_and_deterministic():
    raw = json.loads(_AUTO.read_text())
    filled, notes = _complete(raw)
    assert notes == []
    assert filled.module is not None and filled.module.usb == "left"
    assert len(filled.parts) == 15 and filled.wires
    assert _complete(raw)[0] == filled


def test_auto_placement_keeps_pins():
    raw = json.loads(_AUTO.read_text())
    hand = _proto_raw()["protoboard"]
    raw["protoboard"]["module"] = hand["module"]
    raw["protoboard"]["parts"] = hand["parts"][:3]
    filled, _ = _complete(raw)
    assert filled.module.first_pin == "C1"
    assert [p.model_dump() for p in filled.parts[:3]] == [
        {**p, "off_board": p.get("off_board", False)} for p in hand["parts"][:3]]
    assert _codes(raw) == []


def test_auto_place_off_leaves_the_block_alone():
    raw = json.loads(_AUTO.read_text())
    raw["protoboard"]["auto_place"] = False
    filled, notes = _complete(raw)
    assert filled.parts == [] and filled.wires == [] and filled.module is None
    assert [n.code for n in notes] == ["protoboard_unplaced", "protoboard_unplaced"]


@pytest.mark.parametrize("board", ["adafruit-perma-proto-half", "adafruit-perma-proto-full", "gikfun-gk1007"])
def test_a_module_too_wide_for_a_free_hole_each_side_is_wired_underneath(board):
    from wirestudio.generate.protoboard_gen import _inside, resolve, with_placement
    from wirestudio.migrate import load_design
    lib = default_library()
    raw = json.loads((BUNDLED.parent / "examples" / "air-quality-station.json").read_text())
    raw["protoboard"] = {"board": board}
    placed, notes = with_placement(load_design(raw), lib)
    assert placed.protoboard.module is not None
    assert not any("DevKitC" in n.text for n in notes)
    layout = resolve(placed, lib)
    under = [w for w in placed.protoboard.wires for h in w.holes
             if h not in layout.module.holes and _inside(layout.module.body, *layout.profile.hole_xy(h))]
    assert under and {w.side for w in under} == {"under"}


def test_a_rail_missing_from_the_kicad_symbol_still_gets_its_net():
    from wirestudio.generate.protoboard_gen import resolve, with_placement
    from wirestudio.migrate import load_design
    lib = default_library()
    assert "5V" not in lib.board("esp32-devkitc-v4").kicad.pin_map
    raw = json.loads((BUNDLED.parent / "examples" / "garage-motion.json").read_text())
    raw["protoboard"] = {"board": "adafruit-perma-proto-full"}
    placed, _ = with_placement(load_design(raw), lib)
    nets = {p.label.split(" ", 1)[1]: p.net for p in resolve(placed, lib).pins if p.module}
    assert nets["5V"] == "+5V" and nets["3V3"] == "+3V3"


def test_auto_placement_notes_what_it_cannot_place():
    raw = json.loads((BUNDLED.parent / "examples" / "air-quality-station.json").read_text())
    raw["protoboard"] = {"board": "adafruit-perma-proto-half"}
    _, notes = _complete(raw)
    assert notes and {n.level for n in notes} == {"info"}
    assert all("not placed" in n.text or "off the board" in n.text for n in notes)


def _wire_overlaps(profile, wires) -> list[tuple[str, ...]]:
    """Wire pairs that lie along each other, and wires over a mounting hole."""
    def span(w):
        (xa, ya), (xb, yb) = (profile.hole_xy(h) for h in w.holes)
        if abs(ya - yb) < 0.01:
            return ("row", round(ya, 2), min(xa, xb), max(xa, xb))
        if abs(xa - xb) < 0.01:
            return ("col", round(xa, 2), min(ya, yb), max(ya, yb))
        return None

    out = []
    spans = [(w, span(w)) for w in wires]
    for i, (w1, s1) in enumerate(spans):
        for w2, s2 in spans[i + 1:]:
            if s1 and s2 and s1[:2] == s2[:2] and min(s1[3], s2[3]) - max(s1[2], s2[2]) > 0.01:
                out.append((*w1.holes, *w2.holes))
        for mh in profile.mount_holes:
            r = (mh.diameter_mm or 3.2) / 2
            if s1 and s1[0] == "row" and abs(mh.y_mm - s1[1]) < r and s1[2] < mh.x_mm < s1[3]:
                out.append((*w1.holes, "mount hole"))
            if s1 and s1[0] == "col" and abs(mh.x_mm - s1[1]) < r and s1[2] < mh.y_mm < s1[3]:
                out.append((*w1.holes, "mount hole"))
    return out


@pytest.mark.parametrize("board", ["adafruit-perma-proto-half", "adafruit-perma-proto-full", "gikfun-gk1007"])
def test_auto_placement_passes_its_own_check_on_every_example(board):
    from wirestudio.generate.protoboard_gen import check_protoboard, with_placement
    from wirestudio.migrate import load_design
    lib = default_library()
    profile = lib.protoboard(board)
    failures = []
    for path in sorted((BUNDLED.parent / "examples").glob("*.json")):
        raw = json.loads(path.read_text())
        raw["protoboard"] = {"board": board}
        placed, notes = with_placement(load_design(raw), lib)
        failures += [(path.stem, "overlap", *o) for o in _wire_overlaps(profile, placed.protoboard.wires)]
        fixed = placed.model_copy(update={"protoboard": placed.protoboard.model_copy(update={"auto_place": False})})
        failures += [(path.stem, w.code, w.text) for w in [*notes, *check_protoboard(fixed, lib)]
                     if w.level != "info"]
    assert failures == []


def test_auto_wiring_runs_along_rows_and_columns():
    from wirestudio.generate.protoboard_gen import with_placement
    from wirestudio.migrate import load_design
    lib = default_library()
    placed, _ = with_placement(load_design(json.loads(_AUTO.read_text())), lib)
    profile = lib.protoboard(placed.protoboard.board)
    diagonal = []
    for w in placed.protoboard.wires:
        (xa, ya), (xb, yb) = (profile.hole_xy(h) for h in w.holes)
        if abs(xa - xb) > 0.01 and abs(ya - yb) > 0.01:
            diagonal.append(w.holes)
    assert len(diagonal) <= 3, diagonal
    assert _wire_overlaps(profile, placed.protoboard.wires) == []


def test_auto_sheet_golden():
    from wirestudio.generate.protoboard_gen import render_svg
    from wirestudio.migrate import load_design
    svg = render_svg(load_design(json.loads(_AUTO.read_text())), default_library())
    assert svg == _AUTO_GOLDEN.read_text(), (
        "regenerate: python -m wirestudio.generate.protoboard_gen "
        "tests/fixtures/protoboard/half-bridge-auto.json -o tests/golden/half-bridge-auto.svg")


def _auto_design() -> dict:
    return json.loads(_AUTO.read_text())


def test_set_protoboard_tool(lib):
    from wirestudio.agent.tools import execute_tool

    design = _auto_design()
    design["protoboard"]["parts"] = [{"part": "r_gate_a", "pins": {"1": "A1", "2": "A3"}}]
    out, err = execute_tool("set_protoboard", {"board": "adafruit-perma-proto-half", "auto_place": False}, design, lib)
    assert not err and json.loads(out)["protoboard"]["pinned_parts"] == 1
    assert design["protoboard"]["auto_place"] is False
    execute_tool("set_protoboard", {"board": "adafruit-perma-proto-full"}, design, lib)
    assert design["protoboard"] == {"board": "adafruit-perma-proto-full", "auto_place": True}
    _, err = execute_tool("set_protoboard", {"board": "no-such-board"}, design, lib)
    assert err
    execute_tool("set_protoboard", {"board": ""}, design, lib)
    assert "protoboard" not in design


def test_layout_and_pin_tools(lib):
    from wirestudio.agent.tools import execute_tool

    design = _auto_design()
    out, err = execute_tool("protoboard_layout", {}, design, lib)
    layout = json.loads(out)
    assert not err and layout["ok"] and layout["warnings"] == []
    assert layout["module"]["usb"] == "left" and len(layout["parts"]) == 15
    assert all(p["ref"] for p in layout["parts"])
    assert "GND" in layout["nets"]

    out, err = execute_tool("pin_protoboard_layout", {}, design, lib)
    assert not err and json.loads(out)["pinned"]["parts"] == 15
    assert len(design["protoboard"]["wires"]) == len(layout["wires"])
    again = json.loads(execute_tool("protoboard_layout", {}, design, lib)[0])
    assert again["warnings"] == [] and again["wires"] == layout["wires"]

    del design["protoboard"]
    assert not json.loads(execute_tool("protoboard_layout", {}, design, lib)[0])["ok"]


def test_protoboard_api():
    from fastapi.testclient import TestClient

    from wirestudio.api.app import create_app

    client = TestClient(create_app())
    ids = {p["id"] for p in client.get("/library/protoboards").json()}
    assert ids == {"adafruit-perma-proto-half", "adafruit-perma-proto-full", "gikfun-gk1007"}
    design = _auto_design()
    r = client.post("/design/protoboard", json=design)
    assert r.status_code == 200
    assert r.json()["svg"].startswith("<svg") and len(r.json()["parts"]) == 15
    design["protoboard"]["board"] = "no-such-board"
    assert client.post("/design/protoboard", json=design).status_code == 422
    del design["protoboard"]
    assert client.post("/design/protoboard", json=design).status_code == 422
