"""What a new user meets: starting out, and making mistakes."""
import pytest

from schematool.cli import main
from schematool.parts import PartsDB
from schematool.symbols import BUNDLED_DIR, SymbolLibrary


def test_init_then_build(tmp_path, capsys):
    f = tmp_path / "my circuit.yaml"
    assert main(["init", str(f)]) == 0
    assert main(["build", str(f), "--strict"]) == 0
    assert f.with_suffix(".kicad_sch").exists()


def test_init_never_overwrites(tmp_path, capsys):
    f = tmp_path / "c.yaml"
    f.write_text("mine")
    assert main(["init", str(f)]) == 2
    assert f.read_text() == "mine"
    assert "already exists" in capsys.readouterr().err


@pytest.mark.parametrize("text,says", [
    (None, "No such file or directory: "),
    ("parts: [a\n", "isn't valid YAML near line 2"),
    ("", "needs a 'parts' section"),
    ("parts: {a: led}\nconnect: [{form: a.b}]\n", "needs both 'from' and 'to'"),
])
def test_mistakes_get_a_clear_message(tmp_path, capsys, text, says):
    f = tmp_path / "x.yaml"
    if text is not None:
        f.write_text(text)
    assert main(["build", str(f)]) == 2
    assert says in capsys.readouterr().err


def test_names_in_any_language(tmp_path):
    f = tmp_path / "温度計.yaml"
    f.write_text("name: 温度計\nparts: {センサ: bme280}\n", encoding="utf-8")
    assert main(["build", str(f)]) == 0


def test_every_builtin_part_draws_without_kicad():
    library = SymbolLibrary([BUNDLED_DIR])
    for part in PartsDB().parts.values():
        if part.symbol:
            assert library.load(part.symbol).pins
    assert library.load("power:PWR_FLAG").pins


def test_missing_symbol_says_to_install_kicad():
    with pytest.raises(KeyError, match="Install KiCad"):
        SymbolLibrary([BUNDLED_DIR]).load("Device:Crystal")
