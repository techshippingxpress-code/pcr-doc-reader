"use client";

import type { DocumentSummary } from "@/lib/api";
import { FileIcon, TrashIcon } from "./icons";

type Props = Readonly<{
  items: DocumentSummary[];
  activeId: number | null;
  onSelect: (id: number) => void;
  onDelete: (id: number) => void;
}>;

export default function HistoryList({ items, activeId, onSelect, onDelete }: Props) {
  if (items.length === 0) {
    return <p className="px-1 text-xs text-muted">Nothing uploaded yet.</p>;
  }
  return (
    <ul className="space-y-1">
      {items.map((d) => {
        const name = d.original_filename || `Document ${d.id}`;
        const active = d.id === activeId;
        return (
          <li key={d.id} className={`group flex items-center rounded-lg ${active ? "bg-accentsoft" : "hover:bg-surface"}`}>
            <button className="flex min-w-0 flex-1 items-start gap-2.5 px-2.5 py-2 text-left" onClick={() => onSelect(d.id)} aria-current={active}>
              <FileIcon className={`mt-0.5 h-4 w-4 shrink-0 ${active ? "text-accent" : "text-muted"}`} />
              <span className="min-w-0">
                <span className="flex items-center gap-1.5">
                  <span className="truncate text-sm font-medium">{name}</span>
                  {d.needs_review && <span className="h-1.5 w-1.5 shrink-0 rounded-full bg-flag" title="Check failed, needs review" />}
                </span>
                <span className="block truncate text-xs text-muted">
                  {d.page_count} p · {d.snippet || "no text found"}
                </span>
              </span>
            </button>
            <button
              aria-label={`Delete ${name}`}
              title="Delete"
              className="mr-1 rounded p-1.5 text-muted opacity-0 hover:text-flag focus:opacity-100 group-hover:opacity-100"
              onClick={() => confirm("Delete this document?") && onDelete(d.id)}
            >
              <TrashIcon />
            </button>
          </li>
        );
      })}
    </ul>
  );
}
