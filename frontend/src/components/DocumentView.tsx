"use client";

import { useRef, useState } from "react";
import {
  blocksToMarkdown,
  exportUrl,
  updateDocument,
  type Block,
  type DocumentData,
  type ExportFormat,
} from "@/lib/api";
import { AlertIcon, CheckIcon, DownloadIcon, TableIcon, TextIcon } from "./icons";
import SourcePanel from "./SourcePanel";
import LlmPanel from "./LlmPanel";

const cell =
  "w-full bg-transparent px-3 py-2 outline-none hover:bg-paper focus:bg-accentsoft focus:ring-1 focus:ring-inset focus:ring-accent";

type Props = Readonly<{
  doc: DocumentData;
  onSaved: (doc: DocumentData) => void;
}>;

function Chip({ icon, children }: Readonly<{ icon: React.ReactNode; children: React.ReactNode }>) {
  return (
    <span className="inline-flex items-center gap-1.5 rounded-full bg-paper px-2.5 py-1 text-xs text-muted">
      {icon}
      {children}
    </span>
  );
}

export default function DocumentView({ doc, onSaved }: Props) {
  // The parent remounts this component (via `key`) when a different document is shown.
  const [blocks, setBlocks] = useState<Block[]>(doc.blocks);
  const [insights, setInsights] = useState(doc.insights);
  const [dirty, setDirty] = useState(false);
  const [saving, setSaving] = useState(false);
  const [justSaved, setJustSaved] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [tab, setTab] = useState<"document" | "markdown">("document");
  const menu = useRef<HTMLDetailsElement>(null);
  const [activeIndex, setActiveIndex] = useState<number | null>(null);
  const [showMarks, setShowMarks] = useState(true);

  // Blocks the automatic check flagged (only trustworthy while there are no unsaved edits).
  const flaggedBlocks = new Set(
    dirty
      ? []
      : insights
          .filter((i) => i.kind === "arithmetic_check" && i.bad_rows?.length)
          .map((i) => i.block_index),
  );

  // Clicking a mark on the image: select that block and bring its text into view.
  const selectFromImage = (index: number) => {
    setActiveIndex(index);
    setTab("document");
    requestAnimationFrame(() =>
      document.getElementById(`block-${index}`)?.scrollIntoView({ block: "center", behavior: "smooth" }),
    );
  };

  // Clicking or focusing a block's text: highlight its region on the image.
  const blockProps = (index: number) => ({
    id: `block-${index}`,
    onFocus: () => setActiveIndex(index),
    onClick: () => setActiveIndex(index),
    className: `-mx-2 rounded-lg px-2 py-1 ring-2 transition-colors ${
      activeIndex === index ? "bg-accentsoft/60 ring-accent/50" : "ring-transparent"
    }`,
  });

  const tableCount = blocks.filter((b) => b.type === "table").length;
  const wordCount = blocks.reduce((n, b) => n + (b.text.trim() ? b.text.trim().split(/\s+/).length : 0), 0);
  const multiPage = doc.page_count > 1;

  const setBlock = (i: number, patch: Partial<Block>) => {
    setBlocks((bs) => bs.map((b, k) => (k === i ? { ...b, ...patch } : b)));
    setDirty(true);
    setJustSaved(false);
  };
  const setCell = (bi: number, ri: number, ci: number, value: string) => {
    const rows = (blocks[bi].rows ?? []).map((r, k) => (k === ri ? r.map((c, j) => (j === ci ? value : c)) : r));
    setBlock(bi, { rows });
  };
  const addRow = (bi: number) => {
    const rows = blocks[bi].rows ?? [];
    setBlock(bi, { rows: [...rows, new Array(rows[0]?.length ?? 1).fill("")] });
  };
  const removeRow = (bi: number, ri: number) =>
    setBlock(bi, { rows: (blocks[bi].rows ?? []).filter((_, k) => k !== ri) });

  async function save() {
    setSaving(true);
    setError(null);
    try {
      const saved = await updateDocument(doc.id, blocks);
      setBlocks(saved.blocks);
      setInsights(saved.insights);
      setDirty(false);
      setJustSaved(true);
      onSaved(saved);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Save failed");
    } finally {
      setSaving(false);
    }
  }

  const downloads: { format: ExportFormat; label: string; hint: string; show: boolean }[] = [
    { format: "md", label: "Markdown", hint: ".md", show: true },
    { format: "txt", label: "Plain text", hint: ".txt", show: true },
    { format: "csv", label: "Tables", hint: ".csv", show: tableCount > 0 },
    { format: "json", label: "Structured data", hint: ".json", show: true },
  ];

  return (
    <div className="grid gap-5 xl:grid-cols-[minmax(0,1fr)_400px]">
      <div className="min-w-0 space-y-4">
        <div className="rounded-xl border border-rule bg-surface p-4 shadow-card">
          <div className="flex flex-wrap items-center gap-3">
            <div className="min-w-0 flex-1">
              <h2 className="truncate text-lg font-semibold tracking-tight" title={doc.original_filename}>
                {doc.original_filename || `Document ${doc.id}`}
              </h2>
              <div className="mt-2 flex flex-wrap gap-2">
                <Chip icon={<TextIcon className="h-3.5 w-3.5" />}>
                  {doc.page_count} page{multiPage ? "s" : ""} · {wordCount.toLocaleString()} words
                </Chip>
                <Chip icon={<TableIcon className="h-3.5 w-3.5" />}>
                  {tableCount} table{tableCount === 1 ? "" : "s"}
                </Chip>
                {doc.ocr_engine && (
                  <Chip icon={<TextIcon className="h-3.5 w-3.5" />}>Read locally by {doc.ocr_engine}</Chip>
                )}
              </div>
            </div>

            <div className="flex items-center gap-2">
              {dirty && <span className="text-xs text-muted">Unsaved changes</span>}
              {justSaved && !dirty && <span className="text-xs text-ok">Saved</span>}
              <button
                onClick={save}
                disabled={!dirty || saving}
                className="rounded-md bg-accent px-4 py-2 text-sm font-medium text-accentink shadow-card hover:opacity-90 disabled:opacity-40 disabled:shadow-none"
              >
                {saving ? "Saving…" : "Save changes"}
              </button>
              <details ref={menu} className="relative">
                <summary className="flex cursor-pointer list-none items-center gap-1.5 rounded-md border border-rule bg-surface px-3 py-2 text-sm font-medium hover:bg-paper [&::-webkit-details-marker]:hidden">
                  <DownloadIcon className="h-4 w-4" />
                  Download
                </summary>
                <div className="absolute right-0 z-10 mt-1 w-56 rounded-lg border border-rule bg-surface p-1 shadow-lg">
                  {downloads
                    .filter((d) => d.show)
                    .map((d) => (
                      <a
                        key={d.format}
                        href={exportUrl(doc.id, d.format)}
                        onClick={() => menu.current?.removeAttribute("open")}
                        className="flex items-center justify-between rounded-md px-3 py-2 text-sm hover:bg-paper"
                      >
                        {d.label}
                        <span className="font-mono text-xs text-muted">{d.hint}</span>
                      </a>
                    ))}
                  {dirty && <p className="px-3 py-2 text-xs text-muted">Downloads use the last saved version.</p>}
                </div>
              </details>
            </div>
          </div>
        </div>

        {insights.map((ins) => {
          if (ins.kind === "warning") {
            return (
              <div
                key={`warning-${ins.warnings.join("|")}`}
                className="flex gap-3 rounded-xl border border-flag/30 bg-flagbg p-4"
              >
                <AlertIcon className="mt-0.5 h-5 w-5 shrink-0 text-flag" />
                <div className="min-w-0 text-sm">
                  <p className="font-medium text-flag">Heads up</p>
                  <ul className="mt-1 list-disc space-y-0.5 pl-5 text-flag">
                    {ins.warnings.map((w) => (
                      <li key={w}>{w}</li>
                    ))}
                  </ul>
                </div>
              </div>
            );
          }
          const ok = (ins.warnings?.length ?? 0) === 0;
          return (
            <div
              key={`${ins.kind}-${ins.block_index}`}
              className={`flex gap-3 rounded-xl border p-4 ${ok ? "border-ok/30 bg-okbg" : "border-flag/30 bg-flagbg"}`}
            >
              {ok ? <CheckIcon className="mt-0.5 h-5 w-5 shrink-0 text-ok" /> : <AlertIcon className="mt-0.5 h-5 w-5 shrink-0 text-flag" />}
              <div className="min-w-0 text-sm">
                {ok ? (
                  <p className="font-medium text-ok">
                    Line items add up
                    {ins.printed_total == null ? "" : ` to the printed total (${ins.items_sum.toLocaleString("en-IN")})`}.
                  </p>
                ) : (
                  <>
                    <p className="font-medium text-flag">Some line items don&apos;t add up</p>
                    <ul className="mt-1 list-disc space-y-0.5 pl-5 text-flag">
                      {ins.warnings.map((w) => (
                        <li key={w}>{w}</li>
                      ))}
                    </ul>
                  </>
                )}
                <p className="mt-1.5 text-xs text-muted">Automatic check for invoice-style tables. Save your corrections to re-run it.</p>
              </div>
            </div>
          );
        })}

        <div className="rounded-xl border border-rule bg-surface shadow-card">
          <div className="flex border-b border-rule px-2 pt-2" role="tablist">
            {(["document", "markdown"] as const).map((t) => (
              <button
                key={t}
                role="tab"
                aria-selected={tab === t}
                onClick={() => setTab(t)}
                className={`-mb-px rounded-t-md border-b-2 px-4 py-2 text-sm font-medium capitalize ${
                  tab === t ? "border-accent text-accent" : "border-transparent text-muted hover:text-ink"
                }`}
              >
                {t === "document" ? "Extracted content" : "Markdown"}
              </button>
            ))}
          </div>

          <div className="p-4 sm:p-5">
            {tab === "markdown" ? (
              <pre className="overflow-x-auto whitespace-pre-wrap rounded-lg bg-paper p-4 font-mono text-xs leading-relaxed">
                {blocksToMarkdown(blocks)}
              </pre>
            ) : blocks.length === 0 ? (
              <p className="py-8 text-center text-sm text-muted">No text or tables were found in this file.</p>
            ) : (
              <div className="space-y-5">
                {blocks.map((b, bi) => {
                  const pageLabel = multiPage ? `Page ${b.page} · ` : "";
                  const bad = !dirty && insights.find((i) => i.block_index === bi)?.bad_rows;
                  const key = `${b.page}-${bi}`;

                  if (b.type === "table" && b.rows) {
                    return (
                      <section key={key} {...blockProps(bi)}>
                        <p className="mb-1.5 text-xs font-medium uppercase tracking-wide text-muted">{pageLabel}Table</p>
                        <div className="overflow-x-auto rounded-lg border border-rule">
                          <table className="w-full text-sm">
                            <tbody>
                              {b.rows.map((r, ri) => {
                                const flagged = bad && bad.includes(ri);
                                return (
                                  <tr
                                    key={ri}
                                    className={`border-b border-rule last:border-0 ${ri === 0 ? "bg-paper font-medium" : ""} ${flagged ? "bg-flagbg" : ""}`}
                                  >
                                    {r.map((c, ci) => (
                                      <td key={ci} className={flagged && ci === 0 ? "border-l-2 border-flag" : ""}>
                                        <input
                                          className={`${cell} min-w-24`}
                                          value={c}
                                          aria-label={`Row ${ri + 1}, column ${ci + 1}`}
                                          onChange={(e) => setCell(bi, ri, ci, e.target.value)}
                                        />
                                      </td>
                                    ))}
                                    <td className="w-8">
                                      <button
                                        aria-label={`Remove row ${ri + 1}`}
                                        title="Remove row"
                                        className="px-2 text-muted hover:text-flag"
                                        onClick={() => removeRow(bi, ri)}
                                      >
                                        ×
                                      </button>
                                    </td>
                                  </tr>
                                );
                              })}
                            </tbody>
                          </table>
                        </div>
                        <button className="mt-1.5 text-xs font-medium text-accent hover:underline" onClick={() => addRow(bi)}>
                          + Add row
                        </button>
                      </section>
                    );
                  }

                  let style = "";
                  if (b.type === "title") style = "text-xl font-semibold tracking-tight";
                  else if (b.type === "header" || b.type === "footer") style = "text-xs text-muted";
                  return (
                    <section key={key} {...blockProps(bi)}>
                      {b.type !== "text" && b.type !== "title" && (
                        <p className="mb-0.5 text-xs font-medium uppercase tracking-wide text-muted">
                          {pageLabel}
                          {b.type}
                        </p>
                      )}
                      <textarea
                        className={`field-sizing-content block w-full resize-none rounded-md border border-transparent bg-transparent px-2 py-1.5 outline-none hover:border-rule focus:border-accent focus:bg-accentsoft ${style}`}
                        rows={Math.max(1, b.text.split("\n").length)}
                        value={b.text}
                        aria-label={`${b.type} text`}
                        onChange={(e) => setBlock(bi, { text: e.target.value })}
                      />
                    </section>
                  );
                })}
              </div>
            )}
          </div>
        </div>

        <LlmPanel
          docId={doc.id}
          hasText={blocks.some((b) => b.text.trim() || (b.rows?.length ?? 0) > 0)}
        />

        {error && (
          <p role="alert" className="rounded-lg border border-flag/30 bg-flagbg px-4 py-3 text-sm text-flag">
            {error}
          </p>
        )}
      </div>

      <aside className="xl:sticky xl:top-20 xl:self-start">
        <SourcePanel
          doc={doc}
          blocks={blocks}
          activeIndex={activeIndex}
          flaggedBlocks={flaggedBlocks}
          showMarks={showMarks}
          onShowMarks={setShowMarks}
          onSelect={selectFromImage}
        />
      </aside>
    </div>
  );
}
