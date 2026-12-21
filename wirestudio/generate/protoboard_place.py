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
from wirestudio.kicad.netlist import build_netlist, placed_parts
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
        self.points: dict[str, list[tuple[float, float]]] = {}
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


def _module_spot(board: _Board, layout_board, refs) -> ProtoModule | None:
    """The first spot, scanning the board, where every module pin lands on
    a strip of its own (repeated roles may share), the USB end is on a
    board edge, and each pin keeps a free hole outside the body."""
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
                if any(not any(board.free(h) and not gen._inside(m.body, *board.xy(h))
                               for h in board.holes_of[n]) for n in by_node):
                    continue
                x0, y0, x1, y1 = m.body
                gap = {"left": x0, "right": profile.outline.length_mm - x1,
                       "up": y0, "down": profile.outline.width_mm - y1}[usb]
                score = (round(abs(gap), 1), x0, y0)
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
            module = _module_spot(board, lib_board, refs)
            if module is None:
                note(f"no spot on the {profile.name} fits the {lib_board.name}")
    if module is not None:
        placed = gen.resolve(design.model_copy(update={"protoboard": Protoboard(
            board=spec.board, module=module)}), library)
        for hole in profile.holes():
            if hole not in placed.module.holes and gen._inside(placed.module.body, *board.xy(hole)):
                board.blocked.add(hole)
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
                board.xy(f"{rail.name}{c}") for c in (1, profile.columns))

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
        if pts:
            x, y = board.xy(hole)
            cost += 0.2 * min(math.dist((x, y), q) for q in pts)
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
            if not (board.free(ha) and board.free(hb)):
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
            if hole not in cells:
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
    shortest wire between free holes, with the net's rails tried in every
    combination and the cheapest kept."""
    wires: list[ProtoWire] = []
    for net in nets:
        pieces = sorted({board.uf.find(n) for n in board.live if board.tag_of(n) == net})
        rails = sorted({board.uf.find(r) for r in board.rails if board.tag_of(r) == net} - set(pieces))
        if not pieces:
            continue
        best = None
        for k in range(len(rails) + 1):
            for extra in combinations(rails, k):
                nodes = pieces + list(extra)
                if len(nodes) < 2:
                    continue
                cost = _mst_cost(board, nodes)
                if best is None or cost < best[0] - 1e-6:
                    best = (cost, nodes)
        if best is None:
            continue
        for a, b in _mst_edges(board, best[1]):
            a, b = board.uf.find(a), board.uf.find(b)
            if a == b:
                continue
            pair = _hole_pair(board, a, b)
            if pair is None:
                continue
            ha, hb = pair
            board.wire_end.update(pair)
            board.join(a, b)
            rail_link = all(board.parse(h)[0] in board.rails for h in pair)
            wires.append(ProtoWire(holes=[ha, hb], side=_side(board, ha, hb),
                                   heavy=rail_link or net in heavy_tags, note=net))
    return wires


def _members(board: _Board, root: str) -> list[str]:
    return [n for n in board.holes_of if board.uf.find(n) == root]


def _free_holes(board: _Board, root: str) -> list[str]:
    holes = [h for n in _members(board, root) for h in board.holes_of[n]]
    free = [h for h in holes if board.free(h)]
    return free or [h for h in holes if h not in board.blocked and h not in board.wire_end]


def _hole_pair(board: _Board, a: str, b: str) -> tuple[str, str] | None:
    best = None
    for ha in _free_holes(board, a):
        xa, ya = board.xy(ha)
        for hb in _free_holes(board, b):
            xb, yb = board.xy(hb)
            d = abs(xa - xb) + abs(ya - yb) + (0 if board.free(ha) else 5) + (0 if board.free(hb) else 5)
            if best is None or d < best[0]:
                best = (d, (ha, hb))
    return best[1] if best else None


def _mst_cost(board: _Board, nodes: list[str]) -> float:
    return sum(_edge_cost(board, a, b) for a, b in _mst_edges(board, nodes))


def _edge_cost(board: _Board, a: str, b: str) -> float:
    pair = _hole_pair(board, a, b)
    if pair is None:
        return 1e6
    (xa, ya), (xb, yb) = (board.xy(h) for h in pair)
    return abs(xa - xb) + abs(ya - yb) + 2.0


def _mst_edges(board: _Board, nodes: list[str]) -> list[tuple[str, str]]:
    edges = sorted((_edge_cost(board, a, b), a, b) for a, b in combinations(nodes, 2))
    uf = gen._Groups()
    out = []
    for _, a, b in edges:
        if uf.find(a) != uf.find(b):
            uf.union(a, b)
            out.append((a, b))
    return out


def _side(board: _Board, ha: str, hb: str) -> str:
    """Top for a short straight jumper over empty holes; the solder side
    for anything longer or anything that would cross a part."""
    profile = board.profile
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
