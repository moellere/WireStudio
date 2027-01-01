# wirestudio documentation

Agent-driven hardware design tool for microcontroller devices.
Describe a goal (or pick parts); get firmware for ESPHome, Tasmota,
WLED, LoRaWAN, Meshtastic, CircuitPython or MicroPython, an ASCII
wiring diagram, a schematic and PCB, an enclosure, and a BOM.

## Documentation

- [User guide](user_guide.md) — the Web UI, inspector, header actions,
  the HTTP API, and the bundled examples. The CLI is in the
  [README](../README.md#quickstart).
- [Deployment](deployment.md) — self-host with Docker or Kubernetes.
- [Integrations](integrations.md) — the agent, fleet handoff, enclosure
  search, and KiCad export, plus the env vars that gate each.
- [MCP server](mcp.md) — drive the studio from Claude Code / Desktop
  over the Model Context Protocol.
- [Library reference](library.md) — every board and component shipped
  in the library.
- [Library coverage](library-coverage.md) — which library entries are
  exercised by a bundled example.
- [ESPHome support](esphome-support.md) — which ESPHome releases the
  output validates on, and the component behind any failure.
- [Workbench integration](workbench.md) — hardware-truth layer on an
  Embedded AI Harness: remote flash and headless LoRaWAN bring-up
  (shipped), capability map, later phases, constraints.
- [Roadmap to 1.0](roadmap.md) — what 1.0 promises, what has to land,
  what is left out.
- [Design decisions](architecture.md) — the decisions every change is
  held to, and why.
- [design.json reference](design-schema.md) — every field of the
  document, generated from the schema.
- [Hardware integration spec](integration_spec.md) — what a board or
  component file carries, how each block is used, and what an entry is
  checked against.
- [Intent-to-device](intent-to-device.md) — the `automations` block:
  triggers, actions, transforms, and how they lower to ESPHome.
- [1.0 release notes](release-notes-1.0.md) — what 1.0 promises and
  what changes for an upgrade.

## Architecture

```
   design.json  ── single source of truth (JSON-Schema-validated)
        │
        ▼
  ┌─ wirestudio.model         pydantic models mirroring the schema
  ├─ wirestudio.library       loads boards/ + components/ YAML (bundled + user dir);
  │                           component check gate, per-block electrical rules
  ├─ wirestudio.generate      design + library → ESPHome YAML + ASCII
  ├─ wirestudio.targets       generation targets: esphome (wraps generate), lorawan, tasmota, wled
  ├─ wirestudio.csp           pin solver + port-compatibility checker
  ├─ wirestudio.recommend     deterministic capability ranking
  ├─ wirestudio.seed          board onboard-peripheral auto-placement
  ├─ wirestudio.intent        automation (trigger/action) validation + lowering, melody map;
  │                           display-content (`show`) lowering in wirestudio.generate
  ├─ wirestudio.inventory     owned-parts inventory: library components/modules
  │                           plus discrete `part` records (MPN + specs); BOM check,
  │                           substitutes, pick list, JLCPCB-priced buy list
  ├─ wirestudio.agent         Claude tool-using agent + session store
  ├─ wirestudio.designs       file-backed designs/<id>.json store
  ├─ wirestudio.fleet         fleet-for-esphome HTTP client
  ├─ wirestudio.esphome_dashboard  ESPHome Device Builder client + in-process compile jobs
  ├─ wirestudio.enclosure     parametric OpenSCAD + Thingiverse search
  ├─ wirestudio.kicad         SKiDL schematic emitter, PCB emit/route, .kicad_sym importer
  ├─ wirestudio.jlcpcb        fab outputs (BOM / CPL / Gerber + drill)
  ├─ wirestudio.mcp           MCP server over the agent tool surface
  └─ wirestudio.api           FastAPI HTTP layer (mounts everything above, plus the
                              meshtastic, circuitpython + micropython firmware proxies)
                          serve.py adds the production wrapper:
                          API at /api/*, web bundle at /
```

Generators are pure functions of `design.json` + the static library — no
artifact-to-document round-trips. Library files in `wirestudio/library/components/`
carry the electrical metadata ESPHome doesn't (pin roles, voltage ranges,
current draw, decoupling caps, pull-up requirements) plus a Jinja2 template
that renders the ESPHome YAML for that component, an `enclosure:` block
the OpenSCAD generator reads, and a `kicad:` block the schematic exporter
reads.

## Layout

```
wirestudio/              python package — see Architecture above for the module map
wirestudio/schema/       JSON Schema for design.json (source of truth)
wirestudio/library/      board + component manifests (electrical, ESPHome, enclosure, kicad)
wirestudio/targets/      generation targets: esphome + lorawan (firmware gen, ChirpStack, compile) + tasmota (device template)
wirestudio/examples/     bundled design.json files (every one pinned by goldens)
web/                     React 19 + Vite + Tailwind v4 SPA
tests/                   pytest + golden artifacts; vitest tests under web/src
deploy/                  k8s.yaml, docker-compose.yml, nginx.conf for self-hosting
Dockerfile               multi-stage build for the published GHCR image
.github/workflows/       GHA workflow that publishes ghcr.io/.../wirestudio
scripts/                 CI gates (examples, ERC, PCB, enclosures, coverage) and firmware build helpers
docs/                    this documentation
CHANGELOG.md             per-release feature deltas
START.md                 how to resume work, and where things are
CLAUDE.md                working conventions for both Claude and humans
CONTRIBUTING.md          substantive bar a change has to clear (the YAML gate, etc.)
```

## Roadmap

The tier on each entry below mirrors its row in the README status
table, which is the contract; where they differ, the README is right.

The path from here to 1.0 is in [`roadmap.md`](roadmap.md). What
follows is the per-area status, ordered by how much it raises the
floor on whether the studio is actually useful. Per-release deltas
live in [`CHANGELOG.md`](../CHANGELOG.md); the design decisions in
[`architecture.md`](architecture.md).

**Priority 1 — YAML production correctness.** *Active.* The single
non-negotiable bar: every artifact the studio emits round-trips
through upstream `esphome config`. Shipped: the `esphome config` CI
gate over every bundled example; a weekly `esphome compile` smoke;
the component-coverage matrix ([`library-coverage.md`](library-coverage.md))
with a `--strict` no-regression gate holding **zero unexplained gaps** —
every board and every component but two is exercised (esphome examples,
or the lorawan firmware build for radio boards); the two exceptions,
`axp192` and `battery_adc`, are permanent baseline entries, since the
T-Beam's PMIC and the Heltec battery divider are board properties with
no standalone ESPHome platform, materialized by the generators rather
than named by any example — see
[`library-coverage.md`](library-coverage.md) for the live counts; a
pinned ESPHome version called out in the README + workflow; an
[`esphome-matrix`](../.github/workflows/esphome-matrix.yml) compatibility
report that runs the gate across the pin + latest stables so a pin bump
is evidence-driven; CONTRIBUTING.md establishes the gate as the merge
bar. Next: attribute matrix failures to specific components so support
can be stated per ESPHome release.

**Priority 2 — Wiring schema correctness.** *Verified.* SKiDL
emitter, 100% library `kicad:` coverage, and a `.kicad_sym` symbol
importer (`python -m wirestudio.kicad.import`) shipped. The
[`kicad-schematic`](../.github/workflows/kicad-schematic.yml) gate runs
every bundled example's SKiDL script against the pinned upstream KiCad
symbol libraries and fails the PR unless it builds a netlist with no
unresolved symbols or pins; parts KiCad ships no stock symbol for
render as labeled generic headers. The
[`kicad-render`](../.github/workflows/kicad-render.yml) gate carries the
pipeline the rest of the way — SKiDL script → `.kicad_sch` →
`kicad-cli sch export svg` on real KiCad 8 — catching what only
kicad-cli's parser sees (schematic grammar, embedded `lib_symbols`,
toolchain env), which the netlist gate cannot. The same job now runs
`kicad-cli sch erc` on the rendered schematics
([`scripts/check_erc.py`](../scripts/check_erc.py)): KiCad's own
judgement of the wiring, held to a baseline
([`erc_baseline.yaml`](../scripts/erc_baseline.yaml)) of the three
violation types the writer cannot avoid, each with its reason: inputs
reached through a passive generic header (`pin_not_driven`), onboard
parts on GPIOs no header breaks out (`global_label_dangling`), and
SPI's shared MISO (`pin_to_pin`). The sheet is checked inside a project
whose `sym-lib-table` names the pinned symbol libraries. A stale-entry
rule shrinks the list as the writer improves. Anything else, an output
driving an output, two drivers on one net, fails the PR.
`POST /design/kicad/erc` runs the same check on demand. Next:
pin-solver property tests on randomized designs; compatibility-checker
fuzzing.

**Priority 3 — Enclosures.** *Verified.* Parametric OpenSCAD
generator + Thingiverse search relay shipped. The
[`enclosure-render`](../.github/workflows/enclosure-render.yml) gate
renders every enclosure-capable board's `.scad` through real OpenSCAD
and fails the PR unless it produces a non-empty, manifold solid. The
generator drives [YAPP_Box](https://github.com/mrWheel/YAPP_Box)
(pinned, inlined): base and lid, ridge, snap joins. The `wall-panel` example was printed in PETG through
print-warden and fitted to its board and parts (2026-11-12 to 11-13).
Next: more boards' `enclosure:` metadata.

<img src="images/wall-panel-front.jpg" width="320" alt="The wall-panel enclosure closed: PIR lens, OLED window and encoder knob on the lid">
<img src="images/wall-panel-open.jpg" width="320" alt="The wall-panel enclosure open: OLED and encoder module and HC-SR501 on the lid, YD-ESP32-23 in the face-down cradle, DHT22 behind the base vents">

*The `wall-panel` example as built: PIR, OLED and encoder on the lid;
the YD-ESP32-23 in its cradle and the DHT22 at the vents in the base.*

**Priority 4 — PCB layout.** *Verified (routed).* Shipped in three
steps: the footprint-coverage gate (every component + board names a
real KiCad footprint that resolves in the pinned libraries, 0.13), the
`.kicad_pcb` emit (footprints placed, pads bound to nets, `Edge.Cuts`
outline, 0.14), and the fab outputs (BOM / CPL / Gerber + drill via
`/design/fab/*`, packaged for JLCPCB upload, 0.15). The
[`pcb-layout`](../.github/workflows/pcb-layout.yml) gate proves every
bundled example emits a structurally sound board, and
[`pcb-drc`](../.github/workflows/pcb-drc.yml) opens each board in real
KiCad and runs DRC (unrouted airwires expected). The Freerouting
autoroute step now closes the routing gap:
`python -m wirestudio.kicad.route` runs board → Specctra DSN (pcbnew
bridge) → `freerouting.jar` → SES import, and the
[`pcb-route`](../.github/workflows/pcb-route.yml) gate holds
representative examples to the routed bar (copper present, zero
unconnected items, routed DRC clean). Routing is surfaced everywhere the
board is: `POST /design/kicad/route` (SSE), the `route_pcb` MCP/agent
tool, the web UI's Autoroute section, `?route=true` on the fab exports,
and the `-pcb` image variant that carries the toolchain. A route
reports KiCad's DRC of the result, takes a via cost and keepout
rectangles, and fills the board's GND pour on the bottom layer.

**Tasmota target (0.22).** *Verified.* Emits a Tasmota device template --
a pure mapping of solved pins to Tasmota GPIO function ids -- via
`POST /tasmota/template`, the target seam, and
`python -m wirestudio.targets.tasmota`. Function ids and per-chip
template layouts are sourced from `tasmota_template.h`; unit tests pin
the Sonoff S31 convention for the smart-plug example. Library
components opt in with a `tasmota:` block; I2C sensors ride the bus
pins via Tasmota autodetection, and UART-attached parts (MH-Z19,
PMS5003, LD2410, CSE7766) map their bus pins to the matching Tx/Rx
functions. ESP8266 D-labels resolve to real GPIO numbers.

**WLED target.** *Verified.* Emits the hardware section of WLED's
`cfg.json` -- LED outputs, buttons, the IR receiver, the relay and the
bus pins -- via `POST /wled/cfg`, the target seam and
`python -m wirestudio.targets.wled`. That is WLED's runtime tier: a
stock release image reads it at boot, so a design of those parts needs
no build. Components opt in with a `wled:` block (`kind`, pin roles,
bus type codes keyed by the chipset param); keys and codes come from
`wled00/const.h` and `cfg.cpp`, and goldens pin four examples.
Sensors are WLED usermods, the compile-in tier: a `usermod` block
names the usermod, its build flag, libraries, pin defines and the `um`
settings it reads from `cfg.json`; `build_platformio_override` emits
the environment that compiles them into the pinned release (v0.15.2,
build-flag form), and `wled_build` clones the release and runs
`pio run` behind `POST /wled/compile`, streamed, with the artifact
cached by a hash of the override. The `wled-firmware` workflow builds
the bundled usermod example against the release.

**Meshtastic flashing (0.23).** *Verified.* The unified flash dialog
fetches the official Meshtastic release factory image through the
server proxy (`GET /meshtastic/firmware`, board-to-variant map for
Heltec V2/V3/V4, T-Beam, TTGO LoRa32) and flashes it at 0x0 over the
same WebSerial path. Not a target plugin -- devices run stock firmware,
nothing is generated from the design.

**Meshtastic config push.** *Verified* (against a fake device; not on hardware nightly). After the flash (or against any
node already on a serial port) the dialog pushes region, modem preset,
owner names and the primary channel as protobufs through
`@meshtastic/core` over `@meshtastic/transport-web-serial`, reusing the
port the flash session hands back so there is no second port picker.
The channel key is generated or pasted in the dialog and goes to the
device only; it is never written into the design. Defaults come from
the design (device name, a LoRaWAN region mapped to its Meshtastic
counterpart). A workbench-slot flash has no serial session to push
through; plug the node in and use *Configure connected node*.

**CircuitPython flashing (0.24).** *Verified.* The unified flash
dialog gains a CircuitPython framework: `GET /circuitpython/firmware`
proxies the official release image from downloads.circuitpython.org
(combined binary at 0x0, full erase), resolving the newest stable from
the adafruit/circuitpython releases API. Every ESP32/S3/C3/C6 board
maps to a verified build — exact where upstream has one, a
pin-compatible generic image otherwise (flagged in the status response
and warned about in the UI); ESP8266 has no CircuitPython port.
`GET /circuitpython/code` serves a starter code.py generated from the
board's library metadata (Vext power-up, LED blink, I2C scan, pin
listing) with save-to-CIRCUITPY and download buttons post-flash.

**CircuitPython codegen.** *Verified* (generated `code.py` parses; not run on hardware nightly). Full code.py generation from the
design — the LoRaWAN-fragment pattern applied to Python. 89 library
components carry a `circuitpython:` block (explicit imports, Adafruit
bundle deps, Jinja2 setup/loop fragments); the generator resolves
buses to busio objects, renders each component's wiring, lists the
bundle libraries to copy to CIRCUITPY/lib, and ast-validates the
output. `POST /circuitpython/code` returns {code, deps, warnings};
the flash dialog prefers design code over the board starter and
surfaces deps + unmapped-component warnings. Unmapped parts degrade
to a comment, never a broken file.

**Inventory and circuit building (0.33 -- 0.35).** *Verified.* The
library goes below the module level: a component may be a
**subcircuit** of discrete parts (`hbridge`, `hbridge_mosfet`, and five
building blocks -- `led_indicator`, `npn_low_side_driver`,
`mosfet_low_side_driver`, `voltage_divider`, `level_shifter`) whose
parts carry real KiCad symbols and footprints, parametric values, and
`requires:` ratings. One seam, `placed_parts`, feeds the schematic,
PCB, BOM, CPL and inventory check, so the same expansion prints
everywhere. Blocks declare `verify.checks` (LED current, base drive,
gate drive, divider) and `validate` runs them per instance; nothing is
simulated, and each block says what lies beyond its rules. The
**inventory** holds library modules and a drawer of discrete parts
(lenient CSV import); the check cross-references a design's BOM,
proposes same-package substitutes with caveats, accepts one as a
`part_override`, and ends in a pick list by location plus a buy list
priced on JLCPCB. Components are **authored in the studio** or by the
agent (`component_check` / `component_create`) into a user library
that overlays the bundled one. Proposals are ranked, not just listed:
a known-matching pinout and package first, then no marginal rating
(under 20% headroom on voltage or current, which is called out), then
quantity on hand, and each carries its headroom over the circuit's
need. *Use all suggested substitutes* (`POST
/design/inventory/apply-substitutions`, `apply_substitutions` on MCP)
accepts the best-ranked proposal on every short line at once, so a
board whose drawer is one part off is fixed in one click and the
check re-run shows the new BOM.

**Compile through an ESPHome dashboard.** *Verified.* A second build path
beside fleet-for-esphome: `ESPHOME_DASHBOARD_URL` points at the HA
add-on (port exposed) or a standalone ESPHome Device Builder (ESPHome 2026.6+); the push dialog and
the `esphome_dashboard_*` MCP tools write the YAML, start a compile,
stream the log and report the verdict with the same shapes as the
fleet path. The wire format (the Device Builder's WebSocket API) was validated against a live
ESPHome 2026.10.0 builder, with and without a password, and is isolated in one module;
see `docs/integrations.md`.

**MicroPython flashing + codegen.** *Verified.* The CircuitPython pattern
applied upstream. `GET /micropython/firmware` proxies the newest stable
micropython.org image for the board's chip: every ESP board in the library maps to
a generic port image (`ESP32_GENERIC`, `_S3`, `_C3`, `_C6`,
`ESP8266_GENERIC`, with the SPIRAM / FLASH_1M variants where the board
needs them), because MicroPython addresses pins by GPIO number and
nothing depends on a board-specific build; the site publishes no index,
so the version is read off the board's download page. `main.py` is
generated from the design over the `machine` API from per-component
`micropython:` fragments (89 components carry one, from GPIO in/out,
ADC and PWM through DHT, DS18B20, NeoPixel, SSD1306 and BME280); buses are `SoftI2C` / `SoftSPI` so the
same file runs on ESP32 and ESP8266. Drivers outside the firmware are
`mip` specs listed at the top of the file. The flash dialog pushes the
file through the raw REPL over the port the flash session hands back,
so no drive or IDE is involved. The workbench boot check knows the
banner. Unmapped components degrade to a comment, as with CircuitPython.

**Target backlog.** Deliberately deferred: generic Arduino/PlatformIO
scaffolds (per-driver maintenance sinkhole), Zephyr, Zigbee/Thread on
the C6.

**MCP tool surface — hardware gap (closed).** The design/KiCad/fab tools
used to stop at the artifact: an MCP client could produce a design and a
schematic, then had to hand off to HTTP to put it on a board. That
workaround was worse than it looked, because the two surfaces are not
equivalently exposed — `/mcp` authenticates with `WIRESTUDIO_MCP_TOKEN`
while the REST endpoints authenticate with nothing, so publishing those
instead meant publishing unauthenticated flashing and provisioning.

Twenty-five tools now cover the rest of the path: the `workbench_*`
status, slots, flash and boot-check tools, the `lorawan_*` compile,
provision and activation tools, the `fleet_*` and `esphome_dashboard_*`
push/status/log tools, the print-warden enclosure tools, and
`job_status` / `job_events` / `job_list`.

The open question was how a long SSE compile maps onto a call that
returns once. It doesn't, so the streaming operations return a `job_id`
and the client polls. Fleet builds are the deliberate exception: their
`run_id` belongs to the addon's GitHub run and outlives this process, so
they keep it rather than being wrapped in the in-memory registry — which
also means a `job_id` and a `run_id` are not interchangeable. Firmware
bytes stay server-side: `workbench_flash` takes a `fleet_run_id` and
fetches the artifact itself.

Closed since: the REST surface takes a bearer token of its own
(`WIRESTUDIO_API_TOKEN`; `/health` and `/mcp` excepted, the latter
keeping its own token). Unset it stays open, so a dev loop or a
single-user docker run is unchanged; set, `/workbench/flash` and
`/lorawan/provision` are no longer reachable by anything that can route
to the pod, and the ingress can publish the whole API instead of
`/mcp` alone. The web UI asks for the token once and keeps it in the
browser.

**Workbench featureset (phases 1–3 shipped).** Integrate an
[Embedded AI Harness](https://github.com/SensorsIot/Embedded-AI-Harness)
(Raspberry Pi exposing RFC2217 network serial per USB slot, a JSON HTTP
API, a WiFi AP tester, an MQTT broker, UDP logging, GPIO boot/reset
control, and an optional RTL-SDR) as the studio's hardware truth layer.
The studio verifies artifacts against upstream tools; before the
workbench nothing verified them against silicon — flashing was
WebSerial-only (Chrome, local USB, human present), and the Meshtastic /
CircuitPython / LoRaWAN-join rows all carried a "no live-flash gate"
caveat. The workbench closed that gap. Client-side only: the studio talks to the
workbench API behind a `WORKBENCH_URL` env gate (the usual integration
seam), never re-implements slots/serial/RF. Full capability map and
design constraints in [workbench.md](workbench.md).

Phases, each independently shippable. Note the payoff is not evenly
distributed: phase 1 is what makes a remote bench reachable at all,
and it is phase 3's *flashing* half, running nightly since
2026-10-28, that retired the "no live-flash gate" caveats above.

1. **Remote flash transport — shipped in 0.25.0**, extended in 0.26.0
   with the headless LoRaWAN bring-up
   (`/lorawan/workbench/provision`: flash → register → push keys over
   the slot's serial prompt → verify the join) and in 0.27.0 with the
   MCP tools that drive both. `/workbench/status`, `/workbench/slots`
   and `/workbench/flash`: the server fetches the framework image
   exactly as today, uploads it to the bench, and streams progress over
   SSE while the Pi runs esptool against its own USB. The flash dialog
   gains a Local USB / Workbench-slot target toggle. Flashing is
   delegated rather than driven over RFC2217 from the studio — esptool's
   block protocol is round-trip bound, so one bulk upload plus a local
   flash survives the very link that makes this phase necessary.
   This is not merely a convenience over WebSerial — it removes
   the requirement that the developer be in the same room as the board.
   The motivating case is LoRaWAN: a radio board has to be flashed
   where it can actually reach a gateway, so when the bench and the
   ChirpStack instance sit at one site and the developer at another,
   WebSerial cannot close the loop at all. Remote flash makes the
   provision → flash → join cycle runnable against the real network
   from anywhere, and is the prerequisite for every headless/MCP-driven
   use of the bench.
2. **Boot-marker verification — server side shipped in 0.29.0.** The
   `workbench_verify_boot` tool watches a slot for a line the running
   firmware emits, upgrading "flashed" to "flashed and booted" — the
   failure class CI can't see, since a wrong flash size or an undriven
   front end flashes perfectly and then fails at start-up. Supports
   `esphome`, `lorawan` and `lorawan-esphome`; Meshtastic and
   CircuitPython are explicitly unsupported with the reason rather than
   approximated. Joining is a separate opt-in check, because the first
   join after a flash reliably fails and only the retry succeeds.
   The client half followed: after a slot flash the dialog relays the
   slot's recorder for twenty seconds, so a human watches the boot, and
   shows the bench's verdict (booted with the line that proved it, no
   marker within the timeout, or why the framework cannot be verified).
   `GET /workbench/slots/{slot}/output` and `POST /workbench/verify-boot`
   are the routes behind it. MicroPython's banner joined the markers.
3. **Nightly hardware gate — shipped in 0.30.0.** A scheduled job
   asserts the bench and every board on it: the portal answers, each
   configured slot is present and flashable, its serial recorder is
   capturing, and ChirpStack saw its DevEUI recently. Exits non-zero on
   any failure.

   It runs from a **cluster CronJob, not a self-hosted runner** as this
   roadmap first assumed. WireStudio is a public repository, and
   `pull_request` runs fork-authored workflows by design, so a runner on
   a network that reaches the bench would let any fork's pull request
   execute code there. Scheduling from inside the perimeter keeps the
   reach and removes the inbound execution path; the cost is that the
   gate cannot annotate a PR, so a failed Job is the report.

   The **flashing** half runs on a second bench whose boards exist
   only for the gate: each night it writes ESPHome, CircuitPython,
   MicroPython and Meshtastic with a full erase and asserts each boot
   marker. Its first green week (2026-10-28 to 11-03) moved the remote
   workbench, Meshtastic, CircuitPython and MicroPython rows from
   *Experimental* to *Verified*. Details in [workbench.md](workbench.md#the-gate).
4. **Functional loop + RF truth.** The ESPHome half is written and
   proven once on hardware: a `functional: true` roster entry gets WiFi,
   the native API and a gate switch, and the gate asserts the device
   joined, answers under its design's name and round-trips the switch.
   A `lorawan` flash registers, joins and waits for an uplink. Neither is
   in the nightly roster yet; the MQTT check and the SDR TX capture are
   still to do.

**LoRaWAN target (0.13 standalone, 0.16+ external-component).**
*Verified, both paths.* Two paths share the `wirestudio.targets`
plugin seam:

- **Standalone Arduino path** (`target: "lorawan"`). Builds RadioLib +
  LoRaWAN_ESP32 firmware for US915 radio boards (TTGO LoRa32 / T-Beam,
  Heltec WiFi LoRa 32 V2/V3/V4), flashes it over WebSerial from the
  browser, and provisions the device against ChirpStack. Every radio
  board's firmware builds in CI
  ([`lorawan-firmware`](../.github/workflows/lorawan-firmware.yml));
  validated end-to-end on a TTGO T-Beam and Heltec WiFi LoRa 32 V2 and
  V3 against live ChirpStack 4.17.
- **External-component path** (`target: "esphome"` + `lorawan.payload`).
  When `design.lorawan.payload` is set, the YAML generator emits an
  `external_components: github://moellere/lorawan-for-esphome@<ref>`
  block plus a `lorawan:` config (radio block, region, keys via
  `!secret`, payload sensor bindings). The device joins the same
  ESPHome / fleet-for-esphome pipeline as every other device.
  Provisioning is one endpoint
  (`POST /lorawan/provision-esphome`) that mints an AppKey, registers
  the device in ChirpStack, flushes its DevNonces, and returns the
  three secrets ready for `secrets.yaml`. The web flasher has a
  one-click flow: detect chip → derive DevEUI from eFuse MAC → provision
  → push to fleet, or to the ESPHome dashboard when fleet is not
  configured (secrets inlined) → poll activation. See the
  [LoRaWAN docs](lorawan/) — `esphome-component-pivot.md` for the
  architecture, `workflow-integration.md` for the orchestration.

Both paths sit behind a `[lorawan]` install extra. The uplink payload
and the ChirpStack `decodeUplink` codec are generated from one field
spec so they stay in lockstep.

**Plumbing — already shipped.** API (`0.2`), web UI (`0.3` +
`0.6+`), USB bootstrap (`0.4`), agent (`0.5` + streaming), CSP
solver (`0.6`), fleet handoff (`0.7`), enclosure (`0.8`), KiCad
schematic (`0.9`), MCP server + KiCad symbol importer (`0.10`),
Docker single-image deploy + K8s manifest.

**Future** — a multi-writer state backend so the studio can run as a
HA replica.

**Retired debt** — `mcp` was pinned to `<2` from 0.24.1, because mcp
2.0.0 removed the `mcp.server.fastmcp` import path the server is built
on and images built against it crashed at boot. Migrated in #225: the
package became `mcp.server.mcpserver` and the class `MCPServer`, with
three real breaks beyond the rename — `Settings` dropped
`transport_security` (now an argument to `streamable_http_app()`),
`call_tool` returns a `CallToolResult` rather than a content sequence,
and the model fields are snake_case. Verified on staging, where the
image has served for days without a restart.

Note mcp 2.x pulls **httpx2**, a distribution separate from httpx. The
import names differ, so it coexists with the studio's own httpx usage
rather than replacing it — at the cost of a second HTTP stack in the
image.
