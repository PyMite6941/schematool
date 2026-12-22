"""Shared test helpers."""
import pytest

from schematool.symbols import SymbolLibrary, make_module_symbol

# Stand-ins for KiCad's symbols with the same pin names and types, so the
# rules can be tested on a computer without KiCad.
FAKES = {
    "Device:R": (["~"], ["~"], {}),
    "Device:C": (["~"], ["~"], {}),
    "Device:LED": (["K"], ["A"], {}),
    "Sensor:BME280": (["VDDIO", "VDD", "GND"], ["SDI", "SCK", "CSB", "SDO"],
                      {"VDDIO": "power_in", "VDD": "power_in", "GND": "power_in"}),
    "Regulator_Linear:AMS1117-3.3": (["VI", "GND"], ["VO"],
                                     {"VI": "power_in", "GND": "power_in", "VO": "power_out"}),
    "Test:CHIP": (["VCC", "GND"], ["OUT"], {"VCC": "power_in", "GND": "power_in"}),
}


class FakeLibrary(SymbolLibrary):
    def load(self, lib_id):
        left, right, types = FAKES[lib_id]
        return make_module_symbol(lib_id, left, right, types)


@pytest.fixture
def fake_library():
    return FakeLibrary()
