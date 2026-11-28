"use client";

import { useCallback, useEffect, useState } from "react";
import DocumentView from "@/components/DocumentView";
import Header from "@/components/Header";
import HistoryList from "@/components/HistoryList";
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
      <p className="mt-1 text-sm text-muted">Finding text, headings and tables. This usually takes a few seconds.</p>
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

  async function handleFile(file: File) {
    setError(null);
    if (file.size > MAX_MB * 1024 * 1024) {
      setError(`That file is too large (max ${MAX_MB} MB).`);
      return;
    }
    setBusyName(file.name);
    try {
      const parsed = await parseDocument(file);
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

  // First visit: a proper landing screen instead of an empty app.
  const landing = historyLoaded && history.length === 0 && !current && !busy;

  return (
    <div className="flex min-h-screen flex-col">
      <Header />

      {landing ? (
        <main className="mx-auto w-full max-w-3xl flex-1 px-5 py-14">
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
        <div className="mx-auto flex w-full max-w-7xl flex-1 flex-col gap-6 px-5 py-6 md:flex-row">
          <aside className="w-full shrink-0 space-y-5 md:w-64">
            <UploadZone onFile={handleFile} busy={busy} />
            <section>
              <h2 className="mb-2 px-1 text-xs font-medium uppercase tracking-wide text-muted">Recent documents</h2>
              <HistoryList items={history} activeId={current?.id ?? null} onSelect={select} onDelete={remove} />
            </section>
          </aside>

          <main className="min-w-0 flex-1">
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
