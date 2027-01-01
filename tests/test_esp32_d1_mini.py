"""ESP32 D1 Mini (MiniKit): four header rows, read off the board's silkscreen."""
from __future__ import annotations

from wirestudio.library import default_library
from wirestudio.seed import seed_onboard_components

LIB = default_library()
BOARD = LIB.board("esp32-d1-mini")

# Component side, antenna up, from the antenna end.
LEFT_OUTER = ["GND", None, "GPIO39", "GPIO35", "GPIO33", "GPIO34", "GPIO14", None, None, None]
LEFT_INNER = [None, "GPIO36", "GPIO26", "GPIO18", "GPIO19", "GPIO23", "GPIO5", "3V3", "GPIO13", None]
RIGHT_INNER = ["GPIO1", "GPIO3", "GPIO22", "GPIO21", "GPIO17", "GPIO16", "GND", "5V", "GPIO15", None]
RIGHT_OUTER = ["GND", "GPIO27", "GPIO25", "GPIO32", "GPIO12", "GPIO4", "GPIO0", "GPIO2", None, None]


def test_pin_map_matches_the_silkscreen():
    pads: dict[str, str] = {}
    for start, row in ((1, LEFT_OUTER + LEFT_INNER), (2, RIGHT_OUTER + RIGHT_INNER)):
        for k, role in enumerate(row):
            if role:
                pads.setdefault(role, str(start + 2 * k))
    assert BOARD.kicad.pin_map == pads
    assert set(BOARD.gpio_capabilities) <= set(pads)


def test_inner_rows_follow_the_d1_mini():
    d1_mini = {"D0": 26, "D1": 22, "D2": 21, "D3": 17, "D4": 16, "D5": 18, "D6": 19, "D7": 23, "D8": 5, "A0": 36}
    left = [None, "A0", "D0", "D5", "D6", "D7", "D8", "3V3"]
    right = ["GPIO1", "GPIO3", "D1", "D2", "D3", "D4", "GND", "5V"]
    for labels, row in ((left, LEFT_INNER), (right, RIGHT_INNER)):
        assert [f"GPIO{d1_mini[p]}" if p in d1_mini else p for p in labels] == row[:8]


def test_onboard_led_is_active_high_on_gpio2():
    frag = seed_onboard_components(BOARD, LIB)
    assert frag["warnings"] == []
    assert [c["target"]["pin"] for c in frag["connections"]] == ["GPIO2"]
