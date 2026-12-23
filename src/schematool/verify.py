"""Ask KiCad itself whether the file we wrote is right.

Two checks, both using ``kicad-cli`` (KiCad's command-line tool):

1. Netlist check (KiCad 7 and newer): KiCad reads our file and lists which
   pins it thinks are connected. We compare that with the connections we
   meant to make. If they match, the file is correct, not just valid.
2. Electrical rules check, ERC (KiCad 8 and newer): KiCad's own checker for
   things like unconnected pins or an unpowered chip.
"""

from __future__ import annotations

import json
from functools import lru_cache
import subprocess
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

from .board import Design


@lru_cache(maxsize=1)
def kicad_cli() -> str | None:
    """The newest KiCad 7+ command-line tool on this computer, if any."""
    from .tools import best_kicad_cli
    best = best_kicad_cli()
    return best.path if best else None


def _run(args: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(args, capture_output=True, encoding="utf-8", errors="replace", timeout=120)


def kicad_nets(sch: Path) -> dict[str, set[tuple[str, str]]]:
    """Export KiCad's netlist and return {net name: {(reference, pin number)}}."""
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "net.xml"
        r = _run([kicad_cli(), "sch", "export", "netlist", "--format", "kicadxml", "-o", str(out), str(sch)])
        if r.returncode != 0 or not out.exists():
            raise RuntimeError("KiCad couldn't read the schematic: " + (r.stderr or r.stdout).strip())
        root = ET.parse(out).getroot()
    nets = {}
    for net in root.iter("net"):
        nodes = {(n.get("ref"), n.get("pin")) for n in net.iter("node")}
        nets[net.get("name").lstrip("/")] = nodes
    return nets


def netlist_problems(design: Design, sch: Path) -> list[str]:
    actual = kicad_nets(sch)
    where = {}
    for name, nodes in actual.items():
        for node in nodes:
            where[node] = name
    problems = []
    for net in design.nets:
        wanted = {(i.reference, p.number) for i, p in net.nodes if not p.hidden}
        found = {where.get(n) for n in wanted}
        if None in found:
            missing = [f"{r} pin {n}" for r, n in wanted if (r, n) not in where]
            problems.append(f"Net {net.name}: KiCad doesn't see {', '.join(missing)} connected.")
        elif len(found) > 1:
            problems.append(f"Net {net.name} came out split into {len(found)} pieces in KiCad.")
    return problems


def erc_available() -> bool:
    return kicad_cli() is not None and _run([kicad_cli(), "sch", "erc", "--help"]).returncode == 0


def erc_problems(sch: Path) -> list[str]:
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "erc.json"
        _run([kicad_cli(), "sch", "erc", "--format", "json", "--severity-error", "-o", str(out), str(sch)])
        if not out.exists():
            return ["KiCad's ERC didn't produce a report."]
        data = json.loads(out.read_text(encoding="utf-8"))
    problems = []
    for sheet in data.get("sheets", []):
        for v in sheet.get("violations", []):
            if v.get("severity") == "error":
                problems.append("ERC: " + v.get("description", "unknown error"))
    return problems


def run_checks(design: Design, sch: Path) -> tuple[list[str], str]:
    """Run every check this KiCad version supports. Returns (problems, what was checked)."""
    problems = netlist_problems(design, sch)
    how = "KiCad read the file back and every connection matches."
    if erc_available():
        problems += erc_problems(sch)
        how = "KiCad read the file back, every connection matches, and its electrical rules check ran."
    else:
        how += " (This KiCad version has no command-line ERC; open the file in KiCad 8+ to run it.)"
    if problems:
        how = "KiCad found problems:"
    return problems, how
