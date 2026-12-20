# Running OCR Document Reader locally (no cloud key, nothing leaves this PC)

This project started from [pawan941394/ocr-document-reader](https://github.com/pawan941394/ocr-document-reader)
and was rebuilt to run **fully locally**: OCR with RapidOCR / Tesseract / an
Ollama vision model, plus optional local-LLM tools (clean up, summarize, ask)
powered by the Ollama models already installed on this machine. The original
SoMark cloud engine is still available if you set `OCR_ENGINE=somark` and a key.

## Quick start (Windows, one command)

```powershell
.\run.ps1        # creates venv, installs deps, migrates, checks Ollama,
                 # starts API (:8000) + frontend (:3000), opens the browser
.\stop.ps1       # stops both servers (Ollama keeps running)
```

Then open <http://localhost:3000> and drop in a scan, photo or PDF.
API docs: <http://localhost:8000/api/docs>.

### Manual start (equivalent)

Backend (terminal 1):

```powershell
cd backend
py -3.14 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
copy .env.example .env
.\.venv\Scripts\python.exe manage.py migrate
.\.venv\Scripts\python.exe -m uvicorn config.asgi:application --host 127.0.0.1 --port 8000
```

Frontend (terminal 2):

```powershell
cd frontend
copy .env.local.example .env.local
npm install
npm run dev
```

> **Windows gotcha:** the bare `python` command may be the Microsoft Store
> stub ("Python was not found; run without arguments to install…"). Always use
> the `py` launcher or `backend\.venv\Scripts\python.exe`. `run.ps1` does this
> for you. Verified here with Python **3.14.3** (`py -3.14`), Node 25.

## What runs where

```mermaid
flowchart LR
    U[Browser :3000] -->|REST| API[FastAPI :8000]
    API --> DB[(SQLite)]
    API --> PNG[Media: original uploads]
    API --> OCR{OCR engine}
    OCR -->|digital PDF| PDF[PyMuPDF embedded text]
    OCR -->|default| R[RapidOCR - ONNX, offline]
    OCR -->|if installed| T[Tesseract binary]
    OCR -->|fallback / forced| V[Ollama vision: gemma4:12b]
    API -->|clean / summarize / ask| L[Ollama text: qwen3:1.7b]
    L -.-> O[(Ollama :11434)]
    V -.-> O
```

### OCR engine chain (`OCR_ENGINE`, default `auto`)

| Order | Engine | When | Boxes? | Speed |
|---|---|---|---|---|
| 1 | PDF embedded text (PyMuPDF) | PDF pages that already contain text | yes, from the PDF | instant |
| 2 | RapidOCR (`rapidocr` pip pkg; models bundled in the wheel, works offline after install) | images & scanned PDF pages | yes, per line → grouped into blocks | ~1 s/page |
| 3 | Tesseract (optional binary) | only if RapidOCR unavailable/empty and tesseract is installed | yes | ~1–3 s/page |
| 4 | Ollama vision (`gemma4:12b` default) | only if no local engine could run, or `OCR_ENGINE=vision` / `engine=vision` on upload | no (honest `null`) | minutes/page on CPU |
| — | SoMark cloud (upstream) | only with `OCR_ENGINE=somark` + `SOMARK_API_KEY` | yes | network |

Per-upload override: `POST /api/documents/parse` accepts a form field
`engine=auto|rapidocr|tesseract|vision|somark`.

Table detection: RapidOCR/Tesseract return line text (kept in reading order,
grouped into paragraphs). For real editable tables use the vision engine
(its Markdown tables become table blocks) or the LLM "Clean up" action.

### Local LLM features (Ollama)

In the document view: **Summarize**, **Clean up OCR text**, and **Ask** a
question about the document. Model picker lists whatever Ollama has installed.
Results are side outputs (copyable, never written over your saved document).
If Ollama is stopped, OCR keeps working and these return a clear 503.

## Layout, typing, tables and learning from corrections

OCR text is no longer dumped in raw top-to-bottom order. `lines_to_blocks`
(and digital-PDF extraction) run through `backend/parsing/services/layout.py`:

- **Reading order:** persistent vertical-whitespace (XY-cut) column detection —
  left column fully before right column; full-width letterheads/footers peeled
  first/last. No confident gutter → plain top-to-bottom order (unchanged fallback).
- **Block typing:** `title`, `header`, `footer`, `address`, `subject`, `date`,
  `signature`, `table`, else `text` — from geometry + patterns (pin codes, margin
  zones, signature position…). Uncertain blocks stay `text`.
- **Tables:** consistent multi-column token/segment rows with numeric density
  become real editable tables (feeding the invoice arithmetic check). Prose
  never qualifies.
- **Deep layout (`structure=deep` on upload, or the UI checkbox):** after the
  standard pass, `gemma4:12b` restructures each page (types/tables/order) and
  boxes are borrowed back from the deterministic blocks by text match where
  possible. Slow (minutes/page on CPU) — opt-in for messy pages.

**Learning from your corrections:** every editor save that changes something is
stored (`CorrectionEvent`, the labeled dataset for possible future fine-tuning)
and mined for word fixes (`DictionaryEntry`, `GET/DELETE /api/corrections/dictionary`).
A fix seen in ≥2 edit sessions is applied to future OCR automatically
(whole-word only; tokens with digits are never learned/applied). Recent
corrections are also passed as few-shot examples to the LLM clean pass.

**Guardrailed LLM clean:** after rewriting, numbers must survive exactly
(multiset) and no new capitalised names may appear (learned-dictionary words
excepted). On violation the rewrite is rejected and safe deterministic cleanup
(de-hyphenate, whitespace, dictionary) is returned instead — the UI says which
path produced the text. The LLM never modifies the saved document.

This is deliberately *not* neural fine-tuning yet: RapidOCR/layout-model
training would need a GPU and thousands of labeled pages, and fixes characters
rather than reading order. If golden-set metrics (synthetic pages + your real
corrections, scored in `parsing/tests.py` `GoldenLayoutTests`) ever show
recognition-bound errors, the captured dataset is the starting point.

## Models on this machine (verified 2026-12-13)

`ollama list` / `GET /api/tags`:

| Model | Size | Capabilities | Used for |
|---|---|---|---|
| `qwen3:1.7b` | 1.4 GB | completion, thinking | **default text LLM** (`OLLAMA_TEXT_MODEL`) — fastest; called with `think:false` |
| `qwen2.5:3b` | 1.9 GB | completion | alternative text model |
| `qwen3.5:4b` | 3.3 GB | completion, **vision**, thinking | vision candidate — ⚠️ its vision runner crashed (HTTP 500) repeatedly in live tests here, so it is *not* the default; the code falls through to the next vision model on such failures |
| `gemma4:12b` | 8.0 GB | completion, **vision**, audio, thinking | **default vision OCR** (`OLLAMA_VISION_MODEL`) — verified working (~195 s for a cold first page incl. model load; faster once warm) |
| `qwen3.8:27b` | 17 GB | completion, vision, thinking | last-resort vision candidate — very slow on this CPU (timed out >240 s for a tiny image) |

Any other Ollama model works too: set `OLLAMA_TEXT_MODEL` / `OLLAMA_VISION_MODEL`
in `backend\.env`, or pick a model in the LLM panel. If a requested model is
not installed you get an actionable error (`ollama pull <model>`), never a
silent substitution. Pull more with e.g. `ollama pull qwen3:1.7b`.

## Configuration (`backend\.env`)

| Variable | Default | Meaning |
|---|---|---|
| `OCR_ENGINE` | `auto` | `auto` \| `rapidocr` \| `tesseract` \| `vision` \| `somark` |
| `OLLAMA_BASE_URL` | `http://127.0.0.1:11434` | Ollama server |
| `OLLAMA_TEXT_MODEL` | `qwen3:1.7b` | default LLM for clean/summarize/ask |
| `OLLAMA_VISION_MODEL` | `gemma4:12b` | default vision OCR model |
| `OLLAMA_TIMEOUT` / `VISION_TIMEOUT` | `120` / `600` (s) | LLM / vision call timeouts |
| `MAX_PDF_PAGES` | `20` | pages read per PDF (rest reported as a warning) |
| `MAX_UPLOAD_MB` | `10` | upload size cap |
| `OCR_MAX_PIXELS` / `OCR_MAX_SIDE` | `40000000` / `2800` | decompression-bomb guard / downscale cap |
| `LLM_MAX_CHARS` | `30000` | OCR text sent to the LLM is truncated beyond this (flagged in the UI) |
| `TESSERACT_CMD` / `TESSERACT_LANG` | auto-detect / `eng` | optional Tesseract binary/language |
| `SOMARK_API_KEY` | *(empty)* | only for the optional cloud engine |

## Edge cases handled (tested)

- **Lying file types:** uploads are classified by magic bytes, not the claimed
  `Content-Type` (a `.docx` renamed `.png` → 415). Corrupt/truncated images → 400 with a plain message; empty file → 400; oversize → 413.
- **PDFs:** digital PDFs use embedded text (no OCR errors); scanned PDFs are rendered at 200 dpi and OCR'd per page; password-protected → 400; 0-page → 400; >20 pages → first 20 read + warning shown in the UI and kept across edits.
- **Images:** EXIF rotation applied, transparency flattened onto white, CMYK/palette converted, huge images downscaled instead of exploding memory.
- **Blank/no-text files:** not an error — the document is saved with zero blocks and a "No text could be found…" warning next to your image.
- **Engine failures:** a crashing OCR engine no longer 500s the upload — the next engine is tried (auto) or a clear 502 is returned (forced engine). NumPy-array RapidOCR results, empty LLM replies, `<think>` leakage, missing models, and vision-runner crashes (HTTP 500) all have dedicated handling; vision falls through to the next installed vision model on hard failures.
- **Ollama absent:** health endpoint reports it honestly; OCR still works; LLM actions return 503 with "Is Ollama running? …" guidance.
- **Long documents:** LLM input is truncated at `LLM_MAX_CHARS` and the UI says so instead of failing silently.
- **Exports:** spreadsheet-formula injection in CSV is neutralised (upstream behaviour kept); exports tolerate malformed/legacy blocks.
- Storage failures roll back the document row; stored filenames are random (user filenames never touch disk).

Verified live on this machine: image OCR (RapidOCR, with boxes), digital PDF,
scanned PDF, vision-engine upload (`gemma4:12b`), summarize/ask/clean via
`qwen3:1.7b`, bogus-model 503, Ollama-down degradation, `run.ps1`/`stop.ps1`
cycle, frontend production build. Backend suite: 33 tests (`manage.py test`).
Frontend: `npm run lint && npm run build` clean.

## Troubleshooting

| Symptom | Fix |
|---|---|
| "Cannot reach Ollama…" | Start the Ollama app or run `ollama serve`. Check `curl http://127.0.0.1:11434/api/tags`. OCR works without it. |
| "Model 'x' is not installed" | `ollama pull x` (e.g. `ollama pull gemma4:12b`), or pick another model in the panel. |
| Vision upload takes minutes / times out | Expected on CPU with 12B models (~3 min/page cold). Use RapidOCR (default) for speed; raise `VISION_TIMEOUT` for very slow pages. |
| `qwen3.5:4b` vision errors (HTTP 500 runner crash) | Known on this machine — that's why the default is `gemma4:12b`. `OLLAMA_VISION_MODEL=qwen3.5:4b` to try anyway. |
| RapidOCR text is poor on handwriting | Handwriting is hard for classic OCR. Re-upload with `engine=vision` (API) or set `OCR_ENGINE=vision`. |
| Tesseract not found (optional) | `winget install UB-Mannheim.TesseractOCR`, or set `TESSERACT_CMD`. Not required — RapidOCR is the default. |
| Port 8000/3000 in use | `.\stop.ps1`, or change ports: backend `--port`, frontend `npm run dev -- -p 3001` (+ `CORS_ALLOWED_ORIGINS` / `NEXT_PUBLIC_API_URL`). |
| `python` opens the Store | Use `py -3.14` / the venv python (see gotcha above). |

## Tests

```powershell
cd backend; .\.venv\Scripts\python.exe manage.py test
cd ..\frontend; npm run lint; npm run build
```

## Privacy

Fully local by default: files stay in `backend\media\` (git-ignored), text in
the local SQLite DB, LLM calls go to `127.0.0.1:11434`. Nothing is sent to a
third party unless you explicitly set `OCR_ENGINE=somark`. There is still no
login — bind to localhost (the default) or add auth before exposing it.
