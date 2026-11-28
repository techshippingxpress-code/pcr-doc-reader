<div align="center">

<img src="docs/banner.svg" alt="OCR Document Reader: scans, photos and PDFs in, editable text and tables out" width="100%">

# OCR Document Reader

**Drop in a scan, a photo or a PDF. Get back clean, editable text and tables, and see exactly where on the page each piece came from.**

[![Python](https://img.shields.io/badge/Python-3.11+-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![Django](https://img.shields.io/badge/Django-5-092E20?logo=django&logoColor=white)](https://www.djangoproject.com/)
[![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![Next.js](https://img.shields.io/badge/Next.js-16-000000?logo=nextdotjs&logoColor=white)](https://nextjs.org/)
[![TypeScript](https://img.shields.io/badge/TypeScript-3178C6?logo=typescript&logoColor=white)](https://www.typescriptlang.org/)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)

[Features](#-what-it-does) · [How it works](#-how-it-works) · [Quick start](#-quick-start) · [API](#-api) · [About the author](#-about-the-author)

</div>

---

## 🔍 What it does

Most OCR tools hand you a wall of text and wish you luck. This one keeps the **structure** of the page and lets you **check the result against the original** before you trust it.

- **Reads anything you can photograph.** Invoices, receipts, forms, reports, handwritten bills, screenshots of tables, PDFs.
- **Keeps the layout.** Titles, paragraphs, headers, footers and real tables with rows and columns, in reading order.
- **Shows its work.** The original image sits beside the extracted data. Click a line of text and its region lights up on the image. Click a mark on the image and the matching text scrolls into view.
- **Lets you fix mistakes.** Every text block and table cell is editable, and changes are saved.
- **Checks the maths.** If a table looks like invoice line items, rows are verified (`qty × rate = amount`) and compared with the printed total. Rows that don't add up are flagged in red, right on the image too.
- **Exports what you need.** Markdown, plain text, CSV (all tables) or JSON with block positions.

> Handwriting OCR is never perfect. That is the whole point of the side-by-side view and the arithmetic check: catch the one misread digit before it reaches your books.

## 🧠 How it works

```mermaid
flowchart LR
    A[Next.js frontend<br/>upload · review · edit] -->|multipart upload| B[FastAPI<br/>/api/documents]
    B -->|image / PDF| C[SoMark OCR API]
    C -->|blocks + positions| B
    B --> D[(Django ORM<br/>SQLite)]
    B -->|blocks, boxes, checks| A
    A -->|corrections| B
```

1. The frontend uploads a file to the API.
2. The backend sends it to the [SoMark](https://docs.somark.ai/en/api-reference) OCR service and normalises the answer into **blocks** (`title`, `text`, `table`, …), each with a position on the page stored as fractions of its width and height, so it lines up at any screen size.
3. Optional **insights** run on top, such as the invoice arithmetic check.
4. You review and correct in the browser. Saving re-runs the checks.

**Why Django *and* FastAPI?** Django brings the ORM, migrations, admin and settings. FastAPI brings typed request and response models, automatic OpenAPI docs and a clean async-ready API layer. They run in one process: FastAPI is mounted in Django's ASGI app and falls through to Django for `/admin/`.

## 🗂 Project layout

```
.
├── backend/             Django + FastAPI
│   ├── config/          settings, ASGI entrypoint (mounts FastAPI)
│   └── parsing/
│       ├── api.py       REST routes
│       ├── models.py    Document
│       └── services/    somark.py (OCR client) · blocks.py · insights.py
└── frontend/            Next.js 16 · TypeScript · Tailwind CSS 4
    └── src/components/  DocumentView · SourcePanel · UploadZone · HistoryList
```

## 🚀 Quick start

You need **Python 3.11+**, [uv](https://docs.astral.sh/uv/), **Node 20+** and a [SoMark](https://somark.ai) API key.

**1. Backend** (terminal 1)

```bash
cd backend
uv sync
cp .env.example .env            # then set SOMARK_API_KEY
uv run python manage.py migrate
uv run uvicorn config.asgi:application --reload
```

Swagger docs: <http://localhost:8000/api/docs> · Admin: <http://localhost:8000/admin/>

**2. Frontend** (terminal 2)

```bash
cd frontend
cp .env.example .env.local
npm install
npm run dev
```

Open <http://localhost:3000> and drop a file on the page.

**Tests:** `cd backend && uv run python manage.py test`

## 🔌 API

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/api/health` | Liveness, and whether the OCR key is configured |
| `POST` | `/api/documents/parse` | Upload an image or PDF → OCR, store, return blocks |
| `GET` | `/api/documents` | Recent documents |
| `GET` | `/api/documents/{id}` | One document with blocks and checks |
| `PUT` | `/api/documents/{id}` | Save corrections; checks are recomputed |
| `GET` | `/api/documents/{id}/file` | The original upload |
| `GET` | `/api/documents/{id}/export?format=md\|txt\|csv\|json` | Download |
| `DELETE` | `/api/documents/{id}` | Delete the document and its file |

More detail in [backend/README.md](backend/README.md).

## 🔒 Privacy and security notes

- Uploaded files are sent to the SoMark OCR API and are also **stored on the server** (random filenames, deleted with the document) so the original can be shown next to the result.
- There is **no authentication yet**. Run it locally or behind your own access control. Add auth before exposing it publicly.
- Secrets live in `.env` (git-ignored). Uploads, the database and sample documents are git-ignored too.
- Uploads are limited to 10 MB and to image and PDF types. CSV export neutralises spreadsheet-formula injection from OCR'd text.

## 🗺 Ideas for what's next

- [ ] Authentication and per-user documents
- [ ] Per-row positions inside tables
- [ ] PDF page rendering with the same click-to-locate marks
- [ ] Word and Excel inputs
- [ ] One-click deploy (Vercel + a small container for the API)

Contributions and ideas are welcome. Open an issue or a pull request.

## 👋 About the author

Built by **Pawan Kumar** ([@pawan941394](https://github.com/pawan941394)). Come say hi, or follow along for more builds:

[![GitHub](https://img.shields.io/badge/GitHub-pawan941394-181717?logo=github&logoColor=white)](https://github.com/pawan941394)
[![LinkedIn](https://img.shields.io/badge/LinkedIn-pawan941394-0A66C2?logo=linkedin&logoColor=white)](https://www.linkedin.com/in/pawan941394/)
[![YouTube](https://img.shields.io/badge/YouTube-@Pawankumar--py4tk-FF0000?logo=youtube&logoColor=white)](https://www.youtube.com/@Pawankumar-py4tk)

If this saved you some retyping, a ⭐ on the repo helps others find it.

## 📄 License

[MIT](LICENSE)
