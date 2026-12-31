"""Apply a parsed CSV to the inventory store.

`replace` overwrites a matching entry whole. `merge` adds the quantity
and touches only what the CSV provides. `insert` adds new entries and
leaves existing ones alone. A dry run returns the same result without
writing.
"""
from __future__ import annotations

import hashlib
from dataclasses import asdict, dataclass, field, replace
from typing import Any, Literal, get_args

from wirestudio.inventory.csv_io import ParsedRow, RejectedRow, entries_from_csv
from wirestudio.inventory.store import InventoryEntry, InventoryStore
from wirestudio.library import Library

ImportMode = Literal["replace", "merge", "insert"]
IMPORT_MODES: tuple[str, ...] = get_args(ImportMode)

# Merge fills these when blank and never overwrites them: they are what
# the user wrote down or measured, and a packing list knows less.
_KEEP = ("note", "pinout", "v_max", "i_max")
_UPDATE = ("min_quantity", "family", "polarity", "package", "value")


@dataclass
class ImportChange:
    row: int
    key: str
    action: str  # add | update
    changes: dict[str, dict[str, Any]] = field(default_factory=dict)
    # CSV values merge ignored because the entry already had its own.
    kept: list[str] = field(default_factory=list)


@dataclass
class SkippedRow:
    row: int
    key: str
    reason: str


@dataclass
class ImportOutcome:
    mode: str
    dry_run: bool
    header_row: int
    imported: int = 0
    updated: int = 0
    changes: list[ImportChange] = field(default_factory=list)
    skipped: list[SkippedRow] = field(default_factory=list)
    rejected: list[RejectedRow] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def _join_locations(old: str, new: str) -> str:
    have = [p.strip() for p in old.split(",") if p.strip()]
    seen = {p.lower() for p in have}
    for part in (p.strip() for p in new.split(",")):
        if part and part.lower() not in seen:
            have.append(part)
            seen.add(part.lower())
    return ", ".join(have)


def _merge(old: InventoryEntry, row: ParsedRow) -> tuple[InventoryEntry, list[str]]:
    new = row.entry
    fields: dict[str, Any] = {"quantity": old.quantity + new.quantity}
    kept: list[str] = []
    if "location" in row.provided:
        fields["location"] = _join_locations(old.location, new.location)
    for name in _UPDATE:
        if name not in row.provided:
            continue
        # "other" is what an unrecognised family parses to, not a finding.
        if name == "family" and new.family == "other" and old.family:
            if old.family != "other":
                kept.append(name)
            continue
        fields[name] = getattr(new, name)
    for name in _KEEP:
        if name not in row.provided:
            continue
        if getattr(old, name) in ("", None):
            fields[name] = getattr(new, name)
        elif getattr(old, name) != getattr(new, name):
            kept.append(name)
    return replace(old, **fields), kept


def _diff(old: InventoryEntry, new: InventoryEntry) -> dict[str, dict[str, Any]]:
    before, after = asdict(old), asdict(new)
    return {k: {"from": before[k], "to": after[k]}
            for k in before if before[k] != after[k]}


def _digest(text: str) -> str:
    return hashlib.sha256("\n".join(text.splitlines()).encode()).hexdigest()


def import_csv(
    text: str,
    store: InventoryStore,
    library: Library,
    mode: ImportMode = "replace",
    dry_run: bool = False,
) -> ImportOutcome:
    if mode not in IMPORT_MODES:
        raise ValueError(f"mode must be one of {IMPORT_MODES}, got {mode!r}")
    parsed = entries_from_csv(text)
    out = ImportOutcome(mode=mode, dry_run=dry_run, header_row=parsed.header_row,
                        rejected=list(parsed.rejected))
    current = {e.key: e for e in store.list()}
    touched: dict[str, InventoryEntry] = {}
    added_on: dict[str, int] = {}

    for row in parsed.rows:
        entry = row.entry
        old = current.get(entry.key)
        # A merge or insert row without a kind means the entry it matches.
        if mode != "replace" and old and "kind" not in row.provided:
            entry.kind = old.kind
        if entry.kind != "part":
            try:
                (library.module if entry.kind == "module"
                 else library.component)(entry.library_id)
            except FileNotFoundError:
                out.rejected.append(RejectedRow(
                    row.row, f"no {entry.kind} with library id {entry.library_id!r}",
                    {"library_id": entry.library_id}))
                continue
        if old and mode == "insert":
            first = added_on.get(entry.key)
            out.skipped.append(SkippedRow(
                row.row, entry.key,
                f"repeats row {first}" if first else "already in the inventory"))
            continue
        kept: list[str] = []
        if old and mode == "merge":
            entry, kept = _merge(old, row)
        if old:
            out.updated += 1
            out.changes.append(ImportChange(
                row.row, entry.key, "update", _diff(old, entry), kept))
        else:
            out.imported += 1
            added_on[entry.key] = row.row
            out.changes.append(ImportChange(row.row, entry.key, "add", {
                "quantity": {"from": 0, "to": entry.quantity}}))
        current[entry.key] = touched[entry.key] = entry

    digest = _digest(text)
    seen = store.imported_at(digest)
    if mode == "merge" and seen and any(
            c.action == "update" and "quantity" in c.changes for c in out.changes):
        out.warnings.append(
            f"this file was already imported on {seen}; merging it "
            f"{'would add' if dry_run else 'added'} its quantities again")
    if touched and not dry_run:
        store.apply_import(list(touched.values()), digest)
    return out


def outcome_to_dict(outcome: ImportOutcome) -> dict:
    return asdict(outcome)
