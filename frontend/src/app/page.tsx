"use client";

import { useCallback, useEffect, useState } from "react";
import DocumentView from "@/components/DocumentView";
import Header from "@/components/Header";
import HistoryList from "@/components/HistoryList";
import SettingsPanel from "@/components/SettingsPanel";
import { DownloadIcon, TableIcon, TextIcon } from "@/components/icons";
import UploadZone from "@/components/UploadZone";
import {
  deleteDocument,
  getDocument,
  listDocuments,
  parseDocument,
  type DocumentData,
  type DocumentSummary,
} from "@/lib/api";

const MAX_MB = 10;

const FEATURES = [
  { icon: TextIcon, title: "Text and headings", body: "Paragraphs, titles, headers and footers come out in reading order." },
  { icon: TableIcon, title: "Real tables", body: "Tables keep their rows and columns, so you can edit them cell by cell." },
  { icon: DownloadIcon, title: "Take it anywhere", body: "Download Markdown, plain text, CSV or JSON once you've fixed any mistakes." },
];

function BusyCard({ name }: Readonly<{ name: string }>) {
  return (
    <div className="mx-auto max-w-xl rounded-xl border border-rule bg-surface p-8 text-center shadow-card" role="status">
      <p className="text-base font-medium">Reading {name}…</p>
      <p className="mt-1 text-sm text-muted">Finding text, headings and tables. Standard reading takes a few seconds; deep layout analysis can take minutes.</p>
      <div className="mt-5 h-1.5 overflow-hidden rounded-full bg-paper">
        <div className="progress-bar h-full w-1/3 rounded-full bg-accent" />
      </div>
    </div>
  );
}

export default function Home() {
  const [history, setHistory] = useState<DocumentSummary[]>([]);
  const [historyLoaded, setHistoryLoaded] = useState(false);
  const [current, setCurrent] = useState<DocumentData | null>(null);
  const [busyName, setBusyName] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [settingsOpen, setSettingsOpen] = useState(false);

  const busy = busyName !== null;

  const refresh = useCallback(async () => {
    try {
      setHistory(await listDocuments());
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to load history");
    } finally {
      setHistoryLoaded(true);
    }
  }, []);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect
    refresh();
  }, [refresh]);

  async function handleFile(file: File, deep = false) {
    setError(null);
    if (file.size > MAX_MB * 1024 * 1024) {
      setError(`That file is too large (max ${MAX_MB} MB).`);
      return;
    }
    setBusyName(file.name);
    try {
      const parsed = await parseDocument(file, { structure: deep ? "deep" : "auto" });
      setCurrent(parsed);
      refresh();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Reading the file failed");
    } finally {
      setBusyName(null);
    }
  }

  async function select(id: number) {
    setError(null);
    try {
      setCurrent(await getDocument(id));
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to load document");
    }
  }

  async function remove(id: number) {
    try {
      await deleteDocument(id);
      if (current?.id === id) setCurrent(null);
      refresh();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Delete failed");
    }
  }

  const errorBox = error && (
    <p role="alert" className="mb-4 rounded-lg border border-flag/30 bg-flagbg px-4 py-3 text-sm text-flag">
      {error}
    </p>
  );

  const landing = historyLoaded && history.length === 0 && !current && !busy;

  return (
    <div className="flex h-dvh flex-col overflow-hidden">
      <Header onSettingsClick={() => setSettingsOpen(true)} />

      <SettingsPanel open={settingsOpen} onClose={() => setSettingsOpen(false)} />

      {landing ? (
        <main className="mx-auto w-full max-w-3xl flex-1 overflow-y-auto px-5 py-14">
          <h1 className="text-center text-3xl font-semibold tracking-tight sm:text-4xl">
            Turn any document into clean, editable data
          </h1>
          <p className="mx-auto mt-3 max-w-xl text-center text-base text-muted">
            Upload a scan, photo or PDF. Get the text and tables back, fix anything the OCR got wrong, and download it in the format you need.
          </p>
          <div className="mt-8">
            {errorBox}
            <UploadZone onFile={handleFile} busy={busy} variant="hero" />
          </div>
          <ul className="mt-10 grid gap-4 sm:grid-cols-3">
            {FEATURES.map(({ icon: Icon, title, body }) => (
              <li key={title} className="rounded-xl border border-rule bg-surface p-4 shadow-card">
                <Icon className="h-5 w-5 text-accent" />
                <h2 className="mt-3 text-sm font-semibold">{title}</h2>
                <p className="mt-1 text-sm text-muted">{body}</p>
              </li>
            ))}
          </ul>
        </main>
      ) : (
        <div className="flex flex-1 min-h-0 flex-col overflow-hidden md:flex-row">
          {/* Left sidebar — fixed width on desktop. Upload zone stuck to its top. */}
          <aside className="flex max-h-[45dvh] min-h-0 shrink-0 flex-col border-b border-rule md:h-full md:max-h-none md:w-64 md:border-b-0 md:border-r">
            <div className="z-20 shrink-0 border-b border-rule bg-surface/90 px-4 pt-4 pb-3 backdrop-blur">
              <UploadZone onFile={handleFile} busy={busy} />
            </div>
            {/* Recent documents — scrolls independently within this section only. */}
            <section className="flex min-h-0 flex-1 flex-col overflow-hidden px-4 pt-3">
              <h2 className="mb-2 shrink-0 px-1 text-xs font-medium uppercase tracking-wide text-muted">
                Recent documents
              </h2>
              <div className="min-h-0 flex-1 overflow-y-auto overscroll-contain">
                <HistoryList items={history} activeId={current?.id ?? null} onSelect={select} onDelete={remove} />
              </div>
            </section>
          </aside>

          {/* Main workspace — fills remaining width, scrolls only when its own content overflows. */}
          <main className="flex-1 min-w-0 min-h-0 overflow-y-auto p-4 md:p-6">
            {errorBox}
            {busy ? (
              <BusyCard name={busyName} />
            ) : current ? (
              <DocumentView
                key={current.id}
                doc={current}
                onSaved={(saved) => {
                  setCurrent(saved);
                  refresh();
                }}
              />
            ) : (
              <div className="rounded-xl border border-dashed border-rule p-10 text-center text-sm text-muted">
                Pick a document from the list, or upload a new one to get started.
              </div>
            )}
          </main>
        </div>
      )}
    </div>
  );
}