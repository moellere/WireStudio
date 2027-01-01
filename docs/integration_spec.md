# Hardware integration spec

What a manufacturer supplies to get a board or component into the
wirestudio library, and how each piece of data is used. One YAML file
per product, plus a small submission manifest per batch. Files are
validated strictly on load — unknown keys are rejected — so the
schemas below are exact.

## How the data is consumed

Every downstream artifact is generated from these files plus a user's
`design.json`. Each field feeds one or more phases:

| Phase | Consumes |
|---|---|
| Catalog & search | `id`, `name`, `category`, `use_cases`, `aliases`, `image` |
| Pin solving (CSP) | `electrical.pins` (kind, driven, requires_pwm, requires_interrupt, requires_fast_gpio), board `gpio_capabilities`, `default_buses` |
| Electrical validation | `electrical.vcc_min/max`, `current_ma_*`, `pull_up`, `passives`, board `rails`, board `current_ma_*` |
| ESPHome YAML + compile | `esphome.required_components`, `esphome.yaml_template`, `params_schema`, board `platformio_board`, `framework`, `chip_variant` |
| Automations | `capability` (provides / accepts / checks) |
| Wiring diagram & schematic | `electrical.pins`, `passives`, `kicad` (symbol, footprint, pin_map) |
| PCB + fab bundle | `kicad.footprint` |
| Enclosure generation | board `enclosure` (pcb dims, mount_holes, ports, component_height_max_mm); component or module `enclosure` (pcb, mount_holes, `mount: lid \| base`, lid_gap_mm, heights above/below the PCB, `features`, `connectors`, `vent`) |
| LoRaWAN firmware | board `radio`, component `lorawan` |
| Tasmota template | component `tasmota` (pins / bus function map) |

A product with only the required fields still works end-to-end for
YAML generation and wiring; each optional block unlocks the phase it
feeds, and each is checked by its own gate (see
[What an entry is checked against](#what-an-entry-is-checked-against)).

## Submission bundle

One directory per batch:

```
submission.yaml            # manifest, not loaded by the studio
components/<id>.yaml       # one per sensor/breakout/module product
boards/<id>.yaml           # one per dev board product
datasheets/<id>.pdf
images/<id>.png            # product photo, square, >= 512px
```

`submission.yaml` carries the commerce metadata that stays out of the
library files (a copyable template ships at
[`docs/submission.template.yaml`](submission.template.yaml)):

```yaml
vendor: Example Corp
contact: integrations@example.com
products:
  - id: example-sensor        # matches the library file id
    mpn: EX-1234
    datasheet: datasheets/example-sensor.pdf
    product_url: https://example.com/ex-1234
    purchase_url: https://shop.example.com/ex-1234
    samples_available: true   # engineering samples we can test on a bench
```

## Component spec (`components/<id>.yaml`)

Sensors, actuators, displays, breakouts. A multi-part product (base +
plug-in parts) is one file per part; composite kits can additionally
ship a module file that inserts several parts at once.

```yaml
# --- identity (required; catalog & search) ---
id: example-sensor            # lowercase, digits, dashes; globally unique
name: Example Corp EX-1234 (T/H)
category: sensor              # sensor | input | output | display | expander | ...
use_cases: [temperature, humidity]
aliases: [ex1234]             # alternate names search should match

# --- electrical (required; pin solving + validation + wiring) ---
electrical:
  vcc_min: 1.8                # supply range, volts
  vcc_max: 3.6
  current_ma_typical: 0.6     # active draw; peak covers worst-case bursts
  current_ma_peak: 4
  pins:                       # every pin a user must wire
  - {role: VCC, kind: power}
  - {role: GND, kind: ground}
  - role: SDA
    kind: i2c_sda
    pull_up: {required: true, value: "4.7k", to: VCC}   # omit if on-module
  - role: SCL
    kind: i2c_scl
    pull_up: {required: true, value: "4.7k", to: VCC}
  passives:                   # external parts the wiring diagram must place
  - {kind: capacitor, value: "100nF", between: [VCC, GND], purpose: decoupling}
```

A signal pin's `kind` is the line's direction as the MCU sees it: a
sensor's OUT is `digital_in`, a driver's IN is `digital_out`. Pin
`kind` values in use: `power`, `ground`, `digital_in`,
`digital_out`, `analog_in`, `i2c_sda`, `i2c_scl`, `spi_clk`,
`spi_mosi`, `spi_miso`, `spi_cs`, `uart_tx`, `uart_rx`,
`onewire_data`, `i2s_*`, `hub_ref` (channel of a parent component,
with `parent_library_id`), `passthrough` (a connector position: carries
no signal of its own, see *Connectors* below). Flags on a pin: `requires_pwm: true` for
PWM/analog outputs (solver avoids `no_pwm` pins), `requires_interrupt:
true` for edge-counted inputs (solver avoids `no_interrupt` pins),
`requires_fast_gpio: true` for bit-banged LED data (solver avoids
`no_fast_gpio` pins), `requires_pull_up: true` for an
input that turns on the internal pull-up (solver avoids
`no_pull_internal` pins), `driven: true` on a `digital_in` the part
actively drives -- a sensor or radio output, not a switch or an
open-drain interrupt -- so a strap pin under it gets a boot warning,
`voltage` when a pin's level differs from VCC.

```yaml
# --- functionality (required for ESPHome generation) ---
esphome:
  required_components: [i2c]  # ESPHome components the config must include
  yaml_template: |            # Jinja2; params/bus/label are provided
    sensor:
      - platform: example_i2c
        address: "{{ params.address | default('0x40') }}"
        i2c_id: {{ bus.id }}
        temperature:
          name: "{{ label }} Temperature"

params_schema:                # user-tunable knobs, JSON-Schema style
  address:
    type: string
    enum: ["0x40", "0x41"]
    default: "0x40"

# --- automations (optional; trigger/action/condition surface) ---
capability:
  role: sensor                # input | sensor | output | controller
  provides:
  - {event: on_value, kind: value, channel: temperature}
  accepts: []                 # e.g. {action: turn_on, esphome: switch.turn_on}
  checks: []                  # e.g. {predicate: is_on, esphome: switch.is_on}

# --- physical / schematic (optional; unlocks schematic + PCB phases) ---
kicad:
  symbol_lib: Sensor
  symbol: EX1234
  footprint: Package_LGA:EX-1234_2.5x2.5mm
  pin_map: {VCC: VDD}         # library role -> symbol pin name, where they differ
  # expander_pins: [GPA0, ...]  # IO expanders: symbol pin for expander_pin 0, 1, ...

notes: "3V3 only. On 5V boards, place behind a level shifter."

# --- tasmota (optional; unlocks the Tasmota template target) ---
# Maps pin roles to Tasmota GPIO function names (see the tasmota
# target's FUNC table). UART-attached parts map bus slots instead.
# I2C sensors need no block: Tasmota autodetects them from the bus.
tasmota:
  pins: {DATA: DHT22}         # or e.g. {OUT: Relay}, {IN: Switch}
  # bus: {rx: CSE7766_RX, tx: CSE7766_TX}
```

If no upstream KiCad symbol exists, name the closest generic symbol
(e.g. `Connector_Generic:Conn_01x04`) and set `value` so the
schematic prints the real part name.

A component that is built from discrete parts on the board, rather than
bought as one part, adds a `subcircuit:` block. The schematic, PCB, BOM
and CPL then emit those parts instead of the single `kicad:` symbol;
the pin solver, validator, ESPHome YAML and wiring diagram still see
one component with its `electrical.pins`. Keep the `kicad:` block too,
as the one-part view.

```yaml
subcircuit:
  parts:
  - id: q_hi_a                # unique within the component
    ref_prefix: Q             # designators count per prefix across the design
    kicad: {symbol_lib: Transistor_FET, symbol: IRF4905,
            footprint: "Package_TO_SOT_THT:TO-220-3_Vertical", value: IRF4905}
    pins: {G: gate_a, D: out_a, S: VM}
```

`pins` maps the symbol's pin name to a net; use the pad number where
the symbol doesn't name its pins (`Device:R`, connectors). A net named
after one of the component's pin roles (`VM`, `GND`, `IN1`) joins
whatever that role connects to in the design. Any other name is a net
private to the instance, emitted as `<component id>_<name>`.

A part's `value` may be a Jinja template over the instance params, so
one block covers a 5 mA indicator and a 20 mA LED:

```yaml
  - id: r_led
    ref_prefix: R
    kicad: {symbol_lib: Device, symbol: R, footprint: "...", value: "{{ params.r_led }}"}
params_schema:
  r_led: {type: string, default: "220"}
```

The schematic, PCB, BOM, CPL and inventory check render it per
instance; the recommender and `component_check` render it with the
`params_schema` defaults, and the check fails a template that does not
render that way.

A semiconductor part may add `requires:` -- what the circuit needs of
it, as opposed to what the part it was designed with is rated for:

```yaml
    requires: {family: mosfet, polarity: p, v_min: 20, i_min: 3}
```

The inventory check uses it to propose drawer substitutes: same
`family` and `polarity`, same package as the footprint, ratings at
least `v_min` / `i_min` (magnitudes; polarity carries the sign). Size
these for the load with margin, not for the fitted part, or nothing in
a hobby drawer will ever qualify. Without `requires:` the fitted part's
own drawer rating is the bar. Proposals list what they did not compare
(gate threshold, Rds(on), gain, pinout) and are never applied.
[`hbridge_mosfet`](../wirestudio/library/components/hbridge_mosfet.yaml)
is the worked example.

### Connectors

A wire-to-board connector carries lines that belong to other components:
a motor harness with the bridge outputs, a feedback pot and a tach switch
on one plug. Its positions are pins of `kind: passthrough`: the solver
never assigns them, the YAML and firmware generators ignore them, and
the compatibility checker does not count them as a second user of a
GPIO. Each takes a rail, or a `net` connection target that names the net
it rides on:

```json
{"component_id": "harness", "pin_role": "P1",
 "target": {"kind": "net", "component_id": "bridge", "net": "out_a"}}
{"component_id": "harness", "pin_role": "P4",
 "target": {"kind": "net", "component_id": "brake_pot", "net": "IN"}}
```

`net` is a role of the named component (the position joins whatever
that role is wired to: a GPIO, a bus, a rail, another net target) or,
for a subcircuit component, one of its internal nodes or unconnected
roles (`bridge.out_a`, emitted as `bridge_out_a`). The schematic, PCB,
BOM and CPL put the pad on that net; `validate` warns on a target that
resolves to nothing (`net_unresolved`) or sits on a non-passthrough pin,
and notes an unassigned position at info level (`net_unassigned`). A
component `kicad.footprint` may be a Jinja template over the params, as
a part `value` may; the bundled `connector_1x03` / `1x04` / `1x08` use
it to switch between JST-XH, JST-PH, pin-header and screw-terminal
footprints with a `family` param, and the footprint gate checks every
enum value.

### Declaring electrical checks

A block may declare rules about itself under `verify:`; each is one line
of arithmetic over the block's stated assumptions and the instance's
params, and the report prints the numbers it used:

```yaml
verify:
  checks:
  - {kind: led_current, resistor: r_led, drive: {pin: IN}, vf_v: 2.0, min_ma: 1, max_ma: 12}
  - {kind: base_drive, resistor: r_base, drive: {pin: IN}, vbe_v: 0.7, hfe_min: 30, load: load_ma, max_ma: 200}
  - {kind: gate_drive, drive: {pin: VM}, vgs_on_v: 4.5, rds_on_ohm: 0.02, load: load_ma, max_w: 1.0, max_ma: 20000}
  - {kind: divider, r_top: r_top, r_bottom: r_bottom, sense: sense_v, max_pin_v: 3.1}
```

- `led_current`: (drive - Vf) / R against `min_ma`..`max_ma`.
- `base_drive`: base current through `resistor` times `hfe_min` is what
  the transistor saturates; the load must sit under that and `max_ma`.
- `gate_drive`: the gate voltage must reach `vgs_on_v`, and the load's
  I^2 R through `rds_on_ohm` must stay under `max_w`.
- `divider`: the sensed voltage scaled by the pair must stay under
  `max_pin_v`; the bleed current is reported.

`drive` is a number or `{pin: ROLE}`: a signal pin's declared `voltage`,
or, inside a design, the rail a power pin is wired to. `load` / `sense`
are a number or the name of an instance param (give it a default so
the block is checked at its own defaults). `component_check` runs the
rules at the defaults and lists passes under `verified` -- a block whose
defaults fail its own rule is an error -- and a rule needing a rail only
a design knows lands in `unverified`. `validate` runs them per instance
with the real params and rails and warns on a failure
(`electrical_<kind>`). What a block does not declare stays uncovered,
and `not_checked` says so per block.

### Checking a draft

`python -c` is not the review. `component_check` (MCP and agent tool;
`POST /library/components/check` over REST) takes the YAML text and
reports:

- `errors` -- the file does not validate, the id is not a filename, a
  subcircuit part id repeats, the ESPHome template has a syntax error
  or does not render against a synthetic design, or (with KiCad
  libraries installed) a symbol, symbol pin or footprint does not exist;
- `warnings` -- an internal net touched by one pin, a pin role no part
  connects to, `requires.family` that does not fit the designator
  prefix;
- `unverified` -- checks this server could not run, such as symbol
  lookup without `KICAD8_SYMBOL_DIR` (the `-full` image ships the KiCad
  libraries and runs these; the slim image reports them here);
- `verified` -- the block's own `verify:` rules that pass at its defaults,
  with the numbers used;
- `not_checked` -- what no check covers: nothing is simulated beyond the
  declared rules.

`component_create` runs the same check and, if clean, writes the text
verbatim into `LIBRARY_USER_DIR/components/<id>.yaml`. It refuses a
bundled id and an existing user id unless told to overwrite.

### Accepting a substitution

The inventory check proposes drawer substitutes for a short part; a
design accepts one through `part_overrides`:

```json
"part_overrides": { "bridge.q_hi_a": "IRF9540", "bridge.q_hi_b": "IRF9540" }
```

The key is `<component id>.<part id>` (the check reports it as `keys`
on each line). Only the value printed on the part changes: the BOM, CPL,
schematic and PCB keep the library symbol and footprint, which is what
same-package substitution means. `validate` records every override as
an info warning naming both parts and what the drawer comparison never
covered, and warns on a key that names no part. The `set_part_override`
tool (MCP and agent) and the *Use for Q1, Q4* button on the check
dialog write the map.

## Board spec (`boards/<id>.yaml`)

Dev boards and modules that host the MCU.

```yaml
# --- identity + build (required) ---
id: example-devkit
name: Example Corp DevKit v1
mcu: esp32                    # esp8266 | esp32 today; any ESPHome-supported MCU family
chip_variant: esp32c3         # PlatformIO chip variant
framework: arduino            # arduino | esp-idf
platformio_board: example_devkit
flash_size_mb: 4              # see "Flash size" below -- get this wrong upward and the board boot-loops
image: https://example.com/img/devkit.png

# --- power (required; current budget validation) ---
current_ma_typical: 80        # bare-board draw, Wi-Fi associated
current_ma_peak: 350          # TX burst worst case
rails:
- {name: "5V", voltage: 5.0, source: usb}
- {name: "3V3", voltage: 3.3, source: onboard_regulator}
- {name: "GND", voltage: 0.0}

# --- pinout (required; this is what the solver assigns from) ---
gpio_capabilities:
  GPIO0: [gpio, strap, boot_high, pwm]
  GPIO1: [gpio, adc, adc1, pwm]
  GPIO20: [gpio, uart_rx, serial_rx]
  GPIO21: [gpio, uart_tx, serial_tx]

default_buses:                # canonical bus pins users expect
  i2c: {sda: GPIO6, scl: GPIO7}

onboard_peripherals: {}       # parts already on the PCB, seeded into new designs
```

GPIO tags: capability tags (`gpio`, `pwm`, `adc`, `adc1`, `adc2`,
`touch`, `dac`, `uart_tx`, `uart_rx`) plus restriction tags —
`strap` + `boot_high`/`boot_low` (level required at boot),
`pull_up_external` / `pull_down_external` (fixed board resistor),
`serial_tx`/`serial_rx` (shared with the USB console), `input_only`,
`no_pull_internal`, `no_pwm`, `no_i2c`, `no_interrupt`, `no_fast_gpio`, `adc_no_divider`,
`adc_max_1v`.
Tag accuracy is the single highest-value thing a vendor can review:
strap and ADC2/Wi-Fi conflicts are exactly what users can't see in a
pinout diagram.

```yaml
# --- physical (optional; unlocks enclosure generation) ---
# Origin at the PCB's bottom-left corner, top view; +X along length,
# +Y along width. All millimetres.
enclosure:
  pcb: {length_mm: 54.4, width_mm: 28.6, thickness_mm: 1.6}
  mount_holes:
  - {x_mm: 3.0, y_mm: 14.3, hole_diameter_mm: 3.2}
  ports:                      # connectors needing a wall cutout
  - kind: usb_c               # usb_micro | usb_c | usb_b | barrel_jack | sma | jst | header
    edge: short_a             # short_a (x=0) | short_b | long_a (y=0) | long_b
    offset_mm: 10.3           # from the edge's start
    width_mm: 9.0
    height_mm: 3.2
    height_above_pcb_mm: 1.5  # connector body height above PCB top
  component_height_max_mm: 13.0

# --- schematic (optional) ---
kicad:
  symbol_lib: RF_Module
  symbol: ESP32-WROOM-32
  footprint: RF_Module:ESP32-WROOM-32

# --- LoRa boards only ---
radio:
  chip: sx1262                # sx1276 | sx1278 | sx1262
  radiolib_class: SX1262
  pins: {cs: GPIO8, rst: GPIO12, dio1: GPIO14, busy: GPIO13}
  tcxo_voltage: 1.8
  dio2_as_rf_switch: true
```

### Flash size

`flash_size_mb` is emitted into the ESPHome config and drives the
partition table, so it is the one field where a wrong value bricks
rather than degrades. The asymmetry matters:

- **Under-declaring wastes flash.** A 16MB board declared as 8MB loses
  half its OTA slots and nothing else.
- **Over-declaring boot-loops the board.** Declaring 8MB on a 4MB
  PICO-D4 is how a Heltec V2 was bricked in 0.26.x.

So when in doubt, declare the smallest size the board ships with, and
say so in a comment. Several bundled boards carry exactly that note.

**In-package flash is fixed by the part number.** An Espressif chip
with an `F` in its name carries its flash inside the package, and the
digits after `N`/`H` are the size in MB (ESP32-S3 datasheet v2.2,
Figure 1-1 and Table 1-1: ESP32-S3FN8 is 8 MB). A board built on the
bare chip, such as the Heltec V3 and the AtomS3/AtomS3 Lite, cannot
vary by unit, so the chip marking is the verification. Boards built on
a module (WROOM, WROVER, PICO) take their size from the module marking
instead, and one board name can cover several modules.

**Boards sold in multiple flash sizes under one name are the trap.** The
ESP32-S3-DevKitC-1 ships as N8/N8R2/N8R8 (8MB) *and* N32R16V (32MB); no
static value is right for every unit. Pin the floor and comment that it
must not be raised.

A design that has *measured* its own unit claims the rest with a
per-design override, which wins over the board file in both the ESPHome
and LoRaWAN generators:

```json
"board": { "library_id": "esp32-s3-devkitc-1", "mcu": "esp32", "flash_size_mb": 32 }
```

Allowed values are 4, 8, 16 and 32 — the sizes both generators can name a
partition table for. Raising it above the board file's value validates
with a `flash_size_override_above_board` warning, because that is the
direction that boot-loops; lowering it is safe and silent. Switching the
design's board drops the override, since a size measured on one board
says nothing about another.

To verify against silicon, the reliable route is the ESP-IDF bootloader,
which prints the real size at boot:

```
I (33) boot.esp32s3: SPI Flash Size : 16MB
```

That line only appears on ESP-IDF builds — an Arduino-framework board
prints ROM output and nothing about flash. `esptool flash-id` reads it
directly, but needs the chip in download mode, which auto-reset over a
network RFC2217 link does not reliably achieve; drive the board's
boot/reset pins, or run esptool locally over USB.

### Checking a board

`board_check` (MCP and agent tool; `POST /library/boards/check`) is the
board counterpart of `component_check`, and every bundled board passes it.
It reports:

- `errors`, which block saving:
  - the schema, and an id that names the file;
  - `chip_variant` is an ESPHome platform or ESP32 variant, and agrees with
    `mcu`; `framework` is `arduino` or `esp-idf`;
  - where ESPHome is installed, a `platformio_board` ESPHome knows is on
    the same chip (an unknown key is a warning: ESPHome builds it on the
    variant alone);
  - a `GND` rail and a supply rail, with no name declared twice;
  - every pin a `default_buses`, `onboard_peripherals` or `radio` entry
    names is a key of `gpio_capabilities`, and no `input_only` pin drives
    a bus line (SDA, SCL, CLK, MOSI, TX, BCLK, LRCLK);
  - `kicad.pin_map` binds pins the symbol has, and no two roles share a
    pin; the footprint exists (both only when the KiCad libraries are
    installed);
  - the enclosure's ports fit their edge and its holes sit on the PCB, and
    the `.scad` generates;
  - the onboard peripherals, seeded the way a new design on the board
    seeds them, render to ESPHome YAML with no pin-compatibility error.
- `warnings`: no `kicad:` block, no `pin_map`, `pin_map` roles no design
  can reach, GPIOs the `pin_map` leaves out, no enclosure, and onboard
  peripherals with no library component.
- `unverified`, `verified` and `not_checked`, as for components. What no
  check covers is the pinout against the datasheet, `esphome config`, and
  the OpenSCAD render.

`board_create` runs the same check and, if clean, writes the text
verbatim into `LIBRARY_USER_DIR/boards/<id>.yaml`. It refuses a bundled
id and an existing user id unless told to overwrite. A bundled board
wins over a user file with the same id.

## What an entry is checked against

The library has no per-entry tier. An entry is in or out, and what
backs it is the set of gates it passes:

- `component_check` / `board_check` at submission (schema, pins, KiCad
  symbol and footprint, template render, enclosure geometry).
- Every example that uses the entry validates under the pinned ESPHome
  (`esphome config`) and, where the blocks exist, through the schematic,
  PCB and enclosure gates. [library-coverage.md](library-coverage.md)
  lists which entries an example exercises.
- A board on the hardware bench is flashed nightly and its boot marker
  asserted; see [workbench.md](workbench.md#the-gate). An engineering
  sample is what gets a board onto that roster.

Reference implementations: `wirestudio/library/components/bme280.yaml`
(complete component) and `wirestudio/library/boards/esp32-devkitc-v4.yaml`
(complete board including enclosure geometry).
