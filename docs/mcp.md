# MCP server

Wirestudio exposes its tool surface over the
[Model Context Protocol](https://modelcontextprotocol.io). Point a host
LLM client (Claude Code, Claude Desktop) at the daemon and the model
drives the studio using *your* Claude subscription — wirestudio spends
no Anthropic credits of its own.

The LLM never sits in a generation path. MCP is a thin chat surface
over 62 tools: 37 that read and edit designs, the library and the
inventory, and 25 that reach hardware and the services around it (a
bench, ChirpStack, fleet-for-esphome, an ESPHome dashboard,
print-warden). The generators stay pure functions of `design.json` +
library. Same design in, same YAML /
ASCII / KiCad out, every time.

## Quick start

End-to-end: start the daemon, copy the token, wire up a client, edit a
design by chatting.

### 1. Start the daemon

```bash
pip install -e .          # from a repo checkout
python -m wirestudio.api  # serves http://127.0.0.1:8765
```

On first start with no token configured, the server generates one and
logs where it landed:

```
INFO  Generated MCP token; copy it from /home/<user>/.config/wirestudio/mcp-token
```

### 2. Copy the token

Easiest from the web UI: open the **Settings** (gear) icon in the header,
reveal the token, and copy it. You can also regenerate it there — see
[Viewing and rotating the token](#viewing-and-rotating-the-token).

From the shell instead:

```bash
cat ~/.config/wirestudio/mcp-token
```

To pin a known value instead of the generated one, set
`WIRESTUDIO_MCP_TOKEN` before starting the daemon — the env var wins
over the file and nothing is written to disk.

### 3. Wire up a client

**Claude Code** — one command:

```bash
claude mcp add wirestudio \
  --transport http \
  http://localhost:8765/mcp \
  --header "Authorization: Bearer <paste-token-here>"
```

Confirm it connected with `claude mcp list`. Inside a Claude Code
session, `/mcp` shows the wirestudio tools and resources.

**Claude Desktop** — add to `claude_desktop_config.json`:

```json
{
  "mcpServers": {
    "wirestudio": {
      "url": "http://localhost:8765/mcp",
      "headers": { "Authorization": "Bearer <paste-token-here>" }
    }
  }
}
```

Restart Claude Desktop. The wirestudio tools appear in the tool menu.

**Python SDK** — the studio requires `mcp` 2.x, whose client differs
from 1.x in two ways that are easy to trip over. The entry point is
`streamable_http_client` (was `streamablehttp_client`), and it takes an
`http_client` rather than `headers`:

```python
import httpx2
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

# timeout: httpx2 defaults to 5s, which is too short -- see below.
http = httpx2.AsyncClient(headers={"Authorization": "Bearer <token>"},
                          timeout=60)

async with streamable_http_client("http://localhost:8765/mcp",
                                  http_client=http) as (read, write, *_):
    async with ClientSession(read, write) as session:
        await session.initialize()
        tools = (await session.list_tools()).tools
```

**Set the timeout.** `httpx2.AsyncClient()` defaults to
`Timeout(timeout=5.0)`, and that budget covers the streamed response, so
any tool call slower than five seconds tears the SSE stream down. The
error names neither the timeout nor the tool:

```
MCPError: SSE stream ended without a response
```

It also fails *intermittently*, because it depends on how slow the call
happens to be — which reads like a flaky server rather than a client
setting. Several hardware tools fetch server-side before returning:
`fleet_firmware_info` downloads the build artifact (a few hundred KB),
and `workbench_flash` with a `fleet_run_id` does the same before handing
back a job id. Sixty seconds is a comfortable default.

Note this applies to the Python SDK only. Claude Code and Claude Desktop
speak HTTP directly and are unaffected.

### 4. Create a design to edit

The design-editing tools operate on a design that already exists in the
store (`designs/<id>.json`). Two ways to get one:

- **Web UI** — open <http://localhost:8765>, build a design, click
  Save. Whichever design you select in the sidebar becomes the
  *active* design (see below).
- **Tools** — `create_design` takes a complete `design.json` (one the
  client wrote, or a bundled example), stores it under its id and makes
  it the active design; the editing tools then work on it.

### 5. Chat

Tell the client what you want:

> Add a BME280 to this design, put it on the I2C bus, then solve pins
> and show me the YAML.

The model calls `add_component`, `add_bus`, `solve_pins`, `render` in
sequence and reports back. Because the design is *active*, you didn't
have to name a `design_id` — see the next section.

## Active design

Every design-editing tool takes an optional `design_id`. When omitted,
it resolves to the **active design** — a single-slot pointer on the
server (single-user homelab; one pointer per process).

Two ways the pointer gets set:

- The web UI mirrors the sidebar selection into it. Click a design in
  the browser and the client can act on it immediately — "add a relay
  to this design" just works.
- The `set_active_design` tool sets it from the chat side. Useful when
  you're driving entirely from the client with no browser open.

`get_active_design` reads the current value. Deleting the active design
clears the pointer, so a later default-resolved call returns a clean
`ok: false` rather than a 500. If neither a `design_id` argument nor an
active design is set, design-bound tools return:

```json
{"ok": false, "error": "design_id was not provided and no active design is set. ..."}
```

## Endpoint and transport

`POST /mcp` on the wirestudio HTTP API — Streamable HTTP transport (the
modern single-endpoint MCP HTTP transport), mounted into the same
FastAPI app as `/library/*`, `/design/*`, etc. No subprocess, no second
process racing the daemon over the JSON files.

In the production Docker image the API is mounted under `/api`, so the
MCP endpoint is **`/api/mcp`** there. The dev server
(`python -m wirestudio.api` with no `--static-dir`) serves it at
`/mcp`.

## Auth

Bearer token, always required on the MCP endpoint. Resolution order:

1. `WIRESTUDIO_MCP_TOKEN` env var.
2. Persisted file `~/.config/wirestudio/mcp-token` (override the path
   with `WIRESTUDIO_MCP_TOKEN_PATH`).
3. Auto-generated on first start, persisted with mode 0600, path logged
   at INFO.

The token gates `/mcp` only. The rest of the API (`/design/*`,
`/agent/*`, `/library/*`, the flashing and provisioning routes) has its
own, separate gate: set `WIRESTUDIO_API_TOKEN` and every other route
wants `Authorization: Bearer <api token>` (see
[Deployment](deployment.md)); unset, it stays open and CORS-gated as
before. The two tokens do not stack: an MCP client needs the MCP token
alone, and `GET /mcp/token` (the reveal the web UI uses) counts as API
surface. Both comparisons use `secrets.compare_digest`, so a bad token
can't be brute-forced by timing.

### Viewing and rotating the token

The web UI surfaces the token under the header **Settings** (gear) icon:
reveal, copy, and regenerate. Two endpoints back it. They sit on the
REST surface, not behind the MCP token (a client needs to *see* the
token before it can present it), so they are open on a default install
and require the API token once `WIRESTUDIO_API_TOKEN` is set; a
deployed studio should also keep them behind its SSO:

- `GET /mcp/token` → `{ token, managed }`. `managed` is `"file"`
  (rotatable) or `"env"` (set via `WIRESTUDIO_MCP_TOKEN`, read-only).
- `POST /mcp/token/rotate` → generates a new token, rewrites the
  persisted file (mode 0600), and switches the running server over to it
  with no restart. Returns `409` when the token is env-managed. Rotating
  immediately 401s any client still holding the old token.

## Remote deployment

For a homelab deployment behind a real hostname, swap the URL for
`https://wirestudio.your.domain/api/mcp` and clear two hurdles:

**DNS-rebinding allowlist.** The `mcp` SDK ships a DNS-rebinding
mitigation that defaults to loopback hostnames. Allow your hostname:

```
WIRESTUDIO_MCP_ALLOWED_HOSTS=wirestudio.example.com:443,wirestudio.example.com
```

**Token distribution.** Operators on k8s set `WIRESTUDIO_MCP_TOKEN`
from a Secret; the token-file path is then ignored. The daemon binds to
whatever uvicorn is configured for (`--host`); there's no separate MCP
bind flag.

## Tools

The same tools the embedded `/agent/turn` flow uses, plus the two
active-design tools. Mutating tools load the design, apply the change,
and persist back to `designs/<id>.json`.

| Tool | Mutates | Notes |
|------|---------|-------|
| `search_components` | no | fuzzy library lookup by name/category/use_case/alias, best match first |
| `list_boards` | no | every board with mcu / framework / platformio_board and `source` (bundled or user) |
| `library_detail` | no | full component/board card on demand |
| `component_check` | no | check a draft component YAML: schema, subcircuit nets, template render, KiCad symbols/pins/footprints when libraries are installed |
| `component_create` | yes | `component_check`, then save into the user library (`LIBRARY_USER_DIR`); never a bundled id |
| `component_delete` | yes | remove a user-library component; never a bundled id |
| `board_check` | no | check a draft board YAML: schema, every bus/onboard/radio pin against `gpio_capabilities`, KiCad symbol pins and footprint when libraries are installed, enclosure geometry, an ESPHome render of the onboard peripherals |
| `board_create` | yes | `board_check`, then save into the user library (`LIBRARY_USER_DIR/boards`); never a bundled id |
| `board_delete` | yes | remove a user-library board; never a bundled id |
| `recommend` | no | ranked capability search with rationale + constraints |
| `render` | no | YAML + ASCII for a stored design |
| `validate` | no | schema + library check |
| `set_board` | yes | replace `design.board` (does not retarget pins) |
| `add_component` | yes | append a component instance |
| `remove_component` | yes | drop component + its originating connections |
| `set_param` | yes | per-instance param set (`value: null` deletes) |
| `set_part_override` | yes | accept a drawer substitution for one subcircuit part (`part_overrides[key] = mpn`; empty mpn removes) |
| `set_connection` | yes | retarget a single connection |
| `set_strict` | yes | toggle `design.strict` (violations block generation) |
| `add_bus` | yes | append an i2c / spi / uart / 1wire / i2s bus |
| `solve_pins` | yes | auto-assign unbound connections |
| `kicad_schematic` | no | SKiDL script summary |
| `kicad_sch` | no | write the `.kicad_sch` the studio draws; summary (symbols, labels, notes); the file comes from `POST /design/kicad/sch` |
| `kicad_pcb` | no | board emit summary (size, footprints, nets, routed) |
| `route_pcb` | no | Freerouting autoroute, optionally with `via_costs` and `keepouts` (`[{x, y, w, h, tracks?, vias?}]`, board mm); returns segments/vias/cache_key and the routed DRC (unconnected, errors, counts per type), board via `GET /design/kicad/route/{cache_key}` |
| `fab_status` | no | server fab capabilities (BOM/CPL/Gerbers/route) |
| `fab_bom` | no | JLCPCB BOM CSV |
| `fab_cpl` | no | JLCPCB CPL CSV |
| `list_protoboards` | no | protoboard profiles (id, part number, columns, rails) |
| `set_protoboard` | yes | set `design.protoboard.board` (empty removes); a new profile drops pinned placements |
| `protoboard_layout` | no | placed and checked layout: module, parts by hole, wires, nets, `protoboard_*` warnings; sheet SVG from `POST /design/protoboard` |
| `pin_protoboard_layout` | yes | write the generated layout into the design as pinned placements |
| `create_design` | yes | store a complete `design.json` as a new design (schema-checked and rendered, same report as `validate`); refuses an existing id unless `overwrite`; makes it active unless `activate=false` |
| `set_active_design` | — | set the active-design pointer (validates the id exists) |
| `get_active_design` | — | read the active-design pointer |
| `inventory_list` | no | what is on hand; `kind="part"` for the discrete drawer |
| `inventory_set` | yes | upsert one entry: `mpn` for a discrete part, `library_id` for a library component/module |
| `inventory_import` | yes | bulk-load spreadsheet CSV. `mode`: `replace` (default) overwrites a matching entry whole, `merge` adds the quantity and keeps existing notes, pinout and ratings, `insert` only adds new parts and lists the rest in `skipped`. `dry_run=true` previews. Unusable rows come back in `rejected` with a reason |
| `apply_substitutions` | yes | accept the best-ranked drawer substitute on every short semiconductor line at once (caveats returned); lines without a proposal are left alone |
| `inventory_check` | no | cross-check a design's BOM against the drawer; short semiconductors carry `substitutes` with caveats (proposals until `set_part_override`); `pick_list` groups what to pull by drawer location |
| `buy_list` | no | the check's shortfalls priced on JLCPCB (LCSC id, stock, price, or not found); shortfalls still listed when the API is down |

Every design-bound tool accepts an optional `design_id`; omit it to use
the active design.

The inventory tools matter for headless use specifically: the REST
`/inventory/*` routes sit behind SSO in a deployed studio, so MCP is
the only way a client without a browser session can load a parts
drawer. A `part` entry needs no library file -- it is an MPN plus
optional specs (`family`, `polarity`, `package`, `pinout`, `value`,
`v_max`, `i_max`) -- and keys under `part:<mpn>` so it cannot collide
with a library id.

### Hardware tools

These reach real hardware and the services around it — a bench, a
ChirpStack server, the fleet addon, a standalone ESPHome dashboard,
print-warden. They are registered by default; pass `hardware=False` to
`build_mcp_server` to leave them off.

| Tool | Mutates | Notes |
|------|---------|-------|
| `workbench_status` | no | is a bench configured and reachable |
| `workbench_slots` | no | slot labels, detected chip, and whether each is flashable now |
| `workbench_flash` | yes | flash a slot → `job_id` |
| `workbench_verify_boot` | no | read a slot's serial output and judge the boot for a framework (banner, optional LoRaWAN join); `reset=true` reboots the board first |
| `lorawan_chirpstack_status` | no | ChirpStack token + reachability probe |
| `lorawan_compile` | no | build standalone RadioLib firmware → `job_id` |
| `lorawan_provision` | yes | register in ChirpStack, issue AppKey (standalone path) |
| `lorawan_provision_esphome` | yes | same, formatted for `secrets.yaml` (external-component path) |
| `lorawan_activation` | no | has the device joined |
| `lorawan_workbench_provision` | yes | flash + register + key-push + verify → `job_id` |
| `fleet_status` | no | is the fleet addon configured and reachable |
| `fleet_push` | yes | render + push to fleet, optionally compile → `run_id` |
| `fleet_job_status` | no | compile verdict for a run |
| `fleet_job_log` | no | incremental build log |
| `fleet_firmware_info` | no | artifact size + availability (never the bytes) |
| `esphome_dashboard_status` | no | is an ESPHome dashboard configured and reachable; `targets` lists every configured one |
| `esphome_dashboard_push` | yes | render + write `<device>.yaml` to the dashboard (`target` picks one, default otherwise), optionally compile → `run_id` (studio-local, lost on restart) |
| `esphome_dashboard_job_status` | no | compile verdict for a dashboard run |
| `esphome_dashboard_job_log` | no | incremental dashboard build log |
| `esphome_repo_status` | no | is a GitHub repository of ESPHome configs configured and writable |
| `esphome_repo_push` | yes | render + commit `<device>.yaml` to that repository; no compile; `overwrite` to replace a file last changed outside WireStudio |
| `print_warden_status` | no | is print-warden configured and reachable; its printers and locations |
| `print_enclosure` | yes | generate the enclosure shell, upload, slice and queue it on print-warden → warden `job_id`; never starts the print |
| `print_job_status` | no | a warden job's state, log and start-policy verdict |
| `job_status` | no | poll a `job_id` |
| `job_events` | no | incremental event log for a `job_id` |
| `job_list` | no | jobs this process is holding |

#### Long operations

A tool call returns once; a compile or flash streams for minutes. So
`workbench_flash`, `lorawan_compile` and `lorawan_workbench_provision`
start the work and return a `job_id` — poll `job_status` until `state`
leaves `running`, and read the log with `job_events` using the returned
`next_since` cursor.

Jobs live in the server process and are lost on restart.

Returning a handle keeps the *call* short, but a few tools still do real
work before they answer — fetching an artifact, probing a bench. On the
Python SDK that runs into the client's five-second default; see
[Wire up a client](#3-wire-up-a-client).

**A `job_id` and a `run_id` are not interchangeable.** Fleet builds keep
their own `run_id`, which belongs to the addon's GitHub run, outlives a
wirestudio restart, and is polled with `fleet_job_status` — not
`job_status`. An ESPHome dashboard push returns a `run_id` too, polled
with `esphome_dashboard_job_status`; that one is held by the studio
process and does not survive a restart.

#### Firmware never crosses the boundary

`workbench_flash` takes either `images` (base64, for firmware you already
hold) or `fleet_run_id`, in which case the server fetches that build's
artifact itself. `fleet_firmware_info` reports size and availability
rather than returning the image, because an agent needs the bytes on the
board, not in its context window.

## Resources

Seven read-only resources. Compact indexes for discovery, `{id}`
templates for full detail — so the model pulls the heavy library entry
only for the part it actually needs.

| Resource | Content |
|----------|---------|
| `library://components` | compact index: id, name, category, use_cases, aliases |
| `library://components/{id}` | full entry: pins, ESPHome template, params, KiCad symbol |
| `library://boards` | compact index: id, mcu, chip_variant, framework, platformio_board |
| `library://boards/{id}` | full entry: rails, per-pin GPIO caps, default buses |
| `design://{id}/json` | the raw `design.json` |
| `design://{id}/yaml` | rendered ESPHome YAML (re-rendered on every read) |
| `design://{id}/ascii` | ASCII pinout diagram |

In Claude Desktop / Claude Code these surface as attachable references
(e.g. `@library://components/bme280`).

## Disable

`WIRESTUDIO_MCP_ENABLED=false` skips MCP wiring entirely — used by the
`esphome-config` CI run, where the server's lifespan would add startup
latency for nothing.

## Upgrade path

OAuth 2.1 (the MCP spec's multi-user auth flow) is deferred — the right
shape for a SaaS-grade hosted MCP, the wrong shape for a single-operator
homelab tool. Revisit if/when wirestudio grows multi-user.
