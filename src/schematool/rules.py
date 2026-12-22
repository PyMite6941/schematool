"""Rules that look at the whole circuit, not just one part.

Helpers add small parts that are clearly missing:

* pull-up resistors on an I2C bus that has none
* a 100n decoupling capacitor for a bare chip that doesn't have one

Checks never change anything. They explain likely mistakes in plain words:
wrong supply voltage, a part with no power, two I2C devices at one address,
too much current from one supply, an LED with no resistor.

Both use what the part files say (``supplies``, ``needs``, ``i2c_addresses``).
A part file that leaves those out simply gets fewer checks.
"""

from __future__ import annotations

import re

GROUND = re.compile(r"^(A|D|P)?GND\d*$|^VSSA?\d*$|^0V$", re.I)
VOLTS = re.compile(r"^\+?(\d+)(?:\.(\d+)V|V(\d*))$", re.I)


def volts_from_name(name: str) -> float | None:
    """'5V' -> 5, '3V3' -> 3.3, '+3.3V' -> 3.3, 'VBUS' -> 5, anything else -> None."""
    if name.upper() == "VBUS":
        return 5.0
    m = VOLTS.match(name)
    return float(f"{m[1]}.{m[2] or m[3] or 0}") if m else None


class _Circuit:
    """The nets of a board as they are right now, with easy lookups."""

    def __init__(self, board):
        self.board = board
        self.nets: dict = {}
        for inst in board.instances:
            for pin in inst.symbol.pins:
                self.nets.setdefault(self.root(inst, pin), []).append((inst, pin))

    def root(self, inst, pin):
        return self.board._find((inst.reference, pin.number))

    def is_ground(self, root) -> bool:
        return (bool(GROUND.match(self.board._names.get(root, "")))
                or any(GROUND.match(p.name) for _, p in self.nets[root]))

    def supply_pins(self, inst) -> list:
        """The pins a part takes its power from."""
        if inst.part.needs:
            return [p for alias in inst.part.needs for p in inst.pins(str(alias))]
        return [p for p in inst.symbol.pins
                if p.etype == "power_in" and not p.hidden and not GROUND.match(p.name)]

    def is_rail(self, root) -> bool:
        """True for a net that carries power, like 3V3 or VBUS (but not ground)."""
        if self.is_ground(root):
            return False
        if volts_from_name(self.board._names.get(root, "")) is not None:
            return True
        for inst, pin in self.nets[root]:
            given = [p for alias in inst.part.supplies for p in inst.pins(str(alias))]
            if pin.etype == "power_out" or pin in given or pin in self.supply_pins(inst):
                return True
        return False

    def other_side(self, inst, pin):
        """For a two-pin part: the net on its other pin."""
        return next((self.root(inst, p) for p in inst.symbol.pins if p.number != pin.number), None)

    def volts(self, root) -> list[tuple[float, str]]:
        """Every voltage something claims for this net, and who claims it."""
        out = []
        for inst in {id(i): i for i, _ in self.nets[root]}.values():
            for alias, spec in inst.part.supplies.items():
                if any(self.root(inst, p) == root for p in inst.pins(str(alias))):
                    out.append((float(spec["volts"]), f"{inst.name}.{alias}"))
        named = volts_from_name(self.board._names.get(root, ""))
        if named is not None:
            out.append((named, "its name"))
        return out

    def i2c_nets(self) -> list[tuple[str, object, list]]:
        """(wire, net, parts on it) for every I2C wire that is really used as one.

        A GPIO that *could* be SDA doesn't count: the net needs two I2C pins
        of the same kind, or one part with a known I2C address.
        """
        found: dict = {}
        for inst in self.board.instances:
            for group in inst.part.groups:
                if not str(group).lower().startswith("i2c"):
                    continue
                for wire, pins in inst.group(group).items():
                    if str(wire).lower() in ("sda", "scl"):
                        for p in pins:
                            members = found.setdefault((self.root(inst, p), str(wire).lower()), [])
                            if inst not in members:
                                members.append(inst)
        out = []
        for (root, wire), members in found.items():
            others = {i.reference for i, _ in self.nets[root] if i.part.ref not in ("R", "C")}
            if len(others) > 1 and (len(members) > 1 or any(i.part.i2c_addresses for i in members)):
                out.append((wire, root, members))
        return out

    def has_pullup(self, root) -> bool:
        for inst, pin in self.nets[root]:
            if inst.part.ref == "R":
                other = self.other_side(inst, pin)
                if other is not None and other != root and self.is_rail(other):
                    return True
        return False


# ---------------------------------------------------------------- helpers


def add_helpers(board) -> None:
    """Add the small parts that are missing. Running it twice adds nothing new."""
    _add_pullups(board)
    _add_decoupling(board)


def _add_pullups(board) -> None:
    c = _Circuit(board)
    for wire, root, members in c.i2c_nets():
        if c.has_pullup(root):
            continue
        rails = []
        for inst in members:
            for pin in c.supply_pins(inst):
                rail = c.root(inst, pin)
                if len(c.nets[rail]) > 1 and not c.is_ground(rail):
                    volts = min((v for v, _ in c.volts(rail)), default=float("inf"))
                    rails.append((volts, len(rails), inst, pin))
        if not rails:
            continue  # nowhere sensible to pull up to; the check will say so
        # the lowest rail is the safe choice: no pin sees more than it can take
        _, _, inst, pin = min(rails)
        bus_pin = next(n for n in c.nets[root] if n[0] in members)
        _add_two_pin(board, "resistor", "4.7k", f"pullup_{wire}", (inst, pin), bus_pin,
                     f"I2C needs a pull-up on {wire.upper()} and this bus had none")


def _add_decoupling(board) -> None:
    c = _Circuit(board)
    spare: dict = {}  # (rail, ground) -> capacitors not already claimed by a chip
    for inst in board.instances:
        if inst.part.ref == "C" and inst.helper_for is None and len(inst.symbol.pins) == 2:
            pair = frozenset(c.root(inst, p) for p in inst.symbol.pins)
            spare[pair] = spare.get(pair, 0) + 1
    for inst in list(board.instances):
        # modules carry their own capacitors, and some part files already list theirs
        if (not inst.part.symbol or inst.part.ref != "U"
                or any(e.get("part") == "capacitor" for e in inst.part.extras)):
            continue
        ground = next((p for p in inst.symbol.pins if GROUND.match(p.name) and not p.hidden), None)
        if ground is None or len(c.nets[c.root(inst, ground)]) < 2:
            continue
        done = set()
        for pin in c.supply_pins(inst):
            rail = c.root(inst, pin)
            if rail in done or len(c.nets[rail]) < 2 or c.is_ground(rail):
                continue
            done.add(rail)
            pair = frozenset((rail, c.root(inst, ground)))
            if spare.get(pair, 0) > 0:
                spare[pair] -= 1
                continue
            _add_two_pin(board, "capacitor", "100n", f"{inst.name}_decoupling", (inst, pin),
                         (inst, ground), f"decoupling capacitor for {inst.reference} {pin.name}")


def _add_two_pin(board, part, value, name, a, b, why) -> None:
    unique, n = name, 2
    while unique in board._by_name:
        unique, n = f"{name}{n}", n + 1
    helper = board.add(part, name=unique, value=value)
    first, second = sorted(helper.symbol.pins, key=lambda p: p.number)
    board._join([a, (helper, first)])
    board._join([b, (helper, second)])
    board.notes.append(f"{helper.reference} ({value}) added: {why}.")


# ---------------------------------------------------------------- checks


def check(design) -> list[str]:
    """Likely mistakes, in plain words."""
    c = _Circuit(design.board)
    names = {c.root(*net.nodes[0]): net.name for net in design.nets}
    return (_check_voltage(c, names) + _check_no_power(c) + _check_current(c, names)
            + _check_i2c(c, names) + _check_leds(c))


def _who(inst) -> str:
    return f"{inst.name} ({inst.reference}, {inst.part.name})"


def _check_voltage(c, names) -> list[str]:
    out = []
    for root, name in names.items():
        claims = c.volts(root)
        if not claims:
            continue
        low, high = min(claims), max(claims)
        if high[0] - low[0] > 0.05 * high[0]:
            out.append(f"Net {name} is {low[0]:g} V according to {low[1]}, "
                       f"but {high[0]:g} V according to {high[1]}.")
        for inst in c.board.instances:
            for alias, need in inst.part.needs.items():
                if not any(c.root(inst, p) == root for p in inst.pins(str(alias))):
                    continue
                if "max" in need and high[0] > need["max"]:
                    fix = (" Power it from 3.3 V instead, for example with an 'ldo-3v3' regulator."
                           if need.get("min", 0) <= 3.3 <= need["max"] else "")
                    out.append(f"{_who(inst)} gets {high[0]:g} V on {alias} from net {name}, "
                               f"but it can take {need['max']:g} V at most.{fix}")
                elif "min" in need and low[0] < need["min"]:
                    out.append(f"{_who(inst)} gets {low[0]:g} V on {alias} from net {name}, "
                               f"but it needs at least {need['min']:g} V.")
    return out


def _check_no_power(c) -> list[str]:
    out = []
    for inst in c.board.instances:
        for alias, need in inst.part.needs.items():
            if need.get("optional"):
                continue
            for pin in inst.pins(str(alias)):
                if not any(i is not inst and i.helper_for is not inst
                           for i, _ in c.nets[c.root(inst, pin)]):
                    out.append(f"{_who(inst)} has no power: nothing is connected to {alias}.")
                    break
    return out


def _check_current(c, names) -> list[str]:
    out = []
    for root, name in names.items():
        limits = []
        load, users = 0.0, []
        for inst in {id(i): i for i, _ in c.nets[root]}.values():
            for alias, spec in inst.part.supplies.items():
                if "max_ma" in spec and any(c.root(inst, p) == root for p in inst.pins(str(alias))):
                    limits.append((spec["max_ma"], inst))
            for alias, need in inst.part.needs.items():
                if need.get("ma") and any(c.root(inst, p) == root for p in inst.pins(str(alias))):
                    load += need["ma"]
                    users.append(f"{inst.name} {need['ma']:g}")
        if len(limits) == 1 and load > limits[0][0]:
            limit, source = limits[0]
            out.append(f"Net {name} may need {load:g} mA ({', '.join(users)}), "
                       f"but {_who(source)} can only give about {limit:g} mA.")
    return out


def _check_i2c(c, names) -> list[str]:
    out = []
    for wire, root, members in c.i2c_nets():
        if not c.has_pullup(root):
            out.append(f"I2C net {names.get(root, wire.upper())} has no pull-up resistor. "
                       f"Add about 4.7k from it to the 3.3 V supply.")
        if wire != "sda":
            continue
        at: dict = {}
        for inst in members:
            if inst.i2c_address is not None:
                at.setdefault(inst.i2c_address, []).append(inst)
        for address, insts in at.items():
            if len(insts) > 1:
                choices = sorted({a for i in insts for a in i.part.i2c_addresses if a != address})
                fix = (f"Set one to another address, for example 'address: 0x{choices[0]:02X}'."
                       if choices else "Move one to a different I2C bus.")
                out.append(f"{' and '.join(_who(i) for i in insts)} are on the same I2C bus "
                           f"with the same address, 0x{address:02X}. {fix}")
    return out


def _check_leds(c) -> list[str]:
    out = []
    for inst in c.board.instances:
        if inst.part.symbol != "Device:LED":
            continue
        roots = [c.root(inst, p) for p in inst.symbol.pins]
        if any(len(c.nets[r]) < 2 for r in roots):
            continue  # not wired up yet
        if not any(i.part.ref == "R" for r in roots for i, _ in c.nets[r] if not c.is_rail(r)
                   and not c.is_ground(r)):
            out.append(f"{_who(inst)} has no resistor in series, so it can burn out. "
                       "Put one (330 is a good start) between it and its supply.")
    return out
