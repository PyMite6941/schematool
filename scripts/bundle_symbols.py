"""Copy the KiCad symbols the built-in parts use into src/schematool/data/symbols.

    python scripts/bundle_symbols.py path/to/kicad-symbols-7.0.11

Run this after adding a built-in part that has a 'symbol'. Use KiCad 7's
libraries: schematool writes KiCad 7 files, and newer symbols may hold things
that KiCad 7, 8 and other tools' importers can't read.
"""
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from schematool.parts import PartsDB  # noqa: E402
from schematool.sexpr import dumps  # noqa: E402
from schematool.symbols import BUNDLED_DIR, SymbolLibrary  # noqa: E402

library = SymbolLibrary([Path(sys.argv[1])])
wanted = defaultdict(set)
for lib_id in ["power:PWR_FLAG", *(p.symbol for p in PartsDB().parts.values() if p.symbol)]:
    lib, name = lib_id.split(":", 1)
    wanted[lib].add(name)
BUNDLED_DIR.mkdir(parents=True, exist_ok=True)
for lib, names in sorted(wanted.items()):
    doc = ["kicad_symbol_lib", ["version", "20220914"], ["generator", "schematool"],
           *(library._flatten(lib, n) for n in sorted(names))]
    (BUNDLED_DIR / f"{lib}.kicad_sym").write_text(dumps(doc) + "\n", encoding="utf-8", newline="\n")
    print(lib, sorted(names))
