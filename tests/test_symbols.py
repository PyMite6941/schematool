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
