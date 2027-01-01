"""HTTP request / response models. Distinct from `wirestudio.model` and
`wirestudio.library` so the wire shapes can evolve independently.
"""
from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

from wirestudio.inventory import ImportMode


class _S(BaseModel):
    model_config = ConfigDict(extra="forbid")


class McpTokenResponse(_S):
    token: str = Field(description="Current MCP bearer token.")
    managed: Literal["file", "env"] = Field(
        description="Token source: 'file' (rotatable here) or 'env' (set via "
        "WIRESTUDIO_MCP_TOKEN, read-only)."
    )


class BoardSummary(_S):
    source: str = Field(default="bundled", description="'bundled' or 'user' (LIBRARY_USER_DIR).")
    id: str = Field(description="Board library id, e.g. 'esp32-devkitc-v4'.")
    name: str = Field(description="Human-readable board name.")
    mcu: str = Field(description="MCU family, e.g. 'esp32' or 'esp8266'.")
    chip_variant: str = Field(description="Specific chip variant, e.g. 'esp32c3'.")
    framework: str = Field(description="Default build framework ('arduino' or 'esp-idf').")
    platformio_board: str = Field(description="PlatformIO board key used in the generated YAML.")
    hardware_only: bool = Field(default=False, description="No firmware is generated for it: wiring, schematic and PCB only.")
    flash_size_mb: Optional[int] = Field(default=None, description="Onboard flash size in MB, if known.")
    image: Optional[str] = Field(default=None, description="Product-image URL for the board picker, if known.")
    rail_names: list[str] = Field(description="Power rail names the board exposes, e.g. ['3V3', 'GND'].")
    revisions: list[str] = Field(
        default_factory=list,
        description="Hardware revisions the board file distinguishes (`design.board.revision`); empty for most boards.",
    )


class ComponentSummary(_S):
    id: str = Field(description="Component library id, e.g. 'bme280'.")
    name: str = Field(description="Human-readable component name.")
    category: str = Field(description="Component category, e.g. 'sensor' or 'display'.")
    use_cases: list[str] = Field(description="Capability tags the recommender matches queries against.")
    aliases: list[str] = Field(description="Alternative names/part numbers the component is known by.")
    hardware_only: bool = Field(default=False, description="ESPHome has no driver for it: wiring, schematic and PCB only.")
    required_components: list[str] = Field(
        description="Library ids this component depends on, e.g. an I2C bus."
    )
    current_ma_typical: Optional[float] = Field(
        default=None, description="Typical current draw in mA, if characterised."
    )
    current_ma_peak: Optional[float] = Field(
        default=None, description="Peak current draw in mA, if characterised."
    )
    source: str = Field(default="bundled", description="'bundled' ships with wirestudio; 'user' was created at runtime into LIBRARY_USER_DIR.")
    unverified: list[str] = Field(default_factory=list, description="Blocks nobody has filled in from a datasheet: 'electrical', 'kicad'.")


class ModuleSummary(_S):
    id: str = Field(description="Module library id, e.g. 'oled-knob-13'.")
    name: str = Field(description="Human-readable module name -- the BOM line.")
    category: str = Field(description="Always 'module'.")
    description: Optional[str] = Field(default=None, description="What the module is.")
    use_cases: list[str] = Field(description="Capability tags the picker filters on.")
    component_count: int = Field(description="Number of components the module inserts.")


class ExampleSummary(_S):
    id: str = Field(description="Bundled example id, e.g. 'garage-motion'.")
    name: str = Field(description="Human-readable example name.")
    description: str = Field(description="One-line description of what the example builds.")
    board_library_id: str = Field(description="Library id of the board the example targets.")
    mcu: str = Field(description="The example's `board.mcu` ('esp32', 'esp8266', ...).")


class CompatibilityWarning(_S):
    severity: str = Field(description="Severity level: 'info', 'warn', or 'error'.")
    code: str = Field(description="Stable machine-readable warning code.")
    pin: str = Field(description="Pin the warning concerns.")
    component_id: str = Field(description="Design component id the warning concerns.")
    pin_role: str = Field(description="Component pin role the warning concerns.")
    message: str = Field(description="Human-readable explanation of the issue.")


class RenderResponse(_S):
    yaml: str = Field(description="Rendered ESPHome YAML.")
    ascii: str = Field(description="ASCII wiring diagram and BOM.")
    compatibility_warnings: list[CompatibilityWarning] = Field(
        default_factory=list, description="Pin/electrical compatibility warnings raised while rendering."
    )


class SolverWarning(_S):
    level: str = Field(description="Severity level: 'info', 'warn', or 'error'.")
    code: str = Field(description="Stable machine-readable warning code.")
    text: str = Field(description="Human-readable explanation.")


class PinAssignment(_S):
    component_id: str = Field(description="Design component id whose pin was assigned.")
    pin_role: str = Field(description="Component pin role that was assigned.")
    old_target: dict = Field(description="Connection target before the solver ran.")
    new_target: dict = Field(description="Connection target the solver chose.")


class SolvePinsResponse(_S):
    design: dict = Field(description="The design with solver-assigned pins applied.")
    assigned: list[PinAssignment] = Field(description="Pin assignments the solver made.")
    unresolved: list[SolverWarning] = Field(
        description="Connections the solver could not assign a legal pin to."
    )
    warnings: list[SolverWarning] = Field(description="Non-fatal issues raised during solving.")
    compatibility_warnings: list[CompatibilityWarning] = Field(
        default_factory=list, description="Pin/electrical compatibility warnings for the solved design."
    )


class ValidateResponse(_S):
    ok: bool = Field(description="True when the design has no error-level warnings.")
    design_id: str = Field(description="Id of the validated design.")
    name: str = Field(description="Name of the validated design.")
    component_count: int = Field(description="Number of components in the design.")
    bus_count: int = Field(description="Number of buses in the design.")
    connection_count: int = Field(description="Number of connections in the design.")
    warnings: list[dict] = Field(description="Design-level warnings carried in design.json.")
    compatibility_warnings: list[CompatibilityWarning] = Field(
        default_factory=list, description="Pin/electrical compatibility warnings for the design."
    )


class AgentTurnRequest(_S):
    session_id: Optional[str] = Field(
        default=None, description="Existing session to continue; omit to start a new one."
    )
    design: dict = Field(description="The current design.json the agent should operate on.")
    message: str = Field(description="The user's natural-language message for this turn.")


class AgentToolCall(_S):
    tool: str = Field(description="Name of the tool the agent invoked.")
    input: dict = Field(description="Arguments the agent passed to the tool.")
    is_error: bool = Field(description="True when the tool call returned an error.")


class AgentTurnResponse(_S):
    session_id: str = Field(description="Session id (newly created if none was supplied).")
    design: dict = Field(description="The design.json after the agent's edits this turn.")
    assistant_text: str = Field(description="The agent's natural-language reply.")
    tool_calls: list[AgentToolCall] = Field(description="Tools the agent invoked during the turn.")
    stop_reason: str = Field(description="Why the turn ended, e.g. 'end_turn'.")
    usage: dict = Field(description="Token usage reported by the model.")


class AgentSessionMessage(_S):
    role: str = Field(description="Message author: 'user' or 'assistant'.")
    content: str = Field(description="Message text.")
    timestamp: str = Field(description="ISO 8601 timestamp the message was recorded.")


class AgentSession(_S):
    session_id: str = Field(description="Session id.")
    messages: list[AgentSessionMessage] = Field(description="Conversation history, oldest first.")


class UseCaseEntry(_S):
    """One row of GET /library/use_cases."""
    use_case: str = Field(description="The capability tag.")
    count: int = Field(description="How many library components advertise this use_case.")
    example_components: list[str] = Field(
        description="Up to 3 library ids advertising the use_case, for hover preview."
    )


class ComponentYamlRequest(_S):
    yaml: str = Field(description="Full component YAML text, the shape of wirestudio/library/components/*.yaml.")
    overwrite: bool = Field(default=False, description="Replace an existing user-library component with the same id.")


class ComponentCheckResponse(_S):
    ok: bool = Field(description="No errors. Warnings and unverified items may still be present.")
    library_id: str = Field(default="", description="The component id the YAML declares.")
    exists: str = Field(default="", description="'bundled', 'user' or '' for where the id already resolves.")
    errors: list[str] = Field(default_factory=list, description="Problems that block saving.")
    warnings: list[str] = Field(default_factory=list, description="Suspicious but not blocking.")
    unverified: list[str] = Field(default_factory=list, description="Checks this server could not run (missing KiCad libraries).")
    not_checked: list[str] = Field(default_factory=list, description="What no check here ever covers.")
    verified: list[str] = Field(default_factory=list, description="Declared electrical rules that passed at the block's defaults, with the numbers used.")
    saved: str = Field(default="", description="Path written, when created.")


class BoardYamlRequest(_S):
    yaml: str = Field(description="Full board YAML text, the shape of wirestudio/library/boards/*.yaml.")
    overwrite: bool = Field(default=False, description="Replace an existing user-library board with the same id.")


class BoardCheckResponse(_S):
    ok: bool = Field(description="No errors. Warnings and unverified items may still be present.")
    library_id: str = Field(default="", description="The board id the YAML declares.")
    exists: str = Field(default="", description="'bundled', 'user' or '' for where the id already resolves.")
    errors: list[str] = Field(default_factory=list, description="Problems that block saving.")
    warnings: list[str] = Field(default_factory=list, description="Suspicious but not blocking.")
    unverified: list[str] = Field(default_factory=list, description="Checks this server could not run (missing KiCad libraries).")
    not_checked: list[str] = Field(default_factory=list, description="What no check here ever covers.")
    verified: list[str] = Field(default_factory=list, description="What was rendered or looked up and passed.")
    saved: str = Field(default="", description="Path written, when created.")


class RecommendRequest(_S):
    query: str = Field(description="Free-text capability query, e.g. 'temperature humidity'.")
    limit: int = Field(default=10, description="Maximum number of matches to return.")
    constraints: Optional[dict] = Field(
        default=None, description="Optional filters (voltage, max current, bus, excluded categories)."
    )
    use_inventory: bool = Field(
        default=True,
        description="When true, parts already in the local inventory get a ranking boost.",
    )


class Recommendation(_S):
    library_id: str = Field(description="Recommended component's library id.")
    name: str = Field(description="Human-readable component name.")
    category: str = Field(description="Component category.")
    use_cases: list[str] = Field(description="Capability tags the component advertises.")
    aliases: list[str] = Field(description="Alternative names/part numbers.")
    required_components: list[str] = Field(description="Library ids this component depends on.")
    current_ma_typical: Optional[float] = Field(
        default=None, description="Typical current draw in mA, if characterised."
    )
    current_ma_peak: Optional[float] = Field(
        default=None, description="Peak current draw in mA, if characterised."
    )
    vcc_min: Optional[float] = Field(default=None, description="Minimum supply voltage in volts, if known.")
    vcc_max: Optional[float] = Field(default=None, description="Maximum supply voltage in volts, if known.")
    score: float = Field(description="Recommender score; higher ranks first.")
    in_examples: int = Field(description="Number of bundled examples that use this component.")
    rationale: str = Field(description="Human-readable explanation of why it was recommended.")
    on_hand: int = Field(default=0, description="Quantity of this part in the local inventory.")
    parts_on_hand: int = Field(default=0, description="For a subcircuit component: how many of its discrete parts the inventory covers.")
    parts_total: int = Field(default=0, description="For a subcircuit component: how many discrete parts the drawer would track.")
    notes: Optional[str] = Field(default=None, description="Extra caveats or usage notes, if any.")


class RecommendResponse(_S):
    query: str = Field(description="The query that was matched.")
    matches: list[Recommendation] = Field(description="Recommended components, highest score first.")


class SaveDesignRequest(_S):
    design: dict = Field(description="The design.json to persist.")
    design_id: Optional[str] = Field(
        default=None, description="Id to save under; if absent, derived from design.id."
    )


class SaveDesignResponse(_S):
    id: str = Field(description="Id the design was saved under.")
    saved_at: str = Field(description="ISO 8601 timestamp the design was saved.")


class SavedDesignSummary(_S):
    id: str = Field(description="Saved design id.")
    name: str = Field(description="Design name.")
    description: str = Field(description="Design description.")
    board_library_id: str = Field(description="Library id of the design's board.")
    mcu: str = Field(description="The design's `board.mcu`.")
    saved_at: str = Field(description="ISO 8601 timestamp the design was last saved.")
    component_count: int = Field(description="Number of components in the design.")


class FleetStatus(_S):
    available: bool = Field(description="True when the fleet addon is configured and reachable.")
    reason: Optional[str] = Field(
        default=None, description="Why the fleet is unavailable, when available is false."
    )
    url: Optional[str] = Field(
        default=None, description="Configured fleet base URL (token is never returned)."
    )


class FleetPushRequest(_S):
    design: dict = Field(description="The design.json to push to the fleet addon.")
    compile: bool = Field(default=False, description="Enqueue an OTA compile after pushing the YAML.")
    device_name: Optional[str] = Field(
        default=None, description="Override device name; defaults to fleet.device_name or design.id."
    )
    strict: bool = Field(
        default=False, description="Refuse the push when warn/error compatibility entries remain."
    )
    lorawan_secrets: Optional[dict[str, str]] = Field(
        default=None,
        description=(
            "Optional `{dev_eui, join_eui, app_key}` mapping. When present, "
            "the renderer substitutes these literal values for the matching "
            "`!secret <name>` references in the lorawan: block, so the pushed "
            "YAML carries the keys minted by /lorawan/provision-esphome "
            "without needing a separate write to the fleet's secrets.yaml. "
            "Any key not provided keeps its !secret reference."
        ),
    )


class FleetPushResponse(_S):
    filename: str = Field(description="Filename the YAML was stored under on the fleet addon.")
    created: bool = Field(description="True if a new device file was created, false if updated.")
    run_id: Optional[str] = Field(default=None, description="Compile run id, when compile was requested.")
    enqueued: int = Field(default=0, description="Number of compile jobs enqueued.")


class PrintWardenPrinter(_S):
    name: str = Field(description="Printer name as the warden knows it, e.g. 'garagex4'.")
    location: Optional[str] = Field(default=None, description="Where the printer is; also accepted as `where`.")
    state: Optional[str] = Field(default=None, description="Klipper print state (standby, printing, ...).")
    klippy: Optional[str] = Field(default=None, description="Klipper host state (ready, shutdown, ...).")
    loaded_material: Optional[str] = Field(default=None, description="Material of the active spool.")
    materials: list[str] = Field(default_factory=list, description="Materials the printer has slicer profiles for.")
    qualities: list[str] = Field(default_factory=list, description="Slicing qualities the printer offers.")
    bed: Optional[str] = Field(default=None, description="Bed record: clear, occupied or unknown.")


class EnclosurePrintStatus(_S):
    available: bool = Field(description="True when PRINT_WARDEN_URL is set and the warden answers /healthz.")
    reason: Optional[str] = Field(default=None, description="Why the warden is unavailable, when available is false.")
    url: Optional[str] = Field(default=None, description="Configured warden base URL (token is never returned).")
    version: Optional[str] = Field(default=None, description="The warden's reported version.")
    printers: list[PrintWardenPrinter] = Field(default_factory=list, description="Printers under the warden's watch.")
    locations: list[str] = Field(default_factory=list, description="Distinct printer locations, usable as `where`.")


class EnclosurePrintRequest(_S):
    design: dict = Field(description="The design.json whose board's enclosure shell to print.")
    where: str = Field(description="A warden printer name or a location ('covington'); a location is routed.")
    material: str = Field(description="Filament material, e.g. 'PETG'; must match what the printer has loaded to start.")
    quality: str = Field(default="standard", description="Slicing quality the printer offers (draft, standard, fine, ...).")
    tunables: dict[str, float] = Field(
        default_factory=dict,
        description="OpenSCAD tunables overriding the shell's defaults (wall, floor, clearance, standoff_h, "
        "standoff_d, standoff_hole, port_clearance, component_h), in mm.",
    )
    copies: int = Field(default=1, ge=1, le=20, description="Copies arranged on one plate.")


class EnclosurePrintResponse(_S):
    job_id: str = Field(description="The warden's job id; poll it with GET /enclosure/print/jobs/{job_id}.")
    name: Optional[str] = Field(default=None, description="Job name on the warden.")
    printer: str = Field(description="Printer the job was staged on.")
    routed: bool = Field(default=False, description="True when `where` was a location and the warden chose the printer.")
    state: str = Field(description="Job state on the warden (staged, awaiting_approval, ...).")
    material: str = Field(description="Material the job was sliced for.")
    quality: str = Field(description="Quality the job was sliced at.")
    est_seconds: Optional[float] = Field(default=None, description="Slicer's print-time estimate.")
    est_human: Optional[str] = Field(default=None, description="Estimate corrected by the printer's history, readable.")
    filament_g: Optional[float] = Field(default=None, description="Filament the slice uses, grams.")
    preview_url: Optional[str] = Field(default=None, description="Top-down preview of the sliced plate.")
    warnings: list[str] = Field(default_factory=list, description="Advisory notes from the warden's checks.")
    slice_blockers: list[str] = Field(default_factory=list, description="Findings that stop the start until the operator waives them.")
    queue: Optional[dict] = Field(default=None, description="What the printer's queue did with the job (offered or why not).")
    starts: str = Field(description="How the print starts; never from here.")


class EnclosurePrintJob(_S):
    job_id: str = Field(description="The warden's job id.")
    printer: str = Field(description="Printer the job belongs to.")
    state: str = Field(description="Job state on the warden.")
    est_human: Optional[str] = Field(default=None, description="Corrected estimate, readable.")
    preview_url: Optional[str] = Field(default=None, description="Top-down preview of the sliced plate.")
    can_start: bool = Field(description="The warden's start policy verdict right now.")
    blockers: list[str] = Field(default_factory=list, description="Why can_start is false.")
    warnings: list[str] = Field(default_factory=list, description="Advisory notes from the warden's checks.")
    slice_blockers: list[str] = Field(default_factory=list, description="Findings awaiting the operator's waiver.")
    log: list = Field(default_factory=list, description="The job's transition log.")


class DashboardTarget(_S):
    name: str = Field(description="Target name, as passed to /esphome/push.")
    label: str = Field(description="Name to show for it.")
    url: Optional[str] = Field(default=None, description="The configured dashboard URL.")
    available: bool = Field(description="True when the URL is set and the dashboard answers.")
    reason: Optional[str] = Field(default=None, description="Why it is unavailable, when it is.")
    default: bool = Field(default=False, description="True for the target a push without `target` goes to.")


class DashboardStatus(_S):
    available: bool = Field(description="True when the default dashboard is configured and answers.")
    reason: Optional[str] = Field(default=None, description="Why it is unavailable, when it is.")
    url: Optional[str] = Field(default=None, description="The default dashboard's URL.")
    targets: list[DashboardTarget] = Field(default_factory=list, description="Every configured dashboard, default first.")


class DashboardPushRequest(_S):
    design: dict = Field(description="The design.json to render and push to the dashboard.")
    compile: bool = Field(default=True, description="Start a compile on the dashboard after writing the YAML.")
    device_name: Optional[str] = Field(default=None, description="Filename stem on the dashboard; defaults to fleet.device_name, then the design id.")
    target: Optional[str] = Field(default=None, description="Dashboard to push to, by name from /esphome/status; the default one when omitted.")
    strict: bool = Field(default=False, description="Refuse the push when warn/error compatibility issues remain.")
    lorawan_secrets: Optional[dict[str, str]] = Field(
        default=None,
        description="Optional `{dev_eui, join_eui, app_key}` mapping inlined into the lorawan: block, as on /fleet/push.",
    )


class DashboardPushResponse(_S):
    filename: str = Field(description="Filename the YAML was written under on the dashboard.")
    created: bool = Field(description="True if the dashboard did not have this filename before.")
    run_id: Optional[str] = Field(default=None, description="Compile run id (studio-local), when compile was requested.")
    target: str = Field(default="default", description="Name of the dashboard the YAML went to.")


class DashboardRunStatus(_S):
    run_id: str
    filename: str
    verdict: str = Field(description="running | passed | failed.")
    error: Optional[str] = Field(default=None, description="Relay-side failure, when the compile never produced an exit code.")
    started_at: str
    target: str = Field(default="default", description="Name of the dashboard running the compile.")


class RepoStatus(_S):
    available: bool = Field(description="True when the repository is configured and the token can read its branch.")
    reason: Optional[str] = Field(default=None, description="Why it is unavailable, when it is.")
    repo: Optional[str] = Field(default=None, description="owner/name of the configured repository.")
    branch: Optional[str] = Field(default=None, description="Branch commits go to.")
    url: Optional[str] = Field(default=None, description="Web URL of the directory files are committed to.")


class RepoPushRequest(_S):
    design: dict = Field(description="The design.json to render and commit.")
    device_name: Optional[str] = Field(default=None, description="Filename stem; defaults to fleet.device_name, then the design id.")
    overwrite: bool = Field(default=False, description="Replace a file whose last commit was not made by WireStudio.")
    strict: bool = Field(default=False, description="Refuse the push when warn/error compatibility issues remain.")


class RepoPushResponse(_S):
    filename: str = Field(description="Filename the YAML was committed under.")
    created: bool = Field(description="True if the repository did not have this file before.")
    changed: bool = Field(description="False when the file already held this YAML and nothing was committed.")
    commit: Optional[str] = Field(default=None, description="SHA of the commit, when one was made.")
    url: Optional[str] = Field(default=None, description="Web URL of the file.")


class FleetJobLogResponse(_S):
    log: str = Field(description="Compile log text from the requested offset.")
    offset: int = Field(description="Byte offset to pass on the next poll to resume the log.")
    finished: bool = Field(description="True when the compile job has finished.")


class FleetJobStatus(_S):
    job_id: str = Field(description="Addon job id.")
    target: str = Field(description="YAML filename the job compiled.")
    state: str = Field(description="Addon job state: pending/working/success/failed/timed_out/cancelled.")
    finished_at: Optional[str] = Field(default=None, description="ISO timestamp the job reached a terminal state.")


class FleetRunStatus(_S):
    run_id: str = Field(description="Compile run id from the Push-to-fleet response.")
    verdict: str = Field(
        description="Aggregated compile verdict: running | passed | failed | cancelled | unknown."
    )
    jobs: list[FleetJobStatus] = Field(
        description="Per-target jobs belonging to the run; empty when the run has aged out of the queue."
    )


class InventoryEntryModel(_S):
    key: str = Field(default="", description="Store key: the library id, or 'part:<mpn>' for a discrete part.")
    library_id: str = Field(default="", description="Library id, for the 'component' and 'module' kinds.")
    mpn: str = Field(default="", description="Manufacturer part number, for the 'part' kind.")
    kind: str = Field(default="component", description="Part kind: 'component', 'module' or 'part'.")
    quantity: int = Field(description="Number of this part on hand. Non-negative.")
    min_quantity: int = Field(default=0, description="Low-stock threshold; 0 = none. Low when quantity <= this.")
    low_stock: bool = Field(default=False, description="True when on hand is at/below the threshold.")
    location: str = Field(default="", description="Free-text bin/location, e.g. 'drawer 3'.")
    note: str = Field(default="", description="Free-text note about the part.")
    family: str = Field(default="", description="Part family: bjt, mosfet, resistor, capacitor, inductor, diode, regulator, connector, ic, other.")
    polarity: str = Field(default="", description="npn / pnp for BJTs, n / p for MOSFETs; free text otherwise.")
    package: str = Field(default="", description="Package, e.g. 'TO-220', 'TO-92'.")
    pinout: str = Field(default="", description="Pin order as printed, e.g. 'G-D-S'.")
    value: str = Field(default="", description="Value for passives, e.g. '470', '10k', '100nF'.")
    v_max: Optional[float] = Field(default=None, description="Maximum voltage magnitude, volts.")
    i_max: Optional[float] = Field(default=None, description="Maximum current magnitude, amps.")


class SetInventoryRequest(_S):
    kind: str = Field(default="component", description="Part kind: 'component' or 'module'.")
    quantity: int = Field(description="Number of this part on hand. Non-negative.")
    min_quantity: int = Field(default=0, description="Low-stock threshold; 0 = none.")
    location: str = Field(default="", description="Free-text bin/location.")
    note: str = Field(default="", description="Free-text note about the part.")


class ImportInventoryRequest(_S):
    csv: str = Field(default="", description="Spreadsheet CSV text.")
    mode: ImportMode = Field(
        default="replace",
        description="What a row matching an existing entry does: 'replace' overwrites "
                    "it, 'merge' adds the quantity and updates only what the CSV "
                    "provides, 'insert' leaves it alone.")
    dry_run: bool = Field(default=False, description="Report the result without saving.")


class SetPartRequest(_S):
    """A discrete part with no library file: transistors, passives, regulators."""
    quantity: int = Field(description="Number of this part on hand. Non-negative.")
    min_quantity: int = Field(default=0, description="Low-stock threshold; 0 = none.")
    location: str = Field(default="", description="Free-text bin/location.")
    note: str = Field(default="", description="Free-text note about the part.")
    family: str = Field(default="", description="Part family: bjt, mosfet, resistor, capacitor, inductor, diode, regulator, connector, ic, other.")
    polarity: str = Field(default="", description="npn / pnp for BJTs, n / p for MOSFETs.")
    package: str = Field(default="", description="Package, e.g. 'TO-220'.")
    pinout: str = Field(default="", description="Pin order as printed, e.g. 'G-D-S'.")
    value: str = Field(default="", description="Value for passives, e.g. '10k'.")
    v_max: Optional[float] = Field(default=None, description="Maximum voltage magnitude, volts.")
    i_max: Optional[float] = Field(default=None, description="Maximum current magnitude, amps.")


class InventoryCheckRequest(_S):
    design: dict = Field(description="The design.json to cross-check against the inventory.")


class InventoryCheckLine(_S):
    library_id: str = Field(description="Library id of the BOM part.")
    kind: str = Field(description="Part kind: 'component' or 'module'.")
    name: str = Field(description="Human-readable part name.")
    needed: int = Field(description="Quantity the design needs.")
    on_hand: int = Field(description="Quantity in the local inventory.")
    status: str = Field(description="'have' (enough), 'partial' (some, short), or 'need' (none).")
    location: str = Field(default="", description="Inventory location for the part, if recorded.")
    note: str = Field(default="", description="Inventory note for the part, if recorded.")


class InventorySubstitute(_S):
    """A drawer part proposed in place of one the design calls for. Never applied."""
    mpn: str = Field(description="Manufacturer part number of the candidate.")
    key: str = Field(description="Inventory key, 'part:<mpn>'.")
    headroom: dict[str, Optional[float]] = Field(
        default_factory=dict,
        description="Candidate rating over the circuit's need, keyed 'v' and 'i'; null when either side is unknown.",
    )
    rank: int = Field(default=0, description="Order among the line's proposals, 0 first: known pinout and package, then no marginal rating, then quantity on hand.")
    on_hand: int = Field(description="Quantity of the candidate in the local inventory.")
    location: str = Field(default="", description="Inventory location, if recorded.")
    caveats: list[str] = Field(description="What the comparison did not cover; read before swapping.")


class InventoryPartCheckLine(_S):
    """One discrete part the board carries: a subcircuit part or a design passive."""
    value: str = Field(description="Value as printed on the board, e.g. 'IRF4905' or '10k'.")
    family: str = Field(description="Part family; empty when the designator names something the drawer doesn't track.")
    refs: list[str] = Field(description="Reference designators needing this part.")
    needed: int = Field(description="Quantity the design needs.")
    on_hand: int = Field(description="Quantity in the local inventory.")
    status: str = Field(description="'have', 'partial', 'need', 'assumed' (common passive, not inventoried) or 'untracked'.")
    matched: str = Field(default="", description="Inventory key that satisfied the line, if any.")
    location: str = Field(default="", description="Inventory location for the part, if recorded.")
    substitutes: list[InventorySubstitute] = Field(
        default_factory=list,
        description="Drawer parts that pass family, polarity, package and rating checks for a 'need' or 'partial' semiconductor. Proposals only.",
    )
    keys: list[str] = Field(default_factory=list, description="Subcircuit part keys ('<component id>.<part id>') behind `refs`; the targets for `part_overrides`.")
    substituted_for: list[str] = Field(default_factory=list, description="Library values a part_override replaced on this line.")


class AppliedSubstitution(_S):
    value: str = Field(description="The part the design called for, as printed.")
    mpn: str = Field(description="The drawer part now overriding it.")
    keys: list[str] = Field(description="part_overrides keys that were set.")
    refs: list[str] = Field(description="Designators affected.")
    caveats: list[str] = Field(description="What the comparison did not cover.")


class InventoryApplyResponse(_S):
    design: dict = Field(description="The design with part_overrides updated.")
    applied: list[AppliedSubstitution] = Field(description="One entry per line that received its best-ranked substitute.")


class PickItemModel(_S):
    label: str = Field(description="Component name, or the value printed on a part.")
    needed: int
    on_hand: int
    refs: list[str] = Field(description="Designators, or component instance ids.")
    status: str
    inventory_key: str = Field(default="", description="Inventory entry that satisfies the item, if any.")


class PickGroupModel(_S):
    kind: str = Field(description="'location' (a drawer location), 'unlocated' (in stock, no location recorded), 'assumed' (common value nobody inventories) or 'missing'.")
    location: str = Field(default="", description="The drawer location for kind 'location'.")
    items: list[PickItemModel]


class InventoryCheckResponse(_S):
    design_id: str = Field(description="Id of the checked design.")
    lines: list[InventoryCheckLine] = Field(description="One line per distinct BOM part.")
    summary: dict[str, int] = Field(description="Counts keyed by status: have / partial / need.")
    parts: list[InventoryPartCheckLine] = Field(
        default_factory=list,
        description="Discrete parts: subcircuit expansions and design passives.",
    )
    parts_summary: dict[str, int] = Field(
        default_factory=dict,
        description="Counts keyed by status across `parts`.",
    )
    pick_list: list[PickGroupModel] = Field(
        default_factory=list,
        description="What to pull, grouped by where it is: drawer locations first, then unlocated stock, assumed common values, and what is missing.",
    )
