"""Find the schematic tools on this computer and check their versions.

``schematool scan`` uses this module. For every tool it knows, it looks in
the usual install places, asks the tool for its version where it can, and
says how schematool works with it:

- ``native``: opens schematool's ``.kicad_sch`` files directly.
- ``import``: has a KiCad importer, so it can open a schematool project
  after an import step (``schematool build --package`` makes the zip).
- ``planned``: found, but schematool can't hand it a design yet.
- ``too-old``: found, but this version can't open schematool's files.

To support a new tool, add a ``ToolSpec`` to ``TOOLS`` below.
"""

from __future__ import annotations

import glob
import os
import platform
import re
import shutil
import subprocess
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Callable

# schematool writes KiCad 7 format files (version 20230121)
KICAD_MIN_OPEN = (7, 0)
KICAD_MIN_ERC = (8, 0)


@dataclass
class ToolInfo:
    key: str
    name: str
    found: bool
    version: str | None = None
    path: str | None = None
    support: str = "missing"  # native, import, planned, too-old, missing
    how: str = ""
    checks: list[str] = field(default_factory=list)  # what schematool can verify with it

    def as_dict(self) -> dict:
        return asdict(self)


@dataclass
class ToolSpec:
    key: str
    name: str
    commands: list[str]  # executables to look for on PATH
    version_args: list[list[str]]  # tried in order until one prints a version
    paths: dict[str, list[str]]  # extra install locations per OS (globs allowed)
    support: Callable[[tuple[int, ...] | None], tuple[str, str, list[str]]]
    version_from_path: str | None = None  # regex to pull a version out of an install path


def parse_version(text: str | None) -> tuple[int, ...] | None:
    if not text:
        return None
    m = re.search(r"(\d+)\.(\d+)(?:\.(\d+))?", text)
    if not m:
        return None
    return tuple(int(x) for x in m.groups() if x is not None)


def vstr(v: tuple[int, ...] | None) -> str | None:
    return ".".join(map(str, v)) if v else None


# ---------------------------------------------------------------- support rules


def _kicad_support(v):
    if v is None:
        return ("native", "Opens schematool files directly. Version unknown, so run "
                "'kicad-cli version' to be sure it's 7 or newer.", ["netlist"])
    if v < KICAD_MIN_OPEN:
        return ("too-old", f"KiCad {vstr(v)} can't open schematool files, which use the KiCad 7 "
                "format. Install KiCad 7 or newer.", [])
    checks = ["netlist"] + (["erc"] if v >= KICAD_MIN_ERC else [])
    how = "Opens schematool files directly; --check reads them back."
    if v < KICAD_MIN_ERC:
        how += " Electrical rules check (ERC) from the command line needs KiCad 8 or newer."
    return ("native", how, checks)


def _import_support(steps: str):
    def rule(v):
        return ("import", steps + " Build with --package to get the zip. Not tested by schematool yet.", [])
    return rule


def _planned(why: str):
    def rule(v):
        return ("planned", why, [])
    return rule


def _ngspice_support(v):
    return ("planned", "Simulation. A SPICE netlist export is planned so circuits can be "
            "tested before ordering boards.", [])


TOOLS: list[ToolSpec] = [
    ToolSpec(
        key="kicad", name="KiCad",
        commands=["kicad-cli"], version_args=[["version"], ["--version"]],
        paths={
            "Darwin": ["/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli",
                       "/Applications/KiCad*/KiCad.app/Contents/MacOS/kicad-cli"],
            "Windows": [r"C:\Program Files\KiCad\*\bin\kicad-cli.exe",
                        # "install just for me", which winget can pick too
                        os.path.expandvars(r"%LOCALAPPDATA%\Programs\KiCad\*\bin\kicad-cli.exe")],
            "Linux": ["/usr/bin/kicad-cli", "/usr/local/bin/kicad-cli",
                      "/var/lib/flatpak/exports/bin/org.kicad.KiCad"],
        },
        support=_kicad_support,
        version_from_path=r"KiCad[\\/](\d+\.\d+)",
    ),
    ToolSpec(
        key="easyeda-pro", name="EasyEDA Pro",
        commands=["easyeda-pro", "lceda-pro"], version_args=[],
        paths={
            "Darwin": ["/Applications/EasyEDA-Pro.app", "/Applications/EasyEDA Pro.app",
                       "/Applications/LCEDA-Pro.app"],
            "Windows": [r"C:\Program Files\easyeda-pro\easyeda-pro.exe",
                        r"C:\Program Files\lceda-pro\lceda-pro.exe",
                        os.path.expandvars(r"%LOCALAPPDATA%\Programs\easyeda-pro\easyeda-pro.exe")],
            "Linux": ["/opt/easyeda-pro/easyeda-pro", "/opt/lceda-pro/lceda-pro"],
        },
        support=_import_support("Import with File > Import > KiCad (EasyEDA Pro reads KiCad "
                                "projects older than KiCad 10). The web version works too."),
    ),
    ToolSpec(
        key="fusion", name="Autodesk Fusion (Electronics)",
        commands=[], version_args=[],
        paths={
            "Darwin": ["/Applications/Autodesk Fusion.app", "/Applications/Autodesk Fusion 360.app",
                       os.path.expanduser("~/Applications/Autodesk Fusion.app")],
            "Windows": [os.path.expandvars(r"%LOCALAPPDATA%\Autodesk\webdeploy\production\*\Fusion360.exe")],
        },
        support=_import_support("Import with Data Panel > Upload > KiCad Design Files."),
    ),
    ToolSpec(
        key="altium", name="Altium Designer",
        commands=[], version_args=[],
        paths={"Windows": [r"C:\Program Files\Altium\AD*\X2.EXE"]},
        support=_import_support("Import with the KiCad Importer extension (File > Import Wizard)."),
        version_from_path=r"AD(\d+)",
    ),
    ToolSpec(
        key="librepcb", name="LibrePCB",
        commands=["librepcb-cli"], version_args=[["--version"]],
        paths={
            "Darwin": ["/Applications/LibrePCB.app/Contents/MacOS/librepcb-cli"],
            "Windows": [r"C:\Program Files\LibrePCB\bin\librepcb-cli.exe"],
        },
        support=_planned("No way to hand LibrePCB a schematool design yet."),
    ),
    ToolSpec(
        key="lepton", name="Lepton EDA / gEDA",
        commands=["lepton-cli", "gschem"], version_args=[["--version"]],
        paths={},
        support=_planned("No way to hand Lepton EDA a schematool design yet."),
    ),
    ToolSpec(
        key="ngspice", name="ngspice",
        commands=["ngspice"], version_args=[["--version"], ["-v"]],
        paths={"Windows": [r"C:\Program Files\Spice64\bin\ngspice.exe"]},
        support=_ngspice_support,
    ),
]


# ---------------------------------------------------------------- detection

Runner = Callable[[list[str]], str]


def _default_run(args: list[str]) -> str:
    try:
        r = subprocess.run(args, capture_output=True, encoding="utf-8", errors="replace", timeout=20)
        return (r.stdout or "") + (r.stderr or "")
    except (OSError, subprocess.TimeoutExpired):
        return ""


def _candidates(spec: ToolSpec, system: str, which: Callable[[str], str | None]) -> list[str]:
    found: list[str] = []
    for cmd in spec.commands:
        p = which(cmd)
        if p:
            found.append(p)
    for pattern in spec.paths.get(system, []):
        if not pattern or "%" in pattern:
            continue  # unexpanded Windows variable
        for p in sorted(glob.glob(pattern), reverse=True):
            found.append(p)
    seen, out = set(), []
    for p in found:
        key = os.path.realpath(p)
        if key not in seen:
            seen.add(key)
            out.append(p)
    return out


def _version_of(spec: ToolSpec, path: str, run: Runner) -> tuple[int, ...] | None:
    if spec.version_from_path:
        m = re.search(spec.version_from_path, path)
        if m:
            v = parse_version(m.group(1) + ("" if "." in m.group(1) else ".0"))
            if v:
                return v
    if path.endswith(".app") or (path.lower().endswith(".exe") and not spec.version_args):
        return None
    for args in spec.version_args:
        v = parse_version(run([path, *args]))
        if v:
            return v
    return None


def scan(system: str | None = None, which: Callable[[str], str | None] = shutil.which,
         run: Runner = _default_run, tools: list[ToolSpec] | None = None) -> list[ToolInfo]:
    """Look for every known tool. Returns one ToolInfo per install found (or one 'missing')."""
    system = system or platform.system()
    results: list[ToolInfo] = []
    for spec in tools or TOOLS:
        paths = _candidates(spec, system, which)
        if not paths:
            results.append(ToolInfo(spec.key, spec.name, False, how=_missing_hint(spec)))
            continue
        for p in paths:
            v = _version_of(spec, p, run)
            support, how, checks = spec.support(v)
            results.append(ToolInfo(spec.key, spec.name, True, vstr(v), p, support, how, checks))
    return results


def _missing_hint(spec: ToolSpec) -> str:
    support, how, _ = spec.support(None)
    return f"Not found. If installed: {support} support. {how}"


def best_kicad_cli(results: list[ToolInfo] | None = None) -> ToolInfo | None:
    """The newest KiCad install that can open schematool files, if any."""
    results = results if results is not None else scan(tools=[t for t in TOOLS if t.key == "kicad"])
    usable = [r for r in results if r.key == "kicad" and r.found and r.support == "native"
              and r.path and "flatpak" not in r.path]
    if not usable:
        return None
    return max(usable, key=lambda r: parse_version(r.version) or (0,))


# ---------------------------------------------------------------- requirements

_REQ = re.compile(r"^\s*([a-z0-9-]+)\s*(>=|==|>|<=|<)?\s*([\d.]+)?\s*$")


def check_requirement(req: str, results: list[ToolInfo]) -> tuple[bool, str]:
    """Check a requirement like 'kicad>=8' against scan results."""
    m = _REQ.match(req.lower())
    if not m:
        return False, f"'{req}' isn't a requirement I understand. Use a form like kicad>=8."
    key, op, ver = m.groups()
    known = {t.key for t in TOOLS}
    if key not in known:
        return False, f"I don't know a tool called '{key}'. Known: {', '.join(sorted(known))}."
    installs = [r for r in results if r.key == key and r.found]
    if not installs:
        return False, f"{key}: not found."
    if not op:
        return True, f"{key}: found ({', '.join(r.version or 'version unknown' for r in installs)})."
    want = parse_version(ver if "." in ver else ver + ".0")
    for r in installs:
        have = parse_version(r.version)
        if have is None:
            continue
        ok = {">=": have >= want, ">": have > want, "==": have[:len(want)] == want,
              "<=": have <= want, "<": have < want}[op]
        if ok:
            return True, f"{key}: {r.version} meets {op}{ver} ({r.path})."
    vs = ", ".join(r.version or "version unknown" for r in installs)
    return False, f"{key}: found {vs}, but {op}{ver} is required."


# ---------------------------------------------------------------- printing

SUPPORT_LABEL = {"native": "opens files", "import": "via import", "planned": "not yet",
                 "too-old": "too old", "missing": "-"}


def format_table(results: list[ToolInfo], show_missing: bool = True) -> str:
    rows = [r for r in results if r.found or show_missing]
    headers = ("Tool", "Version", "Works with schematool", "Where")
    table = [headers] + [(r.name, r.version or ("?" if r.found else "-"),
                          SUPPORT_LABEL.get(r.support, r.support) if r.found else "not found",
                          _short(r.path) if r.path else "") for r in rows]
    widths = [max(len(str(row[i])) for row in table) for i in range(4)]
    lines = ["  ".join(str(c).ljust(widths[i]) for i, c in enumerate(row)).rstrip() for row in table]
    lines.insert(1, "  ".join("-" * w for w in widths))
    notes = [f"- {r.name} {r.version or ''}: {r.how}".replace("  ", " ") for r in rows if r.found]
    if notes:
        lines += ["", *notes]
    best = best_kicad_cli(results)
    lines.append("")
    if best:
        lines.append(f"--check will use KiCad {best.version or '(version unknown)'} at {best.path}.")
    else:
        lines.append("No KiCad 7+ command-line tool found, so --check can't run. Install KiCad 7 or newer.")
    return "\n".join(lines)


def _short(path: str) -> str:
    home = str(Path.home())
    return "~" + path[len(home):] if path.startswith(home) else path
