"""Lay the parts out on the page and write the ``.kicad_sch`` file.

The layout trick that keeps this simple: parts are never wired to each
other directly. Every connected pin gets a short wire stub and a net label
with the net's name. KiCad joins all labels with the same name, so the
schematic is correct, easy to read, and no wire ever has to be routed.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from pathlib import Path

from .board import Design, PartInstance
from .sexpr import QStr, dumps
from .symbols import Pin, Symbol, SymbolLibrary

STUB = 2.54  # length of the little wire between a pin and its label
CHAR_W = 1.2  # rough width of one character of label text, in mm
MARGIN = 25.4
GAP = 7.62
PAPERS = [("A4", 297.0, 210.0), ("A3", 420.0, 297.0), ("A2", 594.0, 420.0), ("A1", 841.0, 594.0)]

# outward direction (dx, dy in schematic coordinates, y points DOWN) for each pin angle
OUTWARD = {0: (-1, 0), 90: (0, 1), 180: (1, 0), 270: (0, -1)}
LABEL_ANGLE = {(-1, 0): 180, (1, 0): 0, (0, -1): 90, (0, 1): 270}


@dataclass
class Placed:
    inst: PartInstance | None
    symbol: Symbol
    reference: str
    value: str
    footprint: str
    x: float = 0.0
    y: float = 0.0
    in_bom: bool = True
    flag_net: str | None = None


@dataclass
class BuildResult:
    path: Path
    paper: str
    parts: int
    nets: int
    unused: list[str]
    power_flags: list[str]
    warnings: list[str]
    notes: list[str]

    def summary(self) -> str:
        lines = [f"Wrote {self.path} ({self.parts} parts, {self.nets} nets, paper {self.paper})."]
        if self.power_flags:
            lines.append("Added PWR_FLAG on: " + ", ".join(self.power_flags)
                         + " (tells KiCad these nets are powered from outside).")
        if len(self.unused) > 8:
            lines.append(f"Marked {len(self.unused)} unused pins as not connected.")
        elif self.unused:
            lines.append("Marked as not connected: " + ", ".join(self.unused))
        for n in self.notes:
            lines.append("Note: " + n)
        for w in self.warnings:
            lines.append("Warning: " + w)
        return "\n".join(lines)


def _snap(v: float, step: float = 2.54) -> float:
    return round(v / step) * step


def _uid(board: str, *parts) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, "schematool/" + board + "/" + "/".join(map(str, parts))))


def _effects(hide=False, justify: list[str] | None = None) -> list:
    eff = ["effects", ["font", ["size", 1.27, 1.27]]]
    if justify:
        eff.append(["justify", *justify])
    if hide:
        eff.append("hide")
    return eff


def _label_len(name: str) -> float:
    return STUB + len(name) * CHAR_W + 1.27


def _extent(p: Placed, net_names: dict[tuple[str, str], str]):
    """Space a part needs: body box plus room for its labels on every side."""
    minx, miny, maxx, maxy = p.symbol.bbox()
    # schematic y is flipped
    top, bottom = -maxy, -miny
    left, right = minx, maxx
    room = {(-1, 0): 0.0, (1, 0): 0.0, (0, -1): 0.0, (0, 1): 0.0}
    for pin in p.symbol.pins:
        if pin.hidden:
            continue
        name = net_names.get((p.reference, pin.number))
        need = _label_len(name) if name else 2.54
        d = OUTWARD.get(pin.angle % 360, (-1, 0))
        room[d] = max(room[d], need)
    text = 2.54  # reference above, value below
    return (left - room[(-1, 0)], top - room[(0, -1)] - text - 1.27,
            right + room[(1, 0)], bottom + room[(0, 1)] + text + 1.27)


def _layout(placed: list[Placed], net_names) -> str:
    extents = [_extent(p, net_names) for p in placed]
    for paper, pw, ph in PAPERS:
        x, y, row_h = MARGIN, MARGIN, 0.0
        ok = True
        spots = []
        for (l, t, r, b) in extents:
            w, h = r - l, b - t
            if x + w > pw - MARGIN and x > MARGIN:
                x, y, row_h = MARGIN, y + row_h + GAP, 0.0
            spots.append((_snap(x - l), _snap(y - t)))
            x += w + GAP
            row_h = max(row_h, h)
            if y + h > ph - MARGIN or w > pw - 2 * MARGIN:
                ok = False
        if ok or paper == PAPERS[-1][0]:
            for p, (sx, sy) in zip(placed, spots):
                p.x, p.y = sx, sy
            return paper
    return PAPERS[-1][0]


def pin_point(p: Placed, pin: Pin) -> tuple[float, float]:
    """Where a pin's connection point lands on the sheet."""
    return (round(p.x + pin.x, 4), round(p.y - pin.y, 4))


def write_schematic(design: Design, path: Path, library: SymbolLibrary | None = None) -> BuildResult:
    board = design.board
    library = library or board.library
    # KiCad matches symbols to a project by file name, so the file name is the project name
    name = path.stem

    placed = [Placed(i, i.symbol, i.reference, i.value, i.footprint) for i in design.instances]
    if design.power_flags:
        flag_sym = library.load("power:PWR_FLAG")
        for n, net in enumerate(design.power_flags, start=1):
            placed.append(Placed(None, flag_sym, f"#FLG0{n}" if n < 10 else f"#FLG{n}",
                                 "PWR_FLAG", "", in_bom=False, flag_net=net))

    net_names: dict[tuple[str, str], str] = {}
    for net in design.nets:
        for inst, pin in net.nodes:
            net_names[(inst.reference, pin.number)] = net.name
    for p in placed:
        if p.flag_net:
            net_names[(p.reference, "1")] = p.flag_net

    paper = _layout(placed, net_names)
    root_uuid = _uid(name, "root")

    lib_symbols = {}
    for p in placed:
        lib_symbols.setdefault(p.symbol.lib_id, p.symbol.expr)

    items: list = []
    unused_desc = []
    unused_keys = {(i.reference, pin.number) for i, pin in design.unused}
    for p in placed:
        for pin in p.symbol.pins:
            if pin.hidden:
                continue
            px, py = pin_point(p, pin)
            key = (p.reference, pin.number)
            net = net_names.get(key)
            if net:
                dx, dy = OUTWARD.get(pin.angle % 360, (-1, 0))
                ex, ey = round(px + dx * STUB, 4), round(py + dy * STUB, 4)
                items.append(["wire", ["pts", ["xy", px, py], ["xy", ex, ey]],
                              ["stroke", ["width", 0], ["type", "default"]],
                              ["uuid", _uid(name, "wire", *key)]])
                angle = LABEL_ANGLE[(dx, dy)]
                just = ["left", "bottom"] if angle in (0, 90) else ["right", "bottom"]
                items.append(["label", QStr(net), ["at", ex, ey, angle], ["fields_autoplaced"],
                              _effects(justify=just), ["uuid", _uid(name, "label", *key)]])
            elif key in unused_keys:
                items.append(["no_connect", ["at", px, py], ["uuid", _uid(name, "nc", *key)]])
                unused_desc.append(f"{p.reference} {pin.name}")

    for p in placed:
        minx, miny, maxx, maxy = p.symbol.bbox()
        top_y = p.y - maxy - 1.27
        bottom_y = p.y - miny + 1.27
        has_up = any(OUTWARD.get(pin.angle % 360) == (0, -1) for pin in p.symbol.pins if not pin.hidden)
        has_down = any(OUTWARD.get(pin.angle % 360) == (0, 1) for pin in p.symbol.pins if not pin.hidden)
        ref_at = ["at", round(p.x + maxx + 1.27, 4), round(top_y + 1.27, 4), 0] if has_up else ["at", p.x, round(top_y, 4), 0]
        val_at = ["at", round(p.x + maxx + 1.27, 4), round(bottom_y - 1.27, 4), 0] if has_down else ["at", p.x, round(bottom_y, 4), 0]
        just = ["left"] if has_up or has_down else None
        is_flag = p.flag_net is not None
        sym = ["symbol", ["lib_id", QStr(p.symbol.lib_id)], ["at", p.x, p.y, 0], ["unit", 1],
               ["in_bom", "yes" if p.in_bom else "no"], ["on_board", "yes"], ["dnp", "no"],
               ["uuid", _uid(name, "sym", p.reference)],
               ["property", QStr("Reference"), QStr(p.reference), ref_at,
                _effects(hide=is_flag, justify=just)],
               ["property", QStr("Value"), QStr(p.value), val_at, _effects(justify=just)],
               ["property", QStr("Footprint"), QStr(p.footprint), ["at", p.x, p.y, 0], _effects(hide=True)],
               ["property", QStr("Datasheet"), QStr(p.symbol.datasheet), ["at", p.x, p.y, 0], _effects(hide=True)]]
        for pin in p.symbol.pins:
            sym.append(["pin", QStr(pin.number), ["uuid", _uid(name, "pin", p.reference, pin.number)]])
        sym.append(["instances", ["project", QStr(name),
                                  ["path", QStr("/" + root_uuid), ["reference", QStr(p.reference)], ["unit", 1]]]])
        items.append(sym)

    doc = ["kicad_sch", ["version", "20230121"], ["generator", "schematool"],
           ["uuid", root_uuid], ["paper", QStr(paper)],
           ["title_block", ["title", QStr(board.name)], ["comment", "1", QStr("Generated by schematool")]],
           ["lib_symbols", *lib_symbols.values()],
           *items,
           ["sheet_instances", ["path", QStr("/"), ["page", QStr("1")]]]]

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(dumps(doc) + "\n", encoding="utf-8")
    return BuildResult(path, paper, len(design.instances), len(design.nets), unused_desc,
                       design.power_flags, design.warnings, design.notes)
