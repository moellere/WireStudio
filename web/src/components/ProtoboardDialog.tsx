/**
 * Protoboard build sheet: the design placed and wired on its protoboard,
 * drawn to scale (print the SVG at 100% for a 1:1 template), with the
 * check warnings. "Pin layout" writes the generated placement back into
 * the design so it stays put when other parts change.
 */
import { useEffect, useMemo, useState } from "react";
import { api, ApiError } from "../api/client";
import type { Design, ProtoboardLayoutResponse } from "../types/api";
import { pinProtoboardLayout } from "../lib/design";
import { Button, Dialog, DialogFooter, Notice } from "./ui";

interface Props {
  design: Design;
  onDesignChange: (updater: (d: Design) => Design) => void;
  onClose: () => void;
}

function formatError(e: unknown): string {
  if (e instanceof ApiError) {
    const detail = (e.body as { detail?: unknown } | undefined)?.detail;
    return `${e.status}: ${typeof detail === "string" ? detail : e.message}`;
  }
  return e instanceof Error ? e.message : String(e);
}

function download(url: string, filename: string) {
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
}

export function ProtoboardDialog({ design, onDesignChange, onClose }: Props) {
  const [result, setResult] = useState<
    { design: Design; layout?: ProtoboardLayoutResponse; error?: string } | null
  >(null);

  useEffect(() => {
    if (!design.protoboard) return;
    let cancelled = false;
    api.designProtoboard(design)
      .then((layout) => { if (!cancelled) setResult({ design, layout }); })
      .catch((e) => { if (!cancelled) setResult({ design, error: formatError(e) }); });
    return () => { cancelled = true; };
  }, [design]);

  const layout = design.protoboard ? result?.layout ?? null : null;
  const error = design.protoboard ? result?.error ?? null : null;
  const loading = Boolean(design.protoboard) && result?.design !== design;

  const svgUrl = useMemo(
    () => (layout ? URL.createObjectURL(new Blob([layout.svg], { type: "image/svg+xml" })) : null),
    [layout],
  );
  useEffect(() => () => { if (svgUrl) URL.revokeObjectURL(svgUrl); }, [svgUrl]);

  const id = typeof design.id === "string" ? design.id : "design";
  const warns = layout?.warnings.filter((w) => w.level !== "info") ?? [];
  const notes = layout?.warnings.filter((w) => w.level === "info") ?? [];

  return (
    <Dialog
      title="Protoboard"
      subtitle={layout ? `${layout.board}: ${layout.parts.length} parts, ${layout.wires.length} wires` : undefined}
      onClose={onClose}
      maxWidth="max-w-5xl"
    >
      <div className="space-y-3 text-sm">
        {!design.protoboard && (
          <Notice tone="amber" title="No protoboard">
            Pick a protoboard in the Inspector's Protoboard section first.
          </Notice>
        )}
        {error && <Notice tone="rose" title="Layout failed"><div className="mt-1 font-mono">{error}</div></Notice>}
        {loading && <div className="text-xs text-ink-faint">Placing…</div>}
        {warns.length > 0 && (
          <Notice tone="amber" title={`${warns.length} check finding${warns.length === 1 ? "" : "s"}`}>
            <ul className="mt-1 list-disc space-y-0.5 pl-4">
              {warns.map((w, i) => <li key={i}><code>{w.code}</code> {w.text}</li>)}
            </ul>
          </Notice>
        )}
        {notes.length > 0 && (
          <ul className="space-y-0.5 text-xs text-ink-faint">
            {notes.map((w, i) => <li key={i}>{w.text}</li>)}
          </ul>
        )}
        {svgUrl && (
          <div className="max-h-[65vh] overflow-auto rounded-md border border-line bg-white p-2">
            <img src={svgUrl} alt="protoboard build sheet" className="mx-auto block w-full" />
          </div>
        )}
      </div>
      <DialogFooter note="Print the sheet at 100% for a 1:1 template.">
        {layout && (
          <Button
            onClick={() => onDesignChange((d) => pinProtoboardLayout(d, layout))}
            title="Write this placement into the design so it stays put"
          >
            Pin layout
          </Button>
        )}
        {svgUrl && (
          <Button variant="primary" onClick={() => download(svgUrl, `${id}-protoboard.svg`)}>
            Download SVG
          </Button>
        )}
      </DialogFooter>
    </Dialog>
  );
}
