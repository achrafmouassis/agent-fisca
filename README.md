# FiscalAI Morocco

A French-language Moroccan legal and tax assistant grounded in official PDFs across fiscal, accounting, and civil domains. The browser never receives the Gemini key. Chat responses are either a server-cited answer, an unverified warning (when Gemini cites unknown IDs), a local extractive response (when no model is configured), a request for clarification, or a notice that indexed sources are insufficient.

## Corpus and limits

See [corpus coverage](corpus/README.md) and [manifest](corpus/manifest.json). The manifest covers:
- **Fiscal (`fiscal`)**: DGI General Tax Code (CGI) 2023, 2024, 2025, and 2026 editions; promulgated 2026 Finance Law No. 50-25 (Bulletin Officiel n° 7465 bis); DGI Circulars No. 735 (2024) and No. 737 (2026).
- **Accounting (`comptable`)**: Law No. 44-03 amending Law No. 9-88 on accounting obligations of merchants. CGNC Tome II (`cgnc-tome2-2008`) is scanned/image-only and requires OCR prior to manual import; CGNC Tome I has no direct text-PDF link on MEF.
- **Civil (`civil`)**: Code des obligations et des contrats (DOC, consolidated 18 March 2021).
- **Commercial (`commercial`)**: Law No. 15-95 (Commercial Code) requires manual PDF import because the Adala direct PDF link returns HTTP 404.

Edition year is not assumed to be an effective date. Consult the linked original PDF and applicable provision before relying on an answer.

## Requirements

- Docker Desktop or Docker Engine with Compose; PostgreSQL 17 with pgvector, Python 3.11+, and Node.js 20+.
- Network access on first ingestion to download official PDFs and the local multilingual embedding model (`sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2`).

## Running without Gemini (local extractive mode)

Copy `.env.example` to `.env`. Keep `CHAT_PROVIDER=extractive` (or set `GEMINI_MODEL=null` / leave `GEMINI_API_KEY` blank). The application starts and answers using local extractive passages with server-reconstructed citations, visibly marked as `Mode extractif sans modèle`.

```sh
docker compose up --build -d
docker compose exec backend alembic upgrade head
docker compose exec backend python -m app.ingest
```

Open <http://localhost:3000>. API health is at <http://localhost:8000/health>. Large PDFs are embedded and inserted in batches of 64 excerpts. Re-running `python -m app.ingest` is idempotent (`unchanged`), and `--reindex` replaces excerpts for the same PDF while retaining historical document versions.

## Running with Gemini

In `.env`, set `CHAT_PROVIDER=gemini`, `GEMINI_API_KEY` to your key, and `GEMINI_MODEL=gemini-3.1-flash-lite` (never `null`). Restart the backend with `docker compose up -d --build backend`. Keep `.env` out of Git. If Gemini returns unknown excerpt IDs, the server flags the text as `Réponse non vérifiée` with no invented citations.

## Local process workflow

```sh
docker compose up -d db
cd backend
python -m venv .venv
# Activate .venv in your shell.
pip install -r requirements.txt
alembic upgrade head
python -m app.ingest
uvicorn app.main:app --reload --no-access-log
```

```sh
cd frontend
npm ci
npm run dev
```

## API and maintenance

`POST /api/chat` accepts `{ "question": "..." }` (8–2000 characters) and returns `status`, `text`, `citations` (with `domain`, `authority`, `title`, `article`, `section`, `page`, `edition_year`, `version`, `url`), `simulated`, `unverified`, and `mode`.

Run `npm run typecheck` and `npm run build` in `frontend/` for UI checks, and `docker compose config -q` for Compose validation. Run backend tests against an isolated, migrated database by setting both `DATABASE_URL` and `FISCALAI_TEST_DATABASE_URL` to that database URL, then running `python -m unittest discover -s tests -v` from `backend/`. See [architecture](docs/architecture.md) for details.
