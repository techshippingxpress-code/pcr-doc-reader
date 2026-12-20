# Backend

Django (ORM, admin, settings) + FastAPI (REST API, mounted in Django's ASGI app).

## Setup (local, no cloud key)

From the repo root, `.\run.ps1` does all of this. Manually:

```powershell
py -3.14 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
copy .env.example .env
.\.venv\Scripts\python.exe manage.py migrate
.\.venv\Scripts\python.exe -m uvicorn config.asgi:application --host 127.0.0.1 --port 8000
```

OCR runs locally (RapidOCR by default, PDF embedded text first, optional
Tesseract, optional Ollama vision fallback; see `../LOCAL_SETUP.md`). The
upstream SoMark cloud engine still works with `OCR_ENGINE=somark` +
`SOMARK_API_KEY` in `.env` (original uv-based setup: `uv sync`, set the key,
`uv run python manage.py migrate`, `uv run uvicorn config.asgi:application --reload`).

- Swagger: http://localhost:8000/api/docs
- Django admin: http://localhost:8000/admin/
- Tests: `uv run python manage.py test`

## API

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/health` | Liveness + which OCR engines / Ollama models this machine actually has |
| GET | `/api/llm/models` | Installed Ollama models (name, vision?) + configured defaults |
| POST | `/api/documents/parse` | Upload `file` (image/PDF, multipart; optional `engine=` override) -> local OCR, store, return blocks |
| POST | `/api/documents/{id}/llm` | `{action: clean\|summarize\|ask, question?, model?}` -> local-LLM result (never modifies the document) |
| GET | `/api/documents` | Recent documents (filename, pages, text snippet) |
| GET | `/api/documents/{id}` | One document with its blocks and insights |
| PUT | `/api/documents/{id}` | Save corrected `blocks`; insights are recomputed |
| DELETE | `/api/documents/{id}` | Delete |
| GET | `/api/documents/{id}/file` | The original upload (inline), for the side-by-side view |
| GET | `/api/documents/{id}/export?format=md\|txt\|csv\|json` | Download (`csv` = all tables; 404 if none) |

## Data model

A document is a list of **blocks** in reading order: `{page, type, text, rows, box}`. `box` is `[x1, y1, x2, y2]` as fractions (0-1) of the page, used by the frontend to mark the region on the original image. `type` is what the OCR reports (`title`, `text`, `header`, `footer`, `table`, ...). Table blocks carry `rows` (list of rows of cell strings); everything else carries `text`.

**Insights** are optional extra checks computed from the blocks. Currently one exists: if a table has *rate/price* and *amount* columns, each row is checked for qty x rate = amount (blank qty = 1) and the amounts are compared with the printed total. Documents without such a table get none.

## Layout

```
config/            settings, ASGI entrypoint that mounts FastAPI
parsing/
  models.py        Document
  api.py           FastAPI routes
  schemas.py       Pydantic models
  services/
    local_ocr.py   local OCR dispatch: PDF text -> RapidOCR -> Tesseract -> Ollama vision
    ollama_llm.py  Ollama client: model discovery, clean/summarize/ask, vision transcription
    filetypes.py   magic-byte sniffing (claimed Content-Type is never trusted)
    somark.py      optional cloud OCR API client (OCR_ENGINE=somark)
    blocks.py      OCR output -> blocks; blocks -> markdown / text / csv; markdown -> blocks
    insights.py    optional extra checks (invoice arithmetic, warnings)
```

## Privacy

By default (`OCR_ENGINE=auto`) everything is local: files are **stored on disk** in `backend/media/uploads/` (random filenames) so the original can be shown next to the extracted content, OCR runs on this machine (RapidOCR/Tesseract/vision), and LLM calls go to your local Ollama (`127.0.0.1:11434`). Only the optional SoMark engine sends files to a third party. Files are served only through `/api/documents/{id}/file` and are deleted together with the document. The extracted content and raw OCR response are saved in the database. `media/`, `images/` and `.env` are git-ignored; there is no login yet, so anyone who can reach the API can read every document. Add authentication before hosting this publicly.
