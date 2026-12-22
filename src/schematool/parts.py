"""The parts database: one small YAML file per part.

A part file says which symbol to draw and gives friendly names for its
pins, so a description can say ``sensor.i2c`` instead of "pins 3 and 4".

Fields a part file can have:

``name``         the name you use in a description, e.g. ``bme280``
``description``  one line for humans
``symbol``       a KiCad library symbol, e.g. ``Device:R`` ...
``module``       ... or a pin list for a box schematool draws itself
                 (``left`` and ``right``, each listed top to bottom)
``ref``          reference prefix: R, C, D, U, J, SW
``value``        default value, e.g. ``10k``
``footprint``    PCB footprint, used later when making a board
``aliases``      friendly name -> pin name (or a list of pin names)
``groups``       a bus, e.g. ``i2c: {sda: SDI, scl: SCK}``
``ties``         pins that must join one of the part's own aliases,
                 e.g. ``CSB: vdd`` (for the BME280 that selects I2C mode)
``extras``       small parts that always come with this part,
                 e.g. the two 5.1k resistors a USB-C power socket needs
``supplies``     power this part gives, e.g. ``3v3: {volts: 3.3, max_ma: 300}``
``needs``        power this part takes, e.g. ``vdd: {min: 1.71, max: 3.6, ma: 1}``;
                 add ``optional: true`` if it can also be powered another way
``i2c_addresses``  addresses it can have, the usual one first, e.g. ``[0x3C, 0x3D]``
``notes``        lines shown in the build summary
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import yaml

BUILTIN_DIR = Path(__file__).parent / "data" / "parts"


@dataclass
class PartDef:
    name: str
    description: str = ""
    symbol: str | None = None
    module: dict | None = None
    ref: str = "U"
    value: str | None = None
    footprint: str | None = None
    aliases: dict = field(default_factory=dict)
    groups: dict = field(default_factory=dict)
    ties: dict = field(default_factory=dict)
    extras: list = field(default_factory=list)
    supplies: dict = field(default_factory=dict)
    needs: dict = field(default_factory=dict)
    i2c_addresses: list = field(default_factory=list)
    notes: list = field(default_factory=list)
    source: str = ""


class PartsDB:
    """Looks up parts by name, built-in parts first, then your own folders."""

    def __init__(self, extra_dirs: list[Path] | None = None):
        self.parts: dict[str, PartDef] = {}
        for d in [BUILTIN_DIR, *(extra_dirs or [])]:
            self.load_dir(Path(d))

    def load_dir(self, folder: Path) -> None:
        for path in sorted(folder.glob("*.yaml")):
            self.add_file(path)

    def add_file(self, path: Path) -> PartDef:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        if "name" not in data:
            raise ValueError(f"{path}: every part file needs a 'name'.")
        if not data.get("symbol") and not data.get("module"):
            raise ValueError(f"{path}: give either 'symbol' (a KiCad symbol) or 'module' (a pin list).")
        known = set(PartDef.__dataclass_fields__) - {"source"}
        unknown = set(data) - known
        if unknown:
            raise ValueError(f"{path}: unknown field(s) {sorted(unknown)}.")
        part = PartDef(**data, source=str(path))
        for key in ("value", "footprint"):
            if getattr(part, key) is not None:
                setattr(part, key, str(getattr(part, key)))
        self.parts[part.name] = part
        return part

    def get(self, name: str) -> PartDef:
        if name not in self.parts:
            close = [p for p in self.parts if name.lower() in p or p in name.lower()]
            hint = f" Did you mean: {', '.join(close)}?" if close else ""
            raise KeyError(f"I don't know a part called '{name}'.{hint} "
                           f"Known parts: {', '.join(sorted(self.parts))}.")
        return self.parts[name]
