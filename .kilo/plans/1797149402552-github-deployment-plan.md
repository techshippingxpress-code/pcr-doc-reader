# GitHub + internal deployment plan (3–5 tech team users)

## Decision: GitHub cannot host/run the system

GitHub is a code repository only. It cannot run:
- Python/Django/FastAPI backend
- Node.js/Next.js frontend
- Ollama (LLM service)
- Persistent file storage for uploads
- Long-running services 24/7

GitHub Pages serves static sites only — not applicable here.

GitHub's role: code storage + deployment source (clone/pull on the actual host).

## Where to run it (choose one)

### Option A: Cheap VPS (recommended if no office machine is left on)
- Hostinger KVM 2 (~$9/mo intro) or DigitalOcean equivalent
- Ubuntu 22.04/24.04
- Run Ollama, backend (uvicorn), frontend (Next.js), Nginx reverse proxy
- Team accesses via public IP or domain

### Option B: Office machine left on 24/7 (cheapest, free)
- Old laptop/desktop on company network
- Install Ollama + Python + Node.js
- Run backend + frontend locally
- Team accesses via machine's local LAN IP (e.g., http://192.168.1.50:3000)
- No external domain needed; works entirely offline

### Option C: Existing company server
- Deploy on internal server you already own
- Same stack as Option A

## Domain / access

- **Dummy domain:** Not required. Use the server's IP address directly.
- **Free dynamic DNS:** DuckDNS subdomain pointed at your VPS/IP if you want a name.
- **ngrok:** Temporary tunnel for testing, not for production.
- **Internal only:** For 3–5 tech team members, LAN IP or VPN is sufficient. No public domain needed.

## Security (important)

The system has **no authentication** (no login, no per-user access control).
- Do **not** expose to the public internet.
- Keep on company network / VPN / behind basic auth in Nginx.
- Uploaded files are stored locally on the host; anyone with network access can read them via the API.

## Stack to install on the host

| Component | Install |
|-----------|---------|
| Ollama | `curl -fsSL https://ollama.com/install.sh \| sh` |
| Models | `ollama pull qwen3:1.7b` and `ollama pull gemma4:12b` |
| Python 3.11+ | system python3 + venv |
| Node.js 20+ | nodesource setup |
| Nginx | reverse proxy for frontend + API |
| Git | clone from GitHub |

## Deployment steps (high level)

1. Push code to GitHub (private repo).
2. Provision host (VPS or office machine).
3. Install Ollama + pull models.
4. Install Python + Node.js + Nginx.
5. `git clone` the repo on the host.
6. Backend: venv, `pip install -r requirements.txt`, `cp .env.example .env`, edit for production (DEBUG=0, ALLOWED_HOSTS, CORS), `python manage.py migrate`, `collectstatic`.
7. Frontend: `cp .env.local.example .env.local`, set `NEXT_PUBLIC_API_URL`, `npm install`, `npm run build`.
8. Create systemd services for backend and frontend.
9. Nginx reverse proxy: port 80/443 → frontend on 3000, `/api/` → backend on 8000.
10. Let's Encrypt SSL (if using a domain) or skip for internal IP.
11. UFW firewall: allow SSH, Nginx, block everything else.
12. Test: upload a file, run OCR, try "Clean up"/"Summarize".

## What works vs. what doesn't on a tiny host

| Feature | Behavior on 8 GB RAM VPS |
|---------|--------------------------|
| RapidOCR (default) | ~1 s/page, works fine |
| Vision OCR (`gemma4:12b`) | ~2–4 min/page on CPU, tight on 8 GB RAM; use sparingly |
| Text LLM (`qwen3:1.7b`) | Fast, fine on 8 GB |
| No GPU needed | All models run on CPU |

## Validation

- `GET https://<host>/api/health` returns JSON with `ocr_ready: true`
- Upload image/PDF → 201 with blocks
- `engine=vision` upload → works (slow first request)
- Clean up / Summarize → returns text via Ollama
- No public exposure; only team can reach it

## Open questions (confirm before implementing)

1. Will you use a VPS, an office machine, or an existing company server?
2. Do you have a domain, or will you access via IP address only?
3. Is the machine on the company network with static IP, or dynamic IP needing dynamic DNS?
