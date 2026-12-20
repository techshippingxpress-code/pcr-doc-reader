<div align="center">

<img src="docs/banner.svg" alt="OCR Document Reader: scans, photos and PDFs in, editable text and tables out" width="100%">

### Drop in a scan, a photo or a PDF.<br>Get clean, editable text and tables back, and see exactly where on the page each piece came from.

<br>

[![Python](https://img.shields.io/badge/Python-3.11+-3776AB?style=for-the-badge&logo=python&logoColor=white)](https://www.python.org/)
[![Django](https://img.shields.io/badge/Django-5-092E20?style=for-the-badge&logo=django&logoColor=white)](https://www.djangoproject.com/)
[![FastAPI](https://img.shields.io/badge/FastAPI-009688?style=for-the-badge&logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![Next.js](https://img.shields.io/badge/Next.js-16-000000?style=for-the-badge&logo=nextdotjs&logoColor=white)](https://nextjs.org/)
[![TypeScript](https://img.shields.io/badge/TypeScript-3178C6?style=for-the-badge&logo=typescript&logoColor=white)](https://www.typescriptlang.org/)

[![Stars](https://img.shields.io/github/stars/pawan941394/ocr-document-reader?style=flat-square&logo=github&color=2dd4bf)](https://github.com/pawan941394/ocr-document-reader/stargazers)
[![Last commit](https://img.shields.io/github/last-commit/pawan941394/ocr-document-reader?style=flat-square&color=2dd4bf)](https://github.com/pawan941394/ocr-document-reader/commits/main)
[![License: MIT](https://img.shields.io/badge/license-MIT-2dd4bf?style=flat-square)](LICENSE)
[![PRs welcome](https://img.shields.io/badge/PRs-welcome-2dd4bf?style=flat-square)](#-contributing)

**[See it work](#-see-it-in-action)** · **[Features](#-what-it-does)** · **[How it works](#-how-it-works)** · **[Quick start](#-quick-start)** · **[API](#-api)** · **[Author](#-about-the-author)**

<img src="docs/divider.svg" alt="" width="100%">

</div>

> **🏠 Run it locally on Windows — no cloud key:** see **[LOCAL_SETUP.md](LOCAL_SETUP.md)**.
> One command (`.\run.ps1`) starts everything: OCR runs on-device with RapidOCR
> (PDF embedded text → RapidOCR → Tesseract → Ollama vision), and an optional
> local-LLM panel (clean up / summarize / ask, via Ollama models such as
> `qwen3:1.7b` and `gemma4:12b`) works fully offline. The SoMark cloud engine
> below remains available under `OCR_ENGINE=somark`.

## 🎬 See it in action

<div align="center">
<img src="docs/demo.svg" alt="Animated illustration: clicking a line in the extracted data lights up its region on the original page" width="100%">
</div>

The original image sits right beside the data. **Click a line and its region lights up on the page. Click a mark on the page and the matching text scrolls into view.** No more guessing which scribble produced which number.

## 🔍 What it does

Most OCR tools hand you a wall of text and wish you luck. This one keeps the **structure** of the page and lets you **check the result against the original** before you trust it.

<table>
<tr>
<td width="50%" valign="top">

#### 📄 Reads anything you can photograph
Invoices, receipts, forms, reports, handwritten bills, screenshots of tables and PDFs.

</td>
<td width="50%" valign="top">

#### 🧱 Keeps the layout
Titles, paragraphs, headers, footers and real tables with rows and columns, in reading order.

</td>
</tr>
<tr>
<td valign="top">

#### 🎯 Shows its work
Marks on the original image for every extracted block, linked both ways to the text.

</td>
<td valign="top">

#### ✏️ Lets you fix mistakes
Every text block and table cell is editable, and your corrections are saved.

</td>
</tr>
<tr>
<td valign="top">

#### 🧮 Checks the maths
Invoice-style tables are verified (`qty × rate = amount`) and compared with the printed total. Bad rows turn red, on the image too.

</td>
<td valign="top">

#### 📦 Exports what you need
Markdown, plain text, CSV (all tables) or JSON with block positions.

</td>
</tr>
</table>

> Handwriting OCR is never perfect. That is the whole point of the side-by-side view and the arithmetic check: catch the one misread digit before it reaches your books.

## 🧠 How it works

<div align="center">
<img src="docs/flow.svg" alt="Pipeline: upload, OCR, blocks and boxes, review, export" width="100%">
</div>

1. **Upload.** The frontend sends the file to the API.
2. **OCR.** The backend calls the [SoMark](https://docs.somark.ai/en/api-reference) OCR service and normalises the answer into **blocks** (`title`, `text`, `table`, …). Each block's position is stored as fractions of the page width and height, so it lines up at any screen size.
3. **Insights.** Optional checks run on top, such as the invoice arithmetic check.
4. **Review.** You click, compare and correct in the browser. Saving re-runs the checks.
5. **Export.** Download Markdown, text, CSV or JSON.

<details>
<summary><b>Why Django <i>and</i> FastAPI?</b></summary>

<br>

Django brings the ORM, migrations, admin and settings. FastAPI brings typed request and response models, automatic OpenAPI docs and a clean async-ready API layer. They run in **one process**: FastAPI is mounted in Django's ASGI app and falls through to Django for `/admin/`.

</details>

<details>
<summary><b>Project layout</b></summary>

```
.
├── backend/             Django + FastAPI
│   ├── config/          settings, ASGI entrypoint (mounts FastAPI)
│   └── parsing/
│       ├── api.py       REST routes
│       ├── models.py    Document
│       └── services/    somark.py (OCR client) · blocks.py · insights.py
├── frontend/            Next.js 16 · TypeScript · Tailwind CSS 4
│   └── src/components/  DocumentView · SourcePanel · UploadZone · HistoryList
└── docs/                animated README images
```

</details>

## 🚀 Quick start (local, no key — Windows)

```powershell
.\run.ps1   # venv + deps + migrations + Ollama check + API :8000 + frontend :3000
```

See **[LOCAL_SETUP.md](LOCAL_SETUP.md)** for engines, models, configuration and troubleshooting.

<details>
<summary><b>Original cloud quick start (SoMark)</b></summary>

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

Open <http://localhost:3000> and drop a file on the page. 🎉

**Tests:** `cd backend && uv run python manage.py test`

</details>

## 🔌 API

<details>
<summary><b>Endpoints</b> (click to expand)</summary>

<br>

| Method | Path | Purpose |
|--------|------|---------|
| `GET` | `/api/health` | Liveness, and whether the OCR key is configured |
| `POST` | `/api/documents/parse` | Upload an image or PDF → OCR, store, return blocks |
| `GET` | `/api/documents` | Recent documents |
| `GET` | `/api/documents/{id}` | One document with blocks and checks |
| `PUT` | `/api/documents/{id}` | Save corrections; checks are recomputed |
| `GET` | `/api/documents/{id}/file` | The original upload |
| `GET` | `/api/documents/{id}/export?format=md\|txt\|csv\|json` | Download |
| `DELETE` | `/api/documents/{id}` | Delete the document and its file |

More detail in [backend/README.md](backend/README.md). Live Swagger docs are at `/api/docs` when the server runs.

</details>

## 🔒 Privacy and security notes

- Uploaded files are sent to the SoMark OCR API and are also **stored on the server** (random filenames, deleted with the document) so the original can be shown next to the result.
- There is **no authentication yet**. Run it locally or behind your own access control, and add auth before exposing it publicly.
- Secrets live in `.env` (git-ignored). Uploads, the database and sample documents are git-ignored too.
- Uploads are limited to 10 MB and to image and PDF types. CSV export neutralises spreadsheet-formula injection from OCR'd text.

## 🗺 Roadmap

- [ ] Authentication and per-user documents
- [ ] Per-row positions inside tables
- [ ] PDF page rendering with the same click-to-locate marks
- [ ] Word and Excel inputs
- [ ] One-click deploy (Vercel + a small container for the API)

## 🤝 Contributing

Ideas, bug reports and pull requests are welcome. Open an issue to discuss a change, run the tests (`uv run python manage.py test`, `npm run lint`) and open a PR.

## 👋 About the author

<div align="center">

Built by **Pawan Kumar** ([@pawan941394](https://github.com/pawan941394)).<br>Come say hi, or follow along for more builds:

[![GitHub](https://img.shields.io/badge/GitHub-pawan941394-181717?style=for-the-badge&logo=github&logoColor=white)](https://github.com/pawan941394)
[![LinkedIn](https://img.shields.io/badge/LinkedIn-pawan941394-0A66C2?style=for-the-badge&logo=linkedin&logoColor=white)](https://www.linkedin.com/in/pawan941394/)
[![YouTube](https://img.shields.io/badge/YouTube-@Pawankumar--py4tk-FF0000?style=for-the-badge&logo=youtube&logoColor=white)](https://www.youtube.com/@Pawankumar-py4tk)

If this saved you some retyping, a ⭐ on the repo helps other people find it.

<img src="docs/divider.svg" alt="" width="100%">

<sub>Released under the [MIT License](LICENSE).</sub>

</div>