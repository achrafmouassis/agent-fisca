# FiscalAI Morocco

A foundation for a French-language assistant that will answer questions about Moroccan VAT using official texts and citations. This stage includes a FastAPI health endpoint, a Next.js landing page, PostgreSQL with pgvector, and Alembic migrations. Chat and retrieval are not implemented yet; no tax corpus is included.

## Requirements

- Docker Engine with Docker Compose, for the full local stack.
- Alternatively, Python 3.11+ and Node.js 20+ for running the API and UI directly; PostgreSQL 17 with pgvector is needed to apply migrations.

## Configure

Copy `.env.example` to `.env` and adjust ports and database credentials if needed. Keep `DATABASE_URL` in sync with `POSTGRES_*`; inside Compose its host must be `db`. `GEMINI_API_KEY` may be blank. `GEMINI_MODEL` defaults to `gemini-3.1-flash-lite`. Neither setting is used to call Gemini yet.

## Start with Docker

```sh
docker compose up --build -d
docker compose exec backend alembic upgrade head
```

Open <http://localhost:3000> and <http://localhost:8000/health>. To stop the stack, run `docker compose down`. This preserves the database volume.

## Run directly

Start PostgreSQL first and set `DATABASE_URL` to its local connection string. In separate terminals:

```sh
cd backend
python -m venv .venv
# Activate .venv for your shell.
pip install -r requirements.txt
alembic upgrade head
uvicorn app.main:app --reload
```

```sh
cd frontend
npm ci
npm run dev
```

For local processes, the backend default database host is `localhost`; set `DATABASE_URL` in the environment or `backend/.env` if you use different credentials. See [architecture](docs/architecture.md) for the planned question and ingestion flows.
