import type {
  AgentSession,
  AgentStatus,
  AgentStreamEvent,
  AgentTurnResponse,
  BoardSummary,
  ChirpstackStatus,
  CommunityEntry,
  CommunityLibrary,
  CommunityLibraryEntry,
  CommunityStatus,
  LibraryCollection,
  ComponentSummary,
  EnclosureSearchResponse,
  EnclosureSearchStatus,
  EnclosurePrintJob,
  EnclosurePrintRequest,
  EnclosurePrintResponse,
  EnclosurePrintStatus,
  ExampleSummary,
  FleetJobLogResponse,
  FleetPushResponse,
  FleetRunStatus,
  FleetStatus,
  InventoryEntry,
  BuyListResponse,
  LibraryCheckResponse,
  DashboardPushResponse,
  DashboardRunStatus,
  DashboardStatus,
  InventoryApplyResponse,
  InventoryCheckResponse,
  InventoryImportMode,
  InventoryImportResult,
  FabStatus,
  KicadPcbStatus,
  KicadPcbRenderStatus,
  KicadRenderStatus,
  KicadSchStatus,
  KicadRouteEvent,
  KicadRouteStatus,
  LorawanCompileEvent,
  LorawanCompileStatus,
  LorawanProvisionResponse,
  LorawanProvisionEsphomeResponse,
  LorawanActivationResponse,
  ModuleSummary,
  RecommendConstraints,
  RecommendResponse,
  UseCaseEntry,
  RenderResponse,
  SaveDesignResponse,
  SavedDesignSummary,
  SolvePinsResponse,
  ValidateResponse,
  Design,
  DesignPartsResponse,
  WorkbenchStatus,
  WorkbenchSlot,
  WorkbenchFlashEvent,
  WorkbenchBootResult,
  WorkbenchOutputLine,
  RepoPushResponse,
  RepoStatus,
  ProtoboardLayoutResponse,
  ProtoboardSummary,
} from "../types/api";

// In dev, Vite proxies /api/* to the studio API on :8765 (see vite.config.ts).
// In production, set VITE_API_BASE to the API origin or keep it empty if the
// API is served from the same origin under /api/.
const API_BASE = import.meta.env.VITE_API_BASE ?? "/api";

const TOKEN_KEY = "wirestudio.apiToken";
const TOKEN_COOKIE = "wirestudio_api_token";
/** Fired on the window when the API answers 401, so the app can ask for a token. */
export const UNAUTHORIZED_EVENT = "wirestudio:unauthorized";

/** The API token the studio was given (WIRESTUDIO_API_TOKEN on the server).
 *  Kept in localStorage and mirrored into a cookie, because EventSource
 *  cannot set headers and the SSE routes read the cookie instead. */
export function getApiToken(): string {
  try { return localStorage.getItem(TOKEN_KEY) ?? ""; } catch { return ""; }
}

export function setApiToken(token: string): void {
  const value = token.trim();
  try {
    if (value) localStorage.setItem(TOKEN_KEY, value);
    else localStorage.removeItem(TOKEN_KEY);
  } catch { /* storage blocked: the header still works for this session */ }
  const expiry = value ? "" : "; max-age=0";
  document.cookie = `${TOKEN_COOKIE}=${encodeURIComponent(value)}; path=/; SameSite=Strict${expiry}`;
}

function authHeaders(): Record<string, string> {
  const token = getApiToken();
  return token ? { authorization: `Bearer ${token}` } : {};
}

/** fetch with the API token attached; a 401 also raises the unauthorized event. */
async function apiFetch(url: string, init?: RequestInit): Promise<Response> {
  const res = await fetch(url, { ...init, headers: { ...authHeaders(), ...(init?.headers ?? {}) } });
  if (res.status === 401) window.dispatchEvent(new Event(UNAUTHORIZED_EVENT));
  return res;
}

class ApiError extends Error {
  status: number;
  body: unknown;
  constructor(status: number, message: string, body?: unknown) {
    super(message);
    this.status = status;
    this.body = body;
  }
}

// Surface the server's error detail (tool stderr, validation text) instead
// of just "POST /path -> 500" when the body carries a string detail.
function apiErrorMessage(method: string, path: string, status: number, body: unknown): string {
  const detail = (body as { detail?: unknown } | null | undefined)?.detail;
  if (typeof detail === "string" && detail.trim()) return detail;
  return `${method} ${path} -> ${status}`;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await apiFetch(`${API_BASE}${path}`, {
    headers: { "content-type": "application/json", ...(init?.headers ?? {}) },
    ...init,
  });
  if (!res.ok) {
    let body: unknown = undefined;
    try { body = await res.json(); } catch { /* not json */ }
    throw new ApiError(res.status, apiErrorMessage(init?.method ?? "GET", path, res.status, body), body);
  }
  return (await res.json()) as T;
}

/** Like `request` but expects a text/plain response (used for the OpenSCAD
 *  enclosure download). Errors still come back as JSON, so the failure
 *  parsing is shared. */
async function requestText(path: string, init?: RequestInit): Promise<string> {
  const res = await apiFetch(`${API_BASE}${path}`, {
    headers: { "content-type": "application/json", ...(init?.headers ?? {}) },
    ...init,
  });
  if (!res.ok) {
    let body: unknown = undefined;
    try { body = await res.json(); } catch { /* not json */ }
    throw new ApiError(res.status, apiErrorMessage(init?.method ?? "GET", path, res.status, body), body);
  }
  return await res.text();
}

/** Like `request` but expects a binary response (used for the fab-package
 *  zip). Errors still come back as JSON. */
async function requestBlob(path: string, init?: RequestInit): Promise<Blob> {
  const res = await apiFetch(`${API_BASE}${path}`, {
    headers: { "content-type": "application/json", ...(init?.headers ?? {}) },
    ...init,
  });
  if (!res.ok) {
    let body: unknown = undefined;
    try { body = await res.json(); } catch { /* not json */ }
    throw new ApiError(res.status, apiErrorMessage(init?.method ?? "GET", path, res.status, body), body);
  }
  return await res.blob();
}

export const api = {
  health: () => request<{ ok: boolean; version: string }>("/health"),

  listBoards: () => request<BoardSummary[]>("/library/boards"),
  /** Boards selectable by a generation target (e.g. "lorawan" -> radio boards). */
  listBoardsForTarget: (target: string) =>
    request<BoardSummary[]>(`/library/boards?target=${encodeURIComponent(target)}`),
  getBoard: (id: string) => request<unknown>(`/library/boards/${encodeURIComponent(id)}`),
  getBoardYaml: (id: string) => requestText(`/library/boards/${encodeURIComponent(id)}/yaml`),
  checkBoardYaml: (yaml: string) =>
    request<LibraryCheckResponse>("/library/boards/check", {
      method: "POST",
      body: JSON.stringify({ yaml }),
    }),
  createBoard: (yaml: string, overwrite = false) =>
    request<LibraryCheckResponse>("/library/boards", {
      method: "POST",
      body: JSON.stringify({ yaml, overwrite }),
    }),
  deleteBoard: (id: string) =>
    request<{ deleted: string }>(`/library/boards/${encodeURIComponent(id)}`, { method: "DELETE" }),

  listComponents: (filters?: { category?: string; use_case?: string; bus?: string }) => {
    const qs = new URLSearchParams();
    if (filters?.category) qs.set("category", filters.category);
    if (filters?.use_case) qs.set("use_case", filters.use_case);
    if (filters?.bus) qs.set("bus", filters.bus);
    const suffix = qs.size ? `?${qs.toString()}` : "";
    return request<ComponentSummary[]>(`/library/components${suffix}`);
  },
  getComponent: (id: string) => request<unknown>(`/library/components/${encodeURIComponent(id)}`),
  getComponentYaml: (id: string) => requestText(`/library/components/${encodeURIComponent(id)}/yaml`),
  checkComponentYaml: (yaml: string) =>
    request<LibraryCheckResponse>("/library/components/check", {
      method: "POST",
      body: JSON.stringify({ yaml }),
    }),
  createComponent: (yaml: string, overwrite = false) =>
    request<LibraryCheckResponse>("/library/components", {
      method: "POST",
      body: JSON.stringify({ yaml, overwrite }),
    }),
  deleteComponent: (id: string) =>
    request<{ deleted: string }>(`/library/components/${encodeURIComponent(id)}`, { method: "DELETE" }),

  listModules: () => request<ModuleSummary[]>("/library/modules"),
  insertModule: (design: Design, moduleId: string) =>
    request<Design>(
      `/design/insert_module?module_id=${encodeURIComponent(moduleId)}`,
      { method: "POST", body: JSON.stringify(design) },
    ),
  seedOnboard: (design: Design) =>
    request<Design>("/design/seed_onboard", { method: "POST", body: JSON.stringify(design) }),

  listExamples: () => request<ExampleSummary[]>("/examples"),
  getExample: (id: string) => request<Design>(`/examples/${encodeURIComponent(id)}`),
  communityStatus: () => request<CommunityStatus>("/community/status"),
  communityDesigns: () => request<{ repo: string; designs: CommunityEntry[] }>("/community/designs"),
  communityImport: (slug: string) =>
    request<{ design: Design; entry: CommunityEntry; installed_components: string[]; installed_boards: string[] }>(
      `/community/designs/${encodeURIComponent(slug)}/import`, { method: "POST" }),
  communityShare: (body: {
    design: Design;
    author: string;
    tags: string[];
    notes?: string;
    photos?: { name: string; data: string }[];
  }) =>
    requestBlob("/community/share", { method: "POST", body: JSON.stringify(body) }),
  communityLibrary: () => request<{ repo: string } & CommunityLibrary>("/community/library"),
  communityInstall: (kind: LibraryCollection, id: string) =>
    request<{ kind: LibraryCollection; id: string; installed: boolean; entry: CommunityLibraryEntry }>(
      `/community/library/${kind}/${encodeURIComponent(id)}/install`, { method: "POST" }),
  communityShareLibrary: (body: {
    kind: LibraryCollection;
    id: string;
    author: string;
    tags: string[];
    source?: string;
    notes?: string;
  }) =>
    requestBlob("/community/library/share", { method: "POST", body: JSON.stringify(body) }),

  // --- Local component inventory ---
  listInventory: () => request<InventoryEntry[]>("/inventory"),
  setInventory: (
    libraryId: string,
    body: { kind?: string; quantity: number; min_quantity?: number; location?: string; note?: string },
  ) =>
    request<InventoryEntry>(`/inventory/${encodeURIComponent(libraryId)}`, {
      method: "PUT",
      body: JSON.stringify(body),
    }),
  deleteInventory: (key: string) =>
    request<{ deleted: string }>(
      key.startsWith("part:")
        ? `/inventory/parts/${encodeURIComponent(key.slice(5))}`
        : `/inventory/${encodeURIComponent(key)}`,
      { method: "DELETE" },
    ),
  buyList: (design: Design) =>
    request<BuyListResponse>("/design/buy-list", {
      method: "POST",
      body: JSON.stringify({ design }),
    }),
  applyInventorySubstitutions: (design: Design) =>
    request<InventoryApplyResponse>("/design/inventory/apply-substitutions", {
      method: "POST",
      body: JSON.stringify({ design }),
    }),
  checkDesignInventory: (design: Design) =>
    request<InventoryCheckResponse>("/design/inventory/check", {
      method: "POST",
      body: JSON.stringify({ design }),
    }),
  exportInventoryCsv: () => requestText("/inventory/export.csv"),
  importInventoryCsv: (csv: string, mode: InventoryImportMode = "replace", dryRun = false) =>
    request<InventoryImportResult>("/inventory/import", {
      method: "POST",
      body: JSON.stringify({ csv, mode, dry_run: dryRun }),
    }),

  /** Every part the board carries, with designators; subcircuits expanded. */
  listProtoboards: () => request<ProtoboardSummary[]>("/library/protoboards"),
  designProtoboard: (design: Design) =>
    request<ProtoboardLayoutResponse>("/design/protoboard", {
      method: "POST",
      body: JSON.stringify(design),
    }),
  designParts: (design: Design) =>
    request<DesignPartsResponse>("/design/parts", {
      method: "POST",
      body: JSON.stringify(design),
    }),

  validate: (design: Design) =>
    request<ValidateResponse>("/design/validate", { method: "POST", body: JSON.stringify(design) }),
  render: (design: Design) =>
    request<RenderResponse>(
      "/design/render",
      { method: "POST", body: JSON.stringify(design) },
    ),
  solvePins: (design: Design) =>
    request<SolvePinsResponse>("/design/solve_pins", { method: "POST", body: JSON.stringify(design) }),
  enclosureScad: (design: Design) =>
    requestText("/design/enclosure/openscad", { method: "POST", body: JSON.stringify(design) }),
  kicadSchematic: (design: Design) =>
    requestText("/design/kicad/schematic", { method: "POST", body: JSON.stringify(design) }),
  kicadSchStatus: () =>
    request<KicadSchStatus>("/design/kicad/sch/status"),
  kicadSch: (design: Design) =>
    requestText("/design/kicad/sch", { method: "POST", body: JSON.stringify(design) }),
  kicadRenderStatus: () =>
    request<KicadRenderStatus>("/design/kicad/render/status"),
  kicadRender: (design: Design) =>
    requestText("/design/kicad/render", { method: "POST", body: JSON.stringify(design) }),
  kicadPcbStatus: () =>
    request<KicadPcbStatus>("/design/kicad/pcb/status"),
  kicadPcb: (design: Design) =>
    requestText("/design/kicad/pcb", { method: "POST", body: JSON.stringify(design) }),
  kicadPcbRenderStatus: () =>
    request<KicadPcbRenderStatus>("/design/kicad/pcb/render/status"),
  kicadPcbRender: (design: Design) =>
    requestText("/design/kicad/pcb/render", { method: "POST", body: JSON.stringify(design) }),
  tasmotaTemplate: (design: Design) =>
    request<{ template: { NAME: string; GPIO: number[]; FLAG: number; BASE: number }; warnings: string[] }>(
      "/tasmota/template",
      { method: "POST", body: JSON.stringify(design) },
    ),
  tasmotaFirmwareStatus: () =>
    request<{ available: boolean; chips: string[]; reason: string | null }>("/tasmota/firmware/status"),
  tasmotaFirmware: async (chip: string): Promise<{ data: Uint8Array; offset: number }> => {
    const res = await apiFetch(`${API_BASE}/tasmota/firmware?chip=${encodeURIComponent(chip)}`);
    if (!res.ok) {
      let body: unknown = undefined;
      try { body = await res.json(); } catch { /* not json */ }
      throw new ApiError(res.status, apiErrorMessage("GET", "/tasmota/firmware", res.status, body), body);
    }
    const offset = parseInt(res.headers.get("x-flash-offset") ?? "0", 10) || 0;
    return { data: new Uint8Array(await res.arrayBuffer()), offset };
  },
  meshtasticFirmwareStatus: () =>
    request<{ available: boolean; version: string | null; boards: string[]; reason: string | null }>(
      "/meshtastic/firmware/status",
    ),
  meshtasticFirmware: async (board: string): Promise<{ data: Uint8Array; offset: number }> => {
    const res = await apiFetch(`${API_BASE}/meshtastic/firmware?board=${encodeURIComponent(board)}`);
    if (!res.ok) {
      let body: unknown = undefined;
      try { body = await res.json(); } catch { /* not json */ }
      throw new ApiError(res.status, apiErrorMessage("GET", "/meshtastic/firmware", res.status, body), body);
    }
    const offset = parseInt(res.headers.get("x-flash-offset") ?? "0", 10) || 0;
    return { data: new Uint8Array(await res.arrayBuffer()), offset };
  },
  circuitpythonFirmwareStatus: () =>
    request<{
      available: boolean;
      version: string | null;
      boards: string[];
      generic: string[];
      images: Record<string, string>;
      reason: string | null;
    }>("/circuitpython/firmware/status"),
  circuitpythonFirmware: async (board: string): Promise<{ data: Uint8Array; offset: number }> => {
    const res = await apiFetch(`${API_BASE}/circuitpython/firmware?board=${encodeURIComponent(board)}`);
    if (!res.ok) {
      let body: unknown = undefined;
      try { body = await res.json(); } catch { /* not json */ }
      throw new ApiError(res.status, apiErrorMessage("GET", "/circuitpython/firmware", res.status, body), body);
    }
    const offset = parseInt(res.headers.get("x-flash-offset") ?? "0", 10) || 0;
    return { data: new Uint8Array(await res.arrayBuffer()), offset };
  },
  circuitpythonCode: (board: string) =>
    requestText(`/circuitpython/code?board=${encodeURIComponent(board)}`),
  circuitpythonDesignCode: (design: Design) =>
    request<{ code: string; deps: string[]; warnings: string[] }>(
      "/circuitpython/code",
      { method: "POST", body: JSON.stringify(design) },
    ),
  micropythonFirmwareStatus: () =>
    request<{
      available: boolean;
      version: string | null;
      boards: string[];
      images: Record<string, string>;
      offsets: Record<string, number>;
      reason: string | null;
    }>("/micropython/firmware/status"),
  micropythonFirmware: async (board: string): Promise<{ data: Uint8Array; offset: number; version: string | null }> => {
    const res = await fetch(`${API_BASE}/micropython/firmware?board=${encodeURIComponent(board)}`);
    if (!res.ok) {
      let body: unknown = undefined;
      try { body = await res.json(); } catch { /* not json */ }
      throw new ApiError(res.status, apiErrorMessage("GET", "/micropython/firmware", res.status, body), body);
    }
    const offset = parseInt(res.headers.get("x-flash-offset") ?? "0", 10) || 0;
    return { data: new Uint8Array(await res.arrayBuffer()), offset, version: res.headers.get("x-firmware-version") };
  },
  micropythonCode: (board: string) =>
    requestText(`/micropython/code?board=${encodeURIComponent(board)}`),
  micropythonDesignCode: (design: Design) =>
    request<{ code: string; deps: string[]; warnings: string[] }>(
      "/micropython/code",
      { method: "POST", body: JSON.stringify(design) },
    ),
  workbenchStatus: () => request<WorkbenchStatus>("/workbench/status"),
  workbenchSlots: () => request<{ slots: WorkbenchSlot[] }>("/workbench/slots"),
  workbenchOutput: (slot: string, since: number) =>
    request<{ slot: string; lines: WorkbenchOutputLine[] }>(
      `/workbench/slots/${encodeURIComponent(slot)}/output?since=${since}`,
    ),
  workbenchVerifyBoot: (body: { slot: string; framework: string; since?: number; check_join?: boolean; reset?: boolean }) =>
    request<WorkbenchBootResult>("/workbench/verify-boot", { method: "POST", body: JSON.stringify(body) }),
  kicadRouteStatus: () =>
    request<KicadRouteStatus>("/design/kicad/route/status"),
  kicadRoutedBoard: (cacheKey: string) =>
    requestText(`/design/kicad/route/${cacheKey}`),
  fabStatus: () =>
    request<FabStatus>("/design/fab/status"),
  fabBom: (design: Design) =>
    requestText("/design/fab/bom", { method: "POST", body: JSON.stringify(design) }),
  fabCpl: (design: Design) =>
    requestText("/design/fab/cpl", { method: "POST", body: JSON.stringify(design) }),
  fabPackage: (design: Design, route = false) =>
    requestBlob(`/design/fab/package${route ? "?route=true" : ""}`, {
      method: "POST",
      body: JSON.stringify(design),
    }),
  enclosurePrintStatus: () =>
    request<EnclosurePrintStatus>("/enclosure/print/status"),
  enclosurePrint: (body: EnclosurePrintRequest) =>
    request<EnclosurePrintResponse>("/design/enclosure/print", { method: "POST", body: JSON.stringify(body) }),
  enclosurePrintJob: (jobId: string) =>
    request<EnclosurePrintJob>(`/enclosure/print/jobs/${encodeURIComponent(jobId)}`),
  enclosureSearchStatus: () =>
    request<EnclosureSearchStatus>("/enclosure/search/status"),
  enclosureSearch: (params: { library_id: string; query?: string; limit?: number }) => {
    const qs = new URLSearchParams({ library_id: params.library_id });
    if (params.query) qs.set("query", params.query);
    if (params.limit != null) qs.set("limit", String(params.limit));
    return request<EnclosureSearchResponse>(`/enclosure/search?${qs.toString()}`);
  },

  agentStatus: () => request<AgentStatus>("/agent/status"),
  agentTurn: (body: { session_id?: string | null; design: Design; message: string }) =>
    request<AgentTurnResponse>("/agent/turn", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  agentSession: (id: string) =>
    request<AgentSession>(`/agent/sessions/${encodeURIComponent(id)}`),

  listSavedDesigns: () => request<SavedDesignSummary[]>("/designs"),
  getSavedDesign: (id: string) => request<Design>(`/designs/${encodeURIComponent(id)}`),
  saveDesign: (design: Design, designId?: string) =>
    request<SaveDesignResponse>("/designs", {
      method: "POST",
      body: JSON.stringify({ design, design_id: designId }),
    }),
  deleteSavedDesign: (id: string) =>
    request<{ deleted: boolean; id: string }>(`/designs/${encodeURIComponent(id)}`, {
      method: "DELETE",
    }),
  getActiveDesign: () => request<{ id: string | null }>("/designs/active"),
  setActiveDesign: (id: string | null) =>
    request<{ id: string | null }>("/designs/active", {
      method: "PUT",
      body: JSON.stringify({ id }),
    }),

  esphomeRepoStatus: () => request<RepoStatus>("/esphome-repo/status"),
  esphomeRepoPush: (body: { design: Design; device_name?: string; overwrite?: boolean; strict?: boolean }) =>
    request<RepoPushResponse>("/esphome-repo/push", { method: "POST", body: JSON.stringify(body) }),

  esphomeDashboardStatus: () => request<DashboardStatus>("/esphome/status"),
  esphomeDashboardPush: (body: {
    design: Design;
    compile: boolean;
    device_name?: string;
    target?: string;
    strict?: boolean;
    lorawan_secrets?: Record<string, string>;
  }) =>
    request<DashboardPushResponse>("/esphome/push", { method: "POST", body: JSON.stringify(body) }),
  esphomeDashboardJobLog: (runId: string, offset: number) =>
    request<FleetJobLogResponse>(`/esphome/jobs/${encodeURIComponent(runId)}/log?offset=${offset}`),
  esphomeDashboardRunStatus: (runId: string) =>
    request<DashboardRunStatus>(`/esphome/jobs/${encodeURIComponent(runId)}`),
  /** The dashboard-built image for a finished run; same contract as
   *  `fleetFirmware`. */
  esphomeDashboardFirmware: async (
    runId: string,
    opts: { factory?: boolean } = {},
  ): Promise<Uint8Array> => {
    const path = `/esphome/jobs/${encodeURIComponent(runId)}/firmware${
      opts.factory ? "?factory=true" : ""
    }`;
    const res = await apiFetch(`${API_BASE}${path}`);
    if (!res.ok) {
      let body: unknown = undefined;
      try { body = await res.json(); } catch { /* not json */ }
      throw new ApiError(res.status, `GET ${path} -> ${res.status}`, body);
    }
    return new Uint8Array(await res.arrayBuffer());
  },
  fleetStatus: () => request<FleetStatus>("/fleet/status"),
  fleetPush: (body: {
    design: Design;
    compile?: boolean;
    device_name?: string;
    strict?: boolean;
    /** Optional `{dev_eui, join_eui, app_key}` — when present, the server
     *  inlines these literal values into the pushed YAML in place of the
     *  matching !secret references, so the fleet's secrets.yaml doesn't
     *  need a separate write for the LoRaWAN keys minted by
     *  /lorawan/provision-esphome. */
    lorawan_secrets?: Record<string, string>;
  }) =>
    request<FleetPushResponse>("/fleet/push", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  fleetJobLog: (runId: string, offset: number) =>
    request<FleetJobLogResponse>(
      `/fleet/jobs/${encodeURIComponent(runId)}/log?offset=${offset}`,
    ),
  fleetRunStatus: (runId: string) =>
    request<FleetRunStatus>(`/fleet/jobs/${encodeURIComponent(runId)}`),
  /** Download the fleet-built firmware artifact for a finished compile run.
   *  Mirrors `lorawanFirmware` (standalone path) so the existing WebSerial
   *  flasher in `lib/flash.ts` consumes both paths identically. `factory=true`
   *  fetches the merged bootloader+partitions+app image for flashing a blank
   *  board at 0x0. 404 means the run hasn't finished yet (or the build didn't
   *  produce the requested image); 502 means the fleet itself is unreachable. */
  fleetFirmware: async (
    runId: string,
    opts: { factory?: boolean } = {},
  ): Promise<Uint8Array> => {
    const path = `/fleet/jobs/${encodeURIComponent(runId)}/firmware${
      opts.factory ? "?factory=true" : ""
    }`;
    const res = await apiFetch(`${API_BASE}${path}`);
    if (!res.ok) {
      let body: unknown = undefined;
      try { body = await res.json(); } catch { /* not json */ }
      throw new ApiError(res.status, `GET ${path} -> ${res.status}`, body);
    }
    return new Uint8Array(await res.arrayBuffer());
  },

  lorawanCompileStatus: () => request<LorawanCompileStatus>("/lorawan/compile/status"),
  /** Probe ChirpStack: reachability + token auth. The provision dialog calls
   *  this on mount so a misconfigured server is flagged inline rather than
   *  after a Provision click. */
  lorawanChirpstackStatus: () =>
    request<ChirpstackStatus>("/lorawan/chirpstack/status"),
  /** Register the device in ChirpStack and get back the band/EUIs/AppKey to
   *  write into its serial provisioning prompt. */
  lorawanProvision: (body: { dev_eui: string; design: Design }) =>
    request<LorawanProvisionResponse>("/lorawan/provision", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  /** Set the design's decodeUplink codec on the device's ChirpStack profile so
   *  uplinks decode into named fields (reflects an external GPS component). */
  lorawanSetCodec: (body: { dev_eui: string; design: Design }) =>
    request<{ dev_eui: string; device_profile_id: string; codec_set: boolean }>(
      "/lorawan/codec",
      { method: "POST", body: JSON.stringify(body) },
    ),
  /** Provision a device for the ESPHome external-component path
   *  (lorawan-for-esphome). Mints an AppKey, registers the device + flushes
   *  DevNonces, and returns the keys formatted for the secrets.yaml that
   *  rides next to the rendered ESPHome config. */
  lorawanProvisionEsphome: (body: { dev_eui: string; design: Design }) =>
    request<LorawanProvisionEsphomeResponse>("/lorawan/provision-esphome", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  /** Poll ChirpStack for OTAA-join activation status. Used by the
   *  provision-esphome UI to surface the join landing. */
  lorawanActivation: (devEui: string) =>
    request<LorawanActivationResponse>(`/lorawan/activation/${encodeURIComponent(devEui)}`),
  /** Download a built firmware image by its compile cache_key. */
  lorawanFirmware: async (cacheKey: string): Promise<Uint8Array> => {
    const res = await apiFetch(`${API_BASE}/lorawan/firmware/${encodeURIComponent(cacheKey)}`);
    if (!res.ok) {
      let body: unknown = undefined;
      try { body = await res.json(); } catch { /* not json */ }
      throw new ApiError(res.status, `GET /lorawan/firmware/${cacheKey} -> ${res.status}`, body);
    }
    return new Uint8Array(await res.arrayBuffer());
  },
  /** Download the merged factory image (bootloader+partitions+app, flash at
   *  0x0) for blank-board flashing. 404 if the build produced no factory image. */
  lorawanFactory: async (cacheKey: string): Promise<Uint8Array> => {
    const res = await apiFetch(`${API_BASE}/lorawan/firmware/${encodeURIComponent(cacheKey)}/factory`);
    if (!res.ok) {
      let body: unknown = undefined;
      try { body = await res.json(); } catch { /* not json */ }
      throw new ApiError(res.status, `GET /lorawan/firmware/${cacheKey}/factory -> ${res.status}`, body);
    }
    return new Uint8Array(await res.arrayBuffer());
  },

  listUseCases: () => request<UseCaseEntry[]>("/library/use_cases"),
  recommend: (body: { query: string; limit?: number; constraints?: RecommendConstraints }) =>
    request<RecommendResponse>("/library/recommend", {
      method: "POST",
      body: JSON.stringify(body),
    }),

  /** Current MCP bearer token. `managed: "env"` means it's set via an env var
   *  and can't be rotated here. 404 if the server was built without MCP. */
  mcpToken: () => request<McpTokenInfo>("/mcp/token"),
  /** Generate a new MCP token, persist it, and switch the live server over to
   *  it. Existing MCP clients must update. 409 if the token is env-managed. */
  mcpTokenRotate: () => request<McpTokenInfo>("/mcp/token/rotate", { method: "POST" }),
};

export type McpTokenInfo = { token: string; managed: "file" | "env" };

/**
 * Stream an agent turn over SSE. Yields each event as it arrives. Throws
 * ApiError on non-2xx status (e.g., 503 when the API has no ANTHROPIC_API_KEY).
 */
export async function* agentStream(body: {
  session_id?: string | null;
  design: Design;
  message: string;
}): AsyncGenerator<AgentStreamEvent> {
  const res = await apiFetch(`${API_BASE}/agent/stream`, {
    method: "POST",
    headers: { "content-type": "application/json", accept: "text/event-stream" },
    body: JSON.stringify(body),
  });
  if (!res.ok) {
    let errBody: unknown = undefined;
    try { errBody = await res.json(); } catch { /* not json */ }
    throw new ApiError(res.status, `POST /agent/stream -> ${res.status}`, errBody);
  }
  if (!res.body) {
    throw new Error("agent/stream: no response body");
  }
  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  while (true) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    // SSE separates events by a blank line.
    let sep: number;
    while ((sep = buffer.indexOf("\n\n")) !== -1) {
      const block = buffer.slice(0, sep);
      buffer = buffer.slice(sep + 2);
      for (const line of block.split("\n")) {
        if (line.startsWith("data: ")) {
          const json = line.slice(6);
          try {
            yield JSON.parse(json) as AgentStreamEvent;
          } catch {
            // ignore malformed event line
          }
        }
      }
    }
  }
}

/**
 * Stream a LoRaWAN firmware build over SSE. Yields `{type:"log"}` chunks and a
 * final `{type:"done"}` carrying the cache_key to fetch the bin with. Throws
 * ApiError on non-2xx (422 bad design / non-radio board) and Error on an
 * `event: error` frame (e.g. PlatformIO unavailable mid-build).
 */
/**
 * Stream a Freerouting autoroute over SSE. Yields `{type:"log"}` lines and a
 * final `{type:"done"}` carrying the cache_key to fetch the routed board
 * with. Throws ApiError on non-2xx and Error on an `event: error` frame.
 */
export interface RouteParams {
  viaCosts?: number;
  /** `x,y,w,h` in board mm, optionally `,tracks` or `,vias` to keep out only that. */
  keepouts?: string[];
}

export function routeQuery(params: RouteParams = {}): string {
  const q = new URLSearchParams();
  if (params.viaCosts !== undefined) q.set("via_costs", String(params.viaCosts));
  for (const k of params.keepouts ?? []) q.append("keepout", k);
  const s = q.toString();
  return s ? `?${s}` : "";
}

export async function* kicadRoute(design: Design, params: RouteParams = {}): AsyncGenerator<KicadRouteEvent> {
  const res = await apiFetch(`${API_BASE}/design/kicad/route${routeQuery(params)}`, {
    method: "POST",
    headers: { "content-type": "application/json", accept: "text/event-stream" },
    body: JSON.stringify(design),
  });
  if (!res.ok) {
    let errBody: unknown = undefined;
    try { errBody = await res.json(); } catch { /* not json */ }
    throw new ApiError(res.status, `POST /design/kicad/route -> ${res.status}`, errBody);
  }
  if (!res.body) {
    throw new Error("design/kicad/route: no response body");
  }
  yield* parseSse<KicadRouteEvent>(res.body);
}

async function* parseSse<T>(body: ReadableStream<Uint8Array>): AsyncGenerator<T> {
  const reader = body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  while (true) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    let sep: number;
    while ((sep = buffer.indexOf("\n\n")) !== -1) {
      const block = buffer.slice(0, sep);
      buffer = buffer.slice(sep + 2);
      let isError = false;
      for (const line of block.split("\n")) {
        if (line.startsWith("event: error")) {
          isError = true;
        } else if (line.startsWith("data: ")) {
          const json = line.slice(6);
          if (isError) {
            let message = json;
            try { message = (JSON.parse(json) as { message?: string }).message ?? json; } catch { /* keep raw */ }
            throw new Error(message);
          }
          try {
            yield JSON.parse(json) as T;
          } catch {
            // ignore malformed event line
          }
        }
      }
    }
  }
}

export async function* lorawanCompile(design: Design): AsyncGenerator<LorawanCompileEvent> {
  const res = await apiFetch(`${API_BASE}/lorawan/compile`, {
    method: "POST",
    headers: { "content-type": "application/json", accept: "text/event-stream" },
    body: JSON.stringify(design),
  });
  if (!res.ok) {
    let errBody: unknown = undefined;
    try { errBody = await res.json(); } catch { /* not json */ }
    throw new ApiError(res.status, `POST /lorawan/compile -> ${res.status}`, errBody);
  }
  if (!res.body) {
    throw new Error("lorawan/compile: no response body");
  }
  yield* parseSse<LorawanCompileEvent>(res.body);
}

/**
 * Flash a board on a workbench slot. The studio uploads the image and the
 * bench runs esptool against its own USB, so this yields the whole log at
 * completion rather than live progress -- the bench buffers.
 */
export async function* workbenchFlash(body: {
  slot: string;
  chip: string;
  erase: boolean;
  images: Array<{ offset: string; data: string }>;
}): AsyncGenerator<WorkbenchFlashEvent> {
  const res = await apiFetch(`${API_BASE}/workbench/flash`, {
    method: "POST",
    headers: { "content-type": "application/json", accept: "text/event-stream" },
    body: JSON.stringify(body),
  });
  if (!res.ok) {
    let errBody: unknown = undefined;
    try { errBody = await res.json(); } catch { /* not json */ }
    throw new ApiError(res.status, apiErrorMessage("POST", "/workbench/flash", res.status, errBody), errBody);
  }
  if (!res.body) {
    throw new Error("workbench/flash: no response body");
  }
  yield* parseSse<WorkbenchFlashEvent>(res.body);
}

/**
 * Relay a workbench slot's serial live over SSE, in the flash event shape:
 * `{type:"log"}` per line the bench's recorder captures after `since`, then
 * `{type:"done", reason}` when the server's time or idle bound ends it.
 * Abort `signal` to stop early; the server stops polling the bench as soon
 * as the connection drops.
 */
export async function* workbenchStream(
  slot: string,
  opts: { since?: number; seconds?: number; idle?: number; signal?: AbortSignal } = {},
): AsyncGenerator<WorkbenchFlashEvent> {
  const q = new URLSearchParams();
  if (opts.since !== undefined) q.set("since", String(opts.since));
  if (opts.seconds !== undefined) q.set("seconds", String(opts.seconds));
  if (opts.idle !== undefined) q.set("idle", String(opts.idle));
  const path = `/workbench/slots/${encodeURIComponent(slot)}/stream`;
  const res = await apiFetch(`${API_BASE}${path}?${q}`, {
    headers: { accept: "text/event-stream" },
    signal: opts.signal,
  });
  if (!res.ok) {
    let errBody: unknown = undefined;
    try { errBody = await res.json(); } catch { /* not json */ }
    throw new ApiError(res.status, apiErrorMessage("GET", path, res.status, errBody), errBody);
  }
  if (!res.body) {
    throw new Error("workbench/stream: no response body");
  }
  yield* parseSse<WorkbenchFlashEvent>(res.body);
}

export { ApiError };
