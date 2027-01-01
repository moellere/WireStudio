"""`scripts/esphome_absorb.py`: what it drafts from ESPHome's schema, what
it leaves for a person, and what the rest of the studio makes of a draft.
The `esphome config` half runs in the workflow, which has ESPHome."""
from __future__ import annotations

import copy
import io
import re
import sys
import zipfile
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))

import esphome_absorb as ea  # noqa: E402

from wirestudio.library import default_library  # noqa: E402
from wirestudio.library.check import check_component_yaml  # noqa: E402

I2C = {"i2c_id": {"key": "GeneratedID", "use_id_type": "i2c::I2CBus"}}
UART = {"uart_id": {"key": "GeneratedID", "use_id_type": "uart::UARTComponent"}}
NAME = {"id": {"key": "GeneratedID"}, "name": {"key": "Required", "type": "string"}}


def _config(own: dict, *extends: str) -> dict:
    return {"schemas": {"CONFIG_SCHEMA": {
        "type": "schema", "schema": {"config_vars": own, "extends": list(extends)}}}}


def _schema() -> ea.Schema:
    docs = "*See also: [ZZ100 Light Sensor](https://esphome.io/components/sensor/zz100/#configuration-variables)*"
    return ea.Schema({
        "sensor": {"sensor": {"components": {"zz100": {}}, "schemas": {"_SENSOR_SCHEMA": {
            "type": "schema", "schema": {"config_vars": {**NAME, "accuracy_decimals": {
                "key": "Optional", "type": "integer"}}}}}}},
        "zz100": {"zz100.sensor": _config({
            **I2C,
            "address": {"key": "Optional", "default": "35", "docs": docs},
            "gain": {"key": "Optional", "type": "enum", "values": {"1X": None, "2X": None}},
            "interrupt_pin": {"key": "Optional", "type": "pin", "modes": ["input"]},
        }, "sensor._SENSOR_SCHEMA")},
        # Its readings sit in the base it shares with other variants.
        "zz200_base": {"zz200_base": {"schemas": {"BASE": {"type": "schema", "schema": {"config_vars": {
            "temperature": {"key": "Optional", "type": "schema",
                            "schema": {"extends": ["sensor._SENSOR_SCHEMA"]}}}}}}}},
        "zz200_i2c": {"zz200_i2c.sensor": _config(I2C, "zz200_base.BASE")},
        "zz300": {"zz300.sensor": _config({**UART, "channel": {"key": "Required", "type": "integer"}},
                                          "sensor._SENSOR_SCHEMA")},
        "zz400": {"zz400": {**_config(I2C), "pin": {}}},
        "zz500": {"zz500.sensor": _config({}, "sensor._SENSOR_SCHEMA")},
    })


@pytest.fixture(scope="module")
def drafted():
    text = ea.render_yaml(ea.draft(_schema(), "zz100"), "2099.1.0")
    lib = default_library()
    report = check_component_yaml(text, lib)
    assert report.ok, report.errors
    lib.register(report.component)
    return text, report.component, lib


def test_the_schema_download_names_its_client(monkeypatch):
    zipped = io.BytesIO()
    with zipfile.ZipFile(zipped, "w") as z:
        z.writestr("schema/zz100.json", '{"zz100": {}}')
    requests = []

    def urlopen(request, timeout):
        requests.append(request)
        return io.BytesIO(zipped.getvalue())

    monkeypatch.setattr(ea.urllib.request, "urlopen", urlopen)
    assert ea.Schema.load("2099.1.0").integrations() == {"zz100"}
    assert requests[0].full_url == "https://schema.esphome.io/2099.1.0/schema.zip"
    assert requests[0].get_header("User-agent")


def test_draft_carries_what_the_schema_says_and_marks_the_rest(drafted):
    text, comp, _ = drafted
    assert comp.name == "ZZ100 Light Sensor"
    assert comp.category == "sensor"
    assert [p.role for p in comp.electrical.pins] == ["VCC", "GND", "SDA", "SCL"]
    assert comp.params_schema["address"]["default"] == "0x23"
    assert comp.params_schema["gain"]["enum"] == ["1X", "2X"]
    # A field every sensor has is no param of this one.
    assert "accuracy_decimals" not in comp.params_schema
    assert comp.unverified == ["electrical", "kicad"]
    assert comp.electrical.vcc_max is None and comp.kicad is None
    assert "interrupt_pin" in comp.notes


def test_readings_inherited_from_a_shared_base_are_emitted():
    d = ea.draft(_schema(), "zz200_i2c")
    assert "temperature:" in d.template


@pytest.mark.parametrize("name, reason", [
    ("zz300", "`sensor.channel` needs a value"),
    ("zz400", "I/O expander"),
])
def test_what_the_schema_leaves_open_is_deferred(name, reason):
    with pytest.raises(ea.Deferred, match=reason):
        ea.draft(_schema(), name)


def test_plan_puts_new_parts_first_and_keeps_to_the_ledger():
    schema = _schema()
    p = ea.plan(schema, {"zz200_i2c", "zz300"}, {"zz400"}, ea.Ledger({}, {"zz300": "why"}))
    assert (p.new, p.backlog, p.retry) == (["zz100"], ["zz200_i2c"], ["zz300"])
    p = ea.plan(schema, set(), set(), ea.Ledger({"zz100": "not a part"}, {}))
    assert "zz100" not in p.new and "zz500" not in p.new


def test_ledger_rewrites_deferred_and_keeps_skip_comments(tmp_path):
    path = tmp_path / "ledger.yaml"
    path.write_text('# head\nskip:\n  # a group\n  a: "no"\n\ndeferred: {}\n')
    ledger = ea.Ledger.load(path)
    ledger.deferred["zz300"] = 'needs "x": y'
    ledger.save(path)
    assert path.read_text().startswith('# head\nskip:\n  # a group\n  a: "no"\n')
    assert ea.Ledger.load(path) == ledger
    before = path.read_text()
    ledger.save(path)
    assert path.read_text() == before


def test_committed_ledger_gives_every_reason():
    ledger = ea.Ledger.load(ea.LEDGER)
    assert all(ledger.skip.values()) and all(ledger.deferred.values())
    assert not set(ledger.skip) & set(ledger.deferred)
    assert not set(ledger.skip) & {c.id for c in default_library().list_components()}


def test_reason_is_esphomes_sentence_without_the_temp_path():
    out = ("INFO ESPHome 2099.1.0\nINFO Reading configuration /tmp/x/y.yaml...\nFailed config\n\n"
           "sensor.zz100: [source /tmp/x/y.yaml:9]\n  platform: zz100\n  \n"
           "  Needs a thing.\n  id: a\n")
    assert ea._reason(out) == "Needs a thing."


def test_uart_settings_esphome_demands_are_supplied_and_noted(monkeypatch, tmp_path):
    import check_examples as ce

    schema = _schema()
    del schema._keys["zz300.sensor"]["schemas"]["CONFIG_SCHEMA"]["schema"]["config_vars"]["channel"]
    bauds = []

    def gate(name, design, library, workdir, command):
        bauds.append(design.buses[0].baud_rate)
        ok = design.buses[0].baud_rate == 4800
        return ok, "" if ok else "Component zz300 requires baud rate 4800 for the uart referenced by uart_id."

    monkeypatch.setattr(ce, "_check_design", gate)
    text, problem = ea.esphome_config(ea.draft(schema, "zz300"), "2099.1.0", tmp_path)
    assert not problem and len(bauds) == 2
    assert "baud rate 4800" in yaml.safe_load(text)["notes"]


def test_move_pin_updates_every_place_that_states_it(monkeypatch, tmp_path):
    import esphome_support as es

    for name in ("README.md", "CONTRIBUTING.md"):
        (tmp_path / name).write_text("pip install 'esphome==2099.1.0'\n")
    (tmp_path / "names.txt").write_text("# head\n# esphome==2099.1.0\nold\n")
    monkeypatch.setattr(ea, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(ea, "VERSION_FILE", tmp_path / "version.txt")
    monkeypatch.setattr(ea, "INTEGRATIONS", tmp_path / "names.txt")
    monkeypatch.setattr(es, "main", lambda argv: 0)
    ea.move_pin("2099.1.0", "2099.2.0", ["a", "b"])
    assert (tmp_path / "version.txt").read_text() == "2099.2.0\n"
    assert (tmp_path / "names.txt").read_text() == "# head\n# esphome==2099.2.0\na\nb\n"
    assert "==2099.2.0" in (tmp_path / "README.md").read_text()


def test_a_failing_example_changes_nothing(monkeypatch, tmp_path):
    import check_examples as ce

    (tmp_path / "2099.1.0.json").write_text("{}")

    def fails(argv):
        Path(argv[1]).write_text("{}")
        return 1

    monkeypatch.setattr(ea, "SUPPORT", tmp_path)
    monkeypatch.setattr(ce, "main", fails)
    assert not ea.examples_pass("2099.1.1")
    assert [p.name for p in tmp_path.iterdir()] == ["2099.1.0.json"]


def test_the_pin_is_stated_once_and_repeated_faithfully():
    pin = ea.VERSION_FILE.read_text().strip()
    assert f"esphome=={pin}" in ea.INTEGRATIONS.read_text()
    for doc in ("README.md", "CONTRIBUTING.md"):
        stated = re.findall(r"==(20\d\d\.\d+\.\d+)", (REPO_ROOT / doc).read_text())
        assert stated and set(stated) == {pin}
    for wf in (REPO_ROOT / ".github" / "workflows").glob("*.yml"):
        assert f"esphome=={pin}" not in wf.read_text(), wf.name


@pytest.fixture
def design_with_draft(garage_motion_design):
    raw = copy.deepcopy(garage_motion_design.model_dump(exclude_none=True))
    for n in (1, 2):
        raw["components"].append({"id": f"lux{n}", "library_id": "zz100", "label": f"Lux {n}", "params": {}})
    return type(garage_motion_design).model_validate(raw)


def test_a_design_using_a_draft_is_warned_once_per_part(drafted, design_with_draft, garage_motion_design):
    from wirestudio.validate import check_unverified

    _, _, lib = drafted
    warnings = check_unverified(design_with_draft, lib)
    assert [w.code for w in warnings] == ["component_unverified"]
    assert warnings[0].text.startswith("lux1, lux2 (zz100): ")
    assert "datasheet" in warnings[0].text and "schematic" in warnings[0].text
    assert check_unverified(garage_motion_design, lib) == []


@pytest.fixture
def library_with_drafts(drafted, tmp_path, monkeypatch):
    """zz100 as drafted, and zz101, the same part filled in."""
    monkeypatch.setenv("LIBRARY_USER_DIR", str(tmp_path))
    lib = default_library()
    raw = yaml.safe_load(drafted[0]) | {"use_cases": ["zzlight"]}
    lib.save_component("zz100", yaml.safe_dump(raw))
    del raw["unverified"]
    lib.save_component("zz101", yaml.safe_dump(raw | {"id": "zz101"}))
    return lib


def test_a_draft_is_tagged_in_the_index_and_kept_out_of_the_coverage_bar(library_with_drafts):
    import coverage_matrix as cm

    from wirestudio.agent.agent import _build_library_context

    index = _build_library_context(library_with_drafts)
    assert index.count('"unverified"') == sum(bool(c.unverified) for c in library_with_drafts.list_components())
    assert '"unverified"' in index
    ids = {c.id for c in cm._verified(library_with_drafts)}
    assert "zz101" in ids and "zz100" not in ids


def test_a_filled_in_block_still_marked_is_pointed_out(drafted):
    raw = yaml.safe_load(drafted[0])
    raw["electrical"]["vcc_max"] = 3.6
    report = check_component_yaml(yaml.safe_dump(raw), default_library())
    assert any("`electrical` is filled in" in w for w in report.warnings)


def test_the_recommender_ranks_a_draft_below_an_equal_match(library_with_drafts):
    from wirestudio.recommend.recommender import recommend_components

    ranked = [r for r in recommend_components(library_with_drafts, "zzlight") if r.library_id.startswith("zz")]
    assert [r.library_id for r in ranked] == ["zz101", "zz100"]
    assert "datasheet" in ranked[1].rationale
