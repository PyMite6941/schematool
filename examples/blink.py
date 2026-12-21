"""The blink example again, written with the Python API instead of YAML."""

from schematool import Board

b = Board("blink-python")
pico = b.add("pico", name="mcu")
r1 = b.add("resistor", value="330")
led = b.add("led", value="green")
btn = b.add("button")

b.net("LED_DRIVE", pico.GP15, r1.a)
b.net("LED_A", r1.b, led.anode)
b.net("BUTTON", pico.GP14, btn.a)
b.net("GND", led.cathode, btn.b, pico.gnd)

print(b.write("out/blink-python.kicad_sch").summary())
