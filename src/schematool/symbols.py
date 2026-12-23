"""Load schematic symbols from KiCad's own libraries, or draw simple ones.

Two kinds of symbols come out of here, and both look the same to the rest
of the tool (a ``Symbol`` with a list of ``Pin`` objects):

1. Library symbols, like ``Device:R``, copied out of the ``.kicad_sym``
   files that ship with KiCad. Using KiCad's own drawings means the result
   looks exactly like a schematic a person drew by hand.
2. Module symbols, drawn by schematool from a pin list. Dev boards such as
   a Raspberry Pi Pico are not in every KiCad version's library, so we draw a
   plain box with the pins in the same order as the real board.
"""

from __future__ import annotations

import copy
import math
import os
import platform
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from .sexpr import QStr, find, find_all, parse

# the few symbols the built-in parts use, so drawing works without KiCad
BUNDLED_DIR = Path(__file__).parent / "data" / "symbols"

GRID = 1.27  # KiCad's standard schematic grid, in millimetres


@dataclass
class Pin:
    number: str
    name: str
    etype: str  # electrical type, e.g. "passive", "power_in", "bidirectional"
    x: float  # connection point, in library coordinates (y points UP)
    y: float
    angle: int  # direction the pin line runs from the connection point
    length: float
    hidden: bool = False


@dataclass
class Symbol:
    lib_id: str
    expr: list  # the full symbol definition, ready for lib_symbols
    pins: list[Pin] = field(default_factory=list)
    footprint: str = ""
    datasheet: str = ""

    def pins_named(self, name: str) -> list[Pin]:
        return [p for p in self.pins if p.name == name and not p.hidden]

    def pin_by_number(self, number: str) -> Pin | None:
        for p in self.pins:
            if p.number == number:
                return p
        return None

    def bbox(self) -> tuple[float, float, float, float]:
        """(min_x, min_y, max_x, max_y) in library coordinates, pins included."""
        xs, ys = [], []
        for p in self.pins:
            xs.append(p.x)
            ys.append(p.y)
        _collect_points(self.expr, xs, ys)
        if not xs:
            return (-2.54, -2.54, 2.54, 2.54)
        return (min(xs), min(ys), max(xs), max(ys))


def _collect_points(expr, xs, ys):
    for item in expr:
        if not isinstance(item, list) or not item:
            continue
        if item[0] == "property":
            continue  # text positions should not change the body size
        if item[0] in ("xy", "start", "end", "center") and len(item) >= 3:
            try:
                xs.append(float(item[1]))
                ys.append(float(item[2]))
            except ValueError:
                pass
        else:
            _collect_points(item, xs, ys)


# ---------------------------------------------------------------- library


def default_symbol_dirs() -> list[Path]:
    """Your own folder if you set one, then schematool's copies, then KiCad's folders."""
    dirs: list[Path] = []
    if os.environ.get("SCHEMATOOL_SYMBOL_DIR"):
        dirs.append(Path(os.environ["SCHEMATOOL_SYMBOL_DIR"]))
    dirs.append(BUNDLED_DIR)
    for var in ("KICAD10_SYMBOL_DIR", "KICAD9_SYMBOL_DIR", "KICAD8_SYMBOL_DIR",
                "KICAD7_SYMBOL_DIR", "KICAD_SYMBOL_DIR"):
        if os.environ.get(var):
            dirs.append(Path(os.environ[var]))
    system = platform.system()
    if system == "Darwin":
        dirs.append(Path("/Applications/KiCad/KiCad.app/Contents/SharedSupport/symbols"))
    elif system == "Windows":
        bases = [Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "KiCad"]
        if os.environ.get("LOCALAPPDATA"):  # installed just for this user
            bases.append(Path(os.environ["LOCALAPPDATA"]) / "Programs" / "KiCad")
        versions = [v for base in bases if base.exists() for v in base.iterdir()]
        for ver in sorted(versions, key=_version_key, reverse=True):
            dirs.append(ver / "share" / "kicad" / "symbols")
    dirs += [Path("/usr/share/kicad/symbols"), Path("/usr/local/share/kicad/symbols")]
    return dirs


@lru_cache(maxsize=None)
def _parse_library(path: Path, mtime: int) -> list:
    """Parse a library once per run: some are 4 MB. Callers copy before changing it."""
    return parse(path.read_text(encoding="utf-8"))


class SymbolLibrary:
    """Finds and caches symbols from KiCad's ``.kicad_sym`` files."""

    def __init__(self, search_dirs: list[Path] | None = None):
        self.search_dirs = [Path(d) for d in (search_dirs or default_symbol_dirs())]

    def _raw(self, lib: str, name: str) -> list:
        full_library = False
        for d in self.search_dirs:
            path = d / f"{lib}.kicad_sym"
            if not path.exists():
                continue
            full_library |= d != BUNDLED_DIR
            for sym in find_all(_parse_library(path, path.stat().st_mtime_ns), "symbol"):
                if sym[1] == name:
                    return sym
        if full_library:
            raise KeyError(f"KiCad library '{lib}' has no symbol called '{name}'.")
        where = ", ".join(str(d) for d in self.search_dirs if d != BUNDLED_DIR)
        raise KeyError(
            f"The symbol '{lib}:{name}' doesn't come with schematool, and I couldn't find KiCad's "
            f"'{lib}' library. Install KiCad, or set SCHEMATOOL_SYMBOL_DIR to its 'symbols' folder. "
            f"I looked in: {where}.")

    def load(self, lib_id: str) -> Symbol:
        lib, name = lib_id.split(":", 1)
        expr = self._flatten(lib, name)
        expr = copy.deepcopy(expr)
        expr[1] = QStr(lib_id)
        return _symbol_from_expr(lib_id, expr)

    def _flatten(self, lib: str, name: str) -> list:
        """Resolve ``(extends "Base")`` so the symbol stands on its own."""
        raw = self._raw(lib, name)
        ext = find(raw, "extends")
        if not ext:
            return raw
        base = copy.deepcopy(self._flatten(lib, str(ext[1])))
        base_name = str(base[1])
        out = [raw[0], QStr(name)]
        child_props = {str(p[1]): p for p in find_all(raw, "property")}
        for item in base[2:]:
            if isinstance(item, list) and item and item[0] == "property":
                out.append(child_props.pop(str(item[1]), item))
            elif isinstance(item, list) and item and item[0] == "symbol":
                sub = copy.deepcopy(item)
                sub[1] = QStr(str(sub[1]).replace(base_name, name, 1))
                out.append(sub)
            else:
                out.append(item)
        out.extend(child_props.values())
        return out


def _is_hidden(pin: list) -> bool:
    """KiCad 7 writes ``hide``; KiCad 8 and newer write ``(hide yes)``."""
    flag = find(pin, "hide")
    return "hide" in pin or bool(flag and flag[1] == "yes")


def _version_key(folder: Path) -> tuple[int, ...]:
    """Sorts KiCad's version folders as numbers, so 10.0 is newer than 9.0."""
    return tuple(int(n) for n in re.findall(r"\d+", folder.name))


def _symbol_from_expr(lib_id: str, expr: list) -> Symbol:
    pins: list[Pin] = []
    for sub in find_all(expr, "symbol"):
        sub_name = str(sub[1])
        parts = sub_name.rsplit("_", 2)
        unit = parts[-2] if len(parts) == 3 else "0"
        if unit not in ("0", "1"):
            continue  # only unit 1 (and shared unit 0) for now
        for pin in find_all(sub, "pin"):
            at = find(pin, "at")
            length = find(pin, "length")
            pins.append(Pin(
                number=str(find(pin, "number")[1]),
                name=str(find(pin, "name")[1]),
                etype=str(pin[1]),
                x=float(at[1]), y=float(at[2]),
                angle=int(float(at[3])) if len(at) > 3 else 0,
                length=float(length[1]) if length else 2.54,
                hidden=_is_hidden(pin),
            ))
    props = {str(p[1]): str(p[2]) for p in find_all(expr, "property")}
    return Symbol(lib_id, expr, pins, props.get("Footprint", ""), props.get("Datasheet", ""))


# ---------------------------------------------------------------- modules


def _text_effects(hide: bool = False) -> list:
    eff = ["effects", ["font", ["size", "1.27", "1.27"]]]
    if hide:
        eff.append("hide")
    return eff


def make_module_symbol(name: str, left: list[str], right: list[str],
                       pin_types: dict[str, str] | None = None,
                       reference: str = "U") -> Symbol:
    """Draw a box with pins down the left and right sides, like a dev board.

    Pins are numbered in physical order: down the left side, then up the
    right side, the way most boards are labelled.
    """
    pin_types = pin_types or {}
    lib_id = f"schematool:{name}"
    rows = max(len(left), len(right), 1)
    longest = max([len(p) for p in left] or [0]) + max([len(p) for p in right] or [0])
    width = max(10.16, math.ceil((longest * 1.05 + 5.08) / 2.54) * 2.54)
    half_w = width / 2
    top = (rows - 1) * 2.54 / 2
    top = round(top / GRID) * GRID

    pins: list[Pin] = []
    pin_exprs = []
    number = 1
    for i, pname in enumerate(left):
        y = top - i * 2.54
        pins.append(Pin(str(number), pname, pin_types.get(pname, "bidirectional"),
                        -half_w - 2.54, y, 0, 2.54))
        number += 1
    for i, pname in enumerate(reversed(right)):
        y = top - (len(right) - 1 - i) * 2.54
        pins.append(Pin(str(number), pname, pin_types.get(pname, "bidirectional"),
                        half_w + 2.54, y, 180, 2.54))
        number += 1
    for p in pins:
        pin_exprs.append(["pin", p.etype, "line", ["at", p.x, p.y, p.angle],
                          ["length", p.length],
                          ["name", QStr(p.name), _text_effects()],
                          ["number", QStr(p.number), _text_effects()]])

    box_top = top + 2.54
    box_bottom = -top - 2.54
    expr = ["symbol", QStr(lib_id), ["in_bom", "yes"], ["on_board", "yes"],
            ["property", QStr("Reference"), QStr(reference), ["at", 0.0, box_top + 1.27, 0], _text_effects()],
            ["property", QStr("Value"), QStr(name), ["at", 0.0, box_bottom - 1.27, 0], _text_effects()],
            ["property", QStr("Footprint"), QStr(""), ["at", 0.0, 0.0, 0], _text_effects(True)],
            ["property", QStr("Datasheet"), QStr(""), ["at", 0.0, 0.0, 0], _text_effects(True)],
            ["symbol", QStr(f"{name}_0_1"),
             ["rectangle", ["start", -half_w, box_top], ["end", half_w, box_bottom],
              ["stroke", ["width", 0.254], ["type", "default"]], ["fill", ["type", "background"]]]],
            ["symbol", QStr(f"{name}_1_1"), *pin_exprs]]
    return Symbol(lib_id, expr, pins)
