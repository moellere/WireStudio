"""Protoboard profiles and the board header layouts placed on them."""
from __future__ import annotations

import math
from itertools import pairwise
from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from wirestudio.library import Library, LibraryProtoboard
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
    assert set(boards) == {"adafruit-perma-proto-half", "adafruit-perma-proto-full"}
    assert len(boards["adafruit-perma-proto-half"].holes()) == 14 * 30
    assert len(boards["adafruit-perma-proto-full"].holes()) == 14 * 60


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


@pytest.mark.parametrize("board_id", ["adafruit-perma-proto-half", "adafruit-perma-proto-full"])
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
