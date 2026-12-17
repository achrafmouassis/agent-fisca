# Official source coverage

The manifest ([manifest.json](manifest.json)) tracks official Moroccan legal, tax, accounting, and civil sources from the Ministry of Economy and Finance (DGI, Budget Directorate, CNC), the General Secretariat of the Government (Bulletin Officiel), and the Ministry of Justice (Adala portal).

## Directly ingestible textual PDFs

- **CGI 2026 (`cgi-2026-full`)** — `https://www.finances.gov.ma/Publication/dgi/2025/CGI-2026-FR.pdf`, pages 1–765, domain `fiscal`, edition 2026.
- **CGI 2025 (`cgi-2025-full`)** — `https://www.finances.gov.ma/Publication/dgi/2024/CGI-2025-FR.pdf`, pages 1–750, domain `fiscal`, edition 2025.
- **CGI 2024 (`cgi-2024-full`)** — `https://www.finances.gov.ma/Publication/dgi/2024/CG-2024-fr.pdf`, pages 1–726, domain `fiscal`, edition 2024.
- **CGI 2023 (`cgi-2023-full`)** — `https://www.finances.gov.ma/Publication/dgi/2023/CGI2023FR.pdf`, pages 2–694 (page 1 is a cover page), domain `fiscal`, edition 2023.
- **Loi de finances n° 50-25 for 2026 (`lf-2026-promulgated`)** — `https://www.finances.gov.ma/Publication/db/2025/BO_7465-bis_Fr.pdf`, Bulletin officiel n° 7465 bis (16 December 2025), pages 1–107, domain `fiscal`, edition 2026.
- **DGI Circular No. 737 (`note-737-2026`)** — `https://www.finances.gov.ma/Publication/dgi/2026/NC737LF2026.pdf`, pages 1–74, domain `fiscal`, edition 2026.
- **DGI Circular No. 735 (`note-735-2024-tva`)** — `https://www.finances.gov.ma/Publication/dgi/2024/Note-Circulaire735LF2024.pdf`, pages 5–41, domain `fiscal`, edition 2024.
- **Law No. 44-03 amending Law No. 9-88 on accounting obligations of merchants (`loi-44-03-obligations-comptables`)** — `https://www.finances.gov.ma/Publication/depp/2008/6924_loi44_03modifiantetcompletantlaloin_9_88relativeauxobligationscomptablesdescommercants.pdf`, pages 1–3, domain `comptable`, edition 2006.
- **Code des obligations et des contrats — DOC (`doc-consolidated-2021`)** — `https://adala.justice.gov.ma/api/uploads/2024/02/28/Code%20des%20Obligations%20et%20des%20Contrats_compressed-1709126934943.pdf`, consolidated 18 March 2021, pages 1–312, domain `civil`, edition 2021.

## Sources requiring OCR or manual import

- **CGNC Tome II (`cgnc-tome2-2008`)** — `https://www.finances.gov.ma/Publication/autres/2008/2264_code_comptable_tome2def.pdf` (392 pages): the official PDF is image-only (scanned) and requires OCR before ingestion. Marked `"requires_ocr": true` in `manifest.json`; skipped automatically unless supplied via `--file cgnc-tome2-2008=path/to/ocr.pdf`.
- **CGNC Tome I & CNC Opinions (Avis n° 13, 24)**: no direct text-PDF URL is available on `finances.gov.ma` (Tome I redirects to an unrelated DEPP file, and CNC Opinions 13/24 are scanned PDFs).
- **Commercial Code — Law No. 15-95 (`code-commerce-15-95`)**: the legacy Adala URL (`http://adala.justice.gov.ma/production/legislation/fr/Nouveautes/code%20de%20commerce.pdf`) returns HTTP 404. Marked `"manual_only": true` in `manifest.json`; obtain the official consolidated PDF from `https://adala.justice.gov.ma/` or `https://www.sgg.gov.ma/` and import manually with:
  ```sh
  python -m app.ingest --id code-commerce-15-95 --file code-commerce-15-95=/path/to/code-commerce.pdf
  ```

## Railway corpus export

[`fiscalai-corpus-railway.sql.gz`](fiscalai-corpus-railway.sql.gz) contains the nine indexed documents listed above, with 9,917 excerpts and their precomputed embeddings. It is a data-only export of the two corpus tables. Apply Alembic migrations to the target database first. Stop any background ingestion targeting that database before restoring. The transaction refuses to populate the database if either corpus table already contains data.

After transferring the archive to `/tmp/fiscalai-corpus-railway.sql.gz` on the Railway PostgreSQL service, run this in its Bash console:

```bash
gzip -t /tmp/fiscalai-corpus-railway.sql.gz && (set -o pipefail; gzip -dc /tmp/fiscalai-corpus-railway.sql.gz | psql -U postgres -d railway -X -v ON_ERROR_STOP=1)
```

## Date and provenance rules

The `edition_year` is an **edition or circular year**, not a blanket effective date. Document-level effective date fields remain `null` because individual provisions have distinct commencement dates. Publication date is never treated as an effective date.
