"""Tests for the MCP server wrapper around the agent tool surface."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from wirestudio.designs.store import FileDesignStore
from wirestudio.inventory.store import FileInventoryStore
from wirestudio.library import default_library
from wirestudio.mcp.server import build_mcp_server


pytestmark = pytest.mark.anyio


EXPECTED_TOOLS = {
    "search_components",
    "list_boards",
    "library_detail",
    "component_check",
    "component_create",
    "component_delete",
    "board_check",
    "board_create",
    "board_delete",
    "recommend",
    "render",
    "validate",
    "set_board",
    "add_component",
    "remove_component",
    "set_param",
    "set_part_override",
    "set_connection",
    "set_strict",
    "add_bus",
    "solve_pins",
    "kicad_schematic",
    "kicad_sch",
    "kicad_pcb",
    "route_pcb",
    "fab_status",
    "fab_bom",
    "fab_cpl",
    "set_active_design",
    "get_active_design",
    "create_design",
    "inventory_list",
    "inventory_set",
    "inventory_import",
    "inventory_check",
    "apply_substitutions",
    "buy_list",
    "list_protoboards",
    "set_protoboard",
    "protoboard_layout",
    "pin_protoboard_layout",
}

HARDWARE_TOOLS = {
    "job_status",
    "job_events",
    "job_list",
    "workbench_status",
    "workbench_slots",
    "workbench_verify_boot",
    "workbench_flash",
    "lorawan_chirpstack_status",
    "lorawan_compile",
    "lorawan_provision",
    "lorawan_provision_esphome",
    "lorawan_activation",
    "lorawan_workbench_provision",
    "esphome_dashboard_status",
    "esphome_dashboard_push",
    "esphome_dashboard_job_status",
    "esphome_dashboard_job_log",
    "esphome_repo_status",
    "esphome_repo_push",
    "fleet_status",
    "fleet_push",
    "fleet_job_status",
    "fleet_job_log",
    "fleet_firmware_info",
    "print_warden_status",
    "print_enclosure",
    "print_job_status",
}


def _seed_design(store: FileDesignStore, design_id: str = "test-bench") -> str:
    design = {
        "schema_version": "0.1",
        "id": design_id,
        "name": "Test Bench",
        "board": {"library_id": "esp32-devkitc-v4", "mcu": "esp32", "framework": "arduino"},
        "power": {"supply": "usb-5v", "rail_voltage_v": 5.0, "budget_ma": 500},
        "components": [],
        "buses": [],
        "connections": [],
    }
    store.save(design, design_id=design_id)
    return design_id


def _content_to_dict(result: Any) -> dict:
    """Decode the first TextContent payload of a CallToolResult as JSON."""
    content = result.content
    assert content, "expected at least one content block"
    text = getattr(content[0], "text", None)
    assert isinstance(text, str)
    return json.loads(text)


@pytest.fixture
def mcp_server(tmp_path: Path):
    store = FileDesignStore(root=tmp_path / "designs")
    server = build_mcp_server(
        default_library(), store,
        inventory=FileInventoryStore(path=tmp_path / "inventory.json"),
    )
    return server, store


async def test_all_expected_tools_registered(mcp_server):
    server, _ = mcp_server
    tools = await server.list_tools()
    names = {t.name for t in tools}
    assert names == EXPECTED_TOOLS | HARDWARE_TOOLS


async def test_hardware_tools_can_be_left_off(tmp_path: Path):
    """A build without hardware access registers only the design surface."""
    server = build_mcp_server(
        default_library(),
        FileDesignStore(root=tmp_path / "designs"),
        hardware=False,
        inventory=FileInventoryStore(path=tmp_path / "inventory.json"),
    )
    names = {t.name for t in await server.list_tools()}
    assert names == EXPECTED_TOOLS


async def test_every_tool_binds_a_distinct_function(mcp_server):
    """Stacked @mcp.tool decorators silently alias two names to one function.

    The decorator returns `fn` unchanged, so stacking registers the same
    callable twice under different names -- the second tool's own function
    is then never registered at all. A name-only assertion can't see this.
    """
    server, _ = mcp_server
    tools = server._tool_manager.list_tools()
    by_fn: dict[int, list[str]] = {}
    for tool in tools:
        by_fn.setdefault(id(tool.fn), []).append(tool.name)
    aliased = {tuple(sorted(v)) for v in by_fn.values() if len(v) > 1}
    assert not aliased, f"tools sharing one function: {aliased}"


async def test_recommend_takes_a_query_not_a_library_id(mcp_server):
    server, _ = mcp_server
    tools = {t.name: t for t in await server.list_tools()}
    params = set(tools["recommend"].input_schema.get("properties", {}))
    assert "query" in params
    assert "library_id" not in params

    result = await server.call_tool("recommend", {"query": "temperature"})
    payload = _content_to_dict(result)
    assert payload.get("ok") is not False, payload


async def test_tool_input_schemas_include_design_id_for_mutating_tools(mcp_server):
    server, _ = mcp_server
    tools = {t.name: t for t in await server.list_tools()}
    for name in {"set_board", "add_component", "remove_component", "set_param",
                 "set_connection", "add_bus", "solve_pins", "render", "validate"}:
        schema = tools[name].input_schema
        assert "design_id" in schema.get("properties", {}), f"{name} missing design_id"


async def test_search_components_finds_bme280(mcp_server):
    server, _ = mcp_server
    out = await server.call_tool("search_components", {"query": "bme280"})
    payload = _content_to_dict(out)
    assert payload["total"] >= 1
    ids = [m["library_id"] for m in payload["matches"]]
    assert "bme280" in ids


async def test_list_boards_returns_known_board(mcp_server):
    server, _ = mcp_server
    out = await server.call_tool("list_boards", {})
    payload = _content_to_dict(out)
    ids = {b["library_id"] for b in payload["boards"]}
    assert "esp32-devkitc-v4" in ids


async def test_add_component_persists_to_store(mcp_server):
    server, store = mcp_server
    design_id = _seed_design(store)

    out = await server.call_tool(
        "add_component",
        {"design_id": design_id, "library_id": "bme280"},
    )
    payload = _content_to_dict(out)
    assert payload["ok"] is True

    # The mutation must have been written back to the store -- otherwise
    # the next tool call (or the browser) sees a stale design.
    saved = store.load(design_id)
    assert len(saved["components"]) == 1
    assert saved["components"][0]["library_id"] == "bme280"
    assert saved["components"][0]["id"] == payload["instance_id"]


async def test_set_strict_persists_and_validate_honors_it(mcp_server):
    server, store = mcp_server
    design_id = _seed_design(store)

    out = await server.call_tool("set_strict", {"design_id": design_id, "enabled": True})
    assert _content_to_dict(out)["strict"] is True
    # Persisted so every later tool call (and the browser) sees strict on.
    assert store.load(design_id)["strict"] is True

    out = await server.call_tool("set_strict", {"design_id": design_id, "enabled": False})
    assert _content_to_dict(out)["strict"] is False
    assert store.load(design_id)["strict"] is False


async def test_validate_against_stored_design(mcp_server):
    server, store = mcp_server
    design_id = _seed_design(store)
    out = await server.call_tool("validate", {"design_id": design_id})
    payload = _content_to_dict(out)
    assert payload["ok"] is True
    assert payload["design_id"] == design_id


async def test_render_against_stored_design(mcp_server):
    server, store = mcp_server
    design_id = _seed_design(store)
    out = await server.call_tool("render", {"design_id": design_id})
    payload = _content_to_dict(out)
    assert payload["ok"] is True
    assert "yaml" in payload
    assert "ascii" in payload


async def test_remove_component_persists(mcp_server):
    server, store = mcp_server
    design_id = _seed_design(store)
    add = _content_to_dict(
        await server.call_tool(
            "add_component", {"design_id": design_id, "library_id": "bme280"}
        )
    )
    instance_id = add["instance_id"]

    out = await server.call_tool(
        "remove_component",
        {"design_id": design_id, "instance_id": instance_id},
    )
    assert _content_to_dict(out)["ok"] is True
    assert store.load(design_id)["components"] == []


async def test_unknown_design_id_surfaces_as_tool_error(mcp_server):
    server, _ = mcp_server
    # Unknown design_id triggers FileNotFoundError in the store. MCPServer's
    # contract is that tool exceptions become an isError-flagged result;
    # call_tool itself raises ToolError so the model can recover instead
    # of seeing a black-hole response.
    with pytest.raises(Exception):
        await server.call_tool(
            "validate", {"design_id": "no-such-design"}
        )


async def test_mounted_mcp_route_requires_token(monkeypatch, tmp_path: Path):
    # End-to-end: build the FastAPI app with MCP mounted, hit /mcp without
    # a token, expect 401. We also confirm the route is mounted at all
    # (a 404 would indicate the mount path was wrong).
    monkeypatch.setenv("WIRESTUDIO_MCP_TOKEN", "test-secret")
    monkeypatch.setenv("DESIGNS_DIR", str(tmp_path / "designs"))
    monkeypatch.setenv("SESSIONS_DIR", str(tmp_path / "sessions"))

    from wirestudio.api.app import create_app

    app = create_app()
    transport = httpx.ASGITransport(app=app)
    # Lifespan needs to run for the MCP session manager. httpx.ASGITransport
    # handles startup/shutdown around the request, but we use lifespan="on"
    # via the lifespan manager pattern.
    async with httpx.AsyncClient(transport=transport, base_url="http://t") as c:
        r = await c.post(
            "/mcp",
            json={"jsonrpc": "2.0", "id": 1, "method": "initialize"},
            headers={"Accept": "application/json, text/event-stream"},
        )
    assert r.status_code == 401, r.text


async def test_non_mcp_paths_unaffected_by_token(monkeypatch, tmp_path: Path):
    # Regression: with the MCP app mounted at "/", an unscoped middleware
    # would 401 every fall-through path -- including the SPA root and the
    # rest of the API. The token must only gate /mcp.
    monkeypatch.setenv("WIRESTUDIO_MCP_TOKEN", "test-secret")
    monkeypatch.setenv("DESIGNS_DIR", str(tmp_path / "designs"))
    monkeypatch.setenv("SESSIONS_DIR", str(tmp_path / "sessions"))

    from wirestudio.api.app import create_app

    app = create_app()
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://t") as c:
        # Existing FastAPI route -- token must not interfere.
        health = await c.get("/health")
        assert health.status_code == 200
        # Library route the SPA hits unauthenticated.
        boards = await c.get("/library/boards")
        assert boards.status_code == 200
        # Unknown path: should land in the mcp_app router (not the auth
        # gate) and 404 cleanly. A 401 here would be the regression.
        unknown = await c.get("/no-such-path")
        assert unknown.status_code != 401


async def test_prod_wrapper_gates_api_mcp(monkeypatch, tmp_path: Path):
    # Regression for the nested-mount case. In wirestudio.api.serve the
    # studio app is mounted under /api, which means the inner mcp_app
    # middleware sees scope[path] as "/api/mcp" rather than "/mcp" by the
    # time it runs (Starlette's nested Mount('/') doesn't reliably strip).
    # The middleware must still 401 unauthed traffic, and /api/library/...
    # must remain open.
    monkeypatch.setenv("WIRESTUDIO_MCP_TOKEN", "test-secret")
    monkeypatch.setenv("DESIGNS_DIR", str(tmp_path / "designs"))
    monkeypatch.setenv("SESSIONS_DIR", str(tmp_path / "sessions"))
    static = tmp_path / "static"
    static.mkdir()
    (static / "index.html").write_text("<!doctype html><title>t</title>")

    from wirestudio.api.serve import create_serve_app

    app = create_serve_app(static)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://t") as c:
        # SPA root -- unauthenticated, must serve index.html.
        root = await c.get("/")
        assert root.status_code == 200
        assert "<title>t</title>" in root.text
        # API routes the SPA hits -- still unauthenticated.
        health = await c.get("/api/health")
        assert health.status_code == 200
        # The MCP endpoint -- gated.
        mcp_unauthed = await c.post(
            "/api/mcp",
            json={},
            headers={"Accept": "application/json, text/event-stream"},
        )
        assert mcp_unauthed.status_code == 401, mcp_unauthed.text


FIXTURE_CSV = Path(__file__).resolve().parent / "fixtures" / "transistor_inventory.csv"


async def test_inventory_tools_load_a_real_drawer(mcp_server):
    """The REST inventory sits behind SSO, so MCP is the headless path in."""
    server, _ = mcp_server
    out = _content_to_dict(
        await server.call_tool("inventory_import", {"csv": FIXTURE_CSV.read_text()})
    )
    assert out["imported"] == 63 and out["updated"] == 0
    assert [r["reason"] for r in out["rejected"]] == ["looks like a summary row"]

    listed = _content_to_dict(await server.call_tool("inventory_list", {"kind": "part"}))
    assert listed["count"] == 63
    irf = next(e for e in listed["entries"] if e["mpn"] == "IRF4905")
    assert irf["family"] == "mosfet" and irf["polarity"] == "p" and irf["v_max"] == 55.0


async def test_inventory_import_modes_over_mcp(mcp_server):
    server, _ = mcp_server
    csv = "mpn,qty\nIRF4905,5\n"
    await server.call_tool("inventory_import", {"csv": csv})
    preview = _content_to_dict(await server.call_tool(
        "inventory_import", {"csv": csv, "mode": "merge", "dry_run": True}))
    assert preview["changes"][0]["changes"] == {"quantity": {"from": 5, "to": 10}}
    assert "would add" in preview["warnings"][0]
    skipped = _content_to_dict(await server.call_tool(
        "inventory_import", {"csv": csv, "mode": "insert"}))
    assert skipped["skipped"][0]["key"] == "part:IRF4905"
    listed = _content_to_dict(await server.call_tool("inventory_list", {}))
    assert listed["entries"][0]["quantity"] == 5


async def test_inventory_set_part_and_reject_unknown_library_id(mcp_server):
    server, _ = mcp_server
    out = _content_to_dict(await server.call_tool("inventory_set", {
        "mpn": "IRF9540N", "quantity": 5, "family": "mosfet", "polarity": "p",
    }))
    assert out["entry"]["key"] == "part:IRF9540N" and out["entry"]["kind"] == "part"
    # A library-kind entry still has to name something real.
    bad = _content_to_dict(await server.call_tool(
        "inventory_set", {"library_id": "not-a-component", "quantity": 1}))
    assert "no component with library id" in bad["error"]


async def test_inventory_check_reports_against_a_design(mcp_server):
    server, store = mcp_server
    design_id = _seed_design(store)
    await server.call_tool("inventory_set", {"library_id": "bme280", "quantity": 4})
    out = _content_to_dict(
        await server.call_tool("inventory_check", {"design_id": design_id}))
    assert out["design_id"] == design_id and "summary" in out
    missing = _content_to_dict(
        await server.call_tool("inventory_check", {"design_id": "nope"}))
    assert "error" in missing


async def test_component_check_and_create_over_mcp(tmp_path: Path):
    from wirestudio.library import Library
    from tests.test_library_check import BUNDLED, DRAFT

    library = Library(BUNDLED, tmp_path / "user")
    server = build_mcp_server(
        library, FileDesignStore(root=tmp_path / "designs"),
        inventory=FileInventoryStore(path=tmp_path / "inventory.json"),
    )
    report = _content_to_dict(await server.call_tool("component_check", {"yaml": DRAFT}))
    assert report["ok"] and report["saved"] == "" and report["not_checked"]

    created = _content_to_dict(await server.call_tool("component_create", {"yaml": DRAFT}))
    assert created["ok"] and created["saved"].endswith("led_driver_npn.yaml")
    assert library.component_source("led_driver_npn") == "user"

    bundled = _content_to_dict(await server.call_tool(
        "component_create", {"yaml": (BUNDLED / "components" / "bme280.yaml").read_text()}))
    assert not bundled["ok"] and any("bundled" in e for e in bundled["errors"])


async def test_buy_list_tool_uses_the_store_and_inventory(mcp_server, monkeypatch):
    import wirestudio.mcp.server as servermod
    from wirestudio.inventory.buy import BuyList

    server, store = mcp_server
    seen = {}

    def fake(design, library, inventory):
        seen["design"] = design.id
        seen["inventory"] = list(inventory)
        return BuyList(design_id=design.id, available=False, api_url="u", reason="down")
    monkeypatch.setattr(servermod, "buy_list", fake)
    design_id = _seed_design(store)
    body = _content_to_dict(await server.call_tool("buy_list", {"design_id": design_id}))
    assert body["available"] is False and body["reason"] == "down"
    assert seen["design"] == design_id and seen["inventory"] == []
    missing = _content_to_dict(await server.call_tool("buy_list", {"design_id": "nope"}))
    assert "error" in missing


async def test_apply_substitutions_sets_overrides_on_the_saved_design(mcp_server):
    server, store = mcp_server
    design_id = _seed_design(store)
    out = _content_to_dict(
        await server.call_tool("apply_substitutions", {"design_id": design_id}))
    assert out["ok"] is True and out["design_id"] == design_id
    assert isinstance(out["applied"], list) and isinstance(out["part_overrides"], dict)
    missing = _content_to_dict(
        await server.call_tool("apply_substitutions", {"design_id": "nope"}))
    assert "error" in missing


EXAMPLE_GARAGE = Path(__file__).resolve().parent.parent / "wirestudio" / "examples" / "garage-motion.json"


async def test_create_design_stores_validates_and_activates(mcp_server):
    server, store = mcp_server
    design = json.loads(EXAMPLE_GARAGE.read_text())
    out = _content_to_dict(await server.call_tool("create_design", {"design": design}))
    assert out["ok"] is True, out
    assert out["design_id"] == design["id"]
    assert store.exists(design["id"])
    assert out["active_design_id"] == design["id"]
    assert out["validate"]["components"] == len(design["components"])

    again = _content_to_dict(await server.call_tool("create_design", {"design": design}))
    assert again["ok"] is False and "exists" in again["error"]

    copy = _content_to_dict(await server.call_tool(
        "create_design", {"design": design, "design_id": "garage-copy", "activate": False}))
    assert copy["ok"] is True and copy["design_id"] == "garage-copy"
    assert copy["active_design_id"] == design["id"]
    assert store.exists("garage-copy")

    rendered = _content_to_dict(await server.call_tool("render", {}))
    assert "esphome:" in rendered["yaml"]


async def test_create_design_rejects_a_bad_body(mcp_server):
    server, store = mcp_server
    out = _content_to_dict(await server.call_tool("create_design", {"design": {"id": "broken"}}))
    assert out["ok"] is False and "error" in out
    assert not store.exists("broken")
    nameless = _content_to_dict(await server.call_tool("create_design", {"design": {}}))
    assert nameless["ok"] is False and "design_id" in nameless["error"]


async def test_mcp_tools_accept_every_argument_the_agent_tools_do(mcp_server):
    """An MCP client reaches the same handlers as the embedded agent, so a
    tool on both surfaces takes the same arguments; one missing on MCP
    leaves a task no MCP client can finish."""
    from wirestudio.agent.tools import TOOL_SCHEMAS

    server, _ = mcp_server
    mcp_props = {t.name: set(t.input_schema.get("properties", {})) for t in await server.list_tools()}
    missing = {
        t["name"]: sorted(set(t["input_schema"]["properties"]) - mcp_props[t["name"]])
        for t in TOOL_SCHEMAS if t["name"] in mcp_props
    }
    assert {k: v for k, v in missing.items() if v} == {}


async def test_add_bus_takes_a_1wire_pin_and_refuses_reserved_ids(mcp_server):
    server, store = mcp_server
    design_id = _seed_design(store)
    out = _content_to_dict(await server.call_tool(
        "add_bus", {"id": "wire0", "type": "1wire", "pin": "GPIO4", "design_id": design_id}))
    assert out["ok"], out
    assert {"id": "wire0", "type": "1wire", "pin": "GPIO4"}.items() <= store.load(design_id)["buses"][0].items()
    out = _content_to_dict(await server.call_tool(
        "add_bus", {"id": "uart0", "type": "uart", "rx": "GPIO16", "tx": "GPIO17", "design_id": design_id}))
    assert not out["ok"] and "reserved" in out["error"]
