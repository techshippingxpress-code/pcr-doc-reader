# Backend

Django (ORM, admin, settings) + FastAPI (REST API, mounted in Django's ASGI app).

## Setup

```bash
uv sync
cp .env.example .env        # put your SoMark key in SOMARK_API_KEY
uv run python manage.py migrate
uv run uvicorn config.asgi:application --reload
```

- Swagger: http://localhost:8000/api/docs
- Django admin: http://localhost:8000/admin/
- Tests: `uv run python manage.py test`

## API

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/health` | Liveness + whether the OCR key is configured |
| POST | `/api/documents/parse` | Upload `file` (image/PDF, multipart) -> OCR, store, return blocks |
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
    somark.py      OCR API client
    blocks.py      response -> blocks; blocks -> markdown / text / csv
    insights.py    optional extra checks
```

## Privacy

Uploaded files are sent to SoMark for OCR **and are stored on disk** in `backend/media/uploads/` (random filenames) so the original can be shown next to the extracted content. They are served only through `/api/documents/{id}/file` and are deleted together with the document. The extracted content and raw OCR response are saved in the database. `media/`, `images/` and `.env` are git-ignored; there is no login yet, so anyone who can reach the API can read every document. Add authentication before hosting this publicly.
