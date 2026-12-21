from dataclasses import replace

from schematool.tools import (TOOLS, ToolInfo, best_kicad_cli, check_requirement,
                              format_table, parse_version, scan)


def _specs(*keys):
    # same tools, but with no install folders, so tests never depend on this computer
    return [replace(t, paths={}) for t in TOOLS if t.key in keys]


def fake(versions):
    """which() and run() that pretend the given commands are installed."""
    def which(cmd):
        return f"/fake/{cmd}" if cmd in versions else None

    def run(args):
        return versions.get(args[0].rsplit("/", 1)[-1], "")
    return which, run


def test_parse_version():
    assert parse_version("7.0.11+dfsg-1build4") == (7, 0, 11)
    assert parse_version("ngspice-42") is None
    assert parse_version("Version 9.0") == (9, 0)


def test_kicad_8_is_native_with_erc():
    which, run = fake({"kicad-cli": "8.0.5"})
    [r] = scan("Linux", which, run, _specs("kicad"))
    assert r.found and r.support == "native" and "erc" in r.checks


def test_kicad_7_is_native_without_erc():
    which, run = fake({"kicad-cli": "7.0.11"})
    [r] = scan("Linux", which, run, _specs("kicad"))
    assert r.support == "native" and r.checks == ["netlist"]


def test_kicad_6_is_too_old():
    which, run = fake({"kicad-cli": "6.0.11"})
    [r] = scan("Linux", which, run, _specs("kicad"))
    assert r.support == "too-old"


def test_missing_tools_are_reported():
    which, run = fake({})
    results = scan("Linux", which, run, _specs("kicad", "librepcb"))
    assert [r.found for r in results] == [False, False]


def test_requirements():
    results = [ToolInfo("kicad", "KiCad", True, "8.0.5", "/a", "native")]
    assert check_requirement("kicad>=8", results)[0]
    assert check_requirement("kicad", results)[0]
    assert not check_requirement("kicad>=9", results)[0]
    assert not check_requirement("librepcb", results)[0]
    assert not check_requirement("photoshop>=1", results)[0]
    assert not check_requirement("kicad >= banana", results)[0]


def test_best_kicad_picks_newest_usable():
    results = [ToolInfo("kicad", "KiCad", True, "7.0.11", "/old", "native"),
               ToolInfo("kicad", "KiCad", True, "9.0.1", "/new", "native"),
               ToolInfo("kicad", "KiCad", True, "6.0.0", "/older", "too-old")]
    assert best_kicad_cli(results).path == "/new"


def test_table_mentions_check_tool():
    results = [ToolInfo("kicad", "KiCad", True, "9.0.1", "/new", "native", "ok", ["netlist", "erc"])]
    assert "--check will use KiCad 9.0.1" in format_table(results)
