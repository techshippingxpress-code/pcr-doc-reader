"use client";

import { useCallback, useState } from "react";
import { XIcon, CopyIcon, CheckIcon, GlobeIcon } from "./icons";
import { extractText, cleanText, summarizeText, type ExtractResult, type TextProcessResult } from "@/lib/api";

const LANG = {
  extract: "Extract Text from Image",
  clean: "Clean up OCR Text",
  summarize: "Summarize Text",
};

type ApiTab = "extract" | "clean" | "summarize";

type EndpointDocProps = Readonly<{
  method: string;
  path: string;
  contentType: string;
  description: string;
  requestBody: React.ReactNode;
  successResponse: React.ReactNode;
}>;

function EndpointDoc({ method, path, contentType, description, requestBody, successResponse }: EndpointDocProps) {
  return (
    <section className="rounded-xl border border-rule bg-surface p-4 space-y-3">
      <div className="flex items-start gap-2">
        <span className="shrink-0 rounded-md bg-accent px-2 py-0.5 text-[10px] font-bold text-accentink">
          {method}
        </span>
        <span className="shrink-0 font-mono text-xs text-muted">{path}</span>
        <span className="ml-auto shrink-0 font-mono text-[10px] text-muted">{contentType}</span>
      </div>
      <p className="text-sm text-muted">{description}</p>
      <div className="space-y-2">
        <h4 className="text-xs font-medium uppercase tracking-wide text-muted">Request</h4>
        <div className="rounded-lg border border-rule bg-paper p-3">{requestBody}</div>
      </div>
      <div className="space-y-2">
        <h4 className="text-xs font-medium uppercase tracking-wide text-muted">Responses</h4>
        <div className="rounded-lg border border-rule bg-paper p-3">{successResponse}</div>
      </div>
    </section>
  );
}

export default function SettingsPanel({ open, onClose }: { open: boolean; onClose: () => void }) {
  const [activeTab, setActiveTab] = useState<ApiTab>("extract");
  const [file, setFile] = useState<File | null>(null);
  const [inputText, setInputText] = useState("");
  const [result, setResult] = useState<ExtractResult | TextProcessResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);

  const handleExtract = useCallback(async () => {
    if (!file) { setError("Choose a file first"); return; }
    setError(null); setBusy(true); setResult(null);
    try {
      const res = await extractText(file);
      setResult(res);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Extraction failed");
    } finally { setBusy(false); }
  }, [file]);

  const handleProcess = useCallback(async (action: "clean" | "summarize") => {
    const text = inputText.trim();
    if (!text) { setError("Enter some text first"); return; }
    setError(null); setBusy(true); setResult(null);
    try {
      const res = action === "clean" ? await cleanText({ text }) : await summarizeText({ text });
      setResult(res);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Processing failed");
    } finally { setBusy(false); }
  }, [inputText]);

  const handleCopy = useCallback(async () => {
    if (!result) return;
    const text = "text" in result ? result.text : JSON.stringify(result, null, 2);
    await navigator.clipboard.writeText(text);
    setCopied(true);
    setTimeout(() => setCopied(false), 1500);
  }, [result]);

  if (!open) return null;

  return (
    <div className="fixed inset-0 z-50" role="dialog" aria-modal="true" aria-labelledby="settings-title">
      <div className="absolute inset-0 bg-black/40" onClick={onClose} />
      <div className="absolute right-0 top-0 h-full w-full max-w-2xl bg-surface border-l border-rule shadow-xl flex flex-col">
        <div className="flex items-center justify-between border-b border-rule px-4 py-3">
          <h2 id="settings-title" className="text-lg font-semibold">Settings</h2>
          <button onClick={onClose} className="p-1 rounded hover:bg-muted transition" aria-label="Close">
            <XIcon className="h-5 w-5" />
          </button>
        </div>

        <nav className="flex border-b border-rule px-2 py-1" role="tablist">
          {(["extract", "clean", "summarize"] as ApiTab[]).map((tab) => (
            <button
              key={tab}
              role="tab"
              aria-selected={activeTab === tab}
              onClick={() => { setActiveTab(tab); setResult(null); setError(null); }}
              className={`flex-1 py-2 px-3 text-sm font-medium rounded-md transition ${
                activeTab === tab ? "bg-accent text-accent-foreground" : "text-muted hover:text-foreground hover:bg-muted"
              }`}
            >
              {LANG[tab]}
            </button>
          ))}
        </nav>

        <div className="flex-1 overflow-y-auto p-4 space-y-4">
          {/* Extract tab */}
          {activeTab === "extract" && (
            <section className="space-y-4">
              <p className="text-sm text-muted">
                Upload an image or PDF to extract text and structured blocks.
                No document is saved — this is a stateless API call.
              </p>
              <div className="rounded-lg border border-rule bg-surface p-4 space-y-3">
                <input
                  type="file"
                  accept="image/*,.pdf"
                  onChange={(e) => { setFile(e.target.files?.[0] ?? null); setError(null); }}
                  disabled={busy}
                  className="text-sm"
                  aria-label="Choose file to extract"
                />
                <button
                  onClick={handleExtract}
                  disabled={busy || !file}
                  className="w-full py-2 px-4 rounded-md bg-accent text-accent-foreground font-medium disabled:opacity-50"
                >
                  {busy ? "Extracting…" : "Extract Text"}
                </button>
                {file && <p className="text-xs text-muted">Selected: {file.name} ({Math.round(file.size / 1024)} KB)</p>}
              </div>
            </section>
          )}

          {/* Clean tab */}
          {activeTab === "clean" && (
            <section className="space-y-4">
              <p className="text-sm text-muted">
                Clean up raw OCR output: fix common misreads, normalise spacing,
                preserve numbers and capitalised words.
              </p>
              <div className="space-y-3">
                <textarea
                  value={inputText}
                  onChange={(e) => { setInputText(e.target.value); setError(null); }}
                  placeholder="Paste raw OCR text here…"
                  rows={8}
                  className="w-full rounded-lg border border-rule bg-surface p-3 text-sm resize-y"
                  aria-label="Text to clean"
                />
                <button
                  onClick={() => handleProcess("clean")}
                  disabled={busy || !inputText.trim()}
                  className="w-full py-2 px-4 rounded-md bg-accent text-accent-foreground font-medium disabled:opacity-50"
                >
                  {busy ? "Cleaning…" : "Clean Up Text"}
                </button>
              </div>
            </section>
          )}

          {/* Summarize tab */}
          {activeTab === "summarize" && (
            <section className="space-y-4">
              <p className="text-sm text-muted">
                Generate a concise summary of any text using the local LLM.
              </p>
              <div className="space-y-3">
                <textarea
                  value={inputText}
                  onChange={(e) => { setInputText(e.target.value); setError(null); }}
                  placeholder="Paste text to summarize…"
                  rows={8}
                  className="w-full rounded-lg border border-rule bg-surface p-3 text-sm resize-y"
                  aria-label="Text to summarize"
                />
                <button
                  onClick={() => handleProcess("summarize")}
                  disabled={busy || !inputText.trim()}
                  className="w-full py-2 px-4 rounded-md bg-accent text-accent-foreground font-medium disabled:opacity-50"
                >
                  {busy ? "Summarising…" : "Summarize"}
                </button>
              </div>
            </section>
          )}

          {/* Result panel */}
          {result && (
            <section className="border-t border-rule pt-4 space-y-3">
              <div className="flex items-center justify-between">
                <h3 className="font-medium">Result</h3>
                <button
                  onClick={handleCopy}
                  className="flex items-center gap-1 px-3 py-1 rounded border border-rule text-sm hover:bg-muted transition"
                  aria-label={copied ? "Copied" : "Copy result"}
                >
                  {copied ? <CheckIcon className="h-4 w-4 text-ok" /> : <CopyIcon className="h-4 w-4" />}
                  <span className="hidden sm:inline">{copied ? "Copied" : "Copy"}</span>
                </button>
              </div>
              {activeTab === "extract" && "blocks" in result && (
                <details className="rounded-lg border border-rule bg-surface">
                  <summary className="p-3 text-sm font-medium cursor-pointer">Structured blocks ({result.blocks.length})</summary>
                  <pre className="p-3 text-xs overflow-auto max-h-64">{JSON.stringify(result.blocks, null, 2)}</pre>
                </details>
              )}
              <div className="rounded-lg border border-rule bg-surface p-3 max-h-64 overflow-auto">
                <pre className="text-sm whitespace-pre-wrap font-mono">{("text" in result ? result.text : JSON.stringify(result, null, 2))}</pre>
              </div>
              <p className="text-xs text-muted">
                {(() => {
                  if ("engine" in result) {
                    return `Engine: ${result.engine} · Truncated: N/A`;
                  }
                  return `Model: ${result.model} · Truncated: ${result.truncated ? "yes" : "no"}`;
                })()}
              </p>
            </section>
          )}

          {error && (
            <p role="alert" className="rounded-lg border border-flag/30 bg-flagbg px-3 py-2 text-sm text-flag">
              {error}
            </p>
          )}

          {/* API documentation */}
          <section className="api-docs border-t border-rule pt-6 space-y-6">
            <div className="flex items-center gap-2">
              <GlobeIcon className="h-5 w-5" />
              <h3 className="font-semibold">API Integration</h3>
            </div>
            <p className="text-sm text-muted">
              Call these endpoints from your own scripts or services to extract text from images/PDFs,
              clean up OCR output, or summarize text. The API is local and stateless — no document is
              created, and nothing is stored.
            </p>

            <div className="rounded-xl border border-rule bg-surface p-4">
              <h4 className="mb-3 text-xs font-medium uppercase tracking-wide text-muted">Authentication</h4>
              <p className="text-sm text-muted">
                This is a local API — no bearer token or API key is required. If you run the backend behind a
                gateway, forward the <code className="bg-muted text-white px-1 rounded">Authorization</code> header as your
                gateway expects; the OCR service itself does not validate tokens.
              </p>
              <p className="mt-2 text-sm text-muted">
                Base URL:{" "}
                <code className="bg-muted text-white px-1 rounded break-all">{process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000"}</code>
              </p>
            </div>

            <EndpointDoc
              method="POST"
              path="/api/extract"
              contentType="multipart/form-data"
              description="Upload an image or PDF and get back the extracted text plus structured blocks (tables, headings, paragraphs) in reading order. Rotated images are auto-corrected upright before reading."
              requestBody={
                <>
                  <p className="text-xs text-muted">Form fields:</p>
                  <table className="w-full text-xs border-collapse mb-3">
                    <thead>
                      <tr className="border-b border-rule text-left">
                        <th className="pb-1 font-medium text-muted w-1/3">Field</th>
                        <th className="pb-1 font-medium text-muted">Type</th>
                        <th className="pb-1 font-medium text-muted">Description</th>
                      </tr>
                    </thead>
                    <tbody>
                      <tr className="border-b border-rule">
                        <td className="py-1 font-mono">file</td>
                        <td className="py-1">File (image/PDF)</td>
                        <td className="py-1 text-muted">The document to read. PNG, JPG, PDF, etc.</td>
                      </tr>
                      <tr className="border-b border-rule">
                        <td className="py-1 font-mono">engine</td>
                        <td className="py-1">string (optional)</td>
                        <td className="py-1 text-muted">OCR engine: <code className="bg-muted text-white px-0.5 rounded">auto</code> (default), <code className="bg-muted text-white px-0.5 rounded">rapidocr</code>, <code className="bg-muted text-white px-0.5 rounded">tesseract</code>, <code className="bg-muted text-white px-0.5 rounded">vision</code>, <code className="bg-muted text-white px-0.5 rounded">somark</code>.</td>
                      </tr>
                      <tr>
                        <td className="py-1 font-mono">structure</td>
                        <td className="py-1">string (optional)</td>
                        <td className="py-1 text-muted">Layout mode: <code className="bg-muted text-white px-0.5 rounded">auto</code> (default) or <code className="bg-muted text-white px-0.5 rounded">deep</code> (slower, vision-guided).</td>
                      </tr>
                    </tbody>
                  </table>
                  <p className="mt-2 text-xs text-muted">Example: <code className="bg-muted text-white px-1 rounded">curl -F file=@invoice.png http://localhost:8000/api/extract</code></p>
                </>
              }
              successResponse={
                <>
                  <p className="text-xs text-muted font-medium">200 OK</p>
                  <pre className="overflow-x-auto rounded bg-muted p-2 text-xs font-mono text-ink mb-3">{`{
  "text": "ACME TRADERS\n12 MG Road Pune 411001\nItem Qty Rate Amount\nPipe 2 195 390",
  "blocks": [
    { "page": 1, "type": "header", "text": "ACME TRADERS", "rows": null, "box": [0.04, 0.04, 0.55, 0.07] },
    { "page": 1, "type": "table", "text": "", "rows": [["Item","Qty","Rate","Amount"],["Pipe","2","195","390"]], "box": [...] }
  ],
  "engine": "rapidocr",
  "page_count": 1,
  "warnings": []
}`}</pre>
                  <p className="text-xs text-muted font-medium">400 — Empty file.</p>
                  <p className="text-xs text-muted font-medium">413 — File too large (max 10 MB).</p>
                  <p className="text-xs text-muted font-medium">415 — Unsupported file type.</p>
                  <p className="text-xs text-muted font-medium">422 — Unknown engine or structure value.</p>
                  <p className="text-xs text-muted font-medium">502 — OCR engine crashed.</p>
                  <p className="text-xs text-muted font-medium">503 — No OCR engine available (install RapidOCR / Tesseract or start Ollama).</p>
                </>
              }
            />

            <EndpointDoc
              method="POST"
              path="/api/clean"
              contentType="application/json"
              description="Clean up raw OCR text: fixes common misreads (using learned dictionary), normalizes spacing, and preserves numbers and capitalized words. Falls back to deterministic cleanup if the LLM is unreachable."
              requestBody={
                <>
                  <table className="w-full text-xs border-collapse mb-3">
                    <thead>
                      <tr className="border-b border-rule text-left">
                        <th className="pb-1 font-medium text-muted w-1/3">Field</th>
                        <th className="pb-1 font-medium text-muted">Type</th>
                        <th className="pb-1 font-medium text-muted">Description</th>
                      </tr>
                    </thead>
                    <tbody>
                      <tr className="border-b border-rule">
                        <td className="py-1 font-mono">text</td>
                        <td className="py-1">string (required)</td>
                        <td className="py-1 text-muted">Raw OCR text to clean (max 200,000 chars).</td>
                      </tr>
                      <tr>
                        <td className="py-1 font-mono">model</td>
                        <td className="py-1">string (optional)</td>
                        <td className="py-1 text-muted">Ollama model name (default: <code className="bg-muted text-white px-0.5 rounded">qwen3:1.7b</code>).</td>
                      </tr>
                    </tbody>
                  </table>
                  <p className="mt-2 text-xs text-muted">Example body: <code className="bg-muted text-white px-1 rounded">{`{"text": "Please recieve payment of 390", "model": "qwen3:1.7b"}`}</code></p>
                </>
              }
              successResponse={
                <>
                  <p className="text-xs text-muted font-medium">200 OK</p>
                  <pre className="overflow-x-auto rounded bg-muted p-2 text-xs font-mono text-ink mb-3">{`{
  "text": "Please receive payment of 390",
  "model": "qwen3:1.7b",
  "truncated": false,
  "guardrail": "llm"
}`}</pre>
                  <p className="text-xs text-muted"><code className="bg-muted text-white px-0.5 rounded">guardrail</code> is <code className="bg-muted text-white px-0.5 rounded">&quot;llm&quot;</code> when the model output passed fidelity checks, otherwise <code className="bg-muted text-white px-0.5 rounded">&quot;deterministic-fallback&quot;</code>.</p>
                  <p className="text-xs text-muted font-medium">400 — Input text is empty.</p>
                  <p className="text-xs text-muted font-medium">503 — Ollama unreachable (cleanup still attempted deterministically where possible).</p>
                </>
              }
            />

            <EndpointDoc
              method="POST"
              path="/api/summarize"
              contentType="application/json"
              description="Generate a concise summary of any text using the local LLM."
              requestBody={
                <>
                  <table className="w-full text-xs border-collapse mb-3">
                    <thead>
                      <tr className="border-b border-rule text-left">
                        <th className="pb-1 font-medium text-muted w-1/3">Field</th>
                        <th className="pb-1 font-medium text-muted">Type</th>
                        <th className="pb-1 font-medium text-muted">Description</th>
                      </tr>
                    </thead>
                    <tbody>
                      <tr className="border-b border-rule">
                        <td className="py-1 font-mono">text</td>
                        <td className="py-1">string (required)</td>
                        <td className="py-1 text-muted">Text to summarize (max 200,000 chars).</td>
                      </tr>
                      <tr>
                        <td className="py-1 font-mono">model</td>
                        <td className="py-1">string (optional)</td>
                        <td className="py-1 text-muted">Ollama model name (default: <code className="bg-muted text-white px-0.5 rounded">qwen3:1.7b</code>).</td>
                      </tr>
                    </tbody>
                  </table>
                  <p className="mt-2 text-xs text-muted">Example body: <code className="bg-muted text-white px-1 rounded">{`{"text": "Long invoice text here...", "model": "qwen3:1.7b"}`}</code></p>
                </>
              }
              successResponse={
                <>
                  <p className="text-xs text-muted font-medium">200 OK</p>
                  <pre className="overflow-x-auto rounded bg-muted p-2 text-xs font-mono text-ink mb-3">{`{
  "text": "ACME TRADERS issued an invoice for pipe, labour, valve and filter items totalling 1190 rupees.",
  "model": "qwen3:1.7b",
  "truncated": false,
  "guardrail": "llm"
}`}</pre>
                  <p className="text-xs text-muted font-medium">400 — Input text is empty.</p>
                  <p className="text-xs text-muted font-medium">503 — Ollama unreachable.</p>
                </>
              }
            />
          </section>
        </div>
      </div>
    </div>
  );
}