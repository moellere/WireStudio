import type { Design, ProtoboardLayoutResponse } from "../types/api";

export interface ComponentInstance {
  id: string;
  library_id: string;
  label: string;
  role?: string;
  params?: Record<string, unknown>;
}

export type ConnectionTarget =
  | { kind: "rail"; rail: string }
  | { kind: "gpio"; pin: string }
  | { kind: "bus"; bus_id: string }
  | {
      kind: "expander_pin";
      expander_id: string;
      number: number;
      mode?: string;
      inverted?: boolean;
    }
  | { kind: "component"; component_id: string }
  | { kind: "net"; component_id: string; net: string };

export interface ConnectionRow {
  index: number;       // index into design.connections, for stable identity
  component_id: string;
  pin_role: string;
  target: ConnectionTarget;
  /** The pin name from `components[i].locked_pins[role]` if the user has
   *  locked this role; null otherwise. Read-only -- the inspector mutates
   *  the lock via setLockedPin, not by editing this field. */
  locked_pin: string | null;
}

export function readComponents(d: Design | null): ComponentInstance[] {
  if (!d || !Array.isArray(d.components)) return [];
  return (d.components as Array<Record<string, unknown>>).map((c) => ({
    id: String(c.id),
    library_id: String(c.library_id),
    label: String(c.label),
    role: c.role ? String(c.role) : undefined,
    params: (c.params as Record<string, unknown> | undefined) ?? undefined,
  }));
}

/**
 * Return a new design with `params[paramKey]` of the named component instance
 * set to `value`. Passing `undefined` deletes the key. Pure: never mutates `d`.
 */
export function updateComponentParam(
  d: Design,
  componentInstanceId: string,
  paramKey: string,
  value: unknown,
): Design {
  const components = (d.components as Array<Record<string, unknown>> | undefined) ?? [];
  const next = components.map((c) => {
    if (c.id !== componentInstanceId) return c;
    const params = { ...((c.params as Record<string, unknown> | undefined) ?? {}) };
    if (value === undefined) {
      delete params[paramKey];
    } else {
      params[paramKey] = value;
    }
    return { ...c, params };
  });
  return { ...d, components: next };
}

export function isDirty(original: Design | null, current: Design | null): boolean {
  if (!original || !current) return false;
  // Designs are JSON-shaped; stringify is fine at the scale we have.
  return JSON.stringify(original) !== JSON.stringify(current);
}

export function readConnections(d: Design | null, componentId?: string): ConnectionRow[] {
  if (!d || !Array.isArray(d.connections)) return [];
  const components = (d.components as Array<Record<string, unknown>> | undefined) ?? [];
  const locksByCid = new Map<string, Record<string, string>>();
  for (const c of components) {
    const lp = c.locked_pins as Record<string, string> | undefined;
    if (lp && typeof lp === "object") {
      locksByCid.set(String(c.id), lp);
    }
  }
  // ⚡ Bolt: Use a single-pass loop to avoid intermediate array allocations from .map().filter()
  const result: ConnectionRow[] = [];
  const conns = d.connections as Array<Record<string, unknown>>;
  for (let index = 0; index < conns.length; index++) {
    const c = conns[index];
    const cid = String(c.component_id);
    if (componentId && cid !== componentId) continue;

    const role = String(c.pin_role);
    const locks = locksByCid.get(cid);
    result.push({
      index,
      component_id: cid,
      pin_role: role,
      target: c.target as ConnectionTarget,
      locked_pin: locks && typeof locks[role] === "string" ? locks[role] : null,
    });
  }
  return result;
}

/**
 * Set or clear a single (componentId, pinRole) entry in a component's
 * `locked_pins` map. Passing `null` removes the entry; if the resulting
 * map is empty the field itself is dropped to keep the JSON tidy.
 * Pure: never mutates `d`.
 */
export function setLockedPin(
  d: Design,
  componentId: string,
  pinRole: string,
  pin: string | null,
): Design {
  const components = (d.components as Array<Record<string, unknown>> | undefined) ?? [];
  return {
    ...d,
    components: components.map((c) => {
      if (c.id !== componentId) return c;
      const existing = (c.locked_pins as Record<string, string> | undefined) ?? {};
      const next: Record<string, string> = { ...existing };
      if (pin === null || pin === "") {
        delete next[pinRole];
      } else {
        next[pinRole] = pin;
      }
      const { locked_pins: _drop, ...rest } = c;
      return Object.keys(next).length > 0
        ? { ...rest, locked_pins: next }
        : rest;
    }),
  };
}

/**
 * Replace the target of a single connection identified by its index in
 * `design.connections`. Pure: never mutates `d`.
 */
export function updateConnectionTarget(
  d: Design,
  index: number,
  target: ConnectionTarget,
): Design {
  const connections = (d.connections as Array<Record<string, unknown>> | undefined) ?? [];
  const next = connections.map((c, i) => (i === index ? { ...c, target } : c));
  return { ...d, connections: next };
}

export interface BusSummary {
  id: string;
  type: string;
}

export function readBuses(d: Design | null): BusSummary[] {
  if (!d || !Array.isArray(d.buses)) return [];
  return (d.buses as Array<Record<string, unknown>>).map((b) => ({
    id: String(b.id),
    type: String(b.type),
  }));
}

export interface Requirement {
  id: string;
  kind: "capability" | "environment" | "constraint";
  text: string;
}

export function readRequirements(d: Design | null): Requirement[] {
  if (!d || !Array.isArray(d.requirements)) return [];
  return (d.requirements as Array<Record<string, unknown>>).map((r) => ({
    id: String(r.id ?? ""),
    kind: (r.kind as Requirement["kind"]) ?? "capability",
    text: String(r.text ?? ""),
  }));
}

export function updateRequirement(d: Design, index: number, patch: Partial<Requirement>): Design {
  const reqs = (d.requirements as Array<Record<string, unknown>> | undefined) ?? [];
  const next = reqs.map((r, i) => (i === index ? { ...r, ...patch } : r));
  return { ...d, requirements: next };
}

export function addRequirement(d: Design): Design {
  const reqs = (d.requirements as Array<Record<string, unknown>> | undefined) ?? [];
  // Auto-generate an id like r1, r2, ... that isn't already used.
  const used = new Set<string>();
  for (const r of reqs) used.add(String(r.id));
  let n = reqs.length + 1;
  while (used.has(`r${n}`)) n += 1;
  const fresh = { id: `r${n}`, kind: "capability", text: "" };
  return { ...d, requirements: [...reqs, fresh] };
}

export function removeRequirement(d: Design, index: number): Design {
  const reqs = (d.requirements as Array<Record<string, unknown>> | undefined) ?? [];
  return { ...d, requirements: reqs.filter((_, i) => i !== index) };
}

export interface DesignWarning {
  level: "info" | "warn" | "error";
  code: string;
  text: string;
}

export function readWarnings(d: Design | null): DesignWarning[] {
  if (!d || !Array.isArray(d.warnings)) return [];
  return (d.warnings as Array<Record<string, unknown>>).map((w) => ({
    level: (w.level as DesignWarning["level"]) ?? "info",
    code: String(w.code ?? ""),
    text: String(w.text ?? ""),
  }));
}

export function updateWarning(d: Design, index: number, patch: Partial<DesignWarning>): Design {
  const ws = (d.warnings as Array<Record<string, unknown>> | undefined) ?? [];
  const next = ws.map((w, i) => (i === index ? { ...w, ...patch } : w));
  return { ...d, warnings: next };
}

export function addWarning(d: Design): Design {
  const ws = (d.warnings as Array<Record<string, unknown>> | undefined) ?? [];
  const fresh = { level: "info", code: "", text: "" };
  return { ...d, warnings: [...ws, fresh] };
}

export function removeWarning(d: Design, index: number): Design {
  const ws = (d.warnings as Array<Record<string, unknown>> | undefined) ?? [];
  return { ...d, warnings: ws.filter((_, i) => i !== index) };
}

export function setBoardLibraryId(d: Design, libraryId: string, mcu: string): Design {
  // A flash size measured on the old board says nothing about the new one,
  // and carrying it over is the direction that boot-loops. A revision names
  // the old board's wiring.
  const board = { ...((d.board as Record<string, unknown> | undefined) ?? {}) };
  delete board.flash_size_mb;
  delete board.revision;
  return { ...d, board: { ...board, library_id: libraryId, mcu } };
}

export function setBoardRevision(d: Design, revision: string | null): Design {
  const board = { ...((d.board as Record<string, unknown> | undefined) ?? {}) };
  if (revision === null) delete board.revision;
  else board.revision = revision;
  return { ...d, board };
}

export const FLASH_SIZE_OVERRIDES_MB = [4, 8, 16, 32] as const;

export function setBoardFlashSize(d: Design, sizeMb: number | null): Design {
  const board = { ...((d.board as Record<string, unknown> | undefined) ?? {}) };
  if (sizeMb === null) delete board.flash_size_mb;
  else board.flash_size_mb = sizeMb;
  return { ...d, board };
}

/** Mirrors the backend set_protoboard: a new profile drops placements
 *  pinned on the old one, since its hole names mean nothing there. */
export function setProtoboard(d: Design, board: string | null, autoPlace = true): Design {
  if (board === null) {
    const next = { ...d };
    delete next.protoboard;
    return next;
  }
  const current = (d.protoboard as Record<string, unknown> | undefined) ?? {};
  const kept = current.board === board ? current : {};
  return { ...d, protoboard: { ...kept, board, auto_place: autoPlace } };
}

/** The generated layout written back as pinned placements. */
export function pinProtoboardLayout(d: Design, layout: ProtoboardLayoutResponse): Design {
  const current = (d.protoboard as Record<string, unknown> | undefined) ?? {};
  return {
    ...d,
    protoboard: {
      ...current,
      board: layout.board,
      ...(layout.module ? { module: layout.module } : {}),
      parts: layout.parts.map(({ part, pins, off_board }) => ({ part, pins, ...(off_board ? { off_board } : {}) })),
      wires: layout.wires,
    },
  };
}

export function setFleetField(d: Design, key: string, value: unknown): Design {
  const fleet = (d.fleet as Record<string, unknown> | undefined) ?? {};
  return { ...d, fleet: { ...fleet, [key]: value } };
}

// ---------------------------------------------------------------------------
// add / remove component
// ---------------------------------------------------------------------------

/** Library shape we read from /library/components/{id}. Just the bits used here. */
export interface LibraryComponentDetail {
  id: string;
  name: string;
  category?: string;
  electrical?: {
    vcc_min?: number | null;
    vcc_max?: number | null;
    pins?: Array<{
      role: string;
      kind: string;
      voltage?: number | null;
    }>;
  };
}

/** Optional context the add helper consults to wire up sensible defaults. */
export interface BoardContext {
  rails?: Array<{ name: string; voltage: number }>;
  default_buses?: Record<string, Record<string, string>>;
}

export interface AddComponentOptions {
  label?: string;
  /** Existing buses in the design (so SDA/SCL/SCK/etc. can default to one). */
  buses?: BusSummary[];
  /** Board rails so VCC/GND can pick a matching rail. */
  board?: BoardContext;
  /** Override the auto-generated instance id. */
  instanceIdHint?: string;
}

/** Generate a unique component id derived from the library id. */
export function nextInstanceId(d: Design, libraryId: string, hint?: string): string {
  const used = new Set<string>();
  // ⚡ Bolt: iterate directly over the components array to avoid mapping it to intermediate ComponentInstance objects
  if (Array.isArray(d.components)) {
    for (const c of d.components) {
      if (c && typeof c === "object" && typeof (c as Record<string, unknown>).id === "string") {
        used.add((c as Record<string, unknown>).id as string);
      }
    }
  }
  const safeHint = hint?.replace(/[^a-zA-Z0-9_]/g, "_");
  if (safeHint && !used.has(safeHint)) return safeHint;
  const base = libraryId.replace(/[^a-z0-9]/gi, "_");
  for (let n = 1; n < 1000; n++) {
    const candidate = `${base}_${n}`;
    if (!used.has(candidate)) return candidate;
  }
  return `${base}_${Date.now()}`;
}

/**
 * For a given library pin, build the target most likely to be useful as a
 * starting point. Buses without a matching candidate fall through as
 * `kind: bus, bus_id: ""` so the form shows them as `(invalid)` rather than
 * silently disappearing.
 */
function defaultTargetForPin(
  pin: { role: string; kind: string; voltage?: number | null },
  ctx: { rails: Array<{ name: string; voltage: number }>; buses: BusSummary[]; vccMin?: number | null; vccMax?: number | null },
): ConnectionTarget {
  const k = pin.kind;

  if (k === "power") {
    // Pick the lowest-voltage rail that satisfies the part's [vcc_min, vcc_max].
    // A 0 V rail is ground, never a supply.
    const candidates = ctx.rails.filter((r) =>
      r.voltage > 0
      && (ctx.vccMin == null || r.voltage >= ctx.vccMin) && (ctx.vccMax == null || r.voltage <= ctx.vccMax),
    );
    const chosen = candidates.sort((a, b) => a.voltage - b.voltage)[0]
      ?? ctx.rails.find((r) => r.name === "3V3")
      ?? ctx.rails.find((r) => r.voltage > 0)
      ?? ctx.rails[0];
    return { kind: "rail", rail: chosen?.name ?? "3V3" };
  }
  if (k === "ground") {
    const gnd = ctx.rails.find((r) => r.voltage === 0)?.name
      ?? ctx.rails.find((r) => /gnd/i.test(r.name))?.name
      ?? "GND";
    return { kind: "rail", rail: gnd };
  }

  const busKindToType: Record<string, string> = {
    i2c_sda: "i2c", i2c_scl: "i2c",
    spi_clk: "spi", spi_miso: "spi", spi_mosi: "spi",
    i2s_lrclk: "i2s", i2s_bclk: "i2s",
    uart_rx: "uart", uart_tx: "uart",
    onewire_data: "1wire",
  };
  const wantBus = busKindToType[k];
  if (wantBus) {
    const bus = ctx.buses.find((b) => b.type === wantBus);
    return { kind: "bus", bus_id: bus?.id ?? "" };
  }

  // spi_cs and i2s_dout are per-component native GPIO, not part of the bus.
  // digital_in / digital_out / analog_in fall through to gpio placeholders.
  return { kind: "gpio", pin: "" };
}

/**
 * Bus types a library component requires, derived from its pin kinds.
 * Returns a set of types like `"i2c"`, `"spi"`, etc.
 */
export function neededBusTypes(lib: LibraryComponentDetail): Set<string> {
  const need = new Set<string>();
  for (const p of lib.electrical?.pins ?? []) {
    if (p.kind === "i2c_sda" || p.kind === "i2c_scl") need.add("i2c");
    else if (p.kind === "spi_clk" || p.kind === "spi_miso" || p.kind === "spi_mosi") need.add("spi");
    else if (p.kind === "i2s_lrclk" || p.kind === "i2s_bclk") need.add("i2s");
    else if (p.kind === "uart_rx" || p.kind === "uart_tx") need.add("uart");
    else if (p.kind === "onewire_data") need.add("1wire");
  }
  return need;
}

/**
 * Ensure the design has a bus of every type the library component needs.
 * Missing buses are appended with the board's default pinout if available;
 * otherwise an empty bus skeleton is appended (the user will need to fill
 * in pins via the bus editor when that lands). Returns a new design.
 */
export function prepareBusesForLib(
  d: Design,
  lib: LibraryComponentDetail,
  board: BoardContext,
): Design {
  const need = neededBusTypes(lib);
  if (need.size === 0) return d;

  const existing = readBuses(d);
  const buses = (d.buses as Array<Record<string, unknown>> | undefined) ?? [];
  const additions: Array<Record<string, unknown>> = [];
  const defaults = board.default_buses ?? {};

  for (const t of need) {
    if (existing.some((b) => b.type === t)) continue;
    const id = nextBusId(d, additions, t);
    const def = defaults[t] ?? {};
    additions.push({ id, type: t, ...def });
  }

  if (additions.length === 0) return d;
  return { ...d, buses: [...buses, ...additions] };
}

// ESPHome refuses uart0-uart2 and spi0/spi1 as ids (they name its own
// peripherals), so those types number as uart_bus0, spi_bus0, ... An id
// can't start with a digit either, so a 1-Wire bus is wire0.
const RESERVED_BUS_PREFIXES = new Set(["uart", "spi"]);

function nextBusId(
  d: Design,
  pending: Array<Record<string, unknown>>,
  type: string,
): string {
  const used = new Set([
    ...readBuses(d).map((b) => b.id),
    ...pending.map((b) => String(b.id)),
  ]);
  const prefix = type === "1wire" ? "wire" : RESERVED_BUS_PREFIXES.has(type) ? `${type}_bus` : type;
  for (let n = 0; n < 100; n++) {
    const id = `${prefix}${n}`;
    if (!used.has(id)) return id;
  }
  return `${type}_${Date.now()}`;
}

export type BusType = "i2c" | "spi" | "uart" | "i2s" | "1wire";

// A pin is a clean automatic choice only when every tag is in this set.
// Anything else (strap, console UART, USB data, input_only, or a fixed
// onboard role like led / lora_cs / vext_control) is surfaced as a
// caveat and skipped by auto-selection.
const SAFE_PIN_TAGS = new Set([
  "gpio", "pwm", "adc", "adc1", "adc2", "touch", "dac",
  "i2c_sda", "i2c_scl", "spi_clk", "spi_mosi", "spi_miso",
  "uart_tx", "uart_rx", "no_pull_internal", "no_pwm", "no_i2c", "no_interrupt", "no_fast_gpio",
]);

/** Why a pin is a risky manual choice, or null when it's clean. */
export function pinCaveat(tags: string[]): string | null {
  if (tags.includes("serial_tx") || tags.includes("serial_rx")) return "console UART";
  if (tags.includes("usb")) return "USB";
  if (tags.includes("strap")) return "strap pin";
  if (tags.includes("input_only")) return "input only";
  const special = tags.find((t) => !SAFE_PIN_TAGS.has(t) && t !== "boot_high" && t !== "boot_low");
  if (special) return special.replace(/_/g, " ");
  return null;
}

/** Every GPIO the design already occupies: bus pin slots plus direct
 *  gpio connection targets. */
export function readUsedPins(d: Design): Set<string> {
  const used = new Set<string>();
  for (const b of (d.buses as Array<Record<string, unknown>> | undefined) ?? []) {
    for (const [k, v] of Object.entries(b)) {
      if (k !== "id" && k !== "type" && typeof v === "string" && /^(GPIO|D|A)\d/i.test(v)) {
        used.add(v);
      }
    }
  }
  for (const c of (d.connections as Array<Record<string, unknown>> | undefined) ?? []) {
    const t = c.target as { kind?: string; pin?: unknown } | undefined;
    if (t?.kind === "gpio" && t.pin) used.add(String(t.pin));
  }
  return used;
}

const SUGGEST_SLOTS: Record<BusType, string[]> = {
  i2c: ["sda", "scl"],
  spi: ["clk", "miso", "mosi"],
  uart: ["tx", "rx"],
  i2s: ["lrclk", "bclk"],
  "1wire": ["pin"],
};

const SLOT_PREF_TAG: Record<string, string> = {
  sda: "i2c_sda", scl: "i2c_scl",
  clk: "spi_clk", miso: "spi_miso", mosi: "spi_mosi",
  tx: "uart_tx", rx: "uart_rx",
};

/** Pick free, caveat-less pins for a new bus, preferring pins whose
 *  capability tags match the slot (a non-console uart_tx pin for tx).
 *  Returns undefined when the board can't supply enough clean pins --
 *  the bus then lands with empty slots as before. */
export function suggestBusPins(
  type: BusType,
  caps: Record<string, string[]>,
  used: Set<string>,
): Record<string, string> | undefined {
  const free = Object.entries(caps).filter(([p, tags]) => !used.has(p) && !pinCaveat(tags));
  const result: Record<string, string> = {};
  const taken = new Set<string>();
  for (const slot of SUGGEST_SLOTS[type]) {
    const pref = SLOT_PREF_TAG[slot];
    const pick =
      (pref && free.find(([p, tags]) => !taken.has(p) && tags.includes(pref))) ||
      free.find(([p]) => !taken.has(p));
    if (!pick) return undefined;
    result[slot] = pick[0];
    taken.add(pick[0]);
  }
  return result;
}

/** Add a bus of the given type; the new bus inherits the board's default
 * pinout when one is present, otherwise lands with empty pin slots and
 * relies on the user (or the pin solver) to fill them in. Pure. */
export function addBus(
  d: Design,
  type: BusType,
  defaults?: Record<string, string>,
): Design {
  const buses = (d.buses as Array<Record<string, unknown>> | undefined) ?? [];
  const id = nextBusId(d, [], type);
  const newBus: Record<string, unknown> = { id, type, ...(defaults ?? {}) };
  return { ...d, buses: [...buses, newBus] };
}

/** Patch a single bus by id. Pure: returns a new design.
 *
 *  NOTE: do NOT pass `id` in the patch -- a bus rename is more than a
 *  field write because every `connection.target.bus_id` referencing the
 *  old id has to follow. Use `renameBus` for that path; this helper
 *  silently strips an `id` key to keep the connection table from
 *  drifting out of sync. */
export function updateBus(
  d: Design,
  busId: string,
  patch: Partial<Record<string, unknown>>,
): Design {
  const buses = (d.buses as Array<Record<string, unknown>> | undefined) ?? [];
  const { id: _ignoredId, ...safePatch } = patch;
  return {
    ...d,
    buses: buses.map((b) => (b.id === busId ? { ...b, ...safePatch } : b)),
  };
}

/**
 * Rename a bus and rewrite every connection that targets it. Atomic:
 * the bus list and the connection table never diverge. No-op when
 * `oldId === newId`. If a bus with `newId` already exists we do
 * nothing -- the caller (a UI input on blur) is expected to validate
 * before calling, but the guard here keeps us out of the merge case
 * where two buses claim the same id.
 *
 * Pure: returns a new design.
 */
export function renameBus(d: Design, oldId: string, newId: string): Design {
  if (oldId === newId) return d;
  const buses = (d.buses as Array<Record<string, unknown>> | undefined) ?? [];
  if (!buses.some((b) => b.id === oldId)) return d;
  if (buses.some((b) => b.id === newId)) return d;
  const connections = (d.connections as Array<Record<string, unknown>> | undefined) ?? [];
  return {
    ...d,
    buses: buses.map((b) => (b.id === oldId ? { ...b, id: newId } : b)),
    connections: connections.map((c) => {
      const t = c.target as Record<string, unknown> | undefined;
      if (t && t.kind === "bus" && t.bus_id === oldId) {
        return { ...c, target: { ...t, bus_id: newId } };
      }
      return c;
    }),
  };
}

/** Remove a bus. Connections that target it are left in place; the
 *  inspector's bus-mismatch warning handles the dangling references. */
export function removeBus(d: Design, busId: string): Design {
  const buses = (d.buses as Array<Record<string, unknown>> | undefined) ?? [];
  return { ...d, buses: buses.filter((b) => b.id !== busId) };
}

/**
 * Append a fresh component instance plus auto-generated connections, one
 * per pin in the library entry. Pure: returns a new design.
 */
export function addComponent(
  d: Design,
  lib: LibraryComponentDetail,
  opts: AddComponentOptions = {},
): Design {
  const id = nextInstanceId(d, lib.id, opts.instanceIdHint);
  const components = (d.components as Array<Record<string, unknown>> | undefined) ?? [];
  const existingConnections = (d.connections as Array<Record<string, unknown>> | undefined) ?? [];

  const inst = {
    id,
    library_id: lib.id,
    label: opts.label ?? lib.name,
    params: {},
  };

  const pins = lib.electrical?.pins ?? [];
  const newConnections = pins.map((p) => ({
    component_id: id,
    pin_role: p.role,
    target: defaultTargetForPin(p, {
      rails: opts.board?.rails ?? [],
      buses: opts.buses ?? [],
      vccMin: lib.electrical?.vcc_min,
      vccMax: lib.electrical?.vcc_max,
    }),
  }));

  return {
    ...d,
    components: [...components, inst],
    connections: [...existingConnections, ...newConnections],
  };
}

/**
 * Remove the named component instance plus every connection that originates
 * from it. Connections that *target* it (via `expander_id`) are intentionally
 * left in place and become "(invalid)" in the form so the user can fix or
 * delete them deliberately.
 */
export function removeComponent(d: Design, instanceId: string): Design {
  const components = (d.components as Array<Record<string, unknown>> | undefined) ?? [];
  const connections = (d.connections as Array<Record<string, unknown>> | undefined) ?? [];
  return {
    ...d,
    components: components.filter((c) => c.id !== instanceId),
    connections: connections.filter((c) => c.component_id !== instanceId),
  };
}
