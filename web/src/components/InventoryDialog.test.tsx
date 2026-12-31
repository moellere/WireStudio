import { beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { InventoryDialog } from "./InventoryDialog";
import { api } from "../api/client";
import type { InventoryImportMode, InventoryImportResult } from "../types/api";

vi.mock("../api/client", async () => {
  const actual = await vi.importActual<typeof import("../api/client")>("../api/client");
  return {
    ...actual,
    api: {
      ...actual.api,
      listInventory: vi.fn(), listComponents: vi.fn(), listModules: vi.fn(), importInventoryCsv: vi.fn(),
    },
  };
});
const mockApi = api as unknown as Record<string, ReturnType<typeof vi.fn>>;

function result(mode: InventoryImportMode, dryRun: boolean): InventoryImportResult {
  const merge = mode === "merge";
  return {
    mode, dry_run: dryRun, imported: 0, updated: 1, header_row: 1,
    changes: [{
      row: 2, key: "part:IRF4905", action: "update",
      changes: merge
        ? { quantity: { from: 5, to: 8 } }
        : { quantity: { from: 5, to: 3 }, note: { from: "matched", to: "" } },
      kept: merge ? ["pinout"] : [],
    }],
    skipped: [],
    rejected: [{ row: 3, reason: "looks like a summary row", raw: { mpn: "Total" } }],
    warnings: merge ? ["this file was already imported on 2026-12-31"] : [],
  };
}

async function pick() {
  const { container } = render(<InventoryDialog onClose={vi.fn()} />);
  const input = (container.ownerDocument.querySelector('input[type="file"]')) as HTMLInputElement;
  const file = new File(["mpn,qty\nIRF4905,3\n"], "order.csv", { type: "text/csv" });
  file.text = async () => "mpn,qty\nIRF4905,3\n";
  await userEvent.upload(input, file);
  await screen.findByRole("region", { name: "Import preview" });
}

beforeEach(() => {
  for (const f of ["listInventory", "listComponents", "listModules"]) mockApi[f].mockReset().mockResolvedValue([]);
  mockApi.importInventoryCsv.mockReset().mockImplementation(
    async (_csv: string, mode: InventoryImportMode = "replace", dryRun = false) => result(mode, dryRun),
  );
});

describe("InventoryDialog import", () => {
  it("previews a replace without saving, showing blanked fields and unusable rows", async () => {
    await pick();
    expect(mockApi.importInventoryCsv.mock.calls).toEqual([[expect.any(String), "replace", true]]);
    expect(screen.getByText(/quantity 5 → 3; note matched → blank/)).toBeInTheDocument();
    expect(screen.getByText(/looks like a summary row/)).toBeInTheDocument();
  });

  it("re-previews on a mode change, then imports in that mode", async () => {
    await pick();
    await userEvent.selectOptions(screen.getByLabelText("Import mode"), "merge");
    expect(await screen.findByText(/quantity 5 → 8; kept its own pinout/)).toBeInTheDocument();
    expect(screen.getByText(/already imported on/)).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "Import" }));
    await waitFor(() => expect(screen.getByRole("status")).toHaveTextContent("Imported order.csv: 0 added, 1 updated, 1 not usable."));
    expect(mockApi.importInventoryCsv).toHaveBeenLastCalledWith(expect.any(String), "merge");
    expect(screen.queryByRole("region", { name: "Import preview" })).toBeNull();
  });

  it("cancel drops the import", async () => {
    await pick();
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(screen.queryByRole("region", { name: "Import preview" })).toBeNull();
    expect(mockApi.importInventoryCsv).toHaveBeenCalledTimes(1);
  });
});
