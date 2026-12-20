"use client";

import { useEffect, useState } from "react";
import {
  documentLlm,
  getLlmModels,
  type LlmAction,
  type LlmResult,
  type OllamaModel,
} from "@/lib/api";

type Props = Readonly<{
  docId: number;
  hasText: boolean;
}>;

const ACTION_LABEL: Record<LlmAction, string> = {
  clean: "Clean up OCR text",
  summarize: "Summarize",
  ask: "Ask",
};

/** Local-LLM panel: clean / summarize / ask about the extracted text via Ollama.
 *  Never modifies the saved document; failures (e.g. Ollama stopped) are shown
 *  inline and leave the OCR result untouched. */
export default function LlmPanel({ docId, hasText }: Props) {
  const [models, setModels] = useState<OllamaModel[] | null>(null);
  const [modelsError, setModelsError] = useState<string | null>(null);
  const [model, setModel] = useState<string>("");
  const [question, setQuestion] = useState("");
  const [busy, setBusy] = useState<LlmAction | null>(null);
  const [result, setResult] = useState<LlmResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    let cancelled = false;
    getLlmModels()
      .then((data) => {
        if (cancelled) return;
        setModels(data.models);
        const preferred =
          data.models.find((m) => m.name === data.text_default)?.name ??
          data.models[0]?.name ??
          "";
        setModel(preferred);
      })
      .catch((e) => {
        if (!cancelled) setModelsError(e instanceof Error ? e.message : "Could not list Ollama models");
      });
    return () => {
      cancelled = true;
    };
  }, []);

  async function run(action: LlmAction) {
    setError(null);
    setCopied(false);
    if (action === "ask" && !question.trim()) {
      setError("Type a question first.");
      return;
    }
    setBusy(action);
    try {
      const out = await documentLlm(docId, action, question, model || undefined);
      setResult(out);
    } catch (e) {
      setResult(null);
      setError(e instanceof Error ? e.message : "The local LLM request failed");
    } finally {
      setBusy(null);
    }
  }

  async function copyResult() {
    if (!result) return;
    try {
      await navigator.clipboard.writeText(result.text);
      setCopied(true);
    } catch {
      setError("Could not copy to the clipboard (browser blocked it). Select the text and copy manually.");
    }
  }

  const ollamaDown = models !== null && models.length === 0 && !modelsError;

  return (
    <section className="rounded-xl border border-rule bg-surface p-4 shadow-card" aria-label="Local LLM tools">
      <div className="flex flex-wrap items-center gap-3">
        <h3 className="text-sm font-semibold">Local LLM</h3>
        <span className="text-xs text-muted">runs on this computer via Ollama — your text never leaves it</span>
        <label className="ml-auto flex items-center gap-2 text-xs text-muted">
          Model
          <select
            value={model}
            onChange={(e) => setModel(e.target.value)}
            disabled={busy !== null || models === null}
            className="max-w-44 rounded-md border border-rule bg-paper px-2 py-1.5 text-xs text-ink outline-none focus:ring-1 focus:ring-accent"
            aria-label="Ollama model"
          >
            {models === null && <option value="">…</option>}
            {(models ?? []).map((m) => (
              <option key={m.name} value={m.name}>
                {m.name}{m.vision ? " (vision)" : ""}
              </option>
            ))}
          </select>
        </label>
      </div>

      {!hasText && (
        <p className="mt-3 text-sm text-muted">
          No extracted text yet — the LLM has nothing to work on. Upload a clearer file first.
        </p>
      )}
      {modelsError && (
        <p role="alert" className="mt-3 rounded-lg border border-flag/30 bg-flagbg px-3 py-2 text-xs text-flag">
          Ollama models could not be listed: {modelsError} OCR above is unaffected.
        </p>
      )}
      {ollamaDown && !modelsError && (
        <p role="alert" className="mt-3 rounded-lg border border-flag/30 bg-flagbg px-3 py-2 text-xs text-flag">
          Ollama is reachable but no models are installed. Install one with{" "}
          <code className="font-mono">ollama pull qwen3:1.7b</code> — OCR above is unaffected.
        </p>
      )}

      <div className="mt-3 flex flex-wrap items-center gap-2">
        {(["summarize", "clean"] as LlmAction[]).map((action) => (
          <button
            key={action}
            onClick={() => run(action)}
            disabled={!hasText || busy !== null}
            className="rounded-md border border-rule bg-paper px-3 py-2 text-sm font-medium hover:border-accent disabled:opacity-40"
          >
            {busy === action ? "Working…" : ACTION_LABEL[action]}
          </button>
        ))}
        <input
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && busy === null) void run("ask");
          }}
          placeholder="Ask about this document…"
          aria-label="Question about this document"
          className="min-w-52 flex-1 rounded-md border border-rule bg-paper px-3 py-2 text-sm outline-none focus:ring-1 focus:ring-accent"
        />
        <button
          onClick={() => run("ask")}
          disabled={!hasText || busy !== null}
          className="rounded-md bg-accent px-3 py-2 text-sm font-medium text-accentink shadow-card hover:opacity-90 disabled:opacity-40"
        >
          {busy === "ask" ? "Thinking…" : "Ask"}
        </button>
      </div>

      {error && (
        <p role="alert" className="mt-3 rounded-lg border border-flag/30 bg-flagbg px-3 py-2 text-sm text-flag">
          {error}
        </p>
      )}

      {result && (
        <div className="mt-3 rounded-lg border border-rule bg-paper p-3">
          <div className="flex flex-wrap items-center gap-2 text-xs text-muted">
            <span className="font-medium capitalize text-ink">{result.action}</span>
            <span>· {result.model}</span>
            {result.truncated && <span>· input was long, only the first part was sent</span>}
            <button
              onClick={copyResult}
              className="ml-auto rounded-md border border-rule bg-surface px-2 py-1 text-xs font-medium text-ink hover:border-accent"
            >
              {copied ? "Copied" : "Copy"}
            </button>
          </div>
          <pre className="mt-2 max-h-96 overflow-auto whitespace-pre-wrap font-sans text-sm leading-relaxed">
            {result.text}
          </pre>
          {result.guardrail === "deterministic-fallback" && (
            <p className="mt-2 rounded-md border border-flag/30 bg-flagbg px-3 py-2 text-xs text-flag">
              The AI rewrite was rejected because it changed numbers or names. Showing safe
              deterministic cleanup instead (line joining + your learned corrections) — nothing was reworded.
            </p>
          )}
          <p className="mt-2 text-xs text-muted">
            Generated locally — check numbers and names against the original before relying on it.
            This does not change the saved document above.
          </p>
        </div>
      )}
    </section>
  );
}
