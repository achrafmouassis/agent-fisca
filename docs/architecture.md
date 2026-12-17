# Architecture

## Question path

```text
Browser (French question)
  -> Next.js server route /api/chat
  -> FastAPI POST /api/chat
  -> year/scope clarification
  -> local multilingual query embedding
  -> PostgreSQL French full-text rank + pgvector cosine similarity
  -> top stored excerpts with temporary IDs E1..E8
  -> Gemini (real) or explicit demo provider
  -> validate IDs and reconstruct citations from PostgreSQL metadata
  -> structured French response
```

Next.js proxies requests server-side. `GEMINI_API_KEY` exists only in the backend environment. The Gemini prompt contains selected excerpt text and temporary IDs, not citation URLs. When IDs cannot be matched, the backend displays the model text as unverified without citations. Malformed outputs remain controlled. The demo provider selects an extractive passage and is visibly marked as simulated.

## Ingestion path

```text
Official PDF URL or explicitly supplied local original PDF
  -> signature and text extraction checks (scanned PDFs flagged for OCR)
  -> PDF page ranges from corpus/manifest.json
  -> article and section boundary detection and page-preserving chunks
  -> batched local multilingual passage embedding (384 dimensions, batch size 64)
  -> PostgreSQL source_documents + source_excerpts
```

`source_documents` stores title, canonical official URL, authority, domain (`fiscal`, `comptable`, `commercial`, `civil`), text type, language, version, edition year, optional verified effective dates, and SHA-256 of original PDF bytes. `source_excerpts` stores its parent, article and section heading if identifiable, page, order, text, and vector. Reingestion checks URL, version, and hash and does not duplicate existing excerpts; new versions or changed PDF bytes create separate historical records.

## Search and failure behavior

PostgreSQL ranks French text matches with `ts_rank_cd` and semantic matches by pgvector cosine similarity across all indexed domains. Common abbreviations (`IS`, `IR`, `CA`, `DOC`, `CGNC`) and deductibility terms are expanded for retrieval. Questions identifying a legal reference (`article`, `loi`, `dahir`, `décret`, `circulaire`, or bare number) or non-annual domain (`comptable`, `commercial`, `civil`) are accepted without requiring tax keywords: explicit articles and specific laws can be identified or summarized without a year, whereas ambiguous references (such as `loi 122` or a bare number) request the full title, year, or domain and are never conflated with a CGI article. Cross-domain questions query each matched domain and combine their citations. For 2026 VAT deductibility queries, the retriever targets CGI Articles 101, 102, 104, and 106 so both general rules and exclusions are returned rather than only prorata regularization. If an initial domain-filtered search returns no rows, a second relaxed search runs before abstaining.

When `CHAT_PROVIDER` is `extractive`/`demo`, or when `GEMINI_API_KEY` is missing or `GEMINI_MODEL` is empty/`null`, the backend operates in local extractive mode and returns grounded passages with citations. With Gemini enabled, the server sends selected excerpts with temporary IDs and checks the returned references. A Gemini HTTP 429 falls back to local extractive mode for that request, using the passages already retrieved and returning their citations with a quota notice. Timeouts return a controlled HTTP error. Malformed output produces an insufficient-source result.

## Technology

- FastAPI, SQLAlchemy, Alembic, PostgreSQL 17 with pgvector.
- FastEmbed `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2`, run locally for query and passage embeddings. No paid embedding service.
- Next.js App Router with TypeScript. The browser uses a same-origin server route.
- Docker Compose for local PostgreSQL, backend, and frontend. A named volume retains model files and a bind mount shares ignored original PDF downloads.
