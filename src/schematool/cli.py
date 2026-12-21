"""Command line: ``schematool build circuit.yaml``."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .board import DesignError
from .parts import PartsDB
from .verify import kicad_cli, run_checks
from .yamlspec import load_board


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="schematool", description="Describe a circuit, get a KiCad schematic.")
    sub = ap.add_subparsers(dest="cmd", required=True)

    b = sub.add_parser("build", help="turn a YAML description into a .kicad_sch file")
    b.add_argument("description", type=Path)
    b.add_argument("-o", "--output", type=Path, help="output file (default: next to the YAML)")
    b.add_argument("--check", action="store_true",
                   help="ask KiCad to read the result back and confirm every connection")

    sub.add_parser("parts", help="list the parts schematool knows")
    s = sub.add_parser("show", help="show one part's friendly pin names")
    s.add_argument("part")

    args = ap.parse_args(argv)
    try:
        if args.cmd == "parts":
            for p in sorted(PartsDB().parts.values(), key=lambda p: p.name):
                print(f"{p.name:22} {p.description}")
            return 0
        if args.cmd == "show":
            p = PartsDB().get(args.part)
            print(f"{p.name}: {p.description}")
            for k, v in p.aliases.items():
                print(f"  {k:10} -> {v}")
            for k, v in p.groups.items():
                print(f"  {k:10} -> bus {v}")
            return 0

        board = load_board(args.description)
        out = args.output or args.description.with_suffix(".kicad_sch")
        result = board.write(out)
        print(result.summary())
        if args.check:
            if not kicad_cli():
                print("KiCad's command-line tool (kicad-cli) wasn't found, so I skipped the check.")
            else:
                problems, how = run_checks(board.build(), out)
                print(how)
                for p in problems:
                    print("Problem: " + p)
                return 1 if problems else 0
        return 0
    except (DesignError, KeyError, ValueError, FileNotFoundError) as e:
        msg = e.args[0] if e.args else str(e)
        print(f"schematool: {msg}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
