"""Tasmota target: emit a device template from a solved design.

A Tasmota template is a JSON mapping of the chip's user GPIOs to
function ids -- exactly what the pin solver produces. Generation is a
pure function of the design; no toolchain, no compile. Paste the
template into the Tasmota web UI (Configuration -> Other) or apply it
with the `Template` console command, then `Module 0` to activate.

Function values come from tasmota_template.h's UserSelectablePins enum:
JSON value = enum_index << 5, plus the 0-based unit for numbered
families (Relay2 = 224 + 1). Verified against arendst/Tasmota master
and the blakadder template database (Relay1=224, Button1=32,
Switch1=160, I2C SDA=640/SCL=608). FUNC holds the ESP32 build's
values; the enum wraps some entries in `#ifdef ESP32`, so an ESP8266
build numbers every later function lower by the ESP32-only entries
before it (`func_value`).

I2C sensors need no per-component mapping -- Tasmota autodetects them
once the bus pins carry I2C_SDA/I2C_SCL, so only the bus contributes.

CLI: `python -m wirestudio.targets.tasmota <design.json>`.
"""
from __future__ import annotations

import json
from typing import Optional

from wirestudio.library import Library
from wirestudio.model import Design, DesignWarning
from wirestudio.targets.base import TargetPlugin, register

FUNC = {
    "None": 0,
    "Button": 32,
    "Switch": 160,
    "Relay": 224,
    "Led": 288,
    "Counter": 352,
    "PWM": 416,
    "Buzzer": 480,
    "LedLink": 544,
    "I2C_SCL": 608,
    "I2C_SDA": 640,
    "IRsend": 1056,
    "IRrecv": 1088,
    "DHT11": 1184,
    "DHT22": 1216,
    "SI7021": 1248,
    "DS18x20": 1312,
    "WS2812": 1376,
    "SR04_Trig": 1856,
    "SR04_Echo": 1888,
    "TM1638_CLK": 2048,
    "TM1638_DIO": 2080,
    "TM1638_STB": 2112,
    "HX711_SCK": 2176,
    "HX711_DAT": 2208,
    "NRG_SEL": 2592,
    "NRG_CF1": 2656,
    "HLW_CF": 2688,
    "CSE7766_TX": 3072,
    "CSE7766_RX": 3104,
    "Rotary_A": 3264,
    "Rotary_B": 3296,
    "MHZ_TXD": 1408,
    "MHZ_RXD": 1440,
    "PMS5003_TX": 1664,
    "PMS5003_RX": 1696,
    "ADC_Input": 4704,
    "ADC_CT_POWER": 4896,
    "Wiegand_D0": 6912,
    "Wiegand_D1": 6944,
    "TM1637_CLK": 7104,
    "TM1637_DIO": 7136,
    "MAX7219_CLK": 7392,
    "MAX7219_DIN": 7424,
    "MAX7219_CS": 7456,
    "Shift595_SRCLK": 8288,
    "Shift595_RCLK": 8320,
    "Shift595_OE": 8352,
    "Shift595_SER": 8384,
    "LD2410_TX": 9888,
    "LD2410_RX": 9920,
    "SPI_MISO": 672,
    "SPI_MOSI": 704,
    "SPI_CLK": 736,
    "PZEM0XX_TX": 1472,
    "PZEM016_RX": 1536,
    "SDM120_TX": 1920,
    "SDM120_RX": 1952,
    "SDM630_TX": 1984,
    "SDM630_RX": 2016,
    "TuyaMCU_TX": 2272,
    "TuyaMCU_RX": 2304,
    "MAX31855_CS": 2496,
    "MAX31855_CLK": 2528,
    "MAX31855_DO": 2560,
    "RDM6300_RX": 3616,
    "GPS_RX": 4352,
    "GPS_TX": 4384,
    "WEBCAM_PWDN": 4928,
    "WEBCAM_RESET": 4960,
    "WEBCAM_XCLK": 4992,
    "WEBCAM_SIOD": 5024,
    "WEBCAM_SIOC": 5056,
    **{f"WEBCAM_DATA{k + 1}": 5088 + k for k in range(8)},
    "WEBCAM_VSYNC": 5120,
    "WEBCAM_HREF": 5152,
    "WEBCAM_PCLK": 5184,
    "RC522_RST": 6112,
    "RC522_CS": 6272,
    "XPT2046_CS": 7264,
    "I2S_DOUT": 7776,
    "I2S_BCLK": 7808,
    "I2S_WS": 7840,
    "I2S_DIN": 7872,
    "MCP23SXX_CS": 10272,
    "CC1101_GDO0": 4544,
    "CC1101_GDO2": 4576,
    "CC1101_CS": 12544,
    "LORA_CS": 10656,
    "LORA_RST": 10688,
    "LORA_DI0": 10752,
}

# Enum index ranges (ESP32 numbering) inside tasmota_template.h's
# `#ifdef ESP32` blocks: webcam, Ethernet, hall sensor and EPD, the
# pull-down keys, hosted SDIO, Mitsubishi HVAC Modbus.
_ESP32_ONLY = ((154, 166), (173, 176), (237, 239), (240, 243), (373, 380), (389, 392))


def func_value(name: str, chip: str) -> Optional[int]:
    """The template value of function `name` on `chip`; None when the
    chip's build has no such function."""
    value = FUNC[name]
    if not chip.startswith("esp82"):
        return value
    index = value >> 5
    if any(lo <= index < hi for lo, hi in _ESP32_ONLY):
        return None
    index -= sum(hi - lo for lo, hi in _ESP32_ONLY if hi <= index)
    return index << 5 | value & 31

# Families where repeated use numbers the unit (Relay1, Relay2, ...).
_UNIT_MAX = {"Button": 4, "Switch": 8, "Relay": 8, "Led": 4, "Counter": 4, "PWM": 5}

# Template slot order per chip: the physical GPIO each array position
# addresses, from tasmota_template.h. ESP8266 slot 13 is ADC0 (GPIO17);
# classic ESP32 interleaves flash pins 6/7/8/11 at slots 24-27 for
# backward compatibility (ESP32_TEMPLATE_TO_PHY).
_CHIP_SLOTS: dict[str, list[int]] = {
    "esp8266": [0, 1, 2, 3, 4, 5, 9, 10, 12, 13, 14, 15, 16, 17],
    "esp8285": [0, 1, 2, 3, 4, 5, 9, 10, 12, 13, 14, 15, 16, 17],
    "esp32": [0, 1, 2, 3, 4, 5, 9, 10, 12, 13, 14, 15, 16, 17, 18, 19,
              20, 21, 22, 23, 24, 25, 26, 27, 6, 7, 8, 11,
              32, 33, 34, 35, 36, 37, 38, 39],
    "esp32s2": list(range(0, 22)) + list(range(33, 47)),
    "esp32s3": list(range(0, 22)) + list(range(33, 49)),
    "esp32c3": list(range(0, 22)),
    "esp32c6": list(range(0, 31)),
}

_DHT_MODELS = {"DHT11": "DHT11", "SI7021": "SI7021"}

# Official release images from Tasmota's OTA server, flashed at 0x0.
# ESP8266 uses the plain app image (it includes the boot stub); ESP32
# variants need the .factory image (bootloader + partitions + app).
_OTA_BASE_8266 = "http://ota.tasmota.com/tasmota/release"
_OTA_BASE_32 = "http://ota.tasmota.com/tasmota32/release"
_FIRMWARE: dict[str, tuple[str, int]] = {
    "esp8266": (f"{_OTA_BASE_8266}/tasmota.bin", 0x0),
    "esp8285": (f"{_OTA_BASE_8266}/tasmota.bin", 0x0),
    "esp32": (f"{_OTA_BASE_32}/tasmota32.factory.bin", 0x0),
    "esp32s2": (f"{_OTA_BASE_32}/tasmota32s2.factory.bin", 0x0),
    "esp32s3": (f"{_OTA_BASE_32}/tasmota32s3.factory.bin", 0x0),
    "esp32c3": (f"{_OTA_BASE_32}/tasmota32c3.factory.bin", 0x0),
    "esp32c6": (f"{_OTA_BASE_32}/tasmota32c6.factory.bin", 0x0),
}

_FIRMWARE_TIMEOUT = 60  # seconds; release images are ~1-2 MB


def _fetch_firmware(url: str) -> bytes:
    import httpx

    resp = httpx.get(url, timeout=_FIRMWARE_TIMEOUT, follow_redirects=True)
    resp.raise_for_status()
    return resp.content


def firmware_status() -> dict:
    """Probe whether the server can reach Tasmota's OTA host. Mirrors the
    other feature-gate status endpoints; the web UI gates the Flash
    button on `available` and surfaces `reason`."""
    import httpx

    try:
        resp = httpx.head(
            f"{_OTA_BASE_8266}/tasmota.bin", timeout=10, follow_redirects=True
        )
        available = resp.status_code < 400
        reason = None if available else f"OTA server returned {resp.status_code}"
    except Exception as e:
        available, reason = False, f"OTA server unreachable: {e}"
    return {"available": available, "chips": sorted(_FIRMWARE), "reason": reason}


# ESP8266 D-label convention (D1 Mini / NodeMCU): the digit is not the
# GPIO number. A0 is Tasmota's ADC0 slot (17).
_DPIN = {
    "D0": 16, "D1": 5, "D2": 4, "D3": 0, "D4": 2,
    "D5": 14, "D6": 12, "D7": 13, "D8": 15,
    "RX": 3, "TX": 1, "A0": 17,
}


def pin_number(pin: str) -> Optional[int]:
    if pin in _DPIN:
        return _DPIN[pin]
    digits = "".join(ch for ch in pin if ch.isdigit())
    return int(digits) if digits else None


def build_template(design: Design, library: Library) -> tuple[dict, list[str]]:
    """The template dict plus human-readable warnings for anything the
    design contains that Tasmota can't express."""
    board = library.board(design.board.library_id)
    slots = _CHIP_SLOTS.get(board.chip_variant)
    if slots is None:
        raise ValueError(
            f"Tasmota has no template layout for chip '{board.chip_variant}'"
        )

    assignments: dict[int, int] = {}
    warnings: list[str] = []
    unit_used: dict[str, int] = {}
    bus_mapped: set[tuple[str, Optional[str]]] = set()

    def assign(pin: str, func_name: str, owner: str) -> None:
        num = pin_number(pin)
        if num is None or num not in slots:
            warnings.append(f"{owner}: pin {pin} is not templatable on {board.chip_variant}")
            return
        base = func_value(func_name, board.chip_variant)
        if base is None:
            warnings.append(f"{owner}: {func_name} exists only on ESP32 builds; not in template")
            return
        cap = _UNIT_MAX.get(func_name)
        if cap is not None:
            unit = unit_used.get(func_name, 0)
            if unit >= cap:
                warnings.append(f"{owner}: more than {cap} {func_name} pins; skipped")
                return
            unit_used[func_name] = unit + 1
            base += unit
        if num in assignments:
            if assignments[num] != base:
                warnings.append(f"{owner}: pin {pin} already assigned; skipped")
            return
        assignments[num] = base

    buses = {b.id: b for b in design.buses}
    for bus in buses.values():
        if bus.type == "i2c":
            for role, func in (("sda", "I2C_SDA"), ("scl", "I2C_SCL")):
                pin = getattr(bus, role, None)
                if pin:
                    assign(pin, func, f"bus {bus.id}")

    for comp in design.components:
        lib_comp = library.component(comp.library_id)
        spec = lib_comp.tasmota
        conns = [c for c in design.connections if c.component_id == comp.id]
        i2c_only = "i2c" in lib_comp.esphome.required_components
        if spec is None:
            if not i2c_only:
                warnings.append(
                    f"{comp.id} ({comp.library_id}): no Tasmota mapping; not in template"
                )
            continue
        if not spec.driver:
            warnings.append(f"{comp.id} ({comp.library_id}): Tasmota has no driver for this chip")
            continue

        for conn in conns:
            func_name = spec.pins.get(conn.pin_role)
            t = conn.target
            if func_name is not None:
                if lib_comp.id == "dht":
                    model = str((comp.params or {}).get("model", "")).upper()
                    func_name = _DHT_MODELS.get(model, func_name)
                if t.kind == "gpio" and t.pin:
                    assign(t.pin, func_name, comp.id)
                else:
                    warnings.append(
                        f"{comp.id}.{conn.pin_role}: only direct GPIO wiring is "
                        f"templatable (target is {t.kind})"
                    )
            elif spec.bus and t.kind in ("bus", "component"):
                # A part on a hub (a meter on a Modbus hub) takes its pins
                # from the hub's bus.
                bus_ids = [t.bus_id] if t.kind == "bus" else [
                    c.target.bus_id for c in design.connections
                    if c.component_id == t.component_id and c.target.kind == "bus"]
                for bus_id in bus_ids:
                    # Several connections to one bus (TX and RX roles) map
                    # its pins once, not per connection.
                    bus = buses.get(bus_id or "")
                    if bus is None or (comp.id, bus_id) in bus_mapped:
                        continue
                    bus_mapped.add((comp.id, bus_id))
                    for bus_role, bus_func in spec.bus.items():
                        if lib_comp.id == "sdm_meter" and (comp.params or {}).get("three_phase"):
                            bus_func = bus_func.replace("SDM120", "SDM630")
                        pin = getattr(bus, bus_role, None)
                        if pin:
                            assign(pin, bus_func, comp.id)

    gpio = [assignments.get(phys, 0) for phys in slots]
    template = {
        "NAME": str(design.name or design.id)[:14],
        "GPIO": gpio,
        "FLAG": 0,
        "BASE": 18 if board.chip_variant.startswith("esp82") else 1,
    }
    return template, warnings


class TasmotaTarget(TargetPlugin):
    """Emit a Tasmota device template. Pure mapping; no build step."""

    id = "tasmota"

    def board_ids(self, library: Library) -> list[str]:
        return sorted(
            b.id for b in library.list_boards() if b.chip_variant in _CHIP_SLOTS
        )

    def component_ids(self, library: Library) -> list[str]:
        return sorted(
            c.id for c in library.list_components()
            if (c.tasmota is not None and c.tasmota.driver)
            or (c.tasmota is None and "i2c" in c.esphome.required_components and not c.unverified)
        )

    def generate(self, design: Design, library: Library) -> dict[str, str]:
        template, warnings = build_template(design, library)
        files = {"template.json": json.dumps(template) + "\n"}
        if warnings:
            files["template-warnings.txt"] = "\n".join(warnings) + "\n"
        return files

    def validate(self, design: Design, library: Library) -> list[DesignWarning]:
        try:
            _, warnings = build_template(design, library)
        except (ValueError, FileNotFoundError):
            return []
        return [
            DesignWarning(level="info", code="tasmota_untemplatable", text=w)
            for w in warnings
        ]

    def router(self, library: Library):
        from fastapi import APIRouter, HTTPException, Response

        from wirestudio.api.design_input import validate_document

        router = APIRouter(tags=["tasmota"])

        @router.post("/template")
        def tasmota_template(design: dict) -> dict:
            d = validate_document(design, library)
            try:
                template, warnings = build_template(d, library)
            except ValueError as e:
                raise HTTPException(status_code=422, detail=str(e)) from e
            except FileNotFoundError as e:
                raise HTTPException(status_code=404, detail=str(e)) from e
            return {"template": template, "warnings": warnings}

        @router.get("/firmware/status")
        def tasmota_firmware_status() -> dict:
            return firmware_status()

        # No return annotation: `from __future__ import annotations` turns it
        # into a string that OpenAPI generation can't resolve for the
        # locally-imported Response.
        @router.get("/firmware", response_class=Response)
        def tasmota_firmware(chip: str):
            source = _FIRMWARE.get(chip)
            if source is None:
                raise HTTPException(
                    status_code=422,
                    detail=f"no Tasmota release image for chip '{chip}'",
                )
            url, offset = source
            try:
                data = _fetch_firmware(url)
            except Exception as e:
                raise HTTPException(
                    status_code=502,
                    detail=f"could not fetch {url}: {e}",
                ) from e
            return Response(
                content=data,
                media_type="application/octet-stream",
                headers={
                    "X-Flash-Offset": str(offset),
                    "Content-Disposition": f'attachment; filename="{url.rsplit("/", 1)[-1]}"',
                },
            )

        return router


# Under `python -m wirestudio.targets.tasmota` runpy executes this module
# body a second time after the package import already registered it.
try:
    register(TasmotaTarget())
except ValueError:
    pass


def main(argv: Optional[list[str]] = None) -> int:
    import argparse

    from wirestudio.library import default_library

    parser = argparse.ArgumentParser(
        prog="wirestudio.targets.tasmota",
        description="Emit a Tasmota device template for a design.",
    )
    parser.add_argument("design", help="path to a design.json")
    args = parser.parse_args(argv)

    from wirestudio.migrate import load_design

    library = default_library()
    with open(args.design) as fh:
        design = load_design(json.load(fh), library)
    template, warnings = build_template(design, library)
    print(json.dumps(template))
    for w in warnings:
        print(f"warning: {w}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
