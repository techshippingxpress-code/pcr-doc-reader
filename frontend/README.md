# Frontend

Next.js (App Router) + TypeScript + Tailwind CSS. See the [root README](../README.md) for what the app does.

```bash
cp .env.example .env.local   # NEXT_PUBLIC_API_URL, defaults to http://localhost:8000
npm install
npm run dev                  # http://localhost:3000
```

Checks: `npm run lint`, `npx tsc --noEmit`, `npm run build`.

Main pieces in `src/components/`: `DocumentView` (editable extracted content), `SourcePanel` (original image with clickable marks), `UploadZone`, `HistoryList`.
