import pytest

from schematool import DesignError, PartsDB
from schematool.rules import volts_from_name
from schematool.yamlspec import board_from_dict

CHIP = """
name: chip
symbol: Test:CHIP
ref: U
"""


@pytest.fixture
def make(fake_library):
    def _make(parts, nets=None, connect=None, db=None, **more):
        return board_from_dict({"parts": parts, "nets": nets or {}, "connect": connect or [], **more},
                               db, fake_library)
    return _make


def count(board, part):
    return sum(1 for i in board.instances if i.part.name == part)


def warned(board, text):
    return [w for w in board.build().warnings if text in w]


BUS = dict(parts={"mcu": "pico", "s": "bme280"},
           nets={"3V3": ["mcu.3v3", "s.vdd"], "GND": ["mcu.gnd", "s.gnd"]},
           connect=["mcu.i2c -> s.i2c"])


@pytest.mark.parametrize("name,volts", [("5V", 5), ("3V3", 3.3), ("+3.3V", 3.3), ("1V8", 1.8),
                                        ("VBUS", 5), ("GND", None), ("LED_A", None), ("3V3_EN", None)])
def test_volts_from_name(name, volts):
    assert volts_from_name(name) == volts


# -- helpers

def test_pullups_added_once_and_to_the_supply(make):
    b = make(**BUS)
    d = b.build()
    assert count(b, "resistor") == 2
    rail = next(n for n in d.nets if n.name == "3V3")
    assert sum(i.part.name == "resistor" for i, _ in rail.nodes) == 2
    b.build()
    assert count(b, "resistor") == 2
    assert d.warnings == []


def test_existing_pullups_are_kept(make):
    parts = {**BUS["parts"], "ra": "resistor", "rb": "resistor"}
    nets = {**BUS["nets"], "3V3": ["mcu.3v3", "s.vdd", "ra.a", "rb.a"]}
    b = make(parts, nets, BUS["connect"] + ["ra.b -> s.i2c.sda", "rb.b -> s.i2c.scl"])
    b.build()
    assert count(b, "resistor") == 2


def test_helpers_can_be_turned_off(make):
    b = make(**BUS, helpers=False)
    assert len(warned(b, "no pull-up")) == 2
    assert count(b, "resistor") == 0


def test_gpio_that_could_be_i2c_is_left_alone(make):
    # GP4 is the Pico's SDA, but here it just drives an LED
    b = make({"mcu": "pico", "r": "resistor", "d": "led"},
             {"GND": ["mcu.gnd", "d.cathode"]}, ["mcu.GP4 -> r.a", "r.b -> d.anode"])
    b.build()
    assert count(b, "resistor") == 1


def test_pullups_use_the_lowest_supply(make):
    b = make({"mcu": "pico", "s": "bme280", "o": "oled-ssd1306-i2c"},
             {"5V": ["mcu.5v", "o.vcc"], "3V3": ["mcu.3v3", "s.vdd"],
              "GND": ["mcu.gnd", "s.gnd", "o.gnd"]}, ["mcu.i2c -> o.i2c -> s.i2c"])
    five = next(n for n in b.build().nets if n.name == "5V")
    assert not any(i.part.name == "resistor" for i, _ in five.nodes)


def chip_db(tmp_path):
    (tmp_path / "chip.yaml").write_text(CHIP)
    return PartsDB([tmp_path])


@pytest.mark.parametrize("own_caps,total", [(0, 2), (1, 2), (2, 2)])
def test_every_bare_chip_gets_one_capacitor(make, tmp_path, own_caps, total):
    parts = {"mcu": "pico", "a": "chip", "b": "chip"} | {f"c{i}": "capacitor" for i in range(own_caps)}
    caps = range(own_caps)
    b = make(parts, {"3V3": ["mcu.3v3", "a.VCC", "b.VCC"] + [f"c{i}.a" for i in caps],
                     "GND": ["mcu.gnd", "a.GND", "b.GND"] + [f"c{i}.b" for i in caps]},
             db=chip_db(tmp_path))
    b.build()
    b.build()
    assert count(b, "capacitor") == total


def test_parts_with_their_own_capacitors_get_no_more(make):
    b = make(**BUS)
    b.build()
    assert count(b, "capacitor") == 2


# -- checks

def test_3v3_part_on_5v(make):
    b = make({"mcu": "pico", "s": "bme280"},
             {"SUPPLY": ["mcu.5v", "s.vdd"], "GND": ["mcu.gnd", "s.gnd"]})
    (w,) = warned(b, "at most")
    assert "5 V" in w and "3.6 V" in w and "ldo-3v3" in w


def test_regulator_fed_too_low(make):
    b = make({"mcu": "pico", "reg": "ldo-3v3"},
             {"IN": ["mcu.3v3", "reg.vin"], "GND": ["mcu.gnd", "reg.gnd"]})
    assert warned(b, "needs at least 4.6 V")


def test_two_voltages_on_one_net(make):
    b = make({"mcu": "pico", "r": "resistor"}, {"3V3": ["mcu.5v", "r.a"]})
    assert warned(b, "3.3 V according to its name, but 5 V according to mcu.vbus")


def test_part_with_no_power(make):
    assert warned(make({"s": "bme280"}), "has no power")
    assert not warned(make({"mcu": "pico"}), "has no power")  # USB can power it


def test_same_i2c_address(make):
    parts = {"mcu": "pico", "a": "oled-ssd1306-i2c", "b": "oled-ssd1306-i2c"}
    nets = {"3V3": ["mcu.3v3", "a.vcc", "b.vcc"], "GND": ["mcu.gnd", "a.gnd", "b.gnd"]}
    bus = ["mcu.i2c -> a.i2c -> b.i2c"]
    (w,) = warned(make(parts, nets, bus), "same address")
    assert "0x3C" in w and "address: 0x3D" in w
    parts["b"] = {"part": "oled-ssd1306-i2c", "address": 0x3D}
    assert not warned(make(parts, nets, bus), "same address")


def test_impossible_address_is_an_error(make):
    with pytest.raises(DesignError, match="0x76"):
        make({"s": {"part": "bme280", "address": 0x77}})


def test_too_much_current(make):
    names = [f"o{i}" for i in range(11)]  # 11 x 30 mA on the Pico's 300 mA pin
    b = make({"mcu": "pico"} | {n: "oled-ssd1306-i2c" for n in names},
             {"3V3": ["mcu.3v3"] + [f"{n}.vcc" for n in names]})
    (w,) = warned(b, "may need")
    assert "330 mA" in w and "300 mA" in w


def test_led_without_resistor(make):
    b = make({"mcu": "pico", "d": "led"}, {"GND": ["mcu.gnd", "d.cathode"]}, ["mcu.GP15 -> d.anode"])
    assert warned(b, "no resistor")


def test_strict_exit_code(tmp_path, monkeypatch, fake_library):
    from schematool import cli
    monkeypatch.setattr(cli, "load_board", lambda p: board_from_dict(
        {"parts": {"mcu": "pico", "d": "oled-ssd1306-i2c"}}, library=fake_library))
    args = ["build", str(tmp_path / "x.yaml")]
    assert cli.main(args) == 0
    assert cli.main(args + ["--strict"]) == 1
