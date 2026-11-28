"use client";

import { fileUrl, type Block, type DocumentData } from "@/lib/api";

type Props = Readonly<{
  doc: DocumentData;
  blocks: Block[];
  activeIndex: number | null;
  flaggedBlocks: ReadonlySet<number>;
  showMarks: boolean;
  onShowMarks: (v: boolean) => void;
  onSelect: (index: number) => void;
}>;

/** The original upload, with a box over every region the OCR extracted. */
export default function SourcePanel({ doc, blocks, activeIndex, flaggedBlocks, showMarks, onShowMarks, onSelect }: Props) {
  const isImage = doc.content_type.startsWith("image/");
  const marked = blocks.filter((b) => b.box && b.page === 1).length;

  return (
    <div className="rounded-xl border border-rule bg-surface p-3 shadow-card">
      <div className="mb-2 flex items-center justify-between gap-2">
        <p className="text-xs font-medium uppercase tracking-wide text-muted">Original</p>
        {isImage && marked > 0 && (
          <label className="flex cursor-pointer items-center gap-1.5 text-xs text-muted">
            <input type="checkbox" checked={showMarks} onChange={(e) => onShowMarks(e.target.checked)} className="accent-[var(--accent)]" />
            Show marks
          </label>
        )}
      </div>

      {!doc.has_file ? (
        <p className="rounded-md bg-paper p-3 text-sm text-muted">
          The original file wasn&apos;t saved for this document. Upload it again to see it here.
        </p>
      ) : isImage ? (
        <>
          <div className="max-h-[calc(100vh-11rem)] overflow-auto rounded-md border border-rule">
            <div className="relative">
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img src={fileUrl(doc.id)} alt={`Original upload: ${doc.original_filename}`} className="block w-full select-none" draggable={false} />
              {blocks.map((b, i) => {
                if (!b.box || b.page !== 1) return null;
                const active = i === activeIndex;
                if (!showMarks && !active) return null;
                const [x1, y1, x2, y2] = b.box;
                const flagged = flaggedBlocks.has(i);
                let tone = "border-accent/60 bg-accent/5 hover:bg-accent/20";
                if (flagged) tone = "border-flag/70 bg-flag/10 hover:bg-flag/20";
                if (active) tone = flagged ? "border-flag border-2 bg-flag/25" : "border-accent border-2 bg-accent/25";
                const label = b.type === "table" ? "table" : b.text.slice(0, 40);
                return (
                  <button
                    key={`${b.page}-${i}`}
                    type="button"
                    onClick={() => onSelect(i)}
                    aria-label={`Select ${b.type}: ${label}`}
                    aria-pressed={active}
                    title={`${b.type}: ${label}`}
                    className={`absolute rounded-[2px] border ${tone} ${active ? "z-10" : ""}`}
                    style={{ left: `${x1 * 100}%`, top: `${y1 * 100}%`, width: `${(x2 - x1) * 100}%`, height: `${(y2 - y1) * 100}%` }}
                  />
                );
              })}
            </div>
          </div>
          <p className="mt-2 text-xs text-muted">
            {marked > 0
              ? "Click a mark to jump to its text, or click any text to see where it came from."
              : "No positions were returned for this document, so nothing can be marked."}
          </p>
        </>
      ) : (
        <div className="rounded-md bg-paper p-3 text-sm text-muted">
          <p>Marks are only shown for images.</p>
          <a href={fileUrl(doc.id)} target="_blank" rel="noreferrer" className="mt-1 inline-block font-medium text-accent hover:underline">
            Open the original PDF
          </a>
        </div>
      )}
    </div>
  );
}
