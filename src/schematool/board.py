"""The circuit model: parts, and the nets (connections) between their pins.

This is also the Python API. A short example::

    from schematool import Board

    b = Board("blink")
    pico = b.add("pico", name="mcu")
    r1 = b.add("resistor", value="330")
    led = b.add("led", value="green")
    b.net("LED_DRIVE", pico.GP15, r1.a)
    b.net("LED_A", r1.b, led.anode)
    b.net("GND", led.cathode, pico.gnd)
    b.write("blink.kicad_sch")

Every way of describing a circuit (YAML today, plain English later) ends up
calling these same methods, so they all get the same checks.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from .parts import PartDef, PartsDB
from .symbols import Pin, Symbol, SymbolLibrary, make_module_symbol


class DesignError(Exception):
    """A problem in the description that has to be fixed before drawing."""


@dataclass(frozen=True)
class Ref:
    """Points at something on a part: a pin, an alias like ``gnd`` or a bus like ``i2c``."""
    inst: "PartInstance"
    member: str

    def __repr__(self) -> str:
        return f"{self.inst.name}.{self.member}"


class PartInstance:
    """One part placed on the board, e.g. the resistor called ``r1``."""

    def __init__(self, board: "Board", name: str, part: PartDef, symbol: Symbol,
                 reference: str, value: str, footprint: str, i2c_address: int | None = None):
        self.board = board
        self.name = name
        self.part = part
        self.symbol = symbol
        self.reference = reference
        self.value = value
        self.footprint = footprint
        self.i2c_address = i2c_address
        self.helper_for: PartInstance | None = None  # set on a part's own extras

    def __getattr__(self, member: str) -> Ref:
        if member.startswith("_"):
            raise AttributeError(member)
        return Ref(self, member)

    def __getitem__(self, member: str) -> Ref:
        return Ref(self, member)

    def __repr__(self) -> str:
        return f"<{self.reference} {self.part.name} '{self.name}'>"

    # -- looking up pins -------------------------------------------------
    def is_group(self, member: str) -> bool:
        return self._find_key(self.part.groups, member) is not None

    def group(self, member: str) -> dict[str, list[Pin]]:
        key = self._find_key(self.part.groups, member)
        return {k: self.pins(str(v)) for k, v in self.part.groups[key].items()}

    def pins(self, member: str) -> list[Pin]:
        """Turn a friendly name, pin name or pin number into the pins it means."""
        member = str(member)
        if self.is_group(member):
            raise DesignError(f"'{self.name}.{member}' is a bus with several wires "
                              f"({', '.join(self.part.groups[self._find_key(self.part.groups, member)])}). "
                              "Connect it to another bus, or pick one wire, like "
                              f"'{self.name}.{member}.sda'.")
        if "." in member:  # e.g. i2c.sda
            grp, key = member.split(".", 1)
            if self.is_group(grp):
                g = self.group(grp)
                k = self._find_key(g, key)
                if k is None:
                    raise DesignError(f"Bus '{self.name}.{grp}' has no wire '{key}'. It has: {', '.join(g)}.")
                return g[k]
        alias = self._find_key(self.part.aliases, member)
        if alias is not None:
            targets = self.part.aliases[alias]
            targets = targets if isinstance(targets, list) else [targets]
            out: list[Pin] = []
            for t in targets:
                out += self._pins_by_name_or_number(str(t), via=member)
            return out
        return self._pins_by_name_or_number(member)

    def _pins_by_name_or_number(self, key: str, via: str | None = None) -> list[Pin]:
        named = self.symbol.pins_named(key)
        if not named:
            named = [p for p in self.symbol.pins if p.name.lower() == key.lower() and not p.hidden]
        if named:
            return named
        p = self.symbol.pin_by_number(key)
        if p:
            return [p]
        what = f"'{via}' points to '{key}', which" if via else f"'{key}'"
        visible = sorted({p.name for p in self.symbol.pins if not p.hidden})
        friendly = sorted(set(self.part.aliases) | set(self.part.groups))
        raise DesignError(
            f"{self.name} ({self.part.name}): {what} isn't a pin I can find. "
            f"Friendly names: {', '.join(friendly) or 'none'}. Pin names: {', '.join(visible)}."
        )

    @staticmethod
    def _find_key(d: dict, key: str):
        if key in d:
            return key
        for k in d:
            if str(k).lower() == key.lower():
                return k
        return None


Node = tuple[str, str]  # (reference, pin number)


@dataclass
class Net:
    name: str
    nodes: list[tuple[PartInstance, Pin]] = field(default_factory=list)


@dataclass
class Design:
    """The finished, checked circuit, ready to lay out and write."""
    board: "Board"
    instances: list[PartInstance]
    nets: list[Net]
    unused: list[tuple[PartInstance, Pin]]
    power_flags: list[str]  # names of nets that get a PWR_FLAG
    warnings: list[str]
    notes: list[str]

    def net_of(self, inst: PartInstance, pin: Pin) -> Net | None:
        for net in self.nets:
            for i, p in net.nodes:
                if i is inst and p.number == pin.number:
                    return net
        return None


class Board:
    """A circuit you build up part by part, then write as a KiCad schematic."""

    def __init__(self, name: str, parts: PartsDB | None = None,
                 library: SymbolLibrary | None = None, helpers: bool = True):
        self.name = name
        self.helpers = helpers  # add missing pull-ups and decoupling, see rules.py
        self.parts = parts or PartsDB()
        self.library = library or SymbolLibrary()
        self.instances: list[PartInstance] = []
        self._by_name: dict[str, PartInstance] = {}
        self._parent: dict[Node, Node] = {}
        self._names: dict[Node, str] = {}  # explicit net names
        self._hints: dict[Node, tuple[int, str]] = {}  # suggested names, by priority
        self._counters: dict[str, int] = {}
        self._symbols: dict[str, Symbol] = {}
        self.notes: list[str] = []

    # -- adding parts ----------------------------------------------------
    def add(self, part: str, name: str | None = None, value: str | None = None,
            footprint: str | None = None, address: int | None = None) -> PartInstance:
        pdef = self.parts.get(part)
        address = _pick_address(pdef, address)
        symbol = self._symbol_for(pdef)
        prefix = pdef.ref
        self._counters[prefix] = self._counters.get(prefix, 0) + 1
        reference = f"{prefix}{self._counters[prefix]}"
        name = name or reference.lower()
        if name in self._by_name:
            raise DesignError(f"Two parts are both called '{name}'. Give each part its own name.")
        inst = PartInstance(self, name, pdef, symbol, reference,
                            str(value if value is not None else (pdef.value or symbol_value(symbol, pdef))),
                            footprint or pdef.footprint or symbol.footprint or "", address)
        self.instances.append(inst)
        self._by_name[name] = inst
        for pin in symbol.pins:
            self._find((reference, pin.number))
        for pin_name, alias in pdef.ties.items():
            self._join([(inst, p) for p in inst.pins(str(pin_name))]
                       + [(inst, p) for p in inst.pins(str(alias))])
        for i, extra in enumerate(pdef.extras, start=1):
            self._add_extra(inst, extra, i)
        for note in pdef.notes:
            self.notes.append(f"{inst.reference} ({pdef.name}): {note}")
        return inst

    def _add_extra(self, inst: PartInstance, extra: dict, i: int) -> None:
        between = extra.get("between")
        if not between or len(between) != 2:
            raise DesignError(f"Part file '{inst.part.name}': each extra needs 'between: [pin, pin]'.")
        helper = self.add(extra["part"], name=f"{inst.name}_extra{i}", value=extra.get("value"))
        helper.helper_for = inst
        pins = sorted(helper.symbol.pins, key=lambda p: p.number)
        if len(pins) != 2:
            raise DesignError(f"Extra part '{extra['part']}' must have exactly two pins.")
        self._join([(helper, pins[0])] + [(inst, p) for p in inst.pins(str(between[0]))])
        self._join([(helper, pins[1])] + [(inst, p) for p in inst.pins(str(between[1]))])
        if extra.get("why"):
            self.notes.append(f"{helper.reference} added for {inst.reference}: {extra['why']}")

    def _symbol_for(self, pdef: PartDef) -> Symbol:
        key = pdef.name
        if key not in self._symbols:
            if pdef.module:
                m = pdef.module
                self._symbols[key] = make_module_symbol(
                    pdef.name, list(map(str, m.get("left", []))), list(map(str, m.get("right", []))),
                    {str(k): v for k, v in (m.get("pin_types") or {}).items()}, pdef.ref)
            else:
                self._symbols[key] = self.library.load(pdef.symbol)
        return self._symbols[key]

    def get(self, name: str) -> PartInstance:
        if name not in self._by_name:
            raise DesignError(f"There's no part called '{name}'. Parts so far: {', '.join(self._by_name)}.")
        return self._by_name[name]

    # -- connecting ------------------------------------------------------
    def net(self, name: str, *refs: Ref) -> None:
        """Join pins into one named net, e.g. ``b.net("GND", a.gnd, b.gnd)``."""
        nodes = []
        for ref in refs:
            nodes += [(ref.inst, p) for p in ref.inst.pins(ref.member)]
        if not nodes:
            return
        self._join(nodes)
        self._name(nodes[0], name)

    def connect(self, a: Ref, b: Ref, name: str | None = None) -> None:
        """Connect two pins, or two buses wire by wire (``mcu.i2c`` to ``sensor.i2c``)."""
        a_grp, b_grp = a.inst.is_group(a.member), b.inst.is_group(b.member)
        if a_grp and b_grp:
            ga, gb = a.inst.group(a.member), b.inst.group(b.member)
            missing = [k for k in ga if PartInstance._find_key(gb, k) is None]
            if missing:
                raise DesignError(f"{a} and {b} don't match: {b} has no {', '.join(missing)}.")
            for k, pins in ga.items():
                other = gb[PartInstance._find_key(gb, k)]
                nodes = [(a.inst, p) for p in pins] + [(b.inst, p) for p in other]
                self._join(nodes)
                self._hint(nodes[0], 2, f"{a.member}_{k}".upper())
            return
        if a_grp != b_grp:
            grp = a if a_grp else b
            raise DesignError(f"{grp} is a bus, so it can only connect to another bus.")
        nodes = [(a.inst, p) for p in a.inst.pins(a.member)] + [(b.inst, p) for p in b.inst.pins(b.member)]
        self._join(nodes)
        if name:
            self._name(nodes[0], name)
        else:
            first = nodes[0]
            self._hint(first, 1, f"{first[0].reference}_{_clean(first[1].name)}")

    # -- union-find ------------------------------------------------------
    def _find(self, node: Node) -> Node:
        self._parent.setdefault(node, node)
        while self._parent[node] != node:
            self._parent[node] = self._parent[self._parent[node]]
            node = self._parent[node]
        return node

    def _join(self, nodes) -> None:
        keys = [(inst.reference, pin.number) for inst, pin in nodes]
        if not keys:
            return
        roots = {self._find(k) for k in keys}
        names = {self._names[r] for r in roots if r in self._names}
        if len(names) > 1:
            raise DesignError(f"This would join nets {' and '.join(sorted(names))} into one. "
                              "Check the description: one pin is listed in both.")
        hints = [self._hints[r] for r in roots if r in self._hints]
        target = self._find(keys[0])
        for r in roots:
            self._parent[r] = target
        if names:
            self._names[target] = names.pop()
        if hints:
            self._hints[target] = max(hints)
        for r in roots:
            if r != target:
                self._names.pop(r, None)
                self._hints.pop(r, None)

    def _name(self, node, name: str) -> None:
        root = self._find((node[0].reference, node[1].number))
        old = self._names.get(root)
        if old and old != name:
            raise DesignError(f"One net has two names: {old} and {name}.")
        for other_root, other in self._names.items():
            if other == name and self._find(other_root) != root:
                # same name used twice: that means "join them"
                self._parent[self._find(other_root)] = root
        self._names[root] = name

    def _hint(self, node, priority: int, name: str) -> None:
        root = self._find((node[0].reference, node[1].number))
        if priority > self._hints.get(root, (0, ""))[0]:
            self._hints[root] = (priority, name)

    # -- finishing -------------------------------------------------------
    def build(self) -> Design:
        from .rules import add_helpers, check
        if self.helpers:
            add_helpers(self)
        groups: dict[Node, list[tuple[PartInstance, Pin]]] = {}
        unused = []
        for inst in self.instances:
            for pin in inst.symbol.pins:
                groups.setdefault(self._find((inst.reference, pin.number)), []).append((inst, pin))
        nets: list[Net] = []
        used_names: set[str] = set(self._names.values())
        warnings: list[str] = []
        for root, nodes in groups.items():
            if len(nodes) == 1 and root not in self._names:
                inst, pin = nodes[0]
                if not pin.hidden:
                    unused.append((inst, pin))
                continue
            if all(p.hidden for _, p in nodes):
                continue
            name = self._names.get(root)
            if not name:
                base = self._hints.get(root, (0, f"{nodes[0][0].reference}_{_clean(nodes[0][1].name)}"))[1]
                name, n = base, 2
                while name in used_names:
                    name, n = f"{base}_{n}", n + 1
            used_names.add(name)
            nets.append(Net(name, nodes))
            visible = [(i, p) for i, p in nodes if not p.hidden]
            if len(visible) == 1:
                i, p = visible[0]
                warnings.append(f"Net {name} only touches one pin ({i.reference} {p.name}).")
            outs = [(i, p) for i, p in nodes if p.etype == "power_out"]
            if len(outs) > 1:
                who = ", ".join(f"{i.reference} {p.name}" for i, p in outs)
                warnings.append(f"Net {name} has two power outputs ({who}). They would fight each other.")
        nets.sort(key=lambda n: n.name)
        flags = sorted(n.name for n in nets
                       if any(p.etype == "power_in" for _, p in n.nodes)
                       and not any(p.etype == "power_out" for _, p in n.nodes))
        design = Design(self, list(self.instances), nets, unused, flags, warnings, list(self.notes))
        design.warnings += check(design)
        return design

    def write(self, path: str | Path):
        """Lay out the circuit and write it as a ``.kicad_sch`` file."""
        from .writer import write_schematic
        return write_schematic(self.build(), Path(path))


def symbol_value(symbol: Symbol, pdef: PartDef) -> str:
    for prop in symbol.expr:
        if isinstance(prop, list) and prop[:2] == ["property", "Value"]:
            return str(prop[2])
    return pdef.name


def _pick_address(pdef: PartDef, address: int | str | None) -> int | None:
    allowed = pdef.i2c_addresses
    if address is None:
        return allowed[0] if allowed else None
    try:
        address = int(str(address), 0)
    except ValueError:
        raise DesignError(f"'{address}' isn't an I2C address. Write it like 0x3C.") from None
    if address not in allowed:
        can = ", ".join(f"0x{a:02X}" for a in allowed) or "none listed in its part file"
        raise DesignError(f"{pdef.name} can't use I2C address 0x{address:02X}. It can use: {can}.")
    return address


def _clean(name: str) -> str:
    out = "".join(ch if ch.isalnum() else "_" for ch in name).strip("_")
    return out or "PIN"
