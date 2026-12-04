# Patra Bot — frontend

React 19 + Vite + Tailwind CSS 4. Backend (FastAPI) is proxied at `/api` -> `http://localhost:8000`.

```bash
npm install
npm run dev      # http://localhost:5173
npm run build
```

## Design system
Neutral monochrome, light + dark, inspired by ChatGPT / Claude / Perplexity.
All colors are tokens in `src/index.css` (`--bg`, `--surface`, `--border`, `--text`, `--muted`, `--brand`…).
Change a token there and the whole app follows. Status colors (`--ok`, `--warn`, `--danger`) are used sparingly.

## Dashboard data
`AppContext` keeps an `activity` log (`upload | open | chat | translate | compare`) in localStorage
(`patra-activity`). The dashboard (`pages/HomePage.jsx`) derives every number and chart from it.
To move this to the backend later, replace `logActivity` and the `activity` state with API calls.
