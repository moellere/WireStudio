import { useMemo, useState } from "react";
import { Boxes, ChevronsLeft, ChevronsRight, Component, Cpu, FolderHeart, FolderOpen, Users } from "lucide-react";
import { Loading, Empty } from "./Status";
import type {
  BoardSummary,
  CommunityEntry,
  CommunityLibrary,
  CommunityLibraryEntry,
  ComponentSummary,
  LibraryCollection,
  ExampleSummary,
  ModuleSummary,
  SavedDesignSummary,
} from "../types/api";
import { Chip, ListRow } from "./ui";

type Tab = "examples" | "gallery" | "saved" | "boards" | "components" | "modules";

/** The community catalogue, or null when the studio has it turned off. */
export interface CommunityList {
  items: CommunityEntry[] | null;
  error: string | null;
}

interface Props {
  /** An icon rail instead of the full sidebar. */
  collapsed: boolean;
  onCollapsedChange: (collapsed: boolean) => void;
  examples: ExampleSummary[] | null;
  saved: SavedDesignSummary[] | null;
  boards: BoardSummary[] | null;
  components: ComponentSummary[] | null;
  modules: ModuleSummary[] | null;
  community: CommunityList | null;
  /** The catalogue's components and boards; null when off or unavailable. */
  communityLibrary?: CommunityLibrary | null;
  onInstallLibrary?: (kind: LibraryCollection, id: string) => void;
  selectedExample: string | null;
  selectedCommunity: string | null;
  selectedSaved: string | null;
  onSelectExample: (id: string) => void;
  onSelectCommunity: (slug: string) => void;
  onSelectSaved: (id: string) => void;
  onDeleteSaved: (id: string) => void;
  onSelectBoard: (id: string) => void;
  onSelectComponent: (id: string) => void;
  onNewComponent: () => void;
  onNewBoard: () => void;
  onInsertModule: (id: string) => void;
}

const TAB_ICON: Record<Tab, typeof FolderOpen> = {
  examples: FolderOpen,
  gallery: Users,
  saved: FolderHeart,
  boards: Cpu,
  components: Component,
  modules: Boxes,
};

const GROUP_TABS: Record<"open" | "library", Tab[]> = {
  open: ["examples", "gallery", "saved"],
  library: ["boards", "components", "modules"],
};

export function LeftSidebar(props: Props) {
  const [tab, setTabState] = useState<Tab>("examples");
  const [lastTab, setLastTab] = useState<Record<"open" | "library", Tab>>({ open: "examples", library: "boards" });
  const group = GROUP_TABS.open.includes(tab) ? "open" : "library";
  function setTab(t: Tab) {
    setTabState(t);
    setLastTab((l) => ({ ...l, [GROUP_TABS.open.includes(t) ? "open" : "library"]: t }));
  }
  const [search, setSearch] = useState("");

  if (props.collapsed) {
    return (
      <aside aria-label="Sidebar" className="flex min-h-0 flex-col items-center gap-1 border-r border-line bg-surface-0 p-2">
        {(["open", "library"] as const).map((g, gi) => (
          <div key={g} className="flex flex-col items-center gap-1">
            {gi > 0 && <div className="my-1 h-px w-6 bg-line" />}
            {GROUP_TABS[g]
              .filter((t) => t !== "gallery" || props.community !== null)
              .map((t) => {
                const Icon = TAB_ICON[t];
                const label = t === "gallery" ? "Community designs" : t.charAt(0).toUpperCase() + t.slice(1);
                return (
                  <button
                    key={t}
                    onClick={() => { setTab(t); props.onCollapsedChange(false); }}
                    aria-label={label}
                    title={label}
                    className={`rounded-md p-2 transition-colors ${
                      tab === t ? "bg-surface-2 text-ink" : "text-ink-dim hover:bg-surface-1 hover:text-ink"
                    }`}
                  >
                    <Icon className="h-4 w-4" />
                  </button>
                );
              })}
          </div>
        ))}
        <div className="flex-1" />
        <button
          onClick={() => props.onCollapsedChange(false)}
          aria-label="Expand sidebar"
          title="Expand sidebar"
          className="rounded-md p-2 text-ink-faint transition-colors hover:bg-surface-1 hover:text-ink"
        >
          <ChevronsRight className="h-4 w-4" />
        </button>
      </aside>
    );
  }

  return (
    <aside className="flex min-h-0 flex-col border-r border-line bg-surface-0">
      <div className="space-y-2 p-3 pb-0">
        <div className="flex items-center gap-1">
        <div role="tablist" aria-label="Sidebar" className="flex flex-1 gap-1 rounded-lg bg-surface-1 p-1 ring-1 ring-inset ring-line">
          {(["open", "library"] as const).map((g) => (
            <button
              key={g}
              role="tab"
              aria-selected={group === g}
              onClick={() => setTab(g === group ? tab : lastTab[g])}
              className={`flex-1 rounded-md px-2 py-1.5 text-xs font-medium capitalize transition-colors ${
                group === g
                  ? "bg-surface-2 text-ink ring-1 ring-inset ring-line-strong/50"
                  : "text-ink-dim hover:text-ink"
              }`}
            >
              {g}
            </button>
          ))}
        </div>
        <button
          onClick={() => props.onCollapsedChange(true)}
          aria-label="Collapse sidebar"
          title="Collapse sidebar"
          className="rounded-md p-1.5 text-ink-faint transition-colors hover:bg-surface-1 hover:text-ink"
        >
          <ChevronsLeft className="h-4 w-4" />
        </button>
        </div>
        <div className="flex gap-1">
          {GROUP_TABS[group]
            .filter((t) => t !== "gallery" || props.community !== null)
            .map((t) => (
              <button
                key={t}
                onClick={() => setTab(t)}
                aria-pressed={tab === t}
                className={`rounded-md px-2 py-1 text-xs font-medium capitalize transition-colors ${
                  tab === t ? "bg-surface-2 text-ink" : "text-ink-dim hover:text-ink"
                }`}
                title={t === "gallery" ? "Community designs" : t.charAt(0).toUpperCase() + t.slice(1)}
              >
                {t}
                {t === "saved" && props.saved && props.saved.length > 0 && (
                  <span className="ml-1 opacity-70">({props.saved.length})</span>
                )}
              </button>
            ))}
        </div>
      </div>

      <div className="p-3 pb-2">
        <div className="relative">
          <input
            type="search"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder={`Filter ${tab}...`}
            className="w-full rounded-md border border-line bg-surface-2/40 px-3 py-1.5 text-xs text-ink placeholder:text-ink-ghost focus:border-accent-500/60 focus:bg-surface-1 focus:outline-none transition-all"
          />
        </div>
      </div>

      <div className="min-h-0 flex-1 overflow-y-auto px-3 pb-3">
        {tab === "examples" && (
          <ExamplesList
            items={props.examples}
            search={search}
            selected={props.selectedExample}
            onSelect={props.onSelectExample}
          />
        )}
        {tab === "gallery" && props.community && (
          <CommunityGallery
            list={props.community}
            search={search}
            selected={props.selectedCommunity}
            onSelect={props.onSelectCommunity}
          />
        )}
        {tab === "saved" && (
          <SavedList
            items={props.saved}
            search={search}
            selected={props.selectedSaved}
            onSelect={props.onSelectSaved}
            onDelete={props.onDeleteSaved}
          />
        )}
        {tab === "boards" && (
          <>
            <button
              onClick={props.onNewBoard}
              className="mb-2 w-full rounded-md border border-dashed border-line px-3 py-1.5 text-left text-xs text-ink-dim transition-colors hover:bg-surface-2 hover:text-ink"
              title="Write a board as YAML; it is checked like a bundled one and saved into the user library"
            >
              + New board
            </button>
            <BoardsList items={props.boards} search={search} onSelect={props.onSelectBoard} />
            {props.communityLibrary && props.onInstallLibrary && (
              <CommunityLibraryList
                kind="boards" items={props.communityLibrary.boards} search={search} onInstall={props.onInstallLibrary}
              />
            )}
          </>
        )}
        {tab === "components" && (
          <>
            <button
              onClick={props.onNewComponent}
              className="mb-2 w-full rounded-md border border-dashed border-line px-3 py-1.5 text-left text-xs text-ink-dim transition-colors hover:bg-surface-2 hover:text-ink"
              title="Write a component as YAML; it is checked like a bundled one and saved into the user library"
            >
              + New component
            </button>
            <ComponentsList items={props.components} search={search} onSelect={props.onSelectComponent} />
            {props.communityLibrary && props.onInstallLibrary && (
              <CommunityLibraryList
                kind="components" items={props.communityLibrary.components} search={search} onInstall={props.onInstallLibrary}
              />
            )}
          </>
        )}
        {tab === "modules" && (
          <ModulesList items={props.modules} search={search} onInsert={props.onInsertModule} />
        )}
      </div>
    </aside>
  );
}

function SavedList({
  items, search, selected, onSelect, onDelete,
}: {
  items: SavedDesignSummary[] | null;
  search: string;
  selected: string | null;
  onSelect: (id: string) => void;
  onDelete: (id: string) => void;
}) {
  const filtered = useMemo(() => {
    if (!items) return null;
    const q = search.trim().toLowerCase();
    return q ? items.filter((s) => s.id.toLowerCase().includes(q) || s.name.toLowerCase().includes(q)) : items;
  }, [items, search]);

  if (filtered === null) return <Loading />;
  if (filtered.length === 0) {
    return (
      <div className="flex flex-col items-center justify-center py-8 text-center px-4">
        <FolderHeart className="h-8 w-8 text-ink-ghost mb-3" />
        <p className="text-xs text-ink-faint">No saved designs yet.</p>
        <p className="text-xs text-ink-ghost mt-1">
          Click <span className="font-medium text-ink-dim bg-surface-1 px-1 py-0.5 rounded-md">Save</span> in the header to persist the current design here.
        </p>
      </div>
    );
  }

  return (
    <ul className="space-y-1.5 text-sm">
      {filtered.map((s) => {
        const active = selected === s.id;
        return (
          <li key={s.id} className="flex items-stretch gap-1">
            <ListRow
              onClick={() => onSelect(s.id)}
              active={active}
              className="flex-1"
            >
              <div className="flex items-baseline justify-between gap-2">
                <div className="truncate font-medium text-ink">
                  {s.name || s.id}
                </div>
                <div className="shrink-0 text-[10px] font-medium text-ink-faint">
                  {relativeTime(s.saved_at)}
                </div>
              </div>
              <div className="mt-1 flex items-center gap-2 truncate text-xs text-ink-faint">
                <span className="shrink-0 font-medium text-ink-dim">{s.mcu}</span>
                <span className="h-1 w-1 shrink-0 rounded-full bg-line-strong"></span>
                <span className="truncate font-mono">{s.board_library_id}</span>
                <span className="h-1 w-1 shrink-0 rounded-full bg-line-strong"></span>
                <span className="shrink-0">{s.component_count} comp</span>
              </div>
            </ListRow>
            <button
              onClick={() => {
                if (confirm(`Delete saved design "${s.name || s.id}"?`)) onDelete(s.id);
              }}
              title={`Delete ${s.id}`}
              className={`flex items-center justify-center rounded-md px-2 text-ink-faint transition-colors hover:bg-rose-500/15 hover:text-rose-400 ${
                active ? "bg-accent-500/5 hover:bg-rose-500/15" : "bg-surface-2/40"
              }`}
            >
              ✕
            </button>
          </li>
        );
      })}
    </ul>
  );
}

function relativeTime(iso: string): string {
  const t = Date.parse(iso);
  if (Number.isNaN(t)) return iso;
  const dSec = (Date.now() - t) / 1000;
  if (dSec < 60) return "just now";
  if (dSec < 3600) return `${Math.round(dSec / 60)}m ago`;
  if (dSec < 86400) return `${Math.round(dSec / 3600)}h ago`;
  return `${Math.round(dSec / 86400)}d ago`;
}

function ExamplesList({
  items, search, selected, onSelect,
}: {
  items: ExampleSummary[] | null;
  search: string;
  selected: string | null;
  onSelect: (id: string) => void;
}) {
  const filtered = useMemo(() => {
    if (!items) return null;
    const q = search.trim().toLowerCase();
    return q ? items.filter((e) => e.id.toLowerCase().includes(q) || e.name.toLowerCase().includes(q)) : items;
  }, [items, search]);

  if (filtered === null) return <Loading />;
  if (filtered.length === 0) return <Empty>No examples found.</Empty>;

  return (
    <ul className="space-y-1.5 text-sm">
      {filtered.map((e) => {
        const active = selected === e.id;
        return (
          <li key={e.id}>
            <ListRow onClick={() => onSelect(e.id)} active={active}>
              <div className="truncate font-medium text-ink">
                {e.name}
              </div>
              <div className="mt-1 flex items-center gap-2 truncate text-xs text-ink-faint">
                <span className="shrink-0 font-medium text-ink-dim">{e.mcu}</span>
                <span className="h-1 w-1 shrink-0 rounded-full bg-line-strong"></span>
                <span className="truncate font-mono">{e.board_library_id}</span>
              </div>
            </ListRow>
          </li>
        );
      })}
    </ul>
  );
}

/** Catalogue entries this studio does not have yet, each installable
 *  through the same gate the editor runs. */
function CommunityLibraryList({
  kind, items, search, onInstall,
}: {
  kind: LibraryCollection;
  items: CommunityLibraryEntry[];
  search: string;
  onInstall: (kind: LibraryCollection, id: string) => void;
}) {
  const q = search.trim().toLowerCase();
  const shown = items.filter((e) => !e.installed && (!q || [e.id, e.name ?? "", e.author, ...(e.tags ?? [])]
    .some((s) => s.toLowerCase().includes(q))));
  if (shown.length === 0) return null;
  return (
    <section className="mt-4" aria-label={`Community ${kind}`}>
      <h3 className="mb-1.5 text-[10px] font-medium uppercase tracking-wider text-ink-faint">From the community</h3>
      <ul className="space-y-1.5 text-sm">
        {shown.map((e) => (
          <li key={e.id} className="flex items-center gap-2 rounded-md bg-surface-2/40 px-3 py-2">
            <div className="min-w-0 flex-1">
              <div className="truncate font-medium text-ink" title={e.description || e.name || e.id}>{e.name || e.id}</div>
              <div className="truncate text-xs text-ink-faint">
                <span className="font-mono">{e.id}</span> · @{e.author} · {e.license}
              </div>
            </div>
            <button
              onClick={() => onInstall(kind, e.id)}
              className="shrink-0 rounded-md bg-surface-2 px-2 py-1 text-xs text-ink-dim ring-1 ring-inset ring-line hover:bg-surface-3 hover:text-ink"
              title="Check it with the library gate and add it to your user library"
            >
              Install
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}

function CommunityGallery({
  list, search, selected, onSelect,
}: {
  list: CommunityList;
  search: string;
  selected: string | null;
  onSelect: (slug: string) => void;
}) {
  const filtered = useMemo(() => {
    if (!list.items) return null;
    const q = search.trim().toLowerCase();
    if (!q) return list.items;
    return list.items.filter((d) =>
      [d.name, d.slug, d.author, d.board, ...d.tags, ...d.components].some((s) => s.toLowerCase().includes(q)));
  }, [list.items, search]);

  if (list.error) return <Empty>Community designs unavailable: {list.error}</Empty>;
  if (filtered === null) return <Loading />;
  if (filtered.length === 0) {
    return <Empty>{search ? "No community designs match." : "No community designs yet. Share one of yours."}</Empty>;
  }

  return (
    <ul className="space-y-1.5 text-sm">
      {filtered.map((d) => {
        const active = selected === d.slug;
        return (
          <li key={d.slug}>
            <ListRow
              onClick={() => onSelect(d.slug)}
              title={d.description || d.name}
              active={active}
            >
              <div className="flex items-start gap-2">
                {d.photos && d.photos.length > 0 && (
                  <img
                    src={d.photos[0]}
                    alt=""
                    loading="lazy"
                    className="h-10 w-10 shrink-0 rounded object-cover ring-1 ring-line"
                  />
                )}
                <div className="min-w-0 truncate font-medium text-ink">{d.name}</div>
              </div>
              <div className="mt-1 flex items-center gap-2 truncate text-xs text-ink-faint">
                <span className="shrink-0 font-medium text-ink-dim">@{d.author}</span>
                <span className="h-1 w-1 shrink-0 rounded-full bg-line-strong"></span>
                <span className="truncate font-mono">{d.board}</span>
              </div>
              {(d.tags.length > 0 || (d.custom_code?.length ?? 0) > 0) && (
                <div className="mt-1 flex items-center gap-1.5 truncate text-[10px] text-ink-ghost">
                  {d.custom_code && d.custom_code.length > 0 && (
                    <span
                      className="shrink-0 rounded bg-amber-500/15 px-1 text-amber-300"
                      title={`Runs code the studio did not generate (${d.custom_code.join(", ")}); read it before you flash`}
                    >
                      custom code
                    </span>
                  )}
                  <span className="truncate">{d.tags.join(" · ")}</span>
                </div>
              )}
            </ListRow>
          </li>
        );
      })}
    </ul>
  );
}

function BoardsList({
  items, search, onSelect,
}: {
  items: BoardSummary[] | null;
  search: string;
  onSelect: (id: string) => void;
}) {
  const filtered = useMemo(() => {
    if (!items) return null;
    const q = search.trim().toLowerCase();
    return q ? items.filter((b) => b.id.toLowerCase().includes(q) || b.name.toLowerCase().includes(q)) : items;
  }, [items, search]);

  if (filtered === null) return <Loading />;
  if (filtered.length === 0) return <Empty>No boards found.</Empty>;

  return (
    <ul className="space-y-1.5 text-sm">
      {filtered.map((b) => (
        <li key={b.id}>
          <ListRow onClick={() => onSelect(b.id)}>
            <div className="truncate font-medium text-ink">
              {b.name}
              {b.source === "user" && (
                <Chip variant="source" className="ml-1.5">user</Chip>
              )}
            </div>
            <div className="mt-1 flex items-center gap-1.5 truncate text-xs text-ink-faint">
              <Chip variant="mcu">{b.chip_variant}</Chip>
              <span className="text-ink-ghost">·</span>
              <span>{b.framework}</span>
              {b.flash_size_mb && (
                <>
                  <span className="text-ink-ghost">·</span>
                  <span>{b.flash_size_mb}MB</span>
                </>
              )}
            </div>
          </ListRow>
        </li>
      ))}
    </ul>
  );
}

function ComponentsList({
  items, search, onSelect,
}: {
  items: ComponentSummary[] | null;
  search: string;
  onSelect: (id: string) => void;
}) {
  const filtered = useMemo(() => {
    if (!items) return null;
    const q = search.trim().toLowerCase();
    return q
      ? items.filter((c) =>
          c.id.toLowerCase().includes(q)
          || c.name.toLowerCase().includes(q)
          || c.category.toLowerCase().includes(q)
          || c.use_cases.some((u) => u.toLowerCase().includes(q))
          || c.aliases.some((a) => a.toLowerCase().includes(q))
        )
      : items;
  }, [items, search]);

  if (filtered === null) return <Loading />;
  if (filtered.length === 0) return <Empty>No components found.</Empty>;

  return (
    <ul className="space-y-1.5 text-sm">
      {filtered.map((c) => (
        <li key={c.id}>
          <ListRow onClick={() => onSelect(c.id)}>
            <div className="flex items-baseline justify-between gap-2">
              <div className="truncate font-medium text-ink">
                {c.name}
                {c.source === "user" && (
                  <Chip variant="source" className="ml-1.5">user</Chip>
                )}
                {c.hardware_only && (
                  <Chip variant="state" className="ml-1.5">no firmware</Chip>
                )}
                {!!c.unverified?.length && (
                  <Chip variant="unverified" className="ml-1.5">unverified</Chip>
                )}
              </div>
              <div className="shrink-0 text-[10px] font-medium uppercase tracking-wider text-ink-faint">
                {c.category}
              </div>
            </div>
            {c.required_components.length > 0 && (
              <div className="mt-1 truncate text-xs text-ink-faint">
                <span className="text-ink-ghost mr-1">Requires:</span>
                {c.required_components.join(", ")}
              </div>
            )}
          </ListRow>
        </li>
      ))}
    </ul>
  );
}

function ModulesList({
  items, search, onInsert,
}: {
  items: ModuleSummary[] | null;
  search: string;
  onInsert: (id: string) => void;
}) {
  const filtered = useMemo(() => {
    if (!items) return null;
    const q = search.trim().toLowerCase();
    return q
      ? items.filter((m) =>
          m.id.toLowerCase().includes(q)
          || m.name.toLowerCase().includes(q)
          || (m.description ?? "").toLowerCase().includes(q)
          || m.use_cases.some((u) => u.toLowerCase().includes(q))
        )
      : items;
  }, [items, search]);

  if (filtered === null) return <Loading />;
  if (filtered.length === 0) return <Empty>No modules found.</Empty>;

  return (
    <ul className="space-y-1.5 text-sm">
      {filtered.map((m) => (
        <li key={m.id}>
          <ListRow
            onClick={() => onInsert(m.id)}
            title={m.component_count > 0
              ? `Insert all ${m.component_count} components of this module`
              : "Set the design's supply to this module"}
          >
            <div className="flex items-baseline justify-between gap-2">
              <div className="truncate font-medium text-ink">{m.name}</div>
              <div className="shrink-0 text-[10px] font-medium uppercase tracking-wider text-ink-faint">
                {m.component_count > 0 ? `${m.component_count} parts` : "supply"}
              </div>
            </div>
            {m.description && (
              <div className="mt-1 line-clamp-2 text-xs text-ink-faint">{m.description}</div>
            )}
          </ListRow>
        </li>
      ))}
    </ul>
  );
}

