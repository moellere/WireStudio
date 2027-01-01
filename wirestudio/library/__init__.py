from __future__ import annotations

import os
import re
from pathlib import Path
from collections.abc import Mapping
from typing import Literal, Optional, Union

import yaml
from jinja2 import Environment, StrictUndefined
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PullUp(_Strict):
    required: bool = True
    value: str
    to: str = "VCC"


class Pin(_Strict):
    role: str
    # The line's direction as the MCU sees it: a sensor's output is the
    # MCU's digital_in, a driver's input the MCU's digital_out.
    kind: str
    voltage: Optional[float] = None
    pull_up: Optional[PullUp] = None
    # The part actively drives this digital_in (a sensor or radio output,
    # not a switch or an open-drain interrupt), so at power-up it holds a
    # strapping pin wherever its output rests.
    driven: bool = False
    # A digital_out that carries a PWM/analog output (ledc, esp8266_pwm) rather
    # than a plain level. The pin solver hard-excludes pins tagged `no_pwm`
    # (e.g. ESP8266 GPIO16) for these and prefers pins tagged `pwm`.
    requires_pwm: bool = False
    # A digital_in read via edge interrupts (pulse_counter tach/flow). The pin
    # solver hard-excludes pins tagged `no_interrupt` (ESP8266 GPIO16 can't
    # attachInterrupt). Polled inputs (plain gpio binary_sensor) leave it off.
    requires_interrupt: bool = False
    # A timing-critical output bit-banged through the GPIO registers (WS2812
    # data on the ESP8266). The pin solver hard-excludes pins tagged
    # `no_fast_gpio` (ESP8266 GPIO16 is an RTC pin outside that block).
    requires_fast_gpio: bool = False
    # An input whose driver turns on the chip's internal pull-up. ESPHome
    # refuses it on pins tagged `no_pull_internal` (ESP8266 GPIO16, classic
    # ESP32 GPIO34-39), external resistor or not.
    requires_pull_up: bool = False
    # When kind == "hub_ref", names the library_id of the parent component
    # this pin must connect to (e.g., ads1115_channel.HUB has
    # parent_library_id: ads1115). The pin solver uses this to filter
    # candidates and the bus editor / inspector use it to render a
    # parent-instance dropdown.
    parent_library_id: Optional[str] = None


class PassiveSpec(_Strict):
    kind: str
    value: str
    between: list[str]
    purpose: Optional[str] = None


class Electrical(_Strict):
    vcc_min: Optional[float] = None
    vcc_max: Optional[float] = None
    # The most its inputs take, when that is not its supply voltage.
    input_max_v: Optional[float] = None
    current_ma_typical: Optional[float] = None
    current_ma_peak: Optional[float] = None
    pins: list[Pin] = Field(default_factory=list)
    passives: list[PassiveSpec] = Field(default_factory=list)


class LorawanField(_Strict):
    """One uplink payload field a component contributes (LoRaWAN target).

    `cpp_expr` is the C++ expression packed into the payload; it references the
    C++ symbols the component's `globals`/`loop` declare. `name` and
    `cpp_expr` may name the instance (`{{ id }}_voltage`, `{{ id }}Mv`) so two
    of one part, or a hub's channels, each get their own field. The `ha_*` hints are
    optional Home Assistant entity metadata, consumed by the codec's
    `getHaDeviceInfo` (the chirp2mqtt integration). They mirror the keys on
    codec.Field so a migrated field reproduces its old HA entity exactly.
    """
    name: str
    bytes: int
    cpp_type: str
    cpp_expr: str
    signed: bool = False
    scale: float = 1.0
    ha_device_class: Optional[str] = None
    ha_unit: Optional[str] = None
    ha_state_class: Optional[str] = None
    ha_diagnostic: Optional[bool] = None
    ha_icon: Optional[str] = None
    ha_divide: Optional[float] = None


class LorawanSpec(_Strict):
    """The C++ a component contributes to the LoRaWAN firmware. The
    fragments are Jinja over `id`, `params`, `pins`, `bus`, `board` and:
    `serial`, the hardware UART number its bus was given (with `uart` in
    `requires`); `parent`, the id of the hub a `hub_ref` pin points at,
    whose helpers a part on it calls; and `radio_spi`, the radio's SPI
    pins, which an SPI part shares."""
    lib_deps: list[str] = Field(default_factory=list)
    # Shared build prerequisites a fragment needs ("i2c", "spi", "uart"); the
    # firmware template brings the corresponding bus up once when any
    # component requires it, and each UART bus gets its own hardware UART.
    requires: list[str] = Field(default_factory=list)
    globals: str = ""
    setup: str = ""
    loop: str = ""
    fields: list[LorawanField] = Field(default_factory=list)
    downlink: Optional[str] = None


class EsphomeSpec(_Strict):
    required_components: list[str] = Field(default_factory=list)
    # The chip families (`mcu`) ESPHome's driver builds for; empty is any.
    platforms: list[str] = Field(default_factory=list)
    yaml_template: str = ""
    expander_pin_key: Optional[str] = None
    # Set on display components to enable the `params.show` content
    # intent: "pixel" needs a font and draws at x/y (ssd1306, TFTs),
    # "character" prints into a row/column grid (HD44780-class), and
    # "seven_segment" prints digits (tm1637, max7219). The lowering
    # picks the printf shape from this.
    display_dialect: Optional[str] = None


class CapabilityProvides(_Strict):
    """One event/value a component emits, used as an `automations` trigger.

    `event` is the name a design references (the same name the existing ESPHome
    template `params.<event>` passthrough uses, e.g. `on_press`). `esphome`
    overrides the rendered ESPHome trigger key when it differs from `event`;
    defaults to `event` so the common case is a single line per provide.
    `channel` names the sub-block this provide lives under for multi-channel
    components (e.g. a bme280's `temperature` block); single-output components
    omit it. When set, the rendered params key is `<channel>_<event>` so the
    template's per-channel passthrough fires the right `on_value`.
    """
    event: str
    kind: Literal["event", "value"] = "event"
    esphome: Optional[str] = None
    channel: Optional[str] = None


class CapabilityAccepts(_Strict):
    """One action a component takes, used as an `automations` action target.

    `action` is the studio-side name (e.g. `turn_on`); `esphome` is the
    explicit ESPHome action verb the generator lowers to (e.g.
    `switch.turn_on`). Explicit rather than category-inferred so the mapping
    is reviewed code, not a runtime guess.
    """
    action: str
    esphome: str


class CapabilityChecks(_Strict):
    """One predicate a component supports as an automation `condition`.

    `predicate` is the studio-side name (e.g. `is_on`); `esphome` is the
    explicit ESPHome condition verb (e.g. `switch.is_on`). Mirrors the
    accepts/esphome split so the mapping stays reviewed code. `is_on` / `is_off`
    cover binary_sensor / switch / light state; `in_range` carries above/below
    bounds at the trigger site.
    """
    predicate: str
    esphome: str


class Capability(_Strict):
    """Functional layer (intent-to-device synthesis): what role this component
    plays, what events/values it `provides` to triggers, what actions it
    `accepts` from automations, and what predicates it supports as condition
    `checks`. Optional per component; an unannotated component simply cannot
    be a trigger, action target, or condition source."""
    role: Literal["input", "sensor", "output", "controller"]
    provides: list[CapabilityProvides] = Field(default_factory=list)
    accepts: list[CapabilityAccepts] = Field(default_factory=list)
    checks: list[CapabilityChecks] = Field(default_factory=list)


class TasmotaSpec(_Strict):
    """Tasmota template mapping. `pins` maps a pin role to a function
    name from the tasmota target's FUNC table; `bus` maps a bus pin
    slot (rx/tx) to a function for UART-attached parts. I2C sensors
    need no block -- Tasmota autodetects them from the bus pins -- unless it
    has no driver for the chip, which `driver: false` says."""
    driver: bool = True
    pins: dict[str, str] = Field(default_factory=dict)
    bus: dict[str, str] = Field(default_factory=dict)


class WledParamDefine(_Strict):
    """A compile-time define a component param sets: `values` maps the
    param's values to the define's (a DHT `model` of DHT22 is
    `USERMOD_DHT_DHTTYPE=22`); empty passes the value through. `default`
    is emitted when the param is unset, for a define the build cannot
    do without."""
    define: str
    values: dict[str, Union[int, str]] = Field(default_factory=dict)
    default: Optional[Union[int, str]] = None


class WledSpec(_Strict):
    """WLED mapping, in one of its two tiers.

    The runtime tier (`kind` led / button / ir / relay) is `cfg.json`
    hardware a stock release image reads at boot: `pins` lists the pin
    roles in the order WLED reads them (data, then clock for two-wire
    chips); for an LED output `type` is the WLED bus type code,
    `chipsets` maps the chipset param's values to codes and the
    `*_param` names say which params carry the chipset, colour order and
    LED count.

    The compile-in tier (`kind` usermod) is a usermod built into the
    pinned release: `usermod` is its directory under `usermods/`,
    `define` the build flag that enables it, `build_flags` the other
    flags it needs verbatim, `lib_deps` the libraries its README asks
    for, `pin_defines` the compile-time define per pin role (a role on
    a bus resolves to the bus pin it rides) and `param_defines` the
    ones params set. What the usermod reads
    from `cfg.json` at boot goes under `um_name`: `um` verbatim, plus a
    pin per `um_pins` role and a param per `um_params` key."""
    kind: Literal["led", "button", "ir", "relay", "usermod"]
    pins: list[str] = Field(default_factory=list)
    type: int = 22
    chipsets: dict[str, int] = Field(default_factory=dict)
    chipset_param: Optional[str] = None
    order_param: Optional[str] = None
    length_param: str = "num_leds"
    button: Literal["push", "push_act_high", "switch", "pir", "touch", "analog"] = "push"
    usermod: Optional[str] = None
    define: Optional[str] = None
    build_flags: list[str] = Field(default_factory=list)
    lib_deps: list[str] = Field(default_factory=list)
    pin_defines: dict[str, str] = Field(default_factory=dict)
    param_defines: dict[str, WledParamDefine] = Field(default_factory=dict)
    um_name: Optional[str] = None
    um: dict = Field(default_factory=dict)
    um_pins: dict[str, str] = Field(default_factory=dict)
    um_params: dict[str, str] = Field(default_factory=dict)


class CircuitPythonSpec(_Strict):
    """CircuitPython code.py generation. `setup` is a Jinja2 Python
    fragment run once at boot (context: id, label, params, pins as
    role->GPIO-number, bus, bus_var); `loop` an optional fragment for
    the main while-loop body. `imports` are the exact import lines the
    fragments need; `deps` names the Adafruit bundle libraries to copy
    to CIRCUITPY/lib (core modules need no entry). Explicit rather than
    inferred so the mapping is reviewed code, not a runtime guess. A
    fragment calls `unsupported(reason)` for a variant it has no driver
    for; the generator then skips the component with that reason."""
    imports: list[str] = Field(default_factory=list)
    deps: list[str] = Field(default_factory=list)
    setup: str
    loop: Optional[str] = None


class MicroPythonSpec(_Strict):
    """MicroPython main.py generation, the CircuitPython block's twin
    over the `machine` API. Same fragment contract (`setup` once at
    boot, optional `loop` body; context id, label, params, pins as
    role->GPIO-number, bus, bus_var, board) with `imports` as exact import
    lines. `deps` are `mip` package specs (a micropython-lib name, or
    `github:owner/repo/file.py`); ports ship `machine`, `dht`,
    `onewire`, `ds18x20` and `neopixel` built in, so most entries need
    none. `unsupported(reason)` skips a variant with no driver, as in
    the CircuitPython block."""
    imports: list[str] = Field(default_factory=list)
    deps: list[str] = Field(default_factory=list)
    setup: str
    loop: Optional[str] = None


class PinRef(_Strict):
    """A voltage taken from one of the component's pins: a signal pin's
    declared `voltage`, or, inside a design, the rail a power pin is
    connected to."""
    pin: str


_CHECK_FIELDS = {
    "led_current": ("resistor", "drive", "vf_v", "max_ma"),
    "base_drive": ("resistor", "drive", "hfe_min", "load", "max_ma"),
    "gate_drive": ("drive", "vgs_on_v", "rds_on_ohm", "load", "max_w"),
    "divider": ("r_top", "r_bottom", "sense", "max_pin_v"),
}


class ElectricalCheck(_Strict):
    """One rule a block declares about itself. The numbers are the block
    designer's assumptions (Vf, hFE, Vgs(on), Rds(on)) and the report
    prints them, so a reader can disagree with the premise as well as
    the arithmetic. `load` / `sense` are a fixed value or the name of an
    instance param that carries it."""
    kind: Literal["led_current", "base_drive", "gate_drive", "divider"]
    resistor: Optional[str] = None
    r_top: Optional[str] = None
    r_bottom: Optional[str] = None
    drive: Optional[Union[float, PinRef]] = None
    vf_v: Optional[float] = None
    vbe_v: float = 0.7
    hfe_min: Optional[float] = None
    vgs_on_v: Optional[float] = None
    rds_on_ohm: Optional[float] = None
    load: Optional[Union[float, str]] = None
    sense: Optional[Union[float, str]] = None
    min_ma: float = 0.0
    max_ma: Optional[float] = None
    max_w: Optional[float] = None
    max_pin_v: Optional[float] = None

    @model_validator(mode="after")
    def _fields_for_kind(self) -> "ElectricalCheck":
        missing = [f for f in _CHECK_FIELDS[self.kind] if getattr(self, f) is None]
        if missing:
            raise ValueError(f"{self.kind} check needs {', '.join(missing)}")
        return self


class Verify(_Strict):
    checks: list[ElectricalCheck]


class LibraryComponent(_Strict):
    id: str
    name: str
    category: str
    use_cases: list[str] = Field(default_factory=list)
    aliases: list[str] = Field(default_factory=list)
    # Blocks nobody has filled in from a datasheet yet. ESPHome's schema
    # gives a drafted part its template and pin roles, nothing more.
    unverified: list[Literal["electrical", "kicad"]] = Field(default_factory=list)
    # A part with a job for the firmware to do and no driver to do it. A
    # passive part, which needs no driver, leaves this off.
    hardware_only: bool = False
    electrical: Electrical = Field(default_factory=Electrical)
    esphome: EsphomeSpec = Field(default_factory=EsphomeSpec)
    lorawan: Optional[LorawanSpec] = None
    capability: Optional[Capability] = None
    params_schema: dict = Field(default_factory=dict)
    notes: Optional[str] = None
    kicad: Optional[KicadSymbolRef] = None
    subcircuit: Optional["Subcircuit"] = None
    verify: Optional[Verify] = None
    tasmota: Optional[TasmotaSpec] = None
    wled: Optional[WledSpec] = None
    circuitpython: Optional[CircuitPythonSpec] = None
    micropython: Optional[MicroPythonSpec] = None
    enclosure: Optional["PartEnclosure"] = None


class Rail(_Strict):
    name: str
    voltage: float
    source: Optional[str] = None
    # A condition on the rail being live at its header pin (a solder
    # jumper, a diode). Surfaces as a `rail_note` warning on a design that
    # powers something from it.
    note: Optional[str] = None


class PcbDimensions(_Strict):
    """PCB outline dimensions in millimetres. Origin at the bottom-left
    corner; PCB extends in +X (length) and +Y (width). Thickness is the
    standard 1.6mm by default; bumped to 1.0/0.8mm for thin breakouts."""
    length_mm: float
    width_mm: float
    thickness_mm: float = 1.6


class MountHole(_Strict):
    """A single PCB mounting hole. (x, y) is the hole centre measured
    from the PCB's origin corner. hole_diameter_mm is the through-hole
    diameter; the screw size matches (M2 ≈ 2.4mm, M2.5 ≈ 3.0mm,
    M3 ≈ 3.4mm clearance)."""
    x_mm: float
    y_mm: float
    hole_diameter_mm: float


class BoardPort(_Strict):
    """A connector / cutout that needs to clear the enclosure wall.
    edge values: short_a (x=0), short_b (x=length), long_a (y=0),
    long_b (y=width). offset_mm is measured from the start of the edge
    (bottom or left depending on the edge); width_mm and height_mm are
    the cutout dimensions in the enclosure-wall plane.

    height_above_pcb_mm is how far the connector body sits above the
    PCB's top surface (for centering the cutout vertically).
    """
    kind: str  # usb_micro | usb_c | usb_b | barrel_jack | sma | jst | header
    edge: str
    offset_mm: float
    width_mm: float
    height_mm: float
    height_above_pcb_mm: float = 0.0


class BoardEnclosure(_Strict):
    """Geometry needed to autogenerate a parametric enclosure shell or
    rank a community-uploaded model. Optional on each board -- modules
    that plug into a host PCB (ESP-01S etc.) skip the block.

    `underside_height_mm` is what hangs below the PCB as wired: header
    plastic plus a Dupont housing. It sizes the box when the board is
    mounted face down, headers toward the lid."""
    pcb: PcbDimensions
    mount_holes: list[MountHole] = Field(default_factory=list)
    ports: list[BoardPort] = Field(default_factory=list)
    component_height_max_mm: float = 12.0
    underside_height_mm: float = 0.0


class PanelFeature(_Strict):
    """Something on a part that the enclosure exposes through its panel,
    centred at (x_mm, y_mm) in the part's PCB coordinates seen from the
    component side.

    window: a rectangular opening (a display's glass). With
      glass_top_mm, a frame drops from the lid to just above the glass
      (its top, above the PCB), and taper_mm widens the opening by that
      much each side toward the face, so the display sits in a bezel.
    hole: a round opening something passes through (a knob, a lens).
    button: a tact switch under the panel; the enclosure prints a
      plunger for it. top_mm is the actuator's height above the PCB.
    """
    kind: Literal["window", "hole", "button"]
    x_mm: float
    y_mm: float
    width_mm: Optional[float] = None
    height_mm: Optional[float] = None
    diameter_mm: Optional[float] = None
    top_mm: Optional[float] = None
    glass_top_mm: Optional[float] = None
    taper_mm: float = 0.0

    @model_validator(mode="after")
    def _shape(self) -> "PanelFeature":
        if self.kind == "window" and (self.width_mm is None or self.height_mm is None):
            raise ValueError("a window needs width_mm and height_mm")
        if self.kind in ("hole", "button") and self.diameter_mm is None:
            raise ValueError(f"a {self.kind} needs diameter_mm")
        if self.kind == "button" and self.top_mm is None:
            raise ValueError("a button needs top_mm")
        return self


class PartConnector(_Strict):
    """A header that hangs below a part as wired: a strip centred at
    (x_mm, y_mm) in the part's PCB coordinates, width_mm along x,
    height_mm along y, reaching depth_mm below the PCB with its Dupont
    housing. Only these strips, not the whole part, are stacked against
    what lies under them."""
    x_mm: float
    y_mm: float
    width_mm: float
    height_mm: float
    depth_mm: float


class PartEnclosure(_Strict):
    """How a component or module sits in the design's enclosure.

    mount: lid -- screwed to posts under the lid, component side up,
      its `features` cut through the lid; base -- on standoffs on the
      floor beside the board, its x = length end against the board's
      port wall.
    pcb: the footprint as wired; a connector leaving an edge adds its
      plug's reach to the length or width.
    lid_gap_mm: lid parts only; from the underside of the lid to the
      PCB's top, set by the tallest thing that must stay under the lid.
    height_above_pcb_mm / height_below_pcb_mm: the part's extent each
      side of the PCB; below, its components only when `connectors`
      lists the headers, otherwise everything as wired.
    vent: slot the walls beside the part (temperature/humidity sensors).
    """
    pcb: PcbDimensions
    mount_holes: list[MountHole] = Field(default_factory=list)
    mount: Literal["lid", "base"]
    lid_gap_mm: float = 2.0
    height_above_pcb_mm: float = 5.0
    height_below_pcb_mm: float = 0.0
    features: list[PanelFeature] = Field(default_factory=list)
    connectors: list[PartConnector] = Field(default_factory=list)
    vent: bool = False


class KicadSymbolRef(_Strict):
    """Reference to a KiCad symbol library entry. Lets the schematic
    exporter (0.9) emit a SKiDL Part that points at the right symbol +
    footprint without copying KiCad's data into our library.

    `pin_map` translates our library role names (VCC, SDA, etc.) to
    the symbol's pin names where they differ -- e.g., the BME280
    module's VCC pin is named `VDD` in the KiCad symbol. Roles missing
    from the map are passed through unchanged.

    `value` overrides what's printed on the schematic (KiCad defaults
    to the symbol name); useful for parts whose useful identity differs
    from their canonical symbol (the HC-SR501 PIR uses a generic 3-pin
    header symbol but should print as "HC-SR501" on the sheet).

    `expander_pins` is an IO expander's own GPIOs: the symbol pin name for
    each `expander_pin` number, in order, so a part wired to expander pin
    n lands on the expander's pad for it.
    """
    symbol_lib: str
    symbol: str
    footprint: Optional[str] = None
    value: Optional[str] = None
    pin_map: dict[str, str] = Field(default_factory=dict)
    expander_pins: list[str] = Field(default_factory=list)


# Families a discrete part can belong to. Coarse on purpose: this is what
# substitution matching compares, not a taxonomy. Shared with the inventory.
FAMILIES = (
    "bjt", "mosfet", "resistor", "capacitor", "inductor", "diode",
    "regulator", "connector", "ic", "other",
)


class PartRequirements(_Strict):
    """What the circuit needs of a semiconductor part, as opposed to what
    the part it was designed with happens to be rated for. The inventory
    check proposes drawer substitutes against these: same family and
    polarity, ratings at least `v_min` / `i_min`. Magnitudes: polarity
    carries the sign, so a P-FET needs `v_min: 20`, not -20."""
    family: str
    polarity: str = ""
    v_min: Optional[float] = None
    i_min: Optional[float] = None

    @field_validator("family")
    @classmethod
    def _known_family(cls, v: str) -> str:
        if v not in FAMILIES:
            raise ValueError(f"family must be one of {', '.join(FAMILIES)}")
        return v


class SubcircuitPart(_Strict):
    """One discrete part inside a component's subcircuit.

    `pins` maps the KiCad symbol's pin name (or pad number for a
    `Connector_Generic` symbol) to a net. A net named after one of the host
    component's pin roles joins whatever that role is connected to in the
    design; any other name is a net local to the component instance.
    """
    id: str
    ref_prefix: str
    kicad: KicadSymbolRef
    pins: dict[str, str]
    requires: Optional[PartRequirements] = None


def part_value(part: SubcircuitPart, params: Mapping[str, object], params_schema: Mapping[str, object]) -> str:
    """The value printed on a subcircuit part. A value containing `{{`
    is a Jinja template over the instance params (schema defaults
    filled in), so one block can cover a 5 mA and a 20 mA LED; anything
    else is printed as is. Raises on an undefined param or bad syntax."""
    return render_param_template(part.kicad.value or "", params, params_schema)


def render_param_template(raw: str, params: Mapping[str, object], params_schema: Mapping[str, object]) -> str:
    """`raw` as is, or, when it contains `{{`, rendered as a Jinja template
    over the instance params with the schema defaults filled in. Raises on
    an undefined param or bad syntax."""
    if "{{" not in raw:
        return raw
    merged = {
        key: spec["default"] for key, spec in params_schema.items()
        if isinstance(spec, dict) and "default" in spec
    }
    merged.update(params)
    return _value_env.from_string(raw).render(params=merged).strip()


def component_footprint(comp: LibraryComponent, params: Mapping[str, object]) -> str:
    """The footprint a component instance places: the `kicad.footprint`
    string, or its template rendered over the params (`family` on a
    connector picks JST-XH, JST-PH, a pin header or a screw terminal)."""
    if comp.kicad is None or not comp.kicad.footprint:
        return ""
    return render_param_template(comp.kicad.footprint, params, comp.params_schema)


_value_env = Environment(undefined=StrictUndefined, autoescape=False)


class SchematicPlacement(_Strict):
    """Where one subcircuit part sits in its drawn block: `at` is the symbol
    anchor in grid units (1.27 mm, x right, y down, block origin top-left),
    `rot` turns it counter-clockwise, `mirror` flips it about that axis
    before the turn, as KiCad does."""
    at: tuple[float, float]
    rot: Literal[0, 90, 180, 270] = 0
    mirror: Optional[Literal["x", "y"]] = None


class SchematicPort(_Strict):
    """Where a subcircuit node is brought out of the drawing: a power symbol
    (for a node on a rail) or a global label carrying the net's name, at a
    wire end or vertex in grid units. `rot` 0 points a label right and a
    power symbol its natural way up; 180 the opposite."""
    at: tuple[float, float]
    kind: Literal["label", "power"] = "label"
    rot: Literal[0, 90, 180, 270] = 0


class SchematicLayout(_Strict):
    """How the schematic draws this subcircuit as a circuit rather than a
    pile of parts: part placements, the wires between their pins as
    polylines (grid units), and the ports where host nodes leave the block.
    A pin no wire reaches is still connected -- it gets a stub and a label
    with the net's name -- so a partial layout is never wrong, only less
    pretty; `check_sch` reports such pins."""
    parts: dict[str, SchematicPlacement]
    wires: list[list[tuple[float, float]]] = Field(default_factory=list)
    nodes: dict[str, list[SchematicPort]] = Field(default_factory=dict)


class Subcircuit(_Strict):
    """Discrete parts that realise a component on the board. When present the
    KiCad schematic, PCB, BOM and CPL emit these parts in place of the
    component's single `kicad:` symbol; every other generator still sees one
    component with its electrical pins."""
    parts: list[SubcircuitPart]
    schematic: Optional[SchematicLayout] = None

    @model_validator(mode="after")
    def _layout_names_parts(self):
        if self.schematic is not None:
            ids = {p.id for p in self.parts}
            unknown = sorted(set(self.schematic.parts) - ids)
            if unknown:
                raise ValueError(f"schematic layout places unknown parts: {', '.join(unknown)}")
        return self


class RadioPins(_Strict):
    """Control/IRQ pins wiring the MCU to the LoRa transceiver. cs + rst
    are always present. SX127x (sx1276/sx1278) drive dio0; SX126x (sx1262)
    drive dio1 + busy. The unused fields stay null per chip family."""
    cs: str
    rst: str
    dio0: Optional[str] = None
    dio1: Optional[str] = None
    busy: Optional[str] = None


class Radio(_Strict):
    """LoRa/LoRaWAN transceiver metadata ESPHome's library doesn't carry.
    Only boards with this block are offered by the lorawan target. The
    firmware generator branches on `radiolib_class` to pick the RadioLib
    module and wiring constructor.

    `tcxo_voltage` is the TCXO reference for SX1262 boards (0 = none, i.e.
    a crystal); `dio2_as_rf_switch` is the SX1262 RF-switch control. Both
    are no-ops for SX127x. Getting them wrong on SX126x makes radio init
    fail and presents as 'won't join'.
    """
    chip: Literal["sx1276", "sx1278", "sx1262"]
    radiolib_class: str
    pins: RadioPins
    tcxo_voltage: float = 0.0
    dio2_as_rf_switch: bool = False
    # Pins the firmware drives HIGH before radio.begin(). Boards with an
    # external RF front end (Heltec V4's GC1109/KCT8103L PA+LNA) are deaf
    # until the FEM's power/enable/mode pins are up; the transceiver's SPI
    # works regardless, so the failure presents as a join problem.
    setup_high: list[str] = Field(default_factory=list)
    # Active-low rails driven LOW before radio.begin() (Heltec V4's VEXT on
    # GPIO36 powers the FEM/antenna path; undriven, TX is leakage-grade and
    # RX is deaf).
    setup_low: list[str] = Field(default_factory=list)
    # Per-transfer RF-switch enables handed to RadioLib (setRfSwitchPins):
    # idle LOW, txen HIGH only during TX, rxen HIGH only during RX. For
    # PA/LNA enables that must NOT be held statically -- the Heltec V4.2's
    # GC1109 PA_TX_EN (GPIO46) pinned high leaves the PA output stage
    # engaged and the receiver deaf: joins transmit, accepts never arrive.
    # Bench-proven on the V4, 2026-08-28 (roboat P4 HIL).
    txen: Optional[str] = None
    rxen: Optional[str] = None

    @model_validator(mode="after")
    def _require_family_pins(self) -> "Radio":
        if self.chip == "sx1262":
            missing = [p for p in ("dio1", "busy") if getattr(self.pins, p) is None]
            if missing:
                raise ValueError(
                    f"sx1262 radio requires pins {missing} (SX126x uses dio1 + busy)"
                )
        elif self.pins.dio0 is None:
            raise ValueError(f"{self.chip} radio requires pin 'dio0' (SX127x uses dio0)")
        return self


class BoardRevision(_Strict):
    """One hardware revision sold under the board's name. `radio` holds the
    top-level `radio:` keys this revision changes; everything else is the
    board file's. A design picks one with `board.revision`."""
    radio: dict = Field(default_factory=dict)


class HeaderLayout(_Strict):
    """Where a dev board's pins sit physically, for placing it on a
    protoboard. Viewed component side with the USB end up: `rows` run left
    to right, and each lists its pins from the USB end. A pin is a board
    role (a GPIO, a rail, or a `kicad.pin_map` key); None is a pad with no
    role, such as RST. `row_spacing_mm` is the centre-to-centre distance
    between neighbouring rows; the body is the board's outline, length
    along the rows."""
    rows: list[list[Optional[str]]] = Field(min_length=1)
    row_spacing_mm: float = Field(gt=0)
    pitch_mm: float = Field(default=2.54, gt=0)
    body_length_mm: Optional[float] = Field(default=None, gt=0)
    body_width_mm: Optional[float] = Field(default=None, gt=0)

    @model_validator(mode="after")
    def _rows_have_pins(self) -> "HeaderLayout":
        if any(not row for row in self.rows):
            raise ValueError("every header row needs at least one pin")
        return self

    def positions(self) -> list[tuple[int, int, str]]:
        """(row index, position from the USB end, role) for every pad with a role."""
        return [(r, k, pin) for r, row in enumerate(self.rows)
                for k, pin in enumerate(row) if pin is not None]


class LibraryBoard(_Strict):
    id: str
    name: str
    mcu: str
    chip_variant: str
    framework: str
    platformio_board: str
    # No firmware target builds for this board: it serves inventory, wiring,
    # schematics and PCBs only.
    hardware_only: bool = False
    # What a GPIO drives when high. A part whose inputs stop below it warns.
    logic_voltage: float = 3.3
    flash_size_mb: Optional[int] = None
    # Onboard current draw of the bare board (MCU + integrated peripherals:
    # USB-UART, regulator, status LEDs, onboard radios/displays/PMIC). Added
    # to component draw by the budget check; without it a Wi-Fi MCU's ~70-200
    # mA active draw is invisible. Convention: typical = Wi-Fi associated
    # active, peak = TX burst worst case. Datasheet-sourced per family with
    # per-board overhead for onboard parts.
    current_ma_typical: Optional[float] = None
    current_ma_peak: Optional[float] = None
    # Optional product-image URL, surfaced in the board picker.
    image: Optional[str] = None
    rails: list[Rail] = Field(default_factory=list)
    default_buses: dict = Field(default_factory=dict)
    onboard_peripherals: dict = Field(default_factory=dict)
    gpio_capabilities: dict[str, list[str]] = Field(default_factory=dict)
    enclosure: Optional[BoardEnclosure] = None
    kicad: Optional[KicadSymbolRef] = None
    radio: Optional[Radio] = None
    revisions: dict[str, BoardRevision] = Field(default_factory=dict)
    header_layout: Optional[HeaderLayout] = None

    @property
    def has_radio(self) -> bool:
        return self.radio is not None

    @model_validator(mode="after")
    def _revisions_need_a_radio(self) -> "LibraryBoard":
        if self.revisions and self.radio is None:
            raise ValueError("revisions override radio keys, but the board has no radio: block")
        for name, rev in self.revisions.items():
            unknown = set(rev.radio) - set(Radio.model_fields)
            if unknown:
                raise ValueError(f"revisions.{name}.radio: unknown keys {sorted(unknown)}")
        return self

    def radio_for(self, revision: Optional[str]) -> Optional[Radio]:
        """The radio block as a given revision wires it; `None` is the board
        file's own, which every design without `board.revision` gets."""
        if revision is None or self.radio is None:
            return self.radio
        if revision not in self.revisions:
            raise ValueError(
                f"board {self.id!r} has no revision {revision!r}; "
                f"it lists {sorted(self.revisions) or 'none'}"
            )
        return Radio.model_validate({**self.radio.model_dump(), **self.revisions[revision].radio})

    def revision_differences(self) -> dict[str, dict[str, str]]:
        """radio key -> {revision: value} for every key some revision changes."""
        out: dict[str, dict[str, str]] = {}
        base = self.radio.model_dump() if self.radio else {}
        for name, rev in self.revisions.items():
            for key, value in rev.radio.items():
                out.setdefault(key, {})[name] = str(value)
        for key, by_rev in out.items():
            for name in self.revisions:
                by_rev.setdefault(name, str(base.get(key)))
        return out


class ProtoRow(_Strict):
    name: str
    y_mm: float


class ProtoRail(_Strict):
    """A power rail running the board's length, one hole per column from
    `first_column` to `last_column` (the last column when unset). `name`
    prefixes its hole labels (TP16); `polarity` is what the silkscreen marks."""
    name: str
    y_mm: float
    polarity: Literal["+", "-"]
    first_column: int = Field(default=1, ge=1)
    last_column: Optional[int] = Field(default=None, ge=1)


class ProtoOutline(_Strict):
    length_mm: float = Field(gt=0)
    width_mm: float = Field(gt=0)


class ProtoMountHole(_Strict):
    x_mm: float
    y_mm: float
    diameter_mm: Optional[float] = Field(default=None, gt=0)


_HOLE_RE = re.compile(r"^([A-Za-z]+)(\d+)$")


class LibraryProtoboard(_Strict):
    """A solderable protoboard: its holes and which of them are joined.

    Coordinates are millimetres from the board's top-left corner, component
    side up, with column 1 on the left. Every row has one hole per column;
    a rail may stop short of the ends. Holes are named as the silkscreen names them: row label plus
    column (`J16`), or rail name plus column (`TP30`). `strips` lists the
    groups of rows joined within one column; a row in no strip is a lone
    pad, as on perfboard."""
    id: str
    name: str
    part: Optional[str] = None
    url: Optional[str] = None
    outline: ProtoOutline
    pitch_mm: float = Field(default=2.54, gt=0)
    columns: int = Field(ge=1)
    first_column_x_mm: float
    rows: list[ProtoRow] = Field(min_length=1)
    strips: list[list[str]] = Field(default_factory=list)
    rails: list[ProtoRail] = Field(default_factory=list)
    mount_holes: list[ProtoMountHole] = Field(default_factory=list)

    @model_validator(mode="after")
    def _consistent(self) -> "LibraryProtoboard":
        labels = [r.name for r in self.rows] + [r.name for r in self.rails]
        for label in labels:
            if not label.isalpha():
                raise ValueError(f"row or rail name {label!r} must be letters only")
        dupes = sorted({x for x in labels if labels.count(x) > 1})
        if dupes:
            raise ValueError(f"row and rail names must be unique: {dupes}")
        row_names = {r.name for r in self.rows}
        seen: set[str] = set()
        for strip in self.strips:
            if not strip:
                raise ValueError("a strip needs at least one row")
            for name in strip:
                if name not in row_names:
                    raise ValueError(f"strip row {name!r} is not one of the rows")
                if name in seen:
                    raise ValueError(f"row {name!r} is in two strips")
                seen.add(name)
        for rail in self.rails:
            if not rail.first_column <= (rail.last_column or self.columns) <= self.columns:
                raise ValueError(f"rail {rail.name!r} columns must run within 1-{self.columns}")
        last_x = self.first_column_x_mm + (self.columns - 1) * self.pitch_mm
        ys = [r.y_mm for r in self.rows] + [r.y_mm for r in self.rails]
        if self.first_column_x_mm <= 0 or last_x >= self.outline.length_mm \
                or min(ys) <= 0 or max(ys) >= self.outline.width_mm:
            raise ValueError("holes fall outside the outline")
        for h in self.mount_holes:
            if not (0 < h.x_mm < self.outline.length_mm and 0 < h.y_mm < self.outline.width_mm):
                raise ValueError(f"mount hole at ({h.x_mm}, {h.y_mm}) is outside the outline")
        return self

    def parse_hole(self, hole: str) -> tuple[str, int]:
        """(row or rail name, column) for a hole label; ValueError if the board has no such hole."""
        m = _HOLE_RE.match(hole)
        if not m:
            raise ValueError(f"{hole!r} is not a hole label (row or rail name plus column)")
        label, column = m.group(1), int(m.group(2))
        if label not in {r.name for r in self.rows} | {r.name for r in self.rails}:
            raise ValueError(f"{self.id} has no row or rail {label!r}")
        lo, hi = self.columns_of(label)
        if not lo <= column <= hi:
            raise ValueError(f"{self.id} {label} has columns {lo}-{hi}, not {column}")
        return label, column

    def columns_of(self, label: str) -> tuple[int, int]:
        """First and last column a row or rail has holes in."""
        rail = next((r for r in self.rails if r.name == label), None)
        if rail is None:
            return 1, self.columns
        return rail.first_column, rail.last_column or self.columns

    def holes(self) -> list[str]:
        out = []
        for label in [r.name for r in self.rails] + [r.name for r in self.rows]:
            lo, hi = self.columns_of(label)
            out += [f"{label}{c}" for c in range(lo, hi + 1)]
        return out

    def hole_xy(self, hole: str) -> tuple[float, float]:
        label, column = self.parse_hole(hole)
        y = next(r.y_mm for r in [*self.rows, *self.rails] if r.name == label)
        return round(self.first_column_x_mm + (column - 1) * self.pitch_mm, 3), y

    def node(self, hole: str) -> str:
        """The copper a hole is on: the rail name, the strip as `16J-F`, or
        the hole itself for a lone pad. Two holes connect when their nodes match."""
        label, column = self.parse_hole(hole)
        if label in {r.name for r in self.rails}:
            return label
        for strip in self.strips:
            if label in strip:
                return f"{column}{strip[0]}-{strip[-1]}"
        return hole

    def rail_polarity(self, rail: str) -> str:
        return next(r.polarity for r in self.rails if r.name == rail)


class ModuleComponent(_Strict):
    """One component a composite module places, with its default label
    + params. `id_hint` seeds the instance id when the module is inserted."""
    id_hint: str
    library_id: str
    label: Optional[str] = None
    params: dict = Field(default_factory=dict)
    # pin role -> board pin, for a shield whose copper fixes the pin. Applied
    # as the instance's `locked_pins` on the boards the module `fits`.
    pins: dict[str, str] = Field(default_factory=dict)
    # Pin roles the module's own circuit deals with, so nothing is wired.
    unconnected: list[str] = Field(default_factory=list)


class ModulePower(_Strict):
    """The supply a power module gives the design it is inserted into."""
    supply: str
    rail_voltage_v: float
    regulator: Optional[str] = None
    budget_ma: int


class LibraryModule(_Strict):
    """A composite module -- a physical board bundling several components.

    Selecting a module inserts every `components` entry into the design in
    one action; per-component wiring is auto-seeded the same way a
    hand-added component is. The BOM lists the module, not its parts.
    """
    id: str
    name: str
    category: str = "module"
    description: Optional[str] = None
    image: Optional[str] = None
    aliases: list[str] = Field(default_factory=list)
    use_cases: list[str] = Field(default_factory=list)
    components: list[ModuleComponent]
    # Boards the module plugs straight onto. On any other board its parts
    # are wired by hand, so their `pins` are left to the solver.
    fits: list[str] = Field(default_factory=list)
    power: Optional[ModulePower] = None
    enclosure: Optional[PartEnclosure] = None

    @model_validator(mode="after")
    def _pins_need_a_board(self) -> "LibraryModule":
        if not self.fits and any(c.pins for c in self.components):
            raise ValueError("components fix pins, but the module lists no board under fits:")
        return self


class Library:
    """Lazy loader for board, component, and module definitions.

    `user_dir` is a second tree (`<user_dir>/components/*.yaml`,
    `<user_dir>/boards/*.yaml`) for entries authored at runtime or
    installed from the community catalogue. The bundled tree wins on an id
    clash, so a user file can never shadow a shipped component or board."""

    def __init__(self, root: Path, user_dir: Optional[Path] = None):
        self.root = Path(root)
        self.user_dir = Path(user_dir) if user_dir else None
        # Bumped on every user-tree write so callers caching a listing
        # (the API's component and board summaries) know when to rebuild.
        self.version = 0
        self._components: dict[str, LibraryComponent] = {}
        self._boards: dict[str, LibraryBoard] = {}
        self._modules: dict[str, LibraryModule] = {}
        self._protoboards: dict[str, LibraryProtoboard] = {}

    def _source(self, kind: str, library_id: str) -> str:
        if (self.root / kind / f"{library_id}.yaml").exists():
            return "bundled"
        if self.user_dir and (self.user_dir / kind / f"{library_id}.yaml").exists():
            return "user"
        return ""

    def _path(self, kind: str, library_id: str) -> Path:
        base = self.user_dir if self._source(kind, library_id) == "user" else self.root
        return base / kind / f"{library_id}.yaml"

    def _ids(self, kind: str) -> list[str]:
        ids = {p.stem for p in (self.root / kind).glob("*.yaml")}
        if self.user_dir:
            ids |= {p.stem for p in (self.user_dir / kind).glob("*.yaml")}
        return sorted(ids)

    def _save(self, kind: str, library_id: str, text: str, cache: dict) -> Path:
        if self.user_dir is None:
            raise PermissionError("no user library directory configured (LIBRARY_USER_DIR)")
        if (self.root / kind / f"{library_id}.yaml").exists():
            raise FileExistsError(f"'{library_id}' is a bundled {kind[:-1]}")
        path = self.user_dir / kind / f"{library_id}.yaml"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        cache.pop(library_id, None)
        self.version += 1
        return path

    def _delete(self, kind: str, library_id: str, cache: dict) -> Path:
        source = self._source(kind, library_id)
        if source == "bundled":
            raise PermissionError(f"'{library_id}' is a bundled {kind[:-1]}")
        if source != "user":
            raise FileNotFoundError(f"Unknown {kind[:-1]} '{library_id}'")
        path = self.user_dir / kind / f"{library_id}.yaml"
        path.unlink()
        cache.pop(library_id, None)
        self.version += 1
        return path

    def _yaml(self, kind: str, library_id: str) -> str:
        if not self._source(kind, library_id):
            raise FileNotFoundError(f"Unknown {kind[:-1]} '{library_id}'")
        return self._path(kind, library_id).read_text()

    def component_source(self, library_id: str) -> str:
        """'bundled', 'user' or '' for where a component id resolves."""
        return self._source("components", library_id)

    def component(self, library_id: str) -> LibraryComponent:
        if library_id not in self._components:
            path = self._path("components", library_id)
            if not self.component_source(library_id):
                raise FileNotFoundError(f"Unknown component '{library_id}' (looked at {path})")
            with path.open() as f:
                data = yaml.safe_load(f)
            self._components[library_id] = LibraryComponent.model_validate(data)
        return self._components[library_id]

    def register(self, component: LibraryComponent) -> None:
        """Make a component resolvable without a file, for checking a
        draft against the generators before it is saved."""
        self._components[component.id] = component

    def save_component(self, library_id: str, text: str) -> Path:
        """Write a component's YAML source into the user tree. Refuses a
        bundled id. The source text is kept verbatim so comments survive."""
        return self._save("components", library_id, text, self._components)

    def component_yaml(self, library_id: str) -> str:
        return self._yaml("components", library_id)

    def delete_component(self, library_id: str) -> Path:
        """Remove a user component. A bundled id is refused."""
        return self._delete("components", library_id, self._components)

    def board_source(self, library_id: str) -> str:
        """'bundled', 'user' or '' for where a board id resolves."""
        return self._source("boards", library_id)

    def board(self, library_id: str) -> LibraryBoard:
        if library_id not in self._boards:
            path = self._path("boards", library_id)
            if not self.board_source(library_id):
                raise FileNotFoundError(f"Unknown board '{library_id}' (looked at {path})")
            with path.open() as f:
                data = yaml.safe_load(f)
            self._boards[library_id] = LibraryBoard.model_validate(data)
        return self._boards[library_id]

    def register_board(self, board: LibraryBoard) -> None:
        """A draft board resolvable without a file, as `register` is for components."""
        self._boards[board.id] = board

    def save_board(self, library_id: str, text: str) -> Path:
        return self._save("boards", library_id, text, self._boards)

    def board_yaml(self, library_id: str) -> str:
        return self._yaml("boards", library_id)

    def delete_board(self, library_id: str) -> Path:
        return self._delete("boards", library_id, self._boards)

    def list_components(self) -> list[LibraryComponent]:
        return [self.component(i) for i in self._ids("components")]

    def list_boards(self) -> list[LibraryBoard]:
        return [self.board(i) for i in self._ids("boards")]

    def module(self, module_id: str) -> LibraryModule:
        if module_id not in self._modules:
            path = self.root / "modules" / f"{module_id}.yaml"
            if not path.exists():
                raise FileNotFoundError(f"Unknown module '{module_id}' (looked at {path})")
            with path.open() as f:
                data = yaml.safe_load(f)
            self._modules[module_id] = LibraryModule.model_validate(data)
        return self._modules[module_id]

    def list_modules(self) -> list[LibraryModule]:
        return [self.module(p.stem) for p in sorted((self.root / "modules").glob("*.yaml"))]


    def protoboard(self, protoboard_id: str) -> LibraryProtoboard:
        if protoboard_id not in self._protoboards:
            path = self.root / "protoboards" / f"{protoboard_id}.yaml"
            if not path.exists():
                raise FileNotFoundError(f"Unknown protoboard '{protoboard_id}' (looked at {path})")
            with path.open() as f:
                data = yaml.safe_load(f)
            self._protoboards[protoboard_id] = LibraryProtoboard.model_validate(data)
        return self._protoboards[protoboard_id]

    def list_protoboards(self) -> list[LibraryProtoboard]:
        return [self.protoboard(p.stem) for p in sorted((self.root / "protoboards").glob("*.yaml"))]


def default_library() -> Library:
    # The bundled component + board YAMLs live alongside this module
    # (wirestudio/library/components/, wirestudio/library/boards/) so
    # they ship inside the wheel. LIBRARY_USER_DIR adds a writable tree
    # for components and boards authored at runtime (/data/library in the image).
    user_dir = os.environ.get("LIBRARY_USER_DIR")
    return Library(Path(__file__).resolve().parent, Path(user_dir) if user_dir else None)
