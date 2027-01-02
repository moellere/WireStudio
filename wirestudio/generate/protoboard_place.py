"""Auto-placement for `design.protoboard`: everything the design does not pin.

Breadboard style. Parts lie along a row, each lead on its own strip; the
module straddles the channel so each of its pins owns a strip. A part is
put where most of its leads share strips with their nets already, and
close to the rest. Then each net's strips are joined by a minimum
spanning tree of wires, taking a rail when that is shorter. The result
is a complete `Protoboard`, so the check and the sheet treat it exactly
like a hand layout. It is regenerated from the design, never stored.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass
from itertools import combinations, pairwise

from wirestudio.generate import protoboard_gen as gen
from wirestudio.kicad.netlist import BOARD_KEY, build_netlist, placed_parts
from wirestudio.library import Library, LibraryProtoboard
from wirestudio.model import Design, DesignWarning, Protoboard, ProtoModule, ProtoPart, ProtoWire

_INLINE = re.compile(r"PinHeader_1x(\d+)_P2\.54mm|TO-220-3_Vertical|TO-92_Inline|Potentiometer_Bourns_3339P")
_TERMINAL = re.compile(r"TerminalBlock.*_1x(\d+)_P5\.\d+mm")
_AXIAL = re.compile(r"_Axial_|D_DO-\d+")
_RADIAL = re.compile(r"(?:C_Disc|CP_Radial|Buzzer).*?_P(\d+(?:\.\d+)?)mm|LED_D\d")
# Rows and columns a package's body covers beyond its leads, so the next
# part keeps clear. Flat axial parts, discs, LEDs and headers cover only
# the holes between their own leads.
_BULK = [
    (re.compile(r"TO-220|TerminalBlock|CP_Radial_D(?:[6-9]|1\d)"), 1, 1),
    (re.compile(r"Potentiometer|Buzzer"), 1, 0),
]
_PIN_NUMBER = re.compile(r"^(?:Pin_)?(\d+)$")
_TOP_MAX_MM = 15.0
_UNALIGNED = 2.0  # placement cost of a strip no straight wire reaches its net from


def lead_offsets(footprint: str | None, n: int) -> list[tuple[int, ...]]:
    """Column offsets a part's leads can take along one row, best first.
    Empty when the footprint has no protoboard lead pattern (SMD parts,
    and through-hole packages placement does not know yet)."""
    fp = (footprint or "").split(":")[-1]
    if _INLINE.search(fp):
        return [tuple(range(n))]
    if _TERMINAL.search(fp):
        return [tuple(range(0, 2 * n, 2))]
    if n != 2:
        return []
    if _AXIAL.search(fp):
        return [(0, 3), (0, 4), (0, 2), (0, 1)]
    m = _RADIAL.search(fp)
    if m:
        span = max(1, round(float(m.group(1)) / 2.54)) if m.group(1) else 1
        return [(0, s) for s in (span, span + 1, span - 1) if s >= 1]
    return []


def _clearance(footprint: str) -> tuple[int, int]:
    return next(((r, c) for rx, r, c in _BULK if rx.search(footprint)), (0, 0))


def lead_order(lib_comp, part) -> list[str] | None:
    """A part's pins in lead order along its package. A subcircuit part
    lists its pins that way; a header follows its pin numbers. None when
    the library cannot say (a chip symbol named by function)."""
    if part is not None:
        return list(part.pins)
    roles = [p.role for p in lib_comp.electrical.pins]
    kicad = lib_comp.kicad
    numbers = {r: _PIN_NUMBER.match(kicad.pin_map.get(r, "")) for r in roles}
    if all(numbers.values()):
        return sorted(roles, key=lambda r: int(numbers[r].group(1)))
    if kicad.symbol_lib == "Connector_Generic":
        return roles
    return None


@dataclass
class _Part:
    key: str
    ref: str
    pins: list[str]
    tags: list[str]  # net per pin, or an "(unconnected)" tag of its own
    offsets: list[tuple[int, ...]]
    heavy: set[str]  # tags that carry load current through this part
    clearance: tuple[int, int]  # (rows, columns) the body covers beyond the leads


class _Board:
    """Occupancy while placing: which holes hold a lead or a wire end,
    which sit under a body, and which net each strip or rail carries."""

    def __init__(self, profile: LibraryProtoboard):
        self.profile = profile
        self.uf = gen._Groups()
        self.tag: dict[str, str] = {}
        self.live: set[str] = set()
        self.used: set[str] = set()
        self.wire_end: set[str] = set()
        self.blocked: set[str] = set()
        self.under_module: set[str] = set()
        self.points: dict[str, list[tuple[float, float]]] = {}
        self.segments: list[tuple[str, str]] = []
        self._xy = {h: profile.hole_xy(h) for h in profile.holes()}
        self._node = {h: profile.node(h) for h in profile.holes()}
        self._parse = {h: profile.parse_hole(h) for h in profile.holes()}
        self.holes_of: dict[str, list[str]] = {}
        for hole in profile.holes():
            self.holes_of.setdefault(self._node[hole], []).append(hole)
        self.rails = {r.name for r in profile.rails}

    def xy(self, hole: str) -> tuple[float, float]:
        return self._xy[hole] if hole in self._xy else self.profile.hole_xy(hole)

    def node(self, hole: str) -> str:
        return self._node[hole] if hole in self._node else self.profile.node(hole)

    def parse(self, hole: str) -> tuple[str, int]:
        return self._parse[hole] if hole in self._parse else self.profile.parse_hole(hole)

    def tag_of(self, node: str) -> str | None:
        return self.tag.get(self.uf.find(node))

    def claim(self, node: str, tag: str) -> None:
        self.tag[self.uf.find(node)] = tag
        self.live.add(node)

    def join(self, a: str, b: str) -> None:
        ta, tb = self.tag_of(a), self.tag_of(b)
        self.uf.union(a, b)
        if ta or tb:
            self.tag[self.uf.find(a)] = ta or tb

    def free(self, hole: str) -> bool:
        return hole not in self.used and hole not in self.blocked and hole not in self.wire_end

    def put(self, hole: str, tag: str) -> None:
        self.used.add(hole)
        self.claim(self.node(hole), tag)
        self.points.setdefault(tag, []).append(self.xy(hole))

    def spare(self, node: str) -> int:
        return sum(self.free(h) for h in self.holes_of[node])


def _module_spot(board: _Board, layout_board, refs, nets: dict[str, str]) -> ProtoModule | None:
    """The first spot, scanning the board, where every module pin lands on
    a strip of its own (repeated roles may share) and the USB end is on a
    board edge. A spot where each pin keeps a free hole outside the body
    wins; a module too wide for that goes where the fewest pins in use are
    left with only the holes under it."""
    profile = board.profile
    hl = layout_board.header_layout
    n_pins = sum(len(r) for r in hl.rows)
    best = None
    for usb in ("left", "right", "up", "down"):
        for row in profile.rows:
            for col in range(1, profile.columns + 1):
                spec = ProtoModule(first_pin=f"{row.name}{col}", usb=usb)
                trial = gen.Layout(profile=profile, refs=refs)
                gen._place_module(trial, layout_board, spec)
                m = trial.module
                if m is None or len(m.holes) != n_pins or trial.warnings:
                    continue
                by_node: dict[str, set[str]] = {}
                for hole, role in m.holes.items():
                    by_node.setdefault(board.node(hole), set()).add(role or hole)
                if any(n in board.rails or len(r) > 1 for n, r in by_node.items()):
                    continue
                if any(not board.free(h) for h in m.holes):
                    continue
                cramped = [n for n in by_node
                           if not any(board.free(h) and not gen._inside(m.body, *board.xy(h))
                                      for h in board.holes_of[n])]
                in_use = sum(any(r in nets for r in by_node[n]) for n in cramped)
                x0, y0, x1, y1 = m.body
                gap = {"left": x0, "right": profile.outline.length_mm - x1,
                       "up": y0, "down": profile.outline.width_mm - y1}[usb]
                score = (bool(cramped), in_use, round(abs(gap), 1), x0, y0)
                if best is None or score < best[0]:
                    best = (score, spec)
    return best[1] if best else None


def complete(design: Design, library: Library) -> tuple[Protoboard, list[DesignWarning]]:
    """The design's protoboard with every unpinned part, the module and the
    wires filled in, plus an info note for each part it could not place."""
    spec = design.protoboard
    profile = library.protoboard(spec.board)
    notes: list[DesignWarning] = []

    def note(text: str) -> None:
        notes.append(DesignWarning(level="info", code="protoboard_unplaced", text=text))

    if not spec.auto_place:
        on_board = {p.part for p in spec.parts}
        left = [p.ref for p in placed_parts(design, library) if p.kicad is not None and p.key not in on_board]
        if left:
            note(f"not on the board yet: {', '.join(left)}")
        try:
            lib_board = library.board(design.board.library_id)
        except FileNotFoundError:
            lib_board = None
        if spec.module is None and lib_board is not None and lib_board.header_layout is not None:
            note(f"the {lib_board.name} is not on the board yet")
        return spec, notes

    pinned = gen.resolve(design.model_copy(update={"protoboard": spec.model_copy(
        update={"module": None})}), library)
    refs = pinned.refs
    board = _Board(profile)
    for w in spec.wires:
        try:
            a, b = (board.node(h) for h in w.holes)
        except ValueError:
            continue
        board.join(a, b)
        board.wire_end.update(w.holes)
        board.segments.append((w.holes[0], w.holes[1]))

    net_of: dict[tuple[str, str], str] = {}
    pin_count: dict[str, int] = {}
    for net in build_netlist(design, library):
        for pad in net.pads:
            net_of[(pad.ref, pad.pin_role)] = net.name
        pin_count[net.name] = len(net.pads)

    try:
        lib_board = library.board(design.board.library_id)
    except FileNotFoundError:
        lib_board = None
    for p in pinned.pins:
        board.put(p.hole, p.net or f"{p.label} (unconnected)")
    footprints = {pp.key: pp.kicad.footprint or "" for pp in placed_parts(design, library) if pp.kicad}
    for pp in spec.parts:
        holes = [h for h in pp.pins.values() if h in board._xy]
        if holes and not pp.off_board:
            board.blocked |= _body(board, holes, _clearance(footprints.get(pp.part, ""))) - board.used
    module = spec.module
    if module is None and lib_board is not None:
        if lib_board.header_layout is None:
            note(f"the {lib_board.name} has no header_layout, so it stays off the board")
        else:
            nets = gen.module_nets(lib_board, refs[BOARD_KEY], net_of)
            module = _module_spot(board, lib_board, refs, nets)
            if module is None:
                note(f"no spot on the {profile.name} fits the {lib_board.name}")
    if module is not None:
        placed = gen.resolve(design.model_copy(update={"protoboard": Protoboard(
            board=spec.board, module=module)}), library)
        for hole in profile.holes():
            if hole not in placed.module.holes and gen._inside(placed.module.body, *board.xy(hole)):
                board.blocked.add(hole)
                board.under_module.add(hole)
        for p in placed.pins:
            board.put(p.hole, p.net or f"{p.label} (unconnected)")

    ground = "GND" if "GND" in pin_count and any(r.polarity == "-" for r in profile.rails) else None
    plus = max((n for n in pin_count if n.startswith("+")), key=lambda n: (pin_count[n], n), default=None)
    if not any(r.polarity == "+" for r in profile.rails):
        plus = None
    for rail in profile.rails:
        tag = ground if rail.polarity == "-" else plus
        if tag and board.tag_of(rail.name) is None:
            board.tag[board.uf.find(rail.name)] = tag
            board.points.setdefault(tag, []).extend(
                board.xy(f"{rail.name}{c}") for c in profile.columns_of(rail.name))

    comps = {c.id: c for c in design.components}
    pinned_keys = {p.part for p in spec.parts}
    todo: list[_Part] = []
    for pp in placed_parts(design, library):
        if pp.key in pinned_keys or pp.kicad is None:
            continue
        lib_comp = library.component(comps[pp.component_id].library_id)
        part = None
        if pp.part_id:
            part = next(p for p in lib_comp.subcircuit.parts if p.id == pp.part_id)
        order = lead_order(lib_comp, part)
        offsets = lead_offsets(pp.kicad.footprint, len(order or []))
        if order is None or not offsets:
            why = "its lead order is not in the library" if order is None else \
                f"no protoboard lead pattern for {pp.kicad.footprint or 'its footprint'}"
            note(f"{pp.ref} ({pp.key}) not placed: {why}")
            continue
        tags = [net_of.get((pp.ref, pin)) or f"{pp.ref}.{pin} (unconnected)" for pin in order]
        heavy = set()
        if part is not None and part.requires is not None and part.requires.family == "mosfet":
            heavy = {t for pin, t in zip(order, tags) if pin in ("D", "S")}
        todo.append(_Part(pp.key, pp.ref, order, tags, offsets, heavy, _clearance(pp.kicad.footprint or "")))

    heavy_tags = set().union(*(p.heavy for p in todo)) if todo else set()
    rails_part = [p for p in todo if len(p.pins) == 2 and ground and plus and set(p.tags) == {ground, plus}]
    order_parts = sorted((p for p in todo if p not in rails_part), key=lambda p: -len(p.pins))
    new_parts: list[ProtoPart] = []
    for p in order_parts:
        holes = _best_spot(board, p)
        if holes is None:
            note(f"{p.ref} ({p.key}) not placed: no room left on the {profile.name}")
            continue
        _commit(board, p, holes)
        new_parts.append(ProtoPart(part=p.key, pins=dict(zip(p.pins, holes))))
    for p in rails_part:
        holes = _rail_spot(board, p, ground, plus)
        if holes is None:
            note(f"{p.ref} ({p.key}) not placed: no free rail pair")
            continue
        _commit(board, p, holes)
        new_parts.append(ProtoPart(part=p.key, pins=dict(zip(p.pins, holes))))

    new_wires = _wire(board, sorted({t for t in board.tag.values() if not t.endswith("(unconnected)")}),
                      heavy_tags)
    filled = spec.model_copy(update={
        "module": module,
        "parts": [*spec.parts, *new_parts],
        "wires": [*spec.wires, *new_wires],
    })
    return filled, notes


def _span_holes(row: str, col: int, offsets: tuple[int, ...]) -> list[str]:
    return [f"{row}{col + o}" for o in offsets]


def _best_spot(board: _Board, p: _Part) -> list[str] | None:
    profile = board.profile
    best = None
    for ri, row in enumerate(profile.rows):
        for offsets in p.offsets:
            for col in range(1, profile.columns - offsets[-1] + 1):
                cells = _span_holes(row.name, col, offsets)
                if any(not board.free(h) for h in cells):
                    continue
                body = _body(board, cells, p.clearance)
                if any(h in board.used or h in board.blocked for h in body):
                    continue
                if _strands(board, cells, body):
                    continue
                for flip in (False, True):
                    tags = p.tags[::-1] if flip else p.tags
                    cost = _cost(board, cells, tags)
                    if cost is None:
                        continue
                    cost += 0.001 * col + 0.0001 * ri + 0.005 * p.offsets.index(offsets) \
                        + (0.002 if flip else 0)
                    if best is None or cost < best[0]:
                        best = (cost, cells[::-1] if flip else cells)
    return best[1] if best else None


def _cost(board: _Board, cells: list[str], tags: list[str]) -> float | None:
    nodes = [board.node(h) for h in cells]
    if len(set(nodes)) != len(nodes):
        return None
    cost = 0.0
    for hole, node, tag in zip(cells, nodes, tags):
        have = board.tag_of(node)
        if have is not None and have != tag:
            return None
        if board.spare(node) < 2:
            return None
        if tag.endswith("(unconnected)"):
            continue
        if have != tag:
            cost += 1.0 if board.points.get(tag) else 0.2
        pts = board.points.get(tag)
        if pts and have != tag:
            x, _ = board.xy(hole)
            ys = {round(board.xy(h)[1], 2) for h in board.holes_of[node]}
            cost += 0.2 * min(abs(x - qx) + min(abs(y - qy) for y in ys) for qx, qy in pts)
            if not any(abs(x - qx) < 0.01 or round(qy, 2) in ys for qx, qy in pts):
                cost += _UNALIGNED
    return cost


def _rail_spot(board: _Board, p: _Part, ground: str, plus: str) -> list[str] | None:
    """Columns between a - and a + rail that sit next to each other, nearest
    the middle of the + net's leads."""
    profile = board.profile
    rails = sorted(profile.rails, key=lambda r: r.y_mm)
    pairs = [(a, b) for a, b in pairwise(rails) if a.polarity != b.polarity]
    pts = board.points.get(plus, [])
    target = sum(x for x, _ in pts) / len(pts) if pts else profile.outline.length_mm
    best = None
    for a, b in pairs:
        if board.tag_of(a.name) not in (None, ground if a.polarity == "-" else plus):
            continue
        for col in range(1, profile.columns + 1):
            ha, hb = f"{a.name}{col}", f"{b.name}{col}"
            if ha not in board._xy or hb not in board._xy or not (board.free(ha) and board.free(hb)):
                continue
            if any(h in board.used or h in board.blocked for h in _body(board, [ha, hb], p.clearance)):
                continue
            by_tag = {ground if a.polarity == "-" else plus: ha, ground if b.polarity == "-" else plus: hb}
            x, _ = board.xy(ha)
            score = abs(x - target)
            if best is None or score < best[0]:
                best = (score, [by_tag[t] for t in p.tags])
    return best[1] if best else None


def _body(board: _Board, cells: list[str], clearance: tuple[int, int]) -> set[str]:
    """Holes under a part's body: the box around its leads, grown by its
    clearance, less the lead holes themselves."""
    profile = board.profile
    rows, cols = clearance
    spots = [board.parse(h) for h in cells]
    ys = [board.xy(h)[1] for h in cells]
    lo_c, hi_c = min(c for _, c in spots) - cols, max(c for _, c in spots) + cols
    reach = rows * profile.pitch_mm + 0.2
    out = set()
    for line in [*profile.rows, *profile.rails]:
        if not min(ys) - reach <= line.y_mm <= max(ys) + reach:
            continue
        for c in range(max(1, lo_c), min(profile.columns, hi_c) + 1):
            hole = f"{line.name}{c}"
            if hole not in cells and hole in board._xy:
                out.add(hole)
    return out


def _strands(board: _Board, cells: list[str], body: set[str]) -> bool:
    """Whether the leads and body would leave a strip that carries, or is
    about to carry, a net without a free hole for its wire."""
    taken = set(cells) | body
    for node in {board.node(h) for h in taken}:
        if node in board.rails:
            continue
        if board.tag_of(node) is None and not any(board.node(h) == node for h in cells):
            continue
        if not any(board.free(h) and h not in taken for h in board.holes_of[node]):
            return True
    return False


def _commit(board: _Board, p: _Part, holes: list[str]) -> None:
    board.blocked |= _body(board, holes, p.clearance)
    for hole, tag in zip(holes, p.tags):
        board.put(hole, tag)


def _wire(board: _Board, nets: list[str], heavy_tags: set[str]) -> list[ProtoWire]:
    """Join each net's pieces: Kruskal over the pieces, each edge the
    cheapest route between them, with the net's rails tried in every
    combination and the cheapest kept."""
    wires: list[ProtoWire] = []
    for net in nets:
        pieces = sorted({board.uf.find(n) for n in board.live if board.tag_of(n) == net})
        rails = sorted({board.uf.find(r) for r in board.rails if board.tag_of(r) == net} - set(pieces))
        if not pieces:
            continue
        cache: dict[tuple[str, str], float] = {}
        best = None
        for k in range(len(rails) + 1):
            for extra in combinations(rails, k):
                nodes = pieces + list(extra)
                cost = _mst_cost(board, nodes, cache) if len(nodes) > 1 else 0.0
                if best is None or cost < best[0] - 1e-6:
                    best = (cost, nodes)
        for a, b in _mst_edges(board, best[1], cache):
            a, b = board.uf.find(a), board.uf.find(b)
            if a == b:
                continue
            route = _route(board, a, b)
            if route is None:
                continue
            for ha, hb in route[1]:
                for h in (ha, hb):
                    board.wire_end.add(h)
                    if board.tag_of(board.node(h)) is None:
                        board.claim(board.node(h), net)
                board.join(board.node(ha), board.node(hb))
                board.segments.append((ha, hb))
                rail_link = all(board.parse(h)[0] in board.rails for h in (ha, hb))
                wires.append(ProtoWire(holes=[ha, hb], side=_side(board, ha, hb),
                                       heavy=rail_link or net in heavy_tags, note=net))
    return wires


def _members(board: _Board, root: str) -> list[str]:
    return [n for n in board.holes_of if board.uf.find(n) == root]


def _end_holes(board: _Board, root: str) -> dict[str, float]:
    """Holes a wire into this piece can use, and what each costs: one under
    the module is reached from the solder side, and one a lead is already in
    is a last resort."""
    ends: dict[str, float] = {}
    for n in _members(board, root):
        for h in board.holes_of[n]:
            if board.free(h):
                ends[h] = 0.0
            elif h in board.wire_end:
                continue
            elif h in board.under_module:
                ends[h] = _UNDER_MODULE
            elif h not in board.blocked:
                ends[h] = _SHARED
    return ends


_WIRE = 2.0  # each wire costs this much on top of its length
_DIAGONAL = 20.0
_VIA = 1.0
_OVERLAP = 45.0
_UNDER_MODULE = 10.0
_SHARED = 15.0


def _over_mount(board: _Board, ha: str, hb: str) -> bool:
    """Whether a wire would pass over a mounting hole, where the screw goes."""
    (xa, ya), (xb, yb) = board.xy(ha), board.xy(hb)
    for mh in board.profile.mount_holes:
        r = (mh.diameter_mm or 3.2) / 2 + 0.5
        dx, dy = xb - xa, yb - ya
        t = max(0.0, min(1.0, ((mh.x_mm - xa) * dx + (mh.y_mm - ya) * dy) / (dx * dx + dy * dy or 1)))
        if math.dist((xa + t * dx, ya + t * dy), (mh.x_mm, mh.y_mm)) < r:
            return True
    return False


def _overlaps(board: _Board, ha: str, hb: str) -> bool:
    """Whether a straight wire would lie along part of one already placed."""
    (xa, ya), (xb, yb) = board.xy(ha), board.xy(hb)
    for h1, h2 in board.segments:
        (x1, y1), (x2, y2) = board.xy(h1), board.xy(h2)
        if abs(ya - yb) < 0.01 and abs(y1 - y2) < 0.01 and abs(ya - y1) < 0.01:
            lo, hi = max(min(xa, xb), min(x1, x2)), min(max(xa, xb), max(x1, x2))
        elif abs(xa - xb) < 0.01 and abs(x1 - x2) < 0.01 and abs(xa - x1) < 0.01:
            lo, hi = max(min(ya, yb), min(y1, y2)), min(max(ya, yb), max(y1, y2))
        else:
            continue
        if hi - lo > 0.01:
            return True
    return False


def _aligned(board: _Board, ha: str, hb: str) -> bool:
    (xa, ya), (xb, yb) = board.xy(ha), board.xy(hb)
    return abs(xa - xb) < 0.01 or abs(ya - yb) < 0.01


def _length(board: _Board, ha: str, hb: str) -> float:
    (xa, ya), (xb, yb) = board.xy(ha), board.xy(hb)
    return abs(xa - xb) + abs(ya - yb)


def _route(board: _Board, a: str, b: str) -> tuple[float, list[tuple[str, str]]] | None:
    """The cheapest way to join two pieces: one straight wire along a row or
    column; two, turning on an empty strip; or, failing both, a diagonal."""
    ends_a, ends_b = _end_holes(board, a), _end_holes(board, b)
    best = None
    for ha, pa in ends_a.items():
        for hb, pb in ends_b.items():
            if _over_mount(board, ha, hb):
                continue
            cost = _length(board, ha, hb) + _WIRE + pa + pb
            if not _aligned(board, ha, hb):
                cost += _DIAGONAL
            elif _overlaps(board, ha, hb):
                cost += _OVERLAP
            if best is None or cost < best[0]:
                best = (cost, [(ha, hb)])

    def index(ends: dict[str, float]) -> tuple[dict, dict]:
        by_x: dict[float, list] = {}
        by_y: dict[float, list] = {}
        for h, p in ends.items():
            x, y = board.xy(h)
            by_x.setdefault(round(x, 2), []).append((y, p, h))
            by_y.setdefault(round(y, 2), []).append((x, p, h))
        return by_x, by_y

    idx = {id(ends_a): index(ends_a), id(ends_b): index(ends_b)}
    memo: dict[tuple[int, str], tuple[float, str] | None] = {}

    def nearest(ends: dict[str, float], hole: str) -> tuple[float, str] | None:
        key = (id(ends), hole)
        if key not in memo:
            by_x, by_y = idx[id(ends)]
            x, y = board.xy(hole)
            options = [(abs(y - y2) + p, h) for y2, p, h in by_x.get(round(x, 2), ())]
            options += [(abs(x - x2) + p, h) for x2, p, h in by_y.get(round(y, 2), ())]
            options = [(c + (_OVERLAP if _overlaps(board, h, hole) else 0), h) for c, h in options
                       if not _over_mount(board, h, hole)]
            memo[key] = min(options, default=None)
        return memo[key]

    for node, holes in board.holes_of.items():
        if node in board.rails or node in board.live or board.uf.find(node) != node:
            continue
        free = [h for h in holes if board.free(h)]
        if len(free) < 2:
            continue
        for h1 in free:
            na = nearest(ends_a, h1)
            if na is None or (best is not None and best[0] <= na[0] + 2 * _WIRE + _VIA):
                continue
            for h2 in free:
                if h2 == h1:
                    continue
                nb = nearest(ends_b, h2)
                if nb is None:
                    continue
                cost = na[0] + nb[0] + 2 * _WIRE + _VIA
                if best is None or cost < best[0]:
                    best = (cost, [(na[1], h1), (h2, nb[1])])

    # Across the channel: along a row to an empty strip, over to the empty
    # strip opposite it, then along a row to the other piece.
    by_col: dict[float, list[list[str]]] = {}
    for node, holes in board.holes_of.items():
        if node in board.rails or node in board.live or board.uf.find(node) != node:
            continue
        free = [h for h in holes if board.free(h)]
        if len(free) >= 2 and len({round(board.xy(h)[0], 2) for h in free}) == 1:
            by_col.setdefault(round(board.xy(free[0])[0], 2), []).append(free)
    for strips in by_col.values():
        for n1, n2 in combinations(strips, 2):
            for first, second in ((n1, n2), (n2, n1)):
                legs = []
                for h_in in first:
                    na = nearest(ends_a, h_in)
                    if na is None:
                        continue
                    for h_out in second:
                        nb = nearest(ends_b, h_out)
                        if nb is None:
                            continue
                        h1 = min((h for h in first if h != h_in), key=lambda h: _length(board, h, h_out))
                        h2 = min((h for h in second if h != h_out), key=lambda h: _length(board, h, h1))
                        cost = na[0] + nb[0] + _length(board, h1, h2) + 3 * _WIRE + 2 * _VIA
                        if _over_mount(board, h1, h2):
                            continue
                        if _overlaps(board, h1, h2):
                            cost += _OVERLAP
                        legs.append((cost, [(na[1], h_in), (h1, h2), (h_out, nb[1])]))
                if legs:
                    leg = min(legs)
                    if best is None or leg[0] < best[0]:
                        best = leg
    return best


def _mst_cost(board: _Board, nodes: list[str], cache: dict) -> float:
    return sum(_edge_cost(board, a, b, cache) for a, b in _mst_edges(board, nodes, cache))


def _edge_cost(board: _Board, a: str, b: str, cache: dict) -> float:
    key = (a, b) if a < b else (b, a)
    if key not in cache:
        route = _route(board, a, b)
        cache[key] = 1e6 if route is None else route[0]
    return cache[key]


def _mst_edges(board: _Board, nodes: list[str], cache: dict) -> list[tuple[str, str]]:
    edges = sorted((_edge_cost(board, a, b, cache), a, b) for a, b in combinations(nodes, 2))
    uf = gen._Groups()
    out = []
    for _, a, b in edges:
        if uf.find(a) != uf.find(b):
            uf.union(a, b)
            out.append((a, b))
    return out


def _side(board: _Board, ha: str, hb: str) -> str:
    """Top for a short straight jumper over empty holes; the solder side
    for anything longer, under the module or across a part."""
    profile = board.profile
    if ha in board.under_module or hb in board.under_module:
        return "under"
    (xa, ya), (xb, yb) = board.xy(ha), board.xy(hb)
    if abs(xa - xb) > 0.01 and abs(ya - yb) > 0.01:
        return "under"
    if abs(xa - xb) + abs(ya - yb) > _TOP_MAX_MM:
        return "under"
    for hole in profile.holes():
        x, y = board.xy(hole)
        on_line = (abs(x - xa) < 0.01 and min(ya, yb) < y < max(ya, yb)) or \
                  (abs(y - ya) < 0.01 and min(xa, xb) < x < max(xa, xb))
        if on_line and (hole in board.used or hole in board.blocked):
            return "under"
    return "top"
