from pathlib import Path

import pytest

from schematool.sexpr import parse
from schematool.symbols import _is_hidden, _version_key


@pytest.mark.parametrize("text,hidden", [
    ("(pin passive line (at 0 0 0) hide)", True),        # KiCad 7
    ("(pin passive line (at 0 0 0) (hide yes))", True),  # KiCad 8 and newer
    ("(pin passive line (at 0 0 0) (hide no))", False),
    ("(pin passive line (at 0 0 0))", False),
])
def test_hidden_pins(text, hidden):
    assert _is_hidden(parse(text)) is hidden


def test_newest_kicad_folder_comes_first():
    folders = [Path("9.0"), Path("10.0"), Path("8.0")]
    assert [f.name for f in sorted(folders, key=_version_key, reverse=True)] == ["10.0", "9.0", "8.0"]


def test_finds_kicad_installed_for_one_user(tmp_path, monkeypatch):
    from schematool import symbols
    monkeypatch.setattr(symbols.platform, "system", lambda: "Windows")
    monkeypatch.setenv("ProgramFiles", str(tmp_path / "all"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "me"))
    (tmp_path / "all/KiCad/9.0").mkdir(parents=True)
    (tmp_path / "me/Programs/KiCad/10.0").mkdir(parents=True)
    dirs = [d for d in symbols.default_symbol_dirs() if tmp_path in d.parents]
    assert [d.parts[-4] for d in dirs] == ["10.0", "9.0"]
