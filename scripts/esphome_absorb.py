"""Draft library components for the ESPHome parts the library lacks.

Runs weekly (.github/workflows/esphome-absorb.yml) against the newest
ESPHome release and leaves the result in the working tree for a pull
request. ESPHome's published schema says what a part's config looks like
and which bus and pins it uses, so a draft carries a template, params and
pin roles. It says nothing about supply voltage, current, pull-ups or
footprints; a draft marks those blocks `unverified:` rather than guess.

An integration counts as a part when its config takes an I2C, SPI, UART
or 1-Wire bus or a GPIO pin. Each one ends in exactly one place:
  - a component that names it, curated or drafted;
  - `skip:` in scripts/esphome_absorb.yaml, by hand, with a reason;
  - `deferred:` there, rewritten by this script: what the schema left
    open, or the error `esphome config` gave the draft;
  - the backlog, still to be tried.
Parts new since the pinned release come first; the backlog fills the run
up to --limit.

Usage (the installed ESPHome is the target release):
    python scripts/esphome_absorb.py                  # report only
    python scripts/esphome_absorb.py --write          # add the drafts, move the pin
    python scripts/esphome_absorb.py --only vl53l1x   # print one draft

--write first runs every bundled example on the installed release when it
isn't the pinned one, and changes nothing if any fails: a part that
exists only in the new release needs the pin to move with it.
"""
from __future__ import annotations

import argparse
import io
import json
import os
import re
import sys
import tempfile
import textwrap
import urllib.request
import zipfile
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))
LEDGER = REPO_ROOT / "scripts" / "esphome_absorb.yaml"
VERSION_FILE = REPO_ROOT / "scripts" / "esphome_version.txt"
COMPONENTS = REPO_ROOT / "wirestudio" / "library" / "components"
INTEGRATIONS = REPO_ROOT / "wirestudio" / "generate" / "esphome_integrations.txt"
SUPPORT = REPO_ROOT / "scripts" / "esphome_support"
SCHEMA_URL = "https://schema.esphome.io/{version}/schema.zip"

_BUS_TYPES = {
    "i2c::I2CBus": "i2c", "spi::SPIComponent": "spi",
    "uart::UARTComponent": "uart", "one_wire::OneWireBus": "1wire",
}
_BUS_PINS = {
    "i2c": [("SDA", "i2c_sda"), ("SCL", "i2c_scl")],
    "spi": [("CLK", "spi_clk"), ("MOSI", "spi_mosi"), ("MISO", "spi_miso")],
    "uart": [("TX", "uart_tx"), ("RX", "uart_rx")],
    "1wire": [("DATA", "onewire_data")],
}
# Platforms worth a place in a part's template, most telling first: the
# first one present names the category. Settings-style platforms (number,
# select, switch, button) ride along only in a part that has nothing else.
_READINGS = ("motion", "sensor", "binary_sensor", "display", "touchscreen", "light", "output",
             "stepper", "audio_dac", "audio_adc", "microphone", "speaker", "time", "canbus")
_SETTINGS = ("switch", "text_sensor", "number", "select", "button")
# These name an appliance's wire protocol, not a part on a bench.
_APPLIANCE = ("climate", "water_heater", "cover", "lock", "valve", "alarm_control_panel", "fan")
_NOISE = {"data_rate", "spi_mode", "psram_dma", "release_device", "setup_priority", "lambda",
          "pages", "name", "id", "icon", "internal", "disabled_by_default", "filters"}
# Fields every sensor, display or component has; a part's own are the rest.
_GENERIC = {"core", "i2c", "spi", "uart", "one_wire", "esphome"}
# Every option links its page; the ones under "Configuration variables" do
# so by the page's title, the others by a section heading.
_TITLE_RE = re.compile(r"\[([^\]]+)\]\((https://esphome\.io/components/[^)#]+)#configuration-variables")
# What ESPHome says when a part fixes its UART's settings.
_UART_RE = re.compile(r"requires (baud rate|parity) (\w+) for the uart")


class Deferred(Exception):
    """The schema leaves something open that only a person can settle."""


class Schema:
    """ESPHome's published schema files, with `extends` resolved."""

    def __init__(self, files: dict[str, dict]) -> None:
        self._keys = {key: block for data in files.values() for key, block in data.items()
                      if isinstance(block, dict)}

    @classmethod
    def load(cls, version: str, path: Path | None = None) -> Schema:
        if path and path.is_dir():
            return cls({p.stem: json.loads(p.read_text()) for p in path.rglob("*.json")})
        # The host answers urllib's default User-Agent with a 403.
        request = urllib.request.Request(SCHEMA_URL.format(version=version),
                                         headers={"User-Agent": "esphome-absorb/1.0"})
        raw = path.read_bytes() if path else urllib.request.urlopen(request, timeout=60).read()
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            return cls({Path(n).stem: json.loads(z.read(n)) for n in z.namelist() if n.endswith(".json")})

    def integrations(self) -> set[str]:
        return {k.split(".")[0] for k in self._keys}

    def platforms(self, name: str) -> dict[str, dict]:
        """domain -> CONFIG_SCHEMA; the integration's own config is ''."""
        out = {}
        for key, block in self._keys.items():
            base, _, domain = key.partition(".")
            config = (block.get("schemas") or {}).get("CONFIG_SCHEMA")
            if base == name and isinstance(config, dict):
                out[domain] = config
        return out

    def is_expander(self, name: str) -> bool:
        return "pin" in self._keys.get(name, {})

    def _generic(self, base: str) -> bool:
        """A schema every part of a kind extends (`sensor`, `display`),
        as opposed to one integration's shared base (`bme280_base`)."""
        return base in _GENERIC or "platforms" in self._keys.get(base, {}) or bool(
            self._keys.get(base, {}).get("components"))

    def own_vars(self, config: dict) -> dict[str, dict]:
        return self.all_vars(config, own=True)

    def all_vars(self, config: dict, _seen: frozenset[str] = frozenset(), *, own: bool = False) -> dict[str, dict]:
        schema = config.get("schema")
        if not isinstance(schema, dict):
            return {}
        out: dict[str, dict] = {}
        for ref in schema.get("extends") or []:
            base, _, name = ref.rpartition(".")
            parent = (self._keys.get(base, {}).get("schemas") or {}).get(name)
            if ref not in _seen and isinstance(parent, dict) and not (own and self._generic(base)):
                out.update(self.all_vars(parent, _seen | {ref}, own=own))
        for key, spec in (schema.get("config_vars") or {}).items():
            out[key] = {**out.get(key, {}), **spec}
        return out


@dataclass
class Draft:
    id: str
    name: str
    category: str
    url: str
    buses: list[str]
    pins: list[tuple[str, str]]
    template: str
    params: dict[str, dict]
    use_cases: list[str]
    optional_pins: list[str] = field(default_factory=list)
    # Filled in from what `esphome config` demanded.
    uart: dict[str, str] = field(default_factory=dict)
    needs_display: bool = False


def _buses(variables: dict[str, dict]) -> dict[str, str]:
    """config key -> bus type."""
    return {k: _BUS_TYPES[v["use_id_type"]] for k, v in variables.items()
            if v.get("use_id_type") in _BUS_TYPES}


def is_part(schema: Schema, name: str) -> bool:
    for config in schema.platforms(name).values():
        v = schema.all_vars(config)
        if _buses(v) or any(s.get("type") == "pin" for s in v.values()):
            return True
    return False


def referenced(templates: Iterable[str]) -> set[str]:
    """Integrations a set of component templates names."""
    out: set[str] = set()
    for t in templates:
        out |= set(re.findall(r"platform:\s*([a-z0-9_]+)", t))
        out |= set(re.findall(r"^([a-z0-9_]+):", t, re.MULTILINE))
    return out


def _words(key: str) -> str:
    return " ".join(w if w.isdigit() else w.capitalize() for w in key.split("_"))


def _param(spec: dict, key: str) -> dict:
    kind = spec.get("type")
    out: dict = {"type": {"boolean": "boolean", "integer": "integer"}.get(kind, "string")}
    if kind == "enum":
        out["enum"] = list(spec.get("values") or {})
    if key == "address" and str(spec.get("default", "")).isdigit():
        out["default"] = f"0x{int(spec['default']):02X}"
    elif spec.get("default") not in (None, ""):
        out["description"] = f"ESPHome default: {spec['default']}"
    return out


def _simple(spec: dict) -> bool:
    """A scalar a param can carry."""
    if spec.get("is_list") or spec.get("type") in ("trigger", "pin", "use_id", "typed", "registry"):
        return False
    if spec.get("type") == "schema":
        inner = spec.get("schema") or {}
        return not inner.get("config_vars") and bool(inner.get("extends")) and all(
            e.startswith("core.positive_time_period") for e in inner["extends"])
    return True


class _Builder:
    def __init__(self, schema: Schema, name: str) -> None:
        self.schema, self.name = schema, name
        self.buses: list[str] = []
        self.pins: dict[str, str] = {}
        self.params: dict[str, dict] = {}
        self.optional_pins: list[str] = []
        self.use_cases: list[str] = []
        self.ids: dict[str, str] = {}  # C++ class -> the id that has it

    def body(self, config: dict, indent: str, comp_id: str, *, platform: str) -> tuple[list[str], int]:
        """(template lines, entities named) for one config block."""
        if config.get("type") == "typed" or "types" in config:
            raise Deferred("its config is a choice between types")
        variables, own = self.schema.all_vars(config), self.schema.own_vars(config)
        lines, entities = [f"{indent}id: {comp_id}"], 0
        for key, spec in variables.items():
            if key != "id" and spec.get("use_id_type") in self.ids:
                lines.append(f"{indent}{key}: {self.ids[spec['use_id_type']]}")
        id_type = variables.get("id", {}).get("id_type") or {}
        for cls in (id_type.get("class"), *(id_type.get("parents") or [])):
            if cls and cls.startswith(f"{self.name}::"):
                self.ids.setdefault(cls, comp_id)
        for key, bus in _buses(variables).items():
            lines.append(f"{indent}{key}: {{{{ bus.id }}}}")
            if bus not in self.buses:
                self.buses.append(bus)
        if "name" in variables:
            lines.append(f'{indent}name: "{{{{ label }}}}"')
            entities += 1
            self._use_case(own.get("device_class", {}).get("default"))
        for key, spec in variables.items():
            required = spec.get("key") == "Required"
            if spec.get("type") == "pin":
                if spec.get("is_list"):
                    if required:
                        raise Deferred(f"`{key}` takes a list of pins")
                elif required or key == "cs_pin":
                    lines.append(f"{indent}{key}: {{{{ pins.{self._pin(key, spec)} | tojson }}}}")
                elif key in own:
                    self.optional_pins.append(key)
            elif required and key not in ("id", "name") and spec.get("use_id_type") not in self.ids:
                if spec.get("type") == "enum" and spec.get("values") and not spec.get("is_list"):
                    values = list(spec["values"])
                    self._add_param(key, {
                        "type": "string", "enum": values, "default": values[0],
                        "description": "ESPHome requires this; the default is only its first value."})
                    lines.append(f"{indent}{key}: {{{{ params.{key} | default({values[0]!r}) | tojson }}}}")
                else:
                    raise Deferred(f"`{platform}{key}` needs a value the schema does not give")
        if "address" in own:
            param = _param(own["address"], "address")
            if "default" in param:
                self._add_param("address", param)
                lines.append(f"{indent}address: {{{{ params.address | default({param['default']!r}) }}}}")
        for key, spec in own.items():
            # A param named like a dict method resolves to the method in Jinja.
            if (key in _NOISE or key == "address" or hasattr(dict, key) or key.startswith("on_") or spec.get("key") != "Optional"
                    or not _simple(spec)):
                continue
            self._add_param(key, _param(spec, key))
            lines += [f"{indent[2:]}{{%- if params.{key} is defined %}}",
                      f"{indent}{key}: {{{{ params.{key} | tojson }}}}",
                      f"{indent[2:]}{{%- endif %}}"]
        for key, spec in own.items():
            if spec.get("type") != "schema" or spec.get("is_list") or spec.get("key") == "GeneratedID":
                continue
            inner = self.schema.all_vars(spec)
            if "name" not in inner:
                continue
            for k, s in inner.items():
                if s.get("key") == "Required" and k not in ("id", "name"):
                    raise Deferred(f"`{platform}{key}.{k}` needs a value the schema does not give")
            own_inner = self.schema.own_vars(spec)
            self._use_case(own_inner.get("device_class", {}).get("default") or key)
            lines += [f"{indent}{key}:", f"{indent}  id: {{{{ id }}}}_{key}",
                      f'{indent}  name: "{{{{ label }}}} {_words(key)}"']
            entities += 1
        return lines, entities

    def _pin(self, key: str, spec: dict) -> str:
        role = key.removesuffix("_pin").upper()
        modes = spec.get("modes") or []
        kind = "spi_cs" if key == "cs_pin" else "digital_in" if modes == ["input"] else "digital_out"
        self.pins[role] = kind
        return role

    def _add_param(self, key: str, spec: dict) -> None:
        if self.params.get(key, spec) != spec:
            raise Deferred(f"`{key}` means different things on two platforms")
        self.params[key] = spec

    def _use_case(self, word: str | None) -> None:
        if word and word not in self.use_cases and not re.search(r"\d", word):
            self.use_cases.append(word)


def draft(schema: Schema, name: str) -> Draft:
    """Raises Deferred when the schema alone can't settle the part."""
    platforms = schema.platforms(name)
    domains = [d for d in platforms if d]
    if schema.is_expander(name):
        raise Deferred("an I/O expander: its pin count and pin-block key are not in the schema")
    chosen = [d for d in _READINGS if d in domains]
    if not chosen:
        if any(d in domains for d in _APPLIANCE):
            raise Deferred("an appliance protocol, not a part")
        chosen = [d for d in _SETTINGS if d in domains]
    if not chosen:
        raise Deferred("no entity to emit: the schema gives it no sensor, display or output platform")

    b = _Builder(schema, name)
    lines: list[str] = []
    hub = platforms.get("")
    if hub is not None:
        body, _ = b.body(hub, "  ", "{{ id }}", platform="")
        lines += [f"{name}:", *body]
    entities, last = 0, None
    for i, domain in enumerate(chosen):
        config = platforms[domain]
        variables = schema.all_vars(config)
        own_id = "{{ id }}" if hub is None and i == 0 else f"{{{{ id }}}}_{domain}"
        try:
            body, n = b.body(config, "    ", own_id, platform=f"{domain}.")
        except Deferred as e:
            last = e
            continue
        if domain == "display":
            b._add_param("lambda_", {"type": "string", "description": "ESPHome display lambda (C++)."})
            body += ["  {%- if params.lambda_ is defined %}", "    lambda: {{ params.lambda_ | tojson }}",
                     "  {%- endif %}"]
        if "id" not in variables:
            body = body[1:]
        if domain in _READINGS and not n and domain in ("sensor", "binary_sensor"):
            continue
        entities += 1
        first, rest = body[0], body[1:]
        lines += [f"{domain}:", f"  - platform: {name}", first, *rest]
    if not entities:
        raise last or Deferred("its platforms name no entity")
    if not b.buses and not b.pins:
        raise Deferred("no pin is required, so the schema does not say how it is wired")
    if len(b.buses) > 1:
        raise Deferred(f"it takes more than one bus ({', '.join(b.buses)})")

    title, url = _title(platforms, name)
    category = next(d for d in chosen if f"{d}:" in lines)
    b._use_case(category)
    pins = [("VCC", "power"), ("GND", "ground")]
    for bus in b.buses:
        pins += [p for p in _BUS_PINS[bus] if not (bus == "spi" and category == "display" and p[0] == "MISO")]
    pins += b.pins.items()
    return Draft(name, title, category, url, b.buses, pins, "\n".join(lines) + "\n", b.params,
                 b.use_cases, sorted(set(b.optional_pins)))


def _title(platforms: dict[str, dict], name: str) -> tuple[str, str]:
    """The ESPHome docs page's title and address, or the id in capitals."""
    stem = name.split("_")[0]
    own = [f for f in _TITLE_RE.findall(json.dumps(platforms, ensure_ascii=False)) if stem in f[1]]
    title, url = own[0] if own else (name.upper().replace("_", " "), "")
    if stem not in re.sub(r"[^a-z0-9]", "", title.lower()):
        title = f"{title} ({name})"
    elif name.endswith(("_i2c", "_spi")):
        title = f"{title} ({name[-3:].upper()})"
    return " ".join(title.split()), url.rstrip("/")


def render_yaml(d: Draft, version: str) -> str:
    def dump(obj: object) -> str:
        return yaml.safe_dump(obj, sort_keys=False, allow_unicode=True, width=100)

    notes = ["Drafted from ESPHome's schema, which has no electrical data. Check the supply "
             "voltage, logic level and pull-ups against the datasheet before wiring it."]
    if d.uart:
        notes.append("Set its UART bus to " + ", ".join(f"{k.replace('_', ' ')} {v}" for k, v in d.uart.items())
                     + "; ESPHome refuses any other.")
    if d.needs_display:
        notes.append("ESPHome needs a display in the same design.")
    if d.optional_pins:
        notes.append(f"ESPHome also takes {', '.join(d.optional_pins)}, which this entry does not expose.")
    head = dump({"id": d.id, "name": d.name, "category": d.category, "use_cases": d.use_cases,
                 "unverified": ["electrical", "kicad"]})
    pins = "\n".join(f"  - {{role: {r}, kind: {k}}}" for r, k in d.pins)
    template = "\n".join("    " + ln if ln else "" for ln in d.template.rstrip("\n").split("\n"))
    parts = [
        f"# Drafted by scripts/esphome_absorb.py from ESPHome {version}'s schema.\n"
        + (f"# {d.url}\n" if d.url else "") + head,
        f"electrical:\n  pins:\n{pins}\n",
        f"esphome:\n  required_components: [{', '.join(json.dumps(b) if b == '1wire' else b for b in d.buses)}]\n"
        f"  yaml_template: |\n{template}\n",
    ]
    if d.params:
        parts.append(dump({"params_schema": d.params}))
    parts.append(dump({"notes": " ".join(notes)}))
    return "\n".join(parts)


def esphome_config(d: Draft, version: str, workdir: Path) -> tuple[str, str]:
    """(component YAML, "") when the draft passes the component gate and
    `esphome config`, otherwise ("", what was wrong). UART settings and a
    display ESPHome asks for are supplied and noted on the entry."""
    import check_examples as ce

    from wirestudio.library import default_library
    from wirestudio.library.check import check_component_yaml, synthetic_design

    while True:
        text = render_yaml(d, version)
        library = default_library()
        report = check_component_yaml(text, library)
        if not report.ok:
            return "", report.errors[0]
        library.register(report.component)
        design = synthetic_design(report.component, library, on_buses=True)
        for bus in design.buses:
            if bus.type == "uart":
                bus.baud_rate = int(d.uart.get("baud_rate", bus.baud_rate))
                bus.parity = d.uart.get("parity", bus.parity)
        if d.needs_display:
            design = _with_display(design)
        ok, output = ce._check_design(f"component-{d.id}", design, library, workdir, "config")
        if ok:
            return text, ""
        wanted = {k.replace(" ", "_"): v for k, v in _UART_RE.findall(output)}
        if wanted and not wanted.items() <= d.uart.items():
            d.uart.update(wanted)
        elif "requires component display" in output and not d.needs_display:
            d.needs_display = True
        else:
            return "", f"esphome config: {_reason(output)}"


def _with_display(design):
    """The design plus an I2C OLED, for a part that needs some display."""
    raw = design.model_dump(exclude_none=True)
    bus = next((b for b in raw["buses"] if b["type"] == "i2c"), None)
    if bus is None:
        bus = {"id": "i2c0", "type": "i2c", "sda": "GPIO21", "scl": "GPIO22"}
        raw["buses"].append(bus)
    raw["components"].append({"id": "panel", "library_id": "ssd1306", "label": "Panel", "params": {}})
    raw["connections"] += [
        {"component_id": "panel", "pin_role": role, "target": {"kind": "bus", "bus_id": bus["id"]}}
        for role in ("SDA", "SCL")]
    return type(design).model_validate(raw)


def _reason(output: str) -> str:
    lines = [t for ln in output.splitlines() if (t := ln.strip()) and t != "Failed config"
             and ": [source" not in t and not t.startswith(("INFO", "WARNING"))]
    # ESPHome prints the offending config around its message; the message is
    # the sentence.
    return next((t for t in lines if t.endswith(".")), lines[0] if lines else "failed with no output")[:200]


@dataclass
class Ledger:
    skip: dict[str, str]
    deferred: dict[str, str]

    @classmethod
    def load(cls, path: Path) -> Ledger:
        raw = yaml.safe_load(path.read_text()) or {}
        return cls(dict(raw.get("skip") or {}), dict(raw.get("deferred") or {}))

    def save(self, path: Path) -> None:
        """Rewrites `deferred:` alone; `skip:` keeps its comments."""
        head = re.split(r"^deferred:", path.read_text(), flags=re.MULTILINE)[0].rstrip("\n")
        body = "".join(f"  {k}: {json.dumps(v, ensure_ascii=False)}\n" for k, v in sorted(self.deferred.items()))
        path.write_text(f"{head}\n\ndeferred:{' {}' if not body else ''}\n{body}")


@dataclass
class Plan:
    new: list[str]
    backlog: list[str]
    retry: list[str]


def plan(schema: Schema, pinned: set[str], covered: set[str], ledger: Ledger) -> Plan:
    open_ = sorted(n for n in schema.integrations()
                   if n not in covered and n not in ledger.skip and is_part(schema, n))
    fresh = [n for n in open_ if n not in ledger.deferred]
    return Plan([n for n in fresh if n not in pinned], [n for n in fresh if n in pinned],
                [n for n in open_ if n in ledger.deferred])


def attempt(schema: Schema, names: list[str], version: str) -> tuple[dict[str, str], dict[str, str]]:
    """(id -> yaml text, id -> why not)."""
    drafts: list[Draft] = []
    added: dict[str, str] = {}
    failed: dict[str, str] = {}
    for name in names:
        try:
            drafts.append(draft(schema, name))
        except Deferred as e:
            failed[name] = str(e)
    with tempfile.TemporaryDirectory() as tmp, ThreadPoolExecutor(os.cpu_count() or 2) as pool:
        results = list(pool.map(lambda d: esphome_config(d, version, Path(tmp)), drafts))
    for d, (text, problem) in zip(drafts, results):
        if problem:
            failed[d.id] = problem
        else:
            added[d.id] = text
    return added, failed


def examples_pass(version: str) -> bool:
    """Runs the example gate and, when it passes, files the verdicts where
    the support table reads them, in place of an older patch release's."""
    import check_examples as ce

    result = SUPPORT / f"{version}.json"
    if ce.main(["--json", str(result)]) != 0:
        result.unlink(missing_ok=True)
        return False
    for other in SUPPORT.glob(f"{version.rpartition('.')[0]}.*.json"):
        if other != result:
            other.unlink()
    return True


def move_pin(old: str, new: str, names: list[str]) -> None:
    import esphome_support as es

    VERSION_FILE.write_text(new + "\n")
    for doc in ("README.md", "CONTRIBUTING.md"):
        path = REPO_ROOT / doc
        path.write_text(path.read_text().replace(f"=={old}", f"=={new}"))
    comments = [ln for ln in INTEGRATIONS.read_text().splitlines() if ln.startswith("#")]
    comments[-1] = f"# esphome=={new}"
    INTEGRATIONS.write_text("\n".join([*comments, *names]) + "\n")
    es.main([])


def changelog(added: dict[str, str], old: str, new: str) -> str:
    out = ""
    if added:
        ids = ", ".join(f"`{i}`" for i in sorted(added))
        out += (f"- **{len(added)} components drafted from ESPHome {new}'s schema**, marked\n"
                "  `unverified:` until their electrical and KiCad data is filled in:\n"
                + textwrap.fill(ids, 72, initial_indent="  ", subsequent_indent="  ",
                                break_on_hyphens=False) + ".\n")
    if old != new:
        out += f"- **ESPHome pin moved from {old} to {new}**; every bundled example\n  validates on it.\n"
    return out


def summary(added: dict[str, str], failed: dict[str, str], left: int, old: str, new: str) -> str:
    lines = []
    if old != new:
        lines += [f"Moves the ESPHome pin from {old} to {new}. Every bundled example validates on it.", ""]
    lines += [f"Adds {len(added)} components drafted from ESPHome {new}'s schema. Each passes "
              "`component_check` and `esphome config`; none has been compiled or run on hardware.", "",
              "They are marked `unverified: [electrical, kicad]`: usable for ESPHome YAML, with a "
              "warning on any design that uses one, and left out of the schematic, PCB and BOM until "
              "someone fills those blocks in from the datasheet and removes the marker.", "",
              "To keep one out for good, delete its file here and add it to `skip:` in "
              "`scripts/esphome_absorb.yaml`.", ""]
    for cid, text in sorted(added.items()):
        lines.append(f"- `{cid}`: {yaml.safe_load(text)['name']}")
    if failed:
        lines += ["", f"<details><summary>Not drafted ({len(failed)}), recorded in "
                  "scripts/esphome_absorb.yaml</summary>", ""]
        lines += [f"- `{k}`: {v}" for k, v in sorted(failed.items())]
        lines += ["", "</details>"]
    lines += ["", f"Backlog still to try: {left}."]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--write", action="store_true", help="add the drafts, update the ledger and move the pin")
    ap.add_argument("--limit", type=int, default=25, help="fill the run up to this many with backlog parts")
    ap.add_argument("--retry", action="store_true", help="try the deferred parts again as well")
    ap.add_argument("--only", help="print the draft for one integration and its verdict")
    ap.add_argument("--schema", type=Path, help="a schema.zip or unpacked directory instead of a download")
    ap.add_argument("--summary", type=Path, help="write the pull request body here")
    args = ap.parse_args(argv)

    from importlib.metadata import version as installed
    import pkgutil

    import esphome.components as ec

    from wirestudio.library import default_library

    version, pin = installed("esphome"), VERSION_FILE.read_text().strip()
    schema = Schema.load(version, args.schema)
    if args.only:
        d = draft(schema, args.only)
        with tempfile.TemporaryDirectory() as tmp:
            _, problem = esphome_config(d, version, Path(tmp))
        print(render_yaml(d, version))
        print(problem or "passes component_check and esphome config", file=sys.stderr)
        return bool(problem)

    if args.write and version != pin and not examples_pass(version):
        print(f"bundled examples fail on ESPHome {version}; nothing changed", file=sys.stderr)
        return 1
    names = sorted(m.name for m in pkgutil.iter_modules(ec.__path__))
    pinned = {ln for ln in INTEGRATIONS.read_text().splitlines() if ln and not ln.startswith("#")}
    components = default_library().list_components()
    covered = referenced(c.esphome.yaml_template for c in components) | {c.id for c in components}
    ledger = Ledger.load(LEDGER)
    p = plan(schema, pinned, covered, ledger)
    backlog = p.backlog[:max(0, args.limit - len(p.new))]
    added, failed = attempt(schema, p.new + backlog + (p.retry if args.retry else []), version)
    body = summary(added, failed, len(p.backlog) - len(backlog), pin, version)
    print(body)
    if args.summary:
        args.summary.write_text(body)
    if not args.write:
        return 0

    import coverage_matrix
    from promote_library import add_changelog

    for cid, text in added.items():
        (COMPONENTS / f"{cid}.yaml").write_text(text)
        ledger.deferred.pop(cid, None)
    ledger.deferred.update(failed)
    ledger.save(LEDGER)
    if version != pin:
        move_pin(pin, version, names)
    if line := changelog(added, pin, version):
        add_changelog(REPO_ROOT / "CHANGELOG.md", line)
    return coverage_matrix.main([])


if __name__ == "__main__":
    sys.exit(main())
