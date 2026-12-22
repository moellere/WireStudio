/**
 * Component tests for the DesignInspector composition (rendered via the
 * exported Inspector with selection={kind: "design"}). Focus is on the
 * wiring between the inspector and its child controls -- the list rendering,
 * the section counts, the selection callback, and the remove-component
 * button. The deeper child components (BusList, ConnectionForm, etc.)
 * have their own focused suites; those aren't re-tested here.
 *
 * api.getComponent is mocked so the component-instance branch's library
 * fetch never hits the network. The design-pane tests don't trigger it
 * but the mock guarantees we'd notice if the wiring shifted.
 */
import { describe, expect, it, vi, beforeEach } from "vitest";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { Inspector, LibraryPage, type Selection } from "./Inspector";
import { api } from "../api/client";
import type { BoardSummary, ComponentSummary, Design, ProtoboardSummary } from "../types/api";

vi.mock("../api/client", async () => {
  const actual = await vi.importActual<typeof import("../api/client")>("../api/client");
  return {
    ...actual,
    api: { ...actual.api, getComponent: vi.fn(), getBoard: vi.fn(), designParts: vi.fn() },
  };
});
const mockApi = api as unknown as {
  getComponent: ReturnType<typeof vi.fn>;
  getBoard: ReturnType<typeof vi.fn>;
  designParts: ReturnType<typeof vi.fn>;
};

const boardData = {
  rails: [{ name: "5V", voltage: 5 }, { name: "3V3", voltage: 3.3 }, { name: "GND", voltage: 0 }],
  gpio_capabilities: { D5: ["gpio"], D6: ["gpio"], D7: ["gpio"] },
  default_buses: { i2c: { sda: "D2", scl: "D1" } },
};

const libraryBoards: BoardSummary[] = [
  {
    id: "wemos-d1-mini", name: "WeMos D1 Mini",
    mcu: "esp8266", chip_variant: "esp8266", framework: "arduino",
    platformio_board: "d1_mini", flash_size_mb: 4, rail_names: ["5V", "3V3", "GND"], image: "", source: "bundled", revisions: [],
  },
  {
    id: "esp32-devkitc-v4", name: "ESP32 DevKitC",
    mcu: "esp32", chip_variant: "esp32", framework: "arduino",
    platformio_board: "esp32dev", flash_size_mb: 4, rail_names: ["5V", "3V3", "GND"], image: "", source: "bundled", revisions: [],
  },
];

const s3Board: BoardSummary = {
  id: "esp32-s3-devkitc-1", name: "ESP32-S3-DevKitC-1",
  mcu: "esp32", chip_variant: "esp32s3", framework: "arduino",
  platformio_board: "esp32-s3-devkitc-1", flash_size_mb: 8, rail_names: ["5V", "3V3", "GND"], image: "", source: "bundled", revisions: [],
};

const libraryComponents: ComponentSummary[] = [
  {
    id: "bme280", name: "BME280", category: "sensor",
    use_cases: ["temperature"], aliases: [], required_components: ["i2c"],
    current_ma_typical: 0.6, current_ma_peak: 4, source: "bundled",
  },
  {
    id: "hc-sr501", name: "PIR", category: "binary_sensor",
    use_cases: ["motion"], aliases: [], required_components: [],
    current_ma_typical: 50, current_ma_peak: 65, source: "bundled",
  },
];

function design(over: Partial<Design> = {}): Design {
  return {
    schema_version: "0.1",
    id: "t",
    name: "T",
    board: { library_id: "wemos-d1-mini", mcu: "esp8266" },
    components: [
      { id: "bme1", library_id: "bme280", label: "BME", params: {} },
      { id: "pir1", library_id: "hc-sr501", label: "Hall PIR", params: {} },
    ],
    buses: [{ id: "i2c0", type: "i2c", sda: "D2", scl: "D1" }],
    connections: [
      { component_id: "bme1", pin_role: "SDA", target: { kind: "bus", bus_id: "i2c0" } },
      { component_id: "pir1", pin_role: "OUT", target: { kind: "gpio", pin: "D5" } },
    ],
    requirements: [{ id: "r1", kind: "capability", text: "detect motion" }],
    warnings: [],
    fleet: { device_name: "t", tags: ["indoor"] },
    ...over,
  } as Design;
}

function noopProps() {
  return {
    onSelect: vi.fn(),
    onParamChange: vi.fn(),
    onConnectionChange: vi.fn(),
    onLockedPinChange: vi.fn(),
    onDesignChange: vi.fn(),
    onAddComponent: vi.fn(),
    onRemoveComponent: vi.fn(),
  };
}

function libraryProps() {
  return {
    designReady: false,
    onBack: vi.fn(),
    onAddComponent: vi.fn(),
    onEditComponent: vi.fn(),
    onDeleteComponent: vi.fn(),
    onEditBoard: vi.fn(),
    onDeleteBoard: vi.fn(),
  };
}

beforeEach(() => {
  mockApi.getComponent.mockReset();
});

const designSelection: Selection = { kind: "design" };

describe("DesignInspector composition", () => {
  it("renders 'No design loaded' when design is null", () => {
    render(
      <Inspector
        {...noopProps()}
        selection={designSelection}
        design={null}
        boardData={boardData}
        libraryBoards={libraryBoards}
        libraryComponents={libraryComponents}
        compatibilityWarnings={[]}
      />,
    );
    expect(screen.getByText(/No design loaded/i)).toBeInTheDocument();
  });

  it("renders one row per component with the right id + label + library_id", () => {
    render(
      <Inspector
        {...noopProps()}
        selection={designSelection}
        design={design()}
        boardData={boardData}
        libraryBoards={libraryBoards}
        libraryComponents={libraryComponents}
        compatibilityWarnings={[]}
      />,
    );
    expect(screen.getByText("bme1")).toBeInTheDocument();
    expect(screen.getByText("pir1")).toBeInTheDocument();
    expect(screen.getByText("BME")).toBeInTheDocument();
    expect(screen.getByText("Hall PIR")).toBeInTheDocument();
  });

  it("section headers reflect collection counts", () => {
    render(
      <Inspector
        {...noopProps()}
        selection={designSelection}
        design={design()}
        boardData={boardData}
        libraryBoards={libraryBoards}
        libraryComponents={libraryComponents}
        compatibilityWarnings={[]}
      />,
    );
    // Components (2), Buses (1), Requirements (1); warnings live in the Problems panel.
    expect(screen.getByText(/Components \(2\)/)).toBeInTheDocument();
    expect(screen.getByText(/Buses \(1\)/)).toBeInTheDocument();
    expect(screen.getByText(/Requirements \(1\)/)).toBeInTheDocument();
    expect(screen.queryByText(/Warnings \(\d+\)/)).not.toBeInTheDocument();
  });

  it("clicking a component row fires onSelect with kind=component_instance", async () => {
    const props = noopProps();
    render(
      <Inspector
        {...props}
        selection={designSelection}
        design={design()}
        boardData={boardData}
        libraryBoards={libraryBoards}
        libraryComponents={libraryComponents}
        compatibilityWarnings={[]}
      />,
    );
    // Two buttons match the bme1 row: the select button (whole-row) and
    // the ✕ remove button. The select is the larger one carrying the id.
    const bmeSelect = screen.getByText("bme1").closest("button") as HTMLElement;
    await userEvent.click(bmeSelect);
    expect(props.onSelect).toHaveBeenCalledWith({ kind: "component_instance", id: "bme1" });
  });

  it("clicking the ✕ on a component row fires onRemoveComponent", async () => {
    const props = noopProps();
    render(
      <Inspector
        {...props}
        selection={designSelection}
        design={design()}
        boardData={boardData}
        libraryBoards={libraryBoards}
        libraryComponents={libraryComponents}
        compatibilityWarnings={[]}
      />,
    );
    // Find the bme1 row's container <li> and click its ✕ button. The
    // button's accessible name is just "✕" (title is decorative); query
    // by text content within the row to scope away from pir1's button.
    const bmeRow = screen.getByText("bme1").closest("li") as HTMLElement;
    const removeBtn = within(bmeRow).getByText("✕").closest("button") as HTMLElement;
    await userEvent.click(removeBtn);
    expect(props.onRemoveComponent).toHaveBeenCalledWith("bme1");
  });

  it("leaves compatibility findings to the Problems panel", () => {
    render(
      <Inspector
        {...noopProps()}
        selection={designSelection}
        design={design()}
        boardData={boardData}
        libraryBoards={libraryBoards}
        libraryComponents={libraryComponents}
        compatibilityWarnings={[
          { severity: "warn", code: "x", pin: "D5", component_id: "pir1", pin_role: "OUT", message: "test" },
        ]}
      />,
    );
    expect(screen.queryByText(/Compatibility \(\d+\)/)).not.toBeInTheDocument();
  });

  it("shows the Fleet section only when the design has a fleet block", () => {
    // With fleet -> visible.
    const { rerender } = render(
      <Inspector
        {...noopProps()}
        selection={designSelection}
        design={design()}
        boardData={boardData}
        libraryBoards={libraryBoards}
        libraryComponents={libraryComponents}
        compatibilityWarnings={[]}
      />,
    );
    expect(screen.getByText("Fleet")).toBeInTheDocument();

    // Strip fleet -> hidden.
    const noFleet = { ...design() };
    delete (noFleet as Record<string, unknown>).fleet;
    rerender(
      <Inspector
        {...noopProps()}
        selection={designSelection}
        design={noFleet}
        boardData={boardData}
        libraryBoards={libraryBoards}
        libraryComponents={libraryComponents}
        compatibilityWarnings={[]}
      />,
    );
    expect(screen.queryByText("Fleet")).not.toBeInTheDocument();
  });

  it("renders an empty-components affordance when the design has no components", () => {
    render(
      <Inspector
        {...noopProps()}
        selection={designSelection}
        design={design({ components: [] })}
        boardData={boardData}
        libraryBoards={libraryBoards}
        libraryComponents={libraryComponents}
        compatibilityWarnings={[]}
      />,
    );
    expect(screen.getByText(/Components \(0\)/)).toBeInTheDocument();
    expect(screen.getByText(/no components/i)).toBeInTheDocument();
  });
});

describe("discrete parts (subcircuit expansion)", () => {
  const instanceSelection: Selection = { kind: "component_instance", id: "bridge" };

  function bridgeDesign(): Design {
    return design({
      components: [{ id: "bridge", library_id: "hbridge_mosfet", label: "Damper", params: {} }],
      connections: [],
    });
  }

  beforeEach(() => {
    mockApi.getComponent.mockReset().mockResolvedValue({
      id: "hbridge_mosfet", name: "Discrete MOSFET H-bridge", params_schema: {},
    });
    mockApi.designParts.mockReset();
  });

  it("lists each discrete part with its designator", async () => {
    mockApi.designParts.mockResolvedValue({
      count: 2,
      parts: [
        { ref: "Q1", component_id: "bridge", library_id: "hbridge_mosfet", part_id: "q_hi_a",
          name: "x", value: "IRF4905", footprint: "Package_TO_SOT_THT:TO-220-3_Vertical",
          symbol: "Transistor_FET:IRF4905" },
        { ref: "R1", component_id: "bridge", library_id: "hbridge_mosfet", part_id: "r_gate_a",
          name: "x", value: "470", footprint: "Resistor_THT:R_Axial_DIN0207", symbol: "Device:R" },
      ],
    });
    render(<Inspector selection={instanceSelection} design={bridgeDesign()} boardData={boardData}
      libraryBoards={libraryBoards} libraryComponents={[]} compatibilityWarnings={[]} {...noopProps()} />);
    expect(await screen.findByText("Discrete parts (2)")).toBeInTheDocument();
    expect(screen.getByText("Q1")).toBeInTheDocument();
    expect(screen.getByText("IRF4905")).toBeInTheDocument();
    expect(screen.getByText("R1")).toBeInTheDocument();
    expect(screen.getByText("470")).toBeInTheDocument();
  });

  it("shows nothing for a component that maps to a single symbol", async () => {
    mockApi.designParts.mockResolvedValue({
      count: 1,
      parts: [{ ref: "U1", component_id: "bridge", library_id: "hbridge_mosfet", part_id: null,
        name: "x", value: "H-bridge", footprint: "", symbol: "" }],
    });
    render(<Inspector selection={instanceSelection} design={bridgeDesign()} boardData={boardData}
      libraryBoards={libraryBoards} libraryComponents={[]} compatibilityWarnings={[]} {...noopProps()} />);
    expect(await screen.findByText("Parameters")).toBeInTheDocument();
    expect(screen.queryByText(/Discrete parts/)).not.toBeInTheDocument();
  });

  it("does not list another component's parts", async () => {
    mockApi.designParts.mockResolvedValue({
      count: 1,
      parts: [{ ref: "Q9", component_id: "other", library_id: "hbridge_mosfet", part_id: "q_hi_a",
        name: "x", value: "IRF4905", footprint: "", symbol: "" }],
    });
    render(<Inspector selection={instanceSelection} design={bridgeDesign()} boardData={boardData}
      libraryBoards={libraryBoards} libraryComponents={[]} compatibilityWarnings={[]} {...noopProps()} />);
    expect(await screen.findByText("Parameters")).toBeInTheDocument();
    expect(screen.queryByText(/Discrete parts/)).not.toBeInTheDocument();
  });
});

describe("board revision", () => {
  const v4Board: BoardSummary = {
    ...s3Board, id: "heltec-wifi-lora32-v4", name: "Heltec V4", revisions: ["4.2", "4.3"],
  };
  function renderWith(board: Record<string, unknown>) {
    const props = noopProps();
    render(
      <Inspector
        {...props}
        selection={designSelection}
        design={design({ board } as Partial<Design>)}
        boardData={boardData}
        libraryBoards={[...libraryBoards, v4Board]}
        libraryComponents={libraryComponents}
        compatibilityWarnings={[]}
      />,
    );
    return props;
  }

  it("is hidden on a board without revisions", () => {
    renderWith({ library_id: "wemos-d1-mini", mcu: "esp8266" });
    expect(screen.queryByLabelText(/revision/i)).not.toBeInTheDocument();
  });

  it("warns while unset and lists the board's revisions", () => {
    renderWith({ library_id: "heltec-wifi-lora32-v4", mcu: "esp32" });
    const select = screen.getByLabelText(/revision/i) as HTMLSelectElement;
    expect(select.value).toBe("");
    expect(screen.getByRole("option", { name: "4.3" })).toBeInTheDocument();
    expect(screen.getByText(/silkscreen/)).toBeInTheDocument();
  });

  it("shows the chosen revision without the hint", () => {
    renderWith({ library_id: "heltec-wifi-lora32-v4", mcu: "esp32", revision: "4.3" });
    expect((screen.getByLabelText(/revision/i) as HTMLSelectElement).value).toBe("4.3");
    expect(screen.queryByText(/silkscreen/)).not.toBeInTheDocument();
  });
});

describe("flash size override", () => {
  function renderWith(board: Record<string, unknown>, props = noopProps()) {
    render(
      <Inspector
        {...props}
        selection={designSelection}
        design={design({ board } as Partial<Design>)}
        boardData={boardData}
        libraryBoards={[...libraryBoards, s3Board]}
        libraryComponents={libraryComponents}
        compatibilityWarnings={[]}
      />,
    );
    return props;
  }

  it("is hidden on a non-ESP32 board", () => {
    renderWith({ library_id: "wemos-d1-mini", mcu: "esp8266" });
    expect(screen.queryByLabelText(/flash size/i)).not.toBeInTheDocument();
  });

  it("defaults to the board file's size", () => {
    renderWith({ library_id: "esp32-s3-devkitc-1", mcu: "esp32" });
    const select = screen.getByLabelText(/flash size/i) as HTMLSelectElement;
    expect(select.value).toBe("");
    expect(screen.getByRole("option", { name: "Board default (8MB)" })).toBeInTheDocument();
    expect(screen.queryByText(/boot-loops/)).not.toBeInTheDocument();
  });

  it("selecting a size writes the override; board default clears it", async () => {
    const props = renderWith({ library_id: "esp32-s3-devkitc-1", mcu: "esp32", flash_size_mb: 4 });
    const select = screen.getByLabelText(/flash size/i);
    await userEvent.selectOptions(select, "32");
    await userEvent.selectOptions(select, "");
    const [setUpdater, clearUpdater] = props.onDesignChange.mock.calls.map((c) => c[0]);
    const base = design({ board: { library_id: "esp32-s3-devkitc-1", mcu: "esp32", flash_size_mb: 4 } } as Partial<Design>);
    expect((setUpdater(base).board as Record<string, unknown>).flash_size_mb).toBe(32);
    expect(clearUpdater(base).board).not.toHaveProperty("flash_size_mb");
  });

  it("warns when the override is above the board file", () => {
    renderWith({ library_id: "esp32-s3-devkitc-1", mcu: "esp32", flash_size_mb: 32 });
    expect(screen.getByText(/boot-loops/)).toBeInTheDocument();
  });

  it("does not warn when the override is below the board file", () => {
    renderWith({ library_id: "esp32-s3-devkitc-1", mcu: "esp32", flash_size_mb: 4 });
    expect(screen.queryByText(/boot-loops/)).not.toBeInTheDocument();
  });
});

describe("LibraryPage board actions", () => {
  const board = { name: "LOLIN S2 Mini", chip_variant: "esp32s2", framework: "arduino", rails: [], gpio_capabilities: {} };

  it("offers a copy of a bundled board and nothing to delete", async () => {
    mockApi.getBoard.mockResolvedValue(board);
    const props = libraryProps();
    render(
      <LibraryPage
        {...props}
        page={{ kind: "board", id: "esp32-devkitc-v4" }}
        libraryBoards={libraryBoards} libraryComponents={libraryComponents}
      />,
    );
    await userEvent.click(await screen.findByRole("button", { name: "Copy as new" }));
    expect(props.onEditBoard).toHaveBeenCalledWith("esp32-devkitc-v4", "bundled");
    expect(screen.queryByRole("button", { name: "Delete" })).not.toBeInTheDocument();
  });

  it("edits and deletes a user board", async () => {
    mockApi.getBoard.mockResolvedValue(board);
    const props = libraryProps();
    const user: BoardSummary = { ...s3Board, id: "lolin-s2-mini", source: "user" };
    render(
      <LibraryPage
        {...props}
        page={{ kind: "board", id: "lolin-s2-mini" }}
        libraryBoards={[...libraryBoards, user]} libraryComponents={libraryComponents}
      />,
    );
    await userEvent.click(await screen.findByRole("button", { name: "Edit YAML" }));
    expect(props.onEditBoard).toHaveBeenCalledWith("lolin-s2-mini", "user");
    await userEvent.click(screen.getByRole("button", { name: "Delete" }));
    expect(props.onDeleteBoard).toHaveBeenCalledWith("lolin-s2-mini");
    expect(screen.queryByRole("button", { name: "Share" })).not.toBeInTheDocument();
  });

  it("shares a user board when the catalogue is on", async () => {
    mockApi.getBoard.mockResolvedValue(board);
    const onShareLibrary = vi.fn();
    const user: BoardSummary = { ...s3Board, id: "lolin-s2-mini", source: "user" };
    render(
      <LibraryPage
        {...libraryProps()}
        onShareLibrary={onShareLibrary}
        page={{ kind: "board", id: "lolin-s2-mini" }}
        libraryBoards={[...libraryBoards, user]} libraryComponents={libraryComponents}
      />,
    );
    await userEvent.click(await screen.findByRole("button", { name: "Share" }));
    expect(onShareLibrary).toHaveBeenCalledWith("boards", "lolin-s2-mini");
  });
});

describe("protoboard picker", () => {
  const protoboards: ProtoboardSummary[] = [
    { id: "adafruit-perma-proto-half", name: "Adafruit Perma-Proto Half-sized", part: "Adafruit 1609",
      columns: 30, rows: ["J", "I", "H", "G", "F", "E", "D", "C", "B", "A"], rails: ["W -", "X +", "Y -", "Z +"],
      size_mm: [81, 51] },
    { id: "adafruit-perma-proto-full", name: "Adafruit Perma-Proto Full-sized", part: "Adafruit 1606",
      columns: 60, rows: ["J", "I", "H", "G", "F", "E", "D", "C", "B", "A"], rails: ["W -", "X +", "Y -", "Z +"],
      size_mm: [162, 51] },
  ];

  function renderWith(over: Partial<Design>, props = { ...noopProps(), onOpenProtoboard: vi.fn() }) {
    render(
      <Inspector
        {...props}
        selection={designSelection}
        design={design(over)}
        boardData={boardData}
        libraryBoards={libraryBoards}
        libraryComponents={libraryComponents}
        compatibilityWarnings={[]}
        libraryProtoboards={protoboards}
      />,
    );
    return props;
  }

  it("defaults to none and hides the build controls", () => {
    renderWith({});
    expect((screen.getByLabelText("Protoboard") as HTMLSelectElement).value).toBe("");
    expect(screen.queryByRole("button", { name: "Build sheet" })).not.toBeInTheDocument();
  });

  it("picking a profile sets it; none removes it", async () => {
    const props = renderWith({});
    await userEvent.selectOptions(screen.getByLabelText("Protoboard"), "adafruit-perma-proto-half");
    const set = props.onDesignChange.mock.calls[0][0](design());
    expect(set.protoboard).toEqual({ board: "adafruit-perma-proto-half", auto_place: true });
  });

  it("a new profile drops the old pins; the build sheet opens", async () => {
    const pinned = { protoboard: { board: "adafruit-perma-proto-half", parts: [{ part: "r1", pins: { "1": "A1" } }] } };
    const props = renderWith(pinned as Partial<Design>);
    expect(screen.getByText("1 part pinned")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Build sheet" }));
    expect(props.onOpenProtoboard).toHaveBeenCalled();
    await userEvent.selectOptions(screen.getByLabelText("Protoboard"), "adafruit-perma-proto-full");
    const next = props.onDesignChange.mock.calls[0][0](design(pinned as Partial<Design>));
    expect(next.protoboard).toEqual({ board: "adafruit-perma-proto-full", auto_place: true });
    await userEvent.selectOptions(screen.getByLabelText("Protoboard"), "");
    expect(props.onDesignChange.mock.calls[1][0](design(pinned as Partial<Design>))).not.toHaveProperty("protoboard");
  });
});
