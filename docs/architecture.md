# Architecture

## Scope of this stage

This repository is a runnable foundation. The health endpoint, landing page, database connection settings, and migrations are present. Chat, ingestion, retrieval, embeddings, and Gemini calls are future work. No tax corpus is bundled.

## Planned question flow

```text
Browser (French question)
  -> FastAPI
  -> search in indexed official Moroccan tax texts (PostgreSQL/pgvector)
  -> Gemini, using retrieved excerpts and source metadata
  -> French answer with citations to official URLs and article/page references
```

The backend will own retrieval and model access. The browser will never receive `GEMINI_API_KEY`. The answer path should refuse to invent a citation and should distinguish missing evidence from an answer supported by a retrieved excerpt. The default model setting is `gemini-3.1-flash-lite`; an absent API key does not prevent startup.

## Planned ingestion flow

```text
Official text (canonical URL and version)
  -> text extraction
  -> split by article, then by smaller spans if needed
  -> PostgreSQL source_documents + source_excerpts
  -> embeddings and vector index in a later migration
```

Each excerpt has an article and/or page reference. Its parent document carries the title, official URL, version, and effective period (`effective_from`, `effective_until`) when the source establishes them. The document hash helps identify duplicate imports. Dates and versions must remain null when they cannot be verified. A future ingestion process must retain the original source and extraction provenance, and handle later legal versions without overwriting earlier ones.

## Technical decisions

- Next.js with TypeScript provides the browser interface.
- FastAPI keeps API and future retrieval/model orchestration on the server.
- PostgreSQL 17 with pgvector stores provenance-ready records. The first migration enables the extension and creates document/excerpt tables. A vector column and index follow once an embedding model and its dimensions are selected.
- Alembic owns schema changes; run `alembic upgrade head` after the database starts. The API health endpoint checks only process availability, not database readiness.
- Docker Compose runs all three services for local development. The database has a persistent named volume.
