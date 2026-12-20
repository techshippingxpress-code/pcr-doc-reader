export const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

export type Block = {
  page: number;
  type: string; // title, text, header, footer, table, ...
  text: string;
  rows: string[][] | null; // set for tables
  /** Position on the page as fractions (0-1) of its width/height: [x1, y1, x2, y2]. */
  box?: [number, number, number, number] | null;
};

/** Extra check/warning the server attached to a document. */
export type Insight = {
  kind: string; // "arithmetic_check" | "warning" | future kinds
  block_index: number;
  bad_rows: number[];
  items_sum: number;
  printed_total: number | null;
  warnings: string[];
};

export type DocumentData = {
  id: number;
  original_filename: string;
  content_type: string;
  has_file: boolean;
  page_count: number;
  ocr_engine?: string;
  blocks: Block[];
  insights: Insight[];
  needs_review: boolean;
  created_at: string;
};

export type DocumentSummary = {
  id: number;
  original_filename: string;
  page_count: number;
  snippet: string;
  needs_review: boolean;
  created_at: string;
};

export type ExportFormat = "md" | "txt" | "csv" | "json";

export type ExtractResult = {
  text: string;
  blocks: Block[];
  engine: string;
  page_count: number;
  warnings: string[];
};

export type TextProcessResult = {
  text: string;
  model: string;
  truncated: boolean;
  guardrail: string;
};

export type TextProcessInput = {
  text: string;
  model?: string;
};

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`${API_URL}${path}`, init);
  } catch {
    throw new Error(`Cannot reach the API at ${API_URL}. Is the backend running?`);
  }
  if (!res.ok) {
    let detail = `Request failed (${res.status})`;
    try {
      const body = await res.json();
      if (typeof body.detail === "string") detail = body.detail;
    } catch {}
    throw new Error(detail);
  }
  return res.status === 204 ? (undefined as T) : res.json();
}

export function parseDocument(file: File, opts?: { engine?: string; structure?: "auto" | "deep" }) {
  const form = new FormData();
  form.append("file", file);
  if (opts?.engine) form.append("engine", opts.engine);
  if (opts?.structure) form.append("structure", opts.structure);
  return request<DocumentData>("/api/documents/parse", { method: "POST", body: form });
}

export const listDocuments = () => request<DocumentSummary[]>("/api/documents");
export const getDocument = (id: number) => request<DocumentData>(`/api/documents/${id}`);
export const deleteDocument = (id: number) =>
  request<void>(`/api/documents/${id}`, { method: "DELETE" });

export const updateDocument = (id: number, blocks: Block[]) =>
  request<DocumentData>(`/api/documents/${id}`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ blocks }),
  });

export const fileUrl = (id: number) => `${API_URL}/api/documents/${id}/file`;

export const exportUrl = (id: number, format: ExportFormat) =>
  `${API_URL}/api/documents/${id}/export?format=${format}`;

/** Mirror of the server's Markdown export, so the preview updates while editing. */
export function blocksToMarkdown(blocks: Block[]): string {
  const cell = (s: string) => s.replaceAll("|", "\\|").replaceAll("\n", " ");
  const parts: string[] = [];
  let lastPage: number | null = null;
  for (const b of blocks) {
    if (lastPage !== null && b.page !== lastPage) parts.push("---");
    lastPage = b.page;
    if (b.type === "table" && b.rows?.length) {
      const [head, ...body] = b.rows;
      parts.push(
        [
          `| ${head.map(cell).join(" | ")} |`,
          `|${head.map(() => " --- ").join("|")}|`,
          ...body.map((r) => `| ${r.map(cell).join(" | ")} |`),
        ].join("\n"),
      );
    } else if (b.type === "title") {
      parts.push(`## ${b.text}`);
    } else {
      parts.push(b.text);
    }
  }
  return parts.join("\n\n") + "\n";
}

export type OllamaModel = { name: string; vision: boolean; size: number | null };

export type Health = {
  status: string;
  ocr_configured: boolean;
  ocr_ready: boolean;
  ocr_engine: string;
  rapidocr_installed: boolean;
  tesseract_path: string | null;
  somark_configured: boolean;
  ollama: {
    reachable: boolean;
    models: OllamaModel[];
    text_model: string | null;
    vision_model: string | null;
  };
};

export const getHealth = () => request<Health>("/api/health");

export type LlmAction = "clean" | "summarize" | "ask";

export type LlmResult = {
  action: string;
  model: string;
  text: string;
  truncated: boolean;
  guardrail?: string; // "llm" | "deterministic-fallback" (clean only)
};

export const getLlmModels = () =>
  request<{ models: OllamaModel[]; text_default: string; vision_default: string }>("/api/llm/models");

export function documentLlm(id: number, action: LlmAction, question?: string, model?: string) {
  return request<LlmResult>(`/api/documents/${id}/llm`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ action, question: question?.trim() || undefined, model: model || undefined }),
  });
}

/** Stateless extraction: upload a file, get text + blocks without creating a document. */
export function extractText(file: File, opts?: { engine?: string; structure?: "auto" | "deep" }) {
  const form = new FormData();
  form.append("file", file);
  if (opts?.engine) form.append("engine", opts.engine);
  if (opts?.structure) form.append("structure", opts.structure);
  return request<ExtractResult>("/api/extract", { method: "POST", body: form });
}

/** Stateless clean-up of arbitrary OCR text. */
export function cleanText(input: TextProcessInput) {
  return request<TextProcessResult>("/api/clean", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(input),
  });
}

/** Stateless summarisation of arbitrary text. */
export function summarizeText(input: TextProcessInput) {
  return request<TextProcessResult>(" /summarize", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(input),
  });
}