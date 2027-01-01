"""Where a KiCad library file lives.

KiCad's own libraries come from the machine; the few symbols and footprints
they lack ship in `library/kicad/` under the library name `WireStudio`.
"""
from __future__ import annotations

from pathlib import Path

BUNDLED_LIB = "WireStudio"
BUNDLED_DIR = Path(__file__).resolve().parent.parent / "library" / "kicad"


def symbol_lib_path(lib: str, sym_dir: Path) -> Path:
    return (BUNDLED_DIR if lib == BUNDLED_LIB else sym_dir) / f"{lib}.kicad_sym"


def footprint_path(footprint_ref: str, fp_dir: Path) -> Path:
    """`LIB:NAME` -> `<dir>/LIB.pretty/NAME.kicad_mod`."""
    lib, name = footprint_ref.split(":", 1)
    return (BUNDLED_DIR if lib == BUNDLED_LIB else fp_dir) / f"{lib}.pretty" / f"{name}.kicad_mod"
