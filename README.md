# schematool

Describe a circuit, get a KiCad schematic.

You write down which parts you have and how they connect. schematool draws
the schematic as a real `.kicad_sch` file that opens in KiCad, adds the small
parts people forget (decoupling capacitors, USB-C resistors, regulator
capacitors), and then asks KiCad to read the file back to prove every
connection is right.

```text
examples/weather-node.yaml  ->  schematool build  ->  weather-node.kicad_sch
```

## Quick start

```bash
pip install -e .
schematool build examples/blink.yaml --check
```

That writes `examples/blink.kicad_sch`. Open it in KiCad, or run the
command with `--check` and KiCad's command-line tool reads it back for you.

Other commands:

```bash
schematool scan           # which schematic tools are installed, and their versions
schematool parts          # every part schematool knows
schematool show bme280    # a part's friendly pin names and buses
```

## Which schematic tools work

`schematool scan` looks for these tools in their usual install folders, asks
each one for its version where it can, and says how it works with schematool:

| Tool | How it works with schematool |
| --- | --- |
| KiCad 7, 8, 9 | Opens the files directly. `--check` uses it; KiCad 8+ also runs ERC |
| KiCad 6 or older | Too old: can't open KiCad 7 format files |
| EasyEDA Pro | Imports the KiCad project zip from `--package` (File > Import > KiCad) |
| Autodesk Fusion | Imports the KiCad project (Data Panel > Upload > KiCad Design Files) |
| Altium Designer | Imports the KiCad project with the KiCad Importer extension |
| LibrePCB, Lepton EDA | Found by the scan, but no way to hand them a design yet |
| ngspice | Found by the scan; a SPICE export for simulation is planned |

The three importers come from each tool's own documentation and haven't been
tested with schematool files yet.

```bash
schematool scan                      # installed tools only
schematool scan --all                # include tools that weren't found
schematool scan --json               # for scripts
schematool scan --require kicad>=8   # exit code 1 if not met, handy in CI
```

`--require` takes `>=`, `>`, `==`, `<=` and `<`, and can be given more than
once. `--check` always uses the newest KiCad 7+ the scan finds.

To make a project another tool can import:

```bash
schematool build examples/weather-node.yaml --package
# writes examples/weather-node/ (.kicad_pro + .kicad_sch) and examples/weather-node.zip
```

To teach the scan a new tool, add a `ToolSpec` to `TOOLS` in
`src/schematool/tools.py`.

## Describing a circuit in YAML

```yaml
name: weather-node
parts:
  mcu: esp32-c3-supermini        # your name: which part it is
  sensor: bme280
  r1: {part: resistor, value: 330}
  led1: {part: led, value: blue}
nets:                            # named connections
  3V3: [mcu.3v3, sensor.vdd]
  GND: [mcu.gnd, sensor.gnd, led1.cathode]
  LED_DRIVE: [mcu.GPIO3, r1.a]
  LED_A: [r1.b, led1.anode]
connect:                         # quick connections
  - mcu.i2c -> sensor.i2c        # a bus: SDA to SDA, SCL to SCL
```

After the dot you can use:

- a **friendly name** from the part file, like `gnd`, `3v3`, `anode`
- a **bus**, like `i2c`, which connects wire by wire to another bus
- one wire of a bus, like `mcu.i2c.sda`
- the **pin name** printed on the symbol, like `GP15` or `VDDIO`
- the **pin number**, like `r1.1`

Using the same net name twice joins those pins into one net. Pins you
don't mention get a "not connected" mark, so KiCad knows you meant it.

## Describing a circuit in Python

The same thing as code, for loops and reusable blocks:

```python
from schematool import Board

b = Board("blink")
pico = b.add("pico", name="mcu")
r1 = b.add("resistor", value="330")
led = b.add("led", value="green")
b.net("LED_DRIVE", pico.GP15, r1.a)
b.net("LED_A", r1.b, led.anode)
b.net("GND", led.cathode, pico.gnd)
print(b.write("blink.kicad_sch").summary())
```

Use `pico["3V3(OUT)"]` for pin names that aren't valid Python names.

## The parts it knows

| Part | What it is | Comes with |
| --- | --- | --- |
| `resistor` | Resistor | |
| `capacitor` | Capacitor | |
| `led` | LED | |
| `button` | Push button | |
| `bme280` | Temperature, humidity and pressure sensor (I2C) | two 100n capacitors; wired for I2C address 0x76 |
| `ldo-3v3` | AMS1117-3.3 regulator, 5 V to 3.3 V | 10u input and 22u output capacitors |
| `usb-c-power` | USB-C socket, power only | two 5.1k CC resistors so chargers give 5 V |
| `pico` | Raspberry Pi Pico (all 40 pins, board order) | |
| `esp32-c3-supermini` | ESP32-C3 SuperMini dev board | |
| `oled-ssd1306-i2c` | 0.96 inch OLED module, 4 pins | |

Check the pin order of the SuperMini and the OLED module against your own
boards: cheap modules from different sellers don't always agree.

## Adding your own part

Make a YAML file, put it in a folder, and point your circuit at that folder
with `part_dirs: [my_parts]`. A part either uses a symbol from KiCad's own
library or lists its pins and lets schematool draw a box:

```yaml
name: my-sensor
description: Some I2C sensor breakout
ref: U
module:
  left: [VIN, GND, SCL, SDA]
  right: []
  pin_types: {GND: power_in, VIN: power_in, SCL: input}
aliases: {gnd: GND, 3v3: VIN}
groups:
  i2c: {sda: SDA, scl: SCL}
```

See `src/schematool/parts.py` for every field, including `ties` (pins that
always join one of the part's own nets) and `extras` (small parts that
always come with it).

## How it works

1. Read the description (YAML or Python) into a list of parts and nets.
2. Look up each part in the parts database.
3. Add each part's extras and ties.
4. Find unused pins and nets that need a `PWR_FLAG` (KiCad's way of saying
   "this net is powered from outside").
5. Lay the parts out in rows, picking A4, A3, A2 or A1 paper to fit.
6. Give every connected pin a short wire and a net label instead of drawing
   wires between parts. Labels with the same name are connected in KiCad.
7. Write the file, then (with `--check`) ask KiCad for its netlist and
   compare it with what we meant.

Symbols come from KiCad's own libraries, so the result looks like a
hand-drawn schematic. schematool looks for them in the usual install folders;
set `SCHEMATOOL_SYMBOL_DIR` if yours are somewhere else.

## Checking

`--check` needs KiCad's command-line tool, `kicad-cli`. schematool finds it on
your PATH or in KiCad's usual install folder (run `schematool scan` to see which one).

- **KiCad 7 and newer:** KiCad reads the file back and lists every
  connection; schematool confirms they match the description.
- **KiCad 8 and newer:** KiCad's electrical rules check (ERC) runs too.

Files are written in the KiCad 7 format, which KiCad 8 and 9 open and
upgrade on save.

## Tests

```bash
pip install -e ".[test]"
pytest
```

## What's next

- Helper rules that look at the whole circuit: I2C pull-ups when a bus has
  none, a regulator when 3.3 V parts sit on 5 V, decoupling for every chip.
- Checks in plain words: 3.3 V parts on 5 V, two I2C devices with the same
  address, too much current from one regulator.
- Plain-English input that turns a sentence into the YAML above, always shown
  back for approval before anything is drawn.
- Footprints and a first PCB, through to Gerber files for ordering boards.
- More tools: a SPICE netlist for ngspice, and testing the EasyEDA Pro,
  Fusion and Altium imports with real files.
