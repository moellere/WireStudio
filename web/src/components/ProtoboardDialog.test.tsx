import { beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { ProtoboardDialog } from "./ProtoboardDialog";
import { api, ApiError } from "../api/client";
import type { Design, ProtoboardLayoutResponse } from "../types/api";

vi.mock("../api/client", async () => {
  const actual = await vi.importActual<typeof import("../api/client")>("../api/client");
  return { ...actual, api: { ...actual.api, designProtoboard: vi.fn() } };
});
const mockApi = api as unknown as { designProtoboard: ReturnType<typeof vi.fn> };

const base: Design = {
  schema_version: "0.1",
  id: "bike",
  name: "Bike",
  board: { library_id: "esp32-s3-supermini", mcu: "esp32" },
  components: [],
  buses: [],
  connections: [],
  requirements: [],
  warnings: [],
} as Design;

const layout: ProtoboardLayoutResponse = {
  ok: true,
  board: "adafruit-perma-proto-half",
  module: { first_pin: "E1", usb: "left", socketed: true },
  parts: [{ ref: "R1", part: "r1", pins: { "1": "A5", "2": "A7" } }],
  wires: [{ holes: ["A8", "W8"], side: "top" }],
  nets: { GND: ["2@A7"] },
  warnings: [
    { level: "info", code: "protoboard_unplaced", text: "U1 (u1) not placed: its lead order is not in the library" },
    { level: "warn", code: "protoboard_net_split", text: "GND is split" },
  ],
  svg: "<svg xmlns='http://www.w3.org/2000/svg'/>",
};

beforeEach(() => {
  mockApi.designProtoboard.mockReset();
  URL.createObjectURL = vi.fn(() => "blob:sheet");
  URL.revokeObjectURL = vi.fn();
});

describe("ProtoboardDialog", () => {
  it("asks for a profile when the design has none", () => {
    render(<ProtoboardDialog design={base} onDesignChange={vi.fn()} onClose={vi.fn()} />);
    expect(screen.getByText("No protoboard")).toBeInTheDocument();
    expect(mockApi.designProtoboard).not.toHaveBeenCalled();
  });

  it("shows the sheet, findings and notes; pin writes the layout back", async () => {
    mockApi.designProtoboard.mockResolvedValue(layout);
    const onDesignChange = vi.fn();
    const design = { ...base, protoboard: { board: "adafruit-perma-proto-half" } } as Design;
    render(<ProtoboardDialog design={design} onDesignChange={onDesignChange} onClose={vi.fn()} />);
    expect(await screen.findByAltText("protoboard build sheet")).toHaveAttribute("src", "blob:sheet");
    expect(screen.getByText("1 check finding")).toBeInTheDocument();
    expect(screen.getByText(/lead order is not in the library/)).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "Pin layout" }));
    const pinned = onDesignChange.mock.calls[0][0](design).protoboard;
    expect(pinned).toEqual({
      board: "adafruit-perma-proto-half",
      module: layout.module,
      parts: [{ part: "r1", pins: { "1": "A5", "2": "A7" } }],
      wires: layout.wires,
    });
  });

  it("surfaces a server error", async () => {
    mockApi.designProtoboard.mockRejectedValue(new ApiError(422, "x", { detail: "no protoboard profile 'gone'" }));
    const design = { ...base, protoboard: { board: "gone" } } as Design;
    render(<ProtoboardDialog design={design} onDesignChange={vi.fn()} onClose={vi.fn()} />);
    await waitFor(() => expect(screen.getByText(/no protoboard profile 'gone'/)).toBeInTheDocument());
  });
});
