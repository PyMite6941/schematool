from pathlib import Path

import pytest

from schematool import Board, DesignError, load_board
from schematool.sexpr import dumps, parse
from schematool.symbols import default_symbol_dirs
from schematool.verify import kicad_cli, netlist_problems

EXAMPLES = Path(__file__).parent.parent / "examples"
needs_kicad = pytest.mark.skipif(kicad_cli() is None, reason="kicad-cli not installed")
needs_symbols = pytest.mark.skipif(
    not any((d / "Device.kicad_sym").exists() for d in default_symbol_dirs()),
    reason="KiCad's symbol libraries not found; install KiCad or set SCHEMATOOL_SYMBOL_DIR")


def test_sexpr_round_trip():
    text = '(a "b c" (d 1 2) (e "x\\"y"))'
    assert parse(dumps(parse(text))) == parse(text)


@needs_symbols
@pytest.mark.parametrize("name", ["blink", "weather-node", "usb-power"])
def test_examples_build(tmp_path, name):
    board = load_board(EXAMPLES / f"{name}.yaml")
    out = tmp_path / f"{name}.kicad_sch"
    board.write(out)
    assert out.read_text().startswith("(kicad_sch")


@needs_kicad
@pytest.mark.parametrize("name", ["blink", "weather-node", "usb-power"])
def test_kicad_sees_every_connection(tmp_path, name):
    board = load_board(EXAMPLES / f"{name}.yaml")
    out = tmp_path / f"{name}.kicad_sch"
    board.write(out)
    assert netlist_problems(board.build(), out) == []


@needs_symbols
def test_bus_connect_names_nets():
    b = Board("t")
    mcu = b.add("pico")
    s = b.add("bme280")
    b.connect(mcu.i2c, s.i2c)
    names = {n.name for n in b.build().nets}
    assert {"I2C_SDA", "I2C_SCL"} <= names


@needs_symbols
def test_bme280_extras_and_ties():
    b = Board("t")
    b.add("bme280")
    d = b.build()
    assert sum(1 for i in d.instances if i.part.name == "capacitor") == 2
    # CSB is tied to VDD, so they share a net
    s = d.instances[0]
    csb = d.net_of(s, s.symbol.pins_named("CSB")[0])
    vdd = d.net_of(s, s.symbol.pins_named("VDD")[0])
    assert csb is vdd


@needs_symbols
def test_power_flag_added_when_nothing_drives_ground():
    b = Board("t")
    s = b.add("bme280")
    b.net("GND", s.gnd)
    assert "GND" in b.build().power_flags


@needs_symbols
def test_friendly_errors():
    b = Board("t")
    r = b.add("resistor")
    with pytest.raises(DesignError, match="isn't a pin"):
        b.net("X", r.nope)
    with pytest.raises(KeyError, match="don't know a part"):
        b.add("flux-capacitor")
    mcu = b.add("pico")
    with pytest.raises(DesignError, match="bus"):
        b.connect(mcu.i2c, r.a)


@needs_symbols
def test_same_name_twice_joins_nets():
    b = Board("t")
    r1, r2 = b.add("resistor"), b.add("resistor")
    b.net("GND", r1.a)
    b.net("GND", r2.a)
    gnd = [n for n in b.build().nets if n.name == "GND"][0]
    assert len(gnd.nodes) == 2


@needs_symbols
def test_two_names_on_one_net_is_an_error():
    b = Board("t")
    r = b.add("resistor")
    b.net("A", r.a)
    with pytest.raises(DesignError):
        b.net("B", r.a)


@needs_symbols
def test_package_writes_project_and_zip(tmp_path):
    import zipfile
    from schematool.package import write_package
    board = load_board(EXAMPLES / "usb-power.yaml")
    _, zip_path = write_package(board, tmp_path / "usb-power")
    names = zipfile.ZipFile(zip_path).namelist()
    assert names == ["usb-power/usb-power.kicad_pro", "usb-power/usb-power.kicad_sch"]
