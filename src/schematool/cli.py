"""Command line.

    schematool init [circuit.yaml]
    schematool build circuit.yaml [--check] [--strict] [--package]
    schematool scan [--all] [--json] [--require kicad>=8]
    schematool parts
    schematool show bme280
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

import yaml

from . import __version__
from .board import DesignError
from .parts import PartsDB
from .tools import check_requirement, format_table, scan
from .verify import kicad_cli, run_checks
from .yamlspec import load_board


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):  # a console that can't show a letter prints ? instead of crashing
            stream.reconfigure(errors="replace")
    ap = argparse.ArgumentParser(prog="schematool", description="Describe a circuit, get a KiCad schematic.")
    ap.add_argument("--version", action="version", version=f"schematool {__version__}")
    sub = ap.add_subparsers(dest="cmd", required=True)

    i = sub.add_parser("init", help="write a small example circuit to start from")
    i.add_argument("file", type=Path, nargs="?", default=Path("circuit.yaml"))

    b = sub.add_parser("build", help="turn a YAML description into a .kicad_sch file")
    b.add_argument("description", type=Path)
    b.add_argument("-o", "--output", type=Path,
                   help="output file, or folder with --package (default: next to the YAML)")
    b.add_argument("--check", action="store_true",
                   help="ask KiCad to read the result back and confirm every connection")
    b.add_argument("--strict", action="store_true",
                   help="exit with code 1 if there are any warnings")
    b.add_argument("--package", action="store_true",
                   help="also write a KiCad project folder and a .zip for EasyEDA Pro, Fusion or Altium")

    s = sub.add_parser("scan", help="find schematic tools on this computer and check their versions")
    s.add_argument("--all", action="store_true", help="also list tools that weren't found")
    s.add_argument("--json", action="store_true", help="print the results as JSON")
    s.add_argument("--require", action="append", default=[], metavar="TOOL[>=VER]",
                   help="fail (exit code 1) unless this is installed, e.g. --require kicad>=8")

    sub.add_parser("parts", help="list the parts schematool knows")
    sh = sub.add_parser("show", help="show one part's friendly pin names")
    sh.add_argument("part")

    args = ap.parse_args(argv)
    try:
        if args.cmd == "init":
            return _init(args)
        if args.cmd == "scan":
            return _scan(args)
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
        return _build(args)
    except yaml.YAMLError as e:
        mark = getattr(e, "problem_mark", None)
        where = f" near line {mark.line + 1}" if mark else ""
        msg = f"{args.description if 'description' in args else 'A part file'} isn't valid YAML{where}: " \
              f"{getattr(e, 'problem', None) or e}. Check the brackets, colons and spaces there."
    except OSError as e:
        msg = f"{e.strerror or e}: {e.filename}" if e.filename else str(e)
    except subprocess.TimeoutExpired:
        msg = "KiCad took too long to answer. Try again, or build without --check."
    except (DesignError, KeyError, ValueError, RuntimeError) as e:
        msg = e.args[0] if e.args else str(e)
    print(f"schematool: {msg}", file=sys.stderr)
    return 2


def _init(args) -> int:
    starter = Path(__file__).parent / "data" / "starter.yaml"
    try:
        with args.file.open("x", encoding="utf-8") as f:  # "x" never overwrites
            f.write(starter.read_text(encoding="utf-8"))
    except FileExistsError:
        raise DesignError(f"{args.file} already exists, so I left it alone. Pick another name.") from None
    print(f"Wrote {args.file}. Next: schematool build {args.file}")
    return 0


def _scan(args) -> int:
    results = scan()
    failed = False
    req_lines = []
    for req in args.require:
        ok, line = check_requirement(req, results)
        failed |= not ok
        req_lines.append(("OK   " if ok else "FAIL ") + line)
    if args.json:
        print(json.dumps({"tools": [r.as_dict() for r in results if r.found or args.all],
                          "requirements": req_lines, "ok": not failed}, indent=2))
    else:
        print(format_table(results, show_missing=args.all))
        if req_lines:
            print()
            print("\n".join(req_lines))
    return 1 if failed else 0


def _build(args) -> int:
    board = load_board(args.description)
    if args.package:
        from .package import write_package
        folder = args.output or args.description.with_suffix("")
        result, zip_path = write_package(board, folder)
        out = result.path
        print(result.summary())
        print(f"Packaged as {folder}/ and {zip_path} for import into other tools.")
    else:
        out = args.output or args.description.with_suffix(".kicad_sch")
        result = board.write(out)
        print(result.summary())
    failed = args.strict and bool(result.warnings)
    if args.check:
        if not kicad_cli():
            print("No KiCad 7+ command-line tool (kicad-cli) found, so I skipped the check. "
                  "Run 'schematool scan' to see what's installed.")
        else:
            problems, how = run_checks(board.build(), out)
            print(how)
            for p in problems:
                print("Problem: " + p)
            failed = failed or bool(problems)
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
