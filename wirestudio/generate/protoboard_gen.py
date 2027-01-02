"""Protoboard build sheet and connectivity check for `design.protoboard`.

Holes join into copper nodes (a strip, a rail, a lone pad); wires join two
nodes; every placed pin lands on its hole's node. The check compares the
groups that result against the design's netlist (`build_netlist`), so the
sheet and the KiCad artifacts agree on what is connected to what.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from html import escape

from wirestudio.kicad.netlist import BOARD_KEY, assign_refs, build_netlist, placed_parts
from wirestudio.library import Library, LibraryBoard, LibraryProtoboard
from wirestudio.model import Design, DesignWarning, ProtoModule

_SNAP_MM = 0.3


@dataclass
class PinAt:
    """One placed pin: `label` is how the sheet and warnings name it
    (`Q1.G`, `M1 GPIO4`), `net` the netlist net it belongs on, None when
    the design leaves it unconnected."""
    label: str
    hole: str
    net: str | None
    module: bool = False


@dataclass
class ModulePlace:
    holes: dict[str, str]  # hole -> role ("" for a pad with no role)
    body: tuple[float, float, float, float]  # x0, y0, x1, y1 in mm
    usb_edge: tuple[float, float, float, float]
    name: str
    socketed: bool


@dataclass
class Layout:
    profile: LibraryProtoboard
    refs: dict[str, str]
    pins: list[PinAt] = field(default_factory=list)
    module: ModulePlace | None = None
    warnings: list[DesignWarning] = field(default_factory=list)


def _warn(layout: Layout, code: str, text: str, level: str = "warn") -> None:
    layout.warnings.append(DesignWarning(level=level, code=f"protoboard_{code}", text=text))


def _hole_at(profile: LibraryProtoboard, x: float, y: float) -> str | None:
    column = round((x - profile.first_column_x_mm) / profile.pitch_mm) + 1
    if not 1 <= column <= profile.columns:
        return None
    if abs(profile.first_column_x_mm + (column - 1) * profile.pitch_mm - x) > _SNAP_MM:
        return None
    for row in [*profile.rows, *profile.rails]:
        lo, hi = profile.columns_of(row.name)
        if abs(row.y_mm - y) <= _SNAP_MM and lo <= column <= hi:
            return f"{row.name}{column}"
    return None


def _turn(usb: str, dx: float, dy: float) -> tuple[float, float]:
    """A vector in the module's own frame (USB up, x across the rows, y
    away from the USB end) as it lies on the board."""
    return {
        "up": (dx, dy),
        "down": (-dx, -dy),
        "left": (dy, -dx),
        "right": (-dy, dx),
    }[usb]


def _place_module(layout: Layout, board: LibraryBoard, spec: ProtoModule) -> None:
    profile = layout.profile
    hl = board.header_layout
    if hl is None:
        _warn(layout, "no_header_layout",
              f"board {board.id} has no header_layout, so the module cannot be placed")
        return
    try:
        ox, oy = profile.hole_xy(spec.first_pin)
    except ValueError as e:
        _warn(layout, "bad_hole", f"module first_pin: {e}")
        return
    holes: dict[str, str] = {}
    off: list[str] = []
    for r, row in enumerate(hl.rows):
        for k, role in enumerate(row):
            dx, dy = _turn(spec.usb, r * hl.row_spacing_mm, k * hl.pitch_mm)
            hole = _hole_at(profile, ox + dx, oy + dy)
            if hole is None:
                off.append(role or f"rows[{r}][{k}]")
                continue
            holes[hole] = role or ""
    if off:
        _warn(layout, "module_off_board",
              f"{board.name} pins {', '.join(off)} miss the {profile.name} holes; "
              "move first_pin or turn the module")
    span_x = (len(hl.rows) - 1) * hl.row_spacing_mm
    span_y = (max(len(row) for row in hl.rows) - 1) * hl.pitch_mm
    half_w = (hl.body_width_mm or span_x + hl.pitch_mm) / 2
    half_l = (hl.body_length_mm or span_y + hl.pitch_mm) / 2
    cx, cy = span_x / 2, span_y / 2

    def rect(x0, y0, x1, y1):
        pts = [_turn(spec.usb, x, y) for x, y in ((x0, y0), (x1, y1))]
        xs = sorted(ox + p[0] for p in pts)
        ys = sorted(oy + p[1] for p in pts)
        return (round(xs[0], 3), round(ys[0], 3), round(xs[1], 3), round(ys[1], 3))

    body = rect(cx - half_w, cy - half_l, cx + half_w, cy + half_l)
    usb_edge = rect(cx - 4.5, cy - half_l - 1.5, cx + 4.5, cy - half_l)
    layout.module = ModulePlace(holes=holes, body=body, usb_edge=usb_edge,
                                name=board.name, socketed=spec.socketed)


def module_nets(board: LibraryBoard, board_ref: str,
                net_of: dict[tuple[str, str], str]) -> dict[str, str]:
    """The net each header role carries. A rail the KiCad symbol has no pin
    for (5V on a board drawn as its bare ESP32 module) is still on the
    header, so it takes its net by name."""
    pin_map = board.kicad.pin_map if board.kicad else {}
    names = set(net_of.values())
    out: dict[str, str] = {}
    for _, _, role in board.header_layout.positions() if board.header_layout else ():
        pad = pin_map.get(role)
        if pad:
            net = net_of.get((board_ref, pad))
        else:
            net = next((f"+{r.name}" for r in board.rails if r.name == role and f"+{r.name}" in names), None)
        if net:
            out[role] = net
    return out


def _inside(rect: tuple[float, float, float, float], x: float, y: float) -> bool:
    return rect[0] < x < rect[2] and rect[1] < y < rect[3]


def resolve(design: Design, library: Library) -> Layout | None:
    """Every placed pin with its hole and net, plus the placement warnings.
    None when the design has no protoboard block or names an unknown one."""
    spec = design.protoboard
    if spec is None:
        return None
    try:
        profile = library.protoboard(spec.board)
    except FileNotFoundError:
        return None
    refs = assign_refs(design, library)
    layout = Layout(profile=profile, refs=refs)

    net_of: dict[tuple[str, str], str] = {}
    for net in build_netlist(design, library):
        for pad in net.pads:
            net_of[(pad.ref, pad.pin_role)] = net.name

    try:
        board = library.board(design.board.library_id)
    except FileNotFoundError:
        board = None
    if spec.module is not None and board is not None:
        _place_module(layout, board, spec.module)
    if layout.module is not None:
        board_ref = refs[BOARD_KEY]
        nets = module_nets(board, board_ref, net_of)
        for hole, role in layout.module.holes.items():
            layout.pins.append(PinAt(label=f"{board_ref} {role or hole}", hole=hole,
                                     net=nets.get(role), module=True))

    comps = {c.id: c for c in design.components}
    seen: set[str] = set()
    for placed in spec.parts:
        key = placed.part
        if key in seen:
            _warn(layout, "duplicate_part", f"{key} is placed twice")
            continue
        seen.add(key)
        ref = refs.get(key)
        if ref is None or key == BOARD_KEY:
            _warn(layout, "unknown_part",
                  f"{key}: no such component or subcircuit part (use <component> or <component>.<part>)")
            continue
        comp_id, _, part_id = key.partition(".")
        try:
            lib_comp = library.component(comps[comp_id].library_id)
        except FileNotFoundError:
            continue
        if part_id:
            part = next(p for p in lib_comp.subcircuit.parts if p.id == part_id)
            names = list(part.pins)
        else:
            names = [p.role for p in lib_comp.electrical.pins]
        for pin in sorted(set(placed.pins) - set(names)):
            _warn(layout, "unknown_pin", f"{ref} ({key}) has no pin {pin!r}; it has {', '.join(names)}")
        missing = [n for n in names if n not in placed.pins]
        if missing:
            _warn(layout, "pin_unplaced", f"{ref} ({key}): no hole for pin {', '.join(missing)}")
        for pin in [n for n in names if n in placed.pins]:
            hole = placed.pins[pin]
            try:
                x, y = profile.hole_xy(hole)
            except ValueError as e:
                _warn(layout, "bad_hole", f"{ref}.{pin}: {e}")
                continue
            if not placed.off_board and layout.module is not None \
                    and hole not in layout.module.holes and _inside(layout.module.body, x, y):
                _warn(layout, "under_module",
                      f"{ref}.{pin} at {hole} is under the {layout.module.name}")
            layout.pins.append(PinAt(label=f"{ref}.{pin}", hole=hole,
                                     net=net_of.get((ref, pin))))

    if layout.module is not None and not layout.module.socketed:
        for mh in profile.mount_holes:
            if _inside(layout.module.body, mh.x_mm, mh.y_mm):
                _warn(layout, "mount_hole_covered",
                      f"the {layout.module.name} covers the mounting hole at "
                      f"({mh.x_mm}, {mh.y_mm}) mm; socket it or move it")
    return layout


class _Groups:
    def __init__(self) -> None:
        self.parent: dict[str, str] = {}

    def find(self, x: str) -> str:
        self.parent.setdefault(x, x)
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def union(self, a: str, b: str) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.parent[max(ra, rb)] = min(ra, rb)


def _connectivity(layout: Layout, design: Design) -> tuple[_Groups, dict[str, dict[str, list[str]]]]:
    """Union the copper, add the connectivity warnings, and return the
    groups plus, per group root, the nets on it and the pins carrying each."""
    profile = layout.profile
    groups = _Groups()
    wires_ok = []
    for i, w in enumerate(design.protoboard.wires):
        try:
            a, b = (profile.node(h) for h in w.holes)
        except ValueError as e:
            _warn(layout, "bad_hole", f"wire {i + 1} ({w.holes[0]}-{w.holes[1]}): {e}")
            continue
        groups.union(a, b)
        wires_ok.append(w)
    by_role: dict[str, str] = {}
    for p in layout.pins:
        if p.module:
            role = p.label.split(" ", 1)[1]
            node = profile.node(p.hole)
            if role in by_role:
                groups.union(by_role[role], node)
            by_role.setdefault(role, node)

    occupants: dict[str, list[str]] = {}
    for p in layout.pins:
        occupants.setdefault(p.hole, []).append(p.label)
    for hole, labels in sorted(occupants.items()):
        if len(labels) > 1:
            _warn(layout, "hole_reused", f"{hole} holds {' and '.join(labels)}")
    wire_ends: dict[str, int] = {}
    for w in wires_ok:
        for h in w.holes:
            wire_ends[h] = wire_ends.get(h, 0) + 1
    for hole, n in sorted(wire_ends.items()):
        if n > 1:
            _warn(layout, "hole_reused", f"{hole} holds {n} wire ends")
    if layout.module is not None:
        for w in wires_ok:
            if w.side == "top" and any(
                    h not in layout.module.holes and _inside(layout.module.body, *profile.hole_xy(h))
                    for h in w.holes):
                _warn(layout, "under_module",
                      f"top wire {w.holes[0]}-{w.holes[1]} ends under the {layout.module.name}; "
                      "run it on the solder side")

    def tag(p: PinAt) -> str:
        return p.net if p.net is not None else f"{p.label} (unconnected)"

    nets_in: dict[str, dict[str, list[str]]] = {}
    for p in layout.pins:
        root = groups.find(profile.node(p.hole))
        nets_in.setdefault(root, {}).setdefault(tag(p), []).append(p.label)
    groups_of: dict[str, list[str]] = {}
    for root, nets in nets_in.items():
        for name in nets:
            groups_of.setdefault(name, []).append(root)
        real = sorted(n for n in nets if not n.endswith("(unconnected)"))
        if len(nets) > 1 and real:
            parts = "; ".join(f"{n}: {', '.join(nets[n])}" for n in sorted(nets))
            _warn(layout, "short", f"{' and '.join(sorted(nets))} are joined ({parts})")
    for name, roots in sorted(groups_of.items()):
        if len(roots) > 1 and not name.endswith("(unconnected)"):
            pieces = " | ".join(
                ", ".join(nets_in[r][name]) for r in sorted(roots, key=lambda r: nets_in[r][name]))
            _warn(layout, "net_split", f"{name} is in {len(roots)} pieces: {pieces}")
    for rail in profile.rails:
        nets = list(nets_in.get(groups.find(rail.name), {}))
        if len(nets) != 1 or nets[0].endswith("(unconnected)"):
            continue
        if (rail.polarity == "-" and nets[0] != "GND") or (rail.polarity == "+" and nets[0] == "GND"):
            _warn(layout, "rail_polarity", f"rail {rail.name} is marked {rail.polarity} but carries {nets[0]}")
    return groups, nets_in


def with_placement(design: Design, library: Library) -> tuple[Design, list[DesignWarning]] | None:
    """The design with its protoboard completed by auto-placement, and the
    notes on what could not be placed. None without a known protoboard."""
    from wirestudio.generate.protoboard_place import complete

    spec = design.protoboard
    if spec is None:
        return None
    try:
        library.protoboard(spec.board)
    except FileNotFoundError:
        return None
    filled, notes = complete(design, library)
    return design.model_copy(update={"protoboard": filled}), notes


def check_protoboard(design: Design, library: Library) -> list[DesignWarning]:
    """Permissive checks on `design.protoboard` after auto-placement fills
    in what it does not pin: placement problems, then connectivity against
    the netlist (a net in pieces, two nets joined, a rail carrying the
    wrong polarity, a hole used twice)."""
    if design.protoboard is None:
        return []
    done = with_placement(design, library)
    if done is None:
        return [DesignWarning(level="warn", code="protoboard_unknown_board",
                              text=f"no protoboard profile {design.protoboard.board!r}")]
    design, notes = done
    layout = resolve(design, library)
    _connectivity(layout, design)
    return notes + layout.warnings


_TOP, _UNDER = "#2e9b3e", "#8e44ad"
_SIDE_MM = 10.0
_TABLE_FONT_MM = 2.4
_LINE_MM = 3.4


def _f(v: float) -> str:
    return f"{v:.2f}".rstrip("0").rstrip(".")


def _net_colour(net: str) -> str:
    if net == "GND":
        return "#5b8def"
    if net.startswith("+3V3"):
        return "#f0a040"
    if net.startswith("+"):
        return "#e06060"
    if net.startswith("GPIO_"):
        return "#e8d44d"
    if net.startswith("BUS_"):
        return "#c08fe0"
    return "#8fd18f"


def _text(x: float, y: float, s: str, size: float, anchor: str = "start",
          fill: str = "#222", mono: bool = False, weight: str = "normal") -> str:
    family = "monospace" if mono else "sans-serif"
    space = ' xml:space="preserve"' if mono else ""
    return (f'<text x="{_f(x)}" y="{_f(y)}" font-size="{_f(size)}" font-family="{family}"{space} '
            f'text-anchor="{anchor}" font-weight="{weight}" fill="{fill}">{escape(s)}</text>')


def _table(title: str, header: list[str], rows: list[list[str]]) -> list[str]:
    """Plain-text table lines, columns padded to their widest cell."""
    cells = [header, *rows]
    widths = [max(len(r[i]) for r in cells) for i in range(len(header))]
    out = [title]
    for r in cells:
        out.append("  ".join(c.ljust(w) for c, w in zip(r, widths)).rstrip())
    return out


def render_svg(design: Design, library: Library) -> str:
    """The build sheet: the board drawn to scale (print at 100% for a
    1:1 template), then the parts, wires, nets and check results."""
    import textwrap

    done = with_placement(design, library)
    if done is None:
        raise ValueError("design has no protoboard block, or names an unknown protoboard")
    design, notes = done
    layout = resolve(design, library)
    groups, nets_in = _connectivity(layout, design)
    layout.warnings[:0] = notes
    spec = design.protoboard
    profile = layout.profile
    ox, oy = _SIDE_MM, _SIDE_MM + 8
    bw, bh = profile.outline.length_mm, profile.outline.width_mm
    sheet_w = max(bw + 2 * _SIDE_MM, 200.0)

    def xy(hole: str) -> tuple[float, float]:
        x, y = profile.hole_xy(hole)
        return ox + x, oy + y

    def holes_ok(holes) -> bool:
        try:
            for h in holes:
                profile.parse_hole(h)
        except ValueError:
            return False
        return True

    def real(nets) -> list[str]:
        return sorted(n for n in nets if not n.endswith("(unconnected)"))

    svg: list[str] = []
    title = f"{design.name}: {profile.name}"
    svg.append(_text(ox, _SIDE_MM, title, 4.0, weight="bold"))
    svg.append(f'<rect x="{_f(ox)}" y="{_f(oy)}" width="{_f(bw)}" height="{_f(bh)}" rx="1.5" '
               'fill="#f4efe1" stroke="#7a705a" stroke-width="0.4"/>')

    first_x = ox + profile.first_column_x_mm
    last_x = first_x + (profile.columns - 1) * profile.pitch_mm
    for rail in profile.rails:
        colour = "#d9534f" if rail.polarity == "+" else "#3a6fd8"
        y = oy + rail.y_mm
        lo, hi = profile.columns_of(rail.name)
        x0, x1 = first_x + (lo - 1) * profile.pitch_mm, first_x + (hi - 1) * profile.pitch_mm
        svg.append(f'<line x1="{_f(x0 - 1.6)}" y1="{_f(y)}" x2="{_f(x1 + 1.6)}" y2="{_f(y)}" '
                   f'stroke="{colour}" stroke-width="1.6" stroke-opacity="0.35"/>')
        svg.append(_text(ox - 1.0, y + 0.6, f"{rail.name} {rail.polarity}", 1.8, "end", colour))

    half = profile.pitch_mm * 0.42
    row_y = {r.name: r.y_mm for r in profile.rows}
    for col in range(1, profile.columns + 1):
        for strip in profile.strips:
            nets = real(nets_in.get(groups.find(f"{col}{strip[0]}-{strip[-1]}"), {}))
            if len(nets) != 1:
                continue
            ys = [row_y[r] for r in strip]
            x = first_x + (col - 1) * profile.pitch_mm
            svg.append(f'<rect x="{_f(x - half)}" y="{_f(oy + min(ys) - 1.1)}" width="{_f(2 * half)}" '
                       f'height="{_f(max(ys) - min(ys) + 2.2)}" rx="0.6" fill="{_net_colour(nets[0])}" '
                       'fill-opacity="0.45"/>')

    for mh in profile.mount_holes:
        svg.append(f'<circle cx="{_f(ox + mh.x_mm)}" cy="{_f(oy + mh.y_mm)}" '
                   f'r="{_f((mh.diameter_mm or 3.2) / 2)}" fill="#ffffff" stroke="#999" stroke-width="0.3"/>')
    for hole in profile.holes():
        x, y = xy(hole)
        svg.append(f'<circle cx="{_f(x)}" cy="{_f(y)}" r="0.45" fill="#b08d3c"/>')

    top_y = oy + min(row_y.values())
    bottom_y = oy + max(row_y.values())
    for r in profile.rows:
        svg.append(_text(first_x - 2.0, oy + r.y_mm + 0.55, r.name, 1.5, "middle", "#7a705a"))
        svg.append(_text(last_x + 2.0, oy + r.y_mm + 0.55, r.name, 1.5, "middle", "#7a705a"))
    for col in range(1, profile.columns + 1):
        if col == 1 or col % 5 == 0:
            x = first_x + (col - 1) * profile.pitch_mm
            svg.append(_text(x, top_y - 1.6, str(col), 1.4, "middle", "#7a705a"))
            svg.append(_text(x, bottom_y + 2.8, str(col), 1.4, "middle", "#7a705a"))

    def wire(w) -> str:
        (x1, y1), (x2, y2) = (xy(h) for h in w.holes)
        colour = _TOP if w.side == "top" else _UNDER
        dash = ' stroke-dasharray="1.2 0.8" stroke-opacity="0.75"' if w.side == "under" else ""
        return (f'<line x1="{_f(x1)}" y1="{_f(y1)}" x2="{_f(x2)}" y2="{_f(y2)}" stroke="{colour}" '
                f'stroke-width="{0.9 if w.heavy else 0.45}" stroke-linecap="round"{dash}/>')

    wires = [w for w in spec.wires if holes_ok(w.holes)]
    svg.extend(wire(w) for w in wires if w.side == "under")

    values = {p.key: p.kicad.value for p in placed_parts(design, library) if p.kicad is not None}
    placed = []
    for p in spec.parts:
        ref = layout.refs.get(p.part)
        pins = [(pin, hole) for pin, hole in p.pins.items() if holes_ok([hole])]
        if ref is not None and pins:
            placed.append((p, ref, pins))

    for p, ref, pins in placed:
        if not p.off_board:
            continue
        for pin, hole in pins:
            x, y = xy(hole)
            edge = oy - 3.0 if y - oy < bh / 2 else oy + bh + 3.0
            svg.append(f'<line x1="{_f(x)}" y1="{_f(y)}" x2="{_f(x)}" y2="{_f(edge)}" stroke="#777" '
                       'stroke-width="0.5"/>')
            svg.append(_text(x, edge - 0.8 if edge < oy else edge + 2.2, f"{ref}.{pin}", 1.6, "middle"))

    if layout.module is not None:
        m = layout.module
        x0, y0, x1, y1 = m.body
        svg.append(f'<rect x="{_f(ox + x0)}" y="{_f(oy + y0)}" width="{_f(x1 - x0)}" height="{_f(y1 - y0)}" '
                   'rx="1" fill="#2b2b2b" fill-opacity="0.12" stroke="#333" stroke-width="0.35" '
                   'stroke-dasharray="1.5 0.8"/>')
        u0, v0, u1, v1 = m.usb_edge
        svg.append(f'<rect x="{_f(ox + u0)}" y="{_f(oy + v0)}" width="{_f(u1 - u0)}" height="{_f(v1 - v0)}" '
                   'fill="#999"/>')
        svg.append(_text(ox + (x0 + x1) / 2, oy + (y0 + y1) / 2 + 0.7, m.name, 2.0, "middle",
                         weight="bold"))
        for hole, role in m.holes.items():
            x, y = xy(hole)
            svg.append(f'<rect x="{_f(x - 0.75)}" y="{_f(y - 0.75)}" width="1.5" height="1.5" '
                       'fill="none" stroke="#333" stroke-width="0.25"/>')
            svg.append(_text(x, y - 1.1, role.removeprefix("GPIO"), 1.0, "middle"))

    bodies: list[tuple[float, float, float, float]] = []
    for p, _, pins in placed:
        if p.off_board:
            continue
        xs, ys = [xy(h)[0] for _, h in pins], [xy(h)[1] for _, h in pins]
        m = 1.2 if len(pins) > 2 else 0.8
        bodies.append((min(xs) - m, min(ys) - m, max(xs) + m, max(ys) + m))
    labels: list[tuple[float, float, float, float]] = []

    def label(ref: str, spots: list[tuple[float, float, str]]) -> str:
        """The ref at the first spot clear of part bodies and other labels."""
        w, size = 0.6 * 1.6 * len(ref), 1.6

        def box(x: float, y: float, anchor: str) -> tuple[float, float, float, float]:
            x0 = {"middle": x - w / 2, "end": x - w}.get(anchor, x)
            return (x0, y - size * 0.8, x0 + w, y + size * 0.2)

        def clear(b) -> bool:
            return not any(b[0] < o[2] and o[0] < b[2] and b[1] < o[3] and o[1] < b[3] for o in bodies + labels)

        x, y, anchor = next((spot for spot in spots if clear(box(*spot))), spots[0])
        labels.append(box(x, y, anchor))
        return _text(x, y, ref, size, anchor)

    for p, ref, pins in placed:
        if p.off_board:
            continue
        pts = [xy(h) for _, h in pins]
        if len(pts) == 2:
            (x1, y1), (x2, y2) = pts
            svg.append(f'<line x1="{_f(x1)}" y1="{_f(y1)}" x2="{_f(x2)}" y2="{_f(y2)}" stroke="#555" '
                       'stroke-width="0.45"/>')
            mx, my = (x1 + x2) / 2, (y1 + y2) / 2
            horizontal = abs(x2 - x1) >= abs(y2 - y1)
            w, h = (max(abs(x2 - x1) * 0.5, 1.6), 1.5) if horizontal else (1.5, max(abs(y2 - y1) * 0.5, 1.6))
            svg.append(f'<rect x="{_f(mx - w / 2)}" y="{_f(my - h / 2)}" width="{_f(w)}" height="{_f(h)}" '
                       'rx="0.4" fill="#efe3c4" stroke="#555" stroke-width="0.3"/>')
            if horizontal:
                spots = [(mx, my - 1.2, "middle"), (mx, my + 2.4, "middle"),
                         (min(x1, x2) - 0.8, my + 0.55, "end"), (max(x1, x2) + 0.8, my + 0.55, "start")]
            else:
                spots = [(mx + 1.2, my + 0.55, "start"), (mx - 1.2, my + 0.55, "end"),
                         (mx, min(y1, y2) - 1.0, "middle"), (mx, max(y1, y2) + 2.0, "middle")]
            svg.append(label(ref, spots))
        else:
            xs, ys = [x for x, _ in pts], [y for _, y in pts]
            svg.append(f'<rect x="{_f(min(xs) - 1.2)}" y="{_f(min(ys) - 1.2)}" '
                       f'width="{_f(max(xs) - min(xs) + 2.4)}" height="{_f(max(ys) - min(ys) + 2.4)}" '
                       'rx="0.5" fill="#dddddd" fill-opacity="0.85" stroke="#444" stroke-width="0.3"/>')
            for (pin, _), (x, y) in zip(pins, pts):
                svg.append(f'<circle cx="{_f(x)}" cy="{_f(y)}" r="0.45" fill="#b08d3c"/>')
                svg.append(_text(x, y + 1.0 if len(ys) == 1 or y == max(ys) else y - 0.6, pin, 0.9,
                                 "middle"))
            cy = (min(ys) + max(ys)) / 2 + 0.55
            svg.append(label(ref, [(min(xs) - 1.6, cy, "end"), (max(xs) + 1.6, cy, "start"),
                                   ((min(xs) + max(xs)) / 2, min(ys) - 1.6, "middle"),
                                   ((min(xs) + max(xs)) / 2, max(ys) + 2.8, "middle")]))

    svg.extend(wire(w) for w in wires if w.side == "top")

    lines: list[str] = []
    parts_rows = [[ref, p.part, values.get(p.part, ""),
                   "  ".join(f"{pin} {hole}" for pin, hole in p.pins.items())
                   + ("  (off board)" if p.off_board else "")]
                  for p, ref, _ in placed]
    lines += _table("Parts", ["ref", "part", "value", "pins"], parts_rows)
    lines.append("")
    wire_rows = [[str(i), w.holes[0], w.holes[1], w.side + (", heavy" if w.heavy else ""), w.note]
                 for i, w in enumerate(spec.wires, 1)]
    lines += _table("Wires", ["#", "from", "to", "side", "note"], wire_rows)
    lines.append("")
    net_pins: dict[str, list[str]] = {}
    for nets in nets_in.values():
        for name, labels in nets.items():
            if not name.endswith("(unconnected)"):
                net_pins.setdefault(name, []).extend(labels)
    lines += _table("Nets", ["net", "pins"], [[n, ", ".join(net_pins[n])] for n in sorted(net_pins)])
    lines.append("")
    lines.append("Check")
    if layout.warnings:
        for w in layout.warnings:
            lines += textwrap.wrap(f"{w.level} {w.code}: {w.text}", 110, subsequent_indent="    ")
    else:
        lines.append("Every net is one piece and no two nets touch.")

    legend_y = oy + bh + 7.5
    legend = [("top wire", _TOP, ""), ("solder-side wire", _UNDER, ' stroke-dasharray="1.2 0.8"')]
    lx = ox
    for label, colour, dash in legend:
        svg.append(f'<line x1="{_f(lx)}" y1="{_f(legend_y)}" x2="{_f(lx + 6)}" y2="{_f(legend_y)}" '
                   f'stroke="{colour}" stroke-width="0.6"{dash}/>')
        svg.append(_text(lx + 7, legend_y + 0.7, label, 2.0))
        lx += 30
    for label, net in (("GND", "GND"), ("+5V / VM", "+5V"), ("3V3", "+3V3"), ("GPIO", "GPIO_"),
                       ("bus", "BUS_"), ("local", "x")):
        svg.append(f'<rect x="{_f(lx)}" y="{_f(legend_y - 1.4)}" width="3" height="2.4" '
                   f'fill="{_net_colour(net)}" fill-opacity="0.45"/>')
        svg.append(_text(lx + 4, legend_y + 0.7, label, 2.0))
        lx += 16

    y = legend_y + 8
    for line in lines:
        if line:
            bold = line in ("Parts", "Wires", "Nets", "Check")
            svg.append(_text(ox, y, line, 3.0 if bold else _TABLE_FONT_MM, mono=not bold,
                             weight="bold" if bold else "normal"))
        y += _LINE_MM
    sheet_w = max(sheet_w, ox + max(len(line) for line in lines) * _TABLE_FONT_MM * 0.6 + _SIDE_MM)
    sheet_h = y + _SIDE_MM
    head = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{_f(sheet_w)}mm" height="{_f(sheet_h)}mm" '
            f'viewBox="0 0 {_f(sheet_w)} {_f(sheet_h)}">')
    body = [head, f'<rect width="{_f(sheet_w)}" height="{_f(sheet_h)}" fill="#ffffff"/>', *svg, "</svg>"]
    return "\n".join(body) + "\n"


def main(argv: list[str] | None = None) -> int:
    """``python -m wirestudio.generate.protoboard_gen design.json`` writes
    the build sheet SVG to stdout (or ``-o``) and the check to stderr."""
    import argparse
    import json
    import sys
    from pathlib import Path

    from wirestudio.library import default_library
    from wirestudio.migrate import load_design

    parser = argparse.ArgumentParser(description="Render a design's protoboard build sheet as SVG.")
    parser.add_argument("design", type=Path, help="path to design.json")
    parser.add_argument("-o", "--out", type=Path, default=None, help="write the SVG here")
    args = parser.parse_args(argv)
    design = load_design(json.loads(args.design.read_text()))
    library = default_library()
    try:
        svg = render_svg(design, library)
    except ValueError as e:
        sys.stderr.write(f"{args.design}: {e}\n")
        return 2
    for w in check_protoboard(design, library):
        sys.stderr.write(f"{w.level} {w.code}: {w.text}\n")
    if args.out:
        args.out.write_text(svg)
    else:
        sys.stdout.write(svg)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
