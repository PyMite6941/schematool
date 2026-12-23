"""Read a circuit described in YAML and turn it into a Board.

Example::

    name: blink
    parts:
      mcu: pico
      r1: {part: resistor, value: 330}
      led1: {part: led, value: green}
    nets:
      LED_DRIVE: [mcu.GP15, r1.a]
      LED_A: [r1.b, led1.anode]
      GND: [led1.cathode, mcu.gnd]
    connect:
      - mcu.i2c -> sensor.i2c

``parts``    your name for each part, and which part it is
``nets``     named connections: every pin listed joins that net
``connect``  quick connections; ``a.i2c -> b.i2c`` joins two buses wire by wire
``helpers``  set to false to stop schematool adding pull-ups and decoupling
"""

from __future__ import annotations

from pathlib import Path

import yaml

from .board import Board, DesignError, Ref
from .parts import PartsDB
from .symbols import SymbolLibrary


def _ref(board: Board, text: str) -> Ref:
    text = str(text).strip()
    if "." not in text:
        raise DesignError(f"'{text}' should look like part.pin, for example 'mcu.GP15' or 'r1.a'.")
    part, member = text.split(".", 1)
    return Ref(board.get(part), member)


def board_from_dict(data: dict, parts: PartsDB | None = None,
                    library: SymbolLibrary | None = None, base_dir: Path | None = None) -> Board:
    if not isinstance(data, dict) or "parts" not in data:
        raise DesignError("The description needs a 'parts' section.")
    extra_dirs = [((base_dir or Path(".")) / d) for d in data.get("part_dirs", [])]
    if parts is None:
        parts = PartsDB(extra_dirs)
    else:
        for d in extra_dirs:
            parts.load_dir(d)
    board = Board(str(data.get("name", "circuit")), parts, library,
                  helpers=bool(data.get("helpers", True)))

    for name, spec in (data.get("parts") or {}).items():
        if isinstance(spec, str):
            board.add(spec, name=str(name))
        elif isinstance(spec, dict) and "part" in spec:
            board.add(spec["part"], name=str(name), value=spec.get("value"),
                      footprint=spec.get("footprint"), address=spec.get("address"))
        else:
            raise DesignError(f"Part '{name}' should be a part name like 'resistor', "
                              "or {part: resistor, value: 330}.")

    for net_name, members in (data.get("nets") or {}).items():
        if not isinstance(members, list):
            raise DesignError(f"Net '{net_name}' should be a list, like [mcu.gnd, led1.cathode].")
        board.net(str(net_name), *[_ref(board, m) for m in members])

    for line in data.get("connect") or []:
        if isinstance(line, dict):  # {from: a, to: b, name: X}
            if "from" not in line or "to" not in line:
                raise DesignError(f"Connection {line} needs both 'from' and 'to', "
                                  "or write it as 'a.pin -> b.pin'.")
            board.connect(_ref(board, line["from"]), _ref(board, line["to"]), line.get("name"))
            continue
        bits = [b.strip() for b in str(line).replace("<->", "->").split("->")]
        if len(bits) < 2:
            raise DesignError(f"Connection '{line}' should look like 'a.pin -> b.pin'.")
        for a, b in zip(bits, bits[1:]):
            board.connect(_ref(board, a), _ref(board, b))
    return board


def load_board(path: str | Path, parts: PartsDB | None = None,
               library: SymbolLibrary | None = None) -> Board:
    path = Path(path)
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    return board_from_dict(data, parts, library, base_dir=path.parent)
