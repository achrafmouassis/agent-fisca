"""Reproducible batched import of textual official PDFs listed in corpus/manifest.json."""

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import httpx
from pypdf import PdfReader
from sqlalchemy import select

from app.db import SessionLocal
from app.embeddings import embed_passages
from app.models import SourceDocument, SourceExcerpt

ARTICLE = re.compile(
    r"(?im)^\s*Article[ \t]+(\d+(?:[ \t]+(?:bis|ter|quater|quinquies|sexies|septies|octies|nonies|decies))?|premier|1er)\b[ \t]*\.?[ \t]*[-–:]?",
    re.IGNORECASE,
)
SECTION_HEADING = re.compile(
    r"(?im)^\s*((?:LIVRE|TITRE|CHAPITRE|SECTION|SOUS[- ]TITRE|PARTIE)\b[^\n]{0,120}|[IVX]+\s*[-–.]\s+[A-ZÀ-Ý][^\n]{2,120})\s*$"
)
PROJECT_ROOT = Path(__file__).resolve().parents[2]
EMBED_BATCH_SIZE = 64


@dataclass
class Excerpt:
    body: str
    page: int
    article: str | None
    section: str | None = None


def split_text(text: str, max_chars: int = 1300) -> list[str]:
    words = text.split()
    chunks: list[str] = []
    current: list[str] = []
    size = 0
    for word in words:
        if size + len(word) + 1 > max_chars and current:
            chunks.append(" ".join(current))
            current, size = [], 0
        current.append(word)
        size += len(word) + 1
    if current:
        chunks.append(" ".join(current))
    return chunks


def _normalize_article(raw_num: str) -> str:
    cleaned = " ".join(raw_num.split())
    if cleaned.lower() in ("premier", "1er"):
        return "Article 1"
    return f"Article {cleaned}"


def _latest_section_before(text: str, current_section: str | None) -> str | None:
    matches = list(SECTION_HEADING.finditer(text))
    if not matches:
        return current_section
    return " ".join(matches[-1].group(1).split())[:180]


def _ocr_page_images(page) -> str:
    """Run Tesseract OCR on embedded page images when a PDF page has no text layer."""
    tesseract_bin = shutil.which("tesseract")
    if not tesseract_bin or not getattr(page, "images", None):
        return ""
    texts: list[str] = []
    with tempfile.TemporaryDirectory() as tmp_dir:
        for index, image in enumerate(page.images):
            suffix = Path(getattr(image, "name", "") or f"img_{index}.png").suffix or ".png"
            img_path = Path(tmp_dir) / f"page_img_{index}{suffix}"
            img_path.write_bytes(image.data)
            result = subprocess.run(
                [tesseract_bin, str(img_path), "stdout", "-l", "fra"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                check=False,
            )
            if result.returncode == 0 and result.stdout.strip():
                texts.append(result.stdout.strip())
    return "\n".join(texts)


def extract_pdf(path: Path, source: dict) -> list[Excerpt]:
    if not path.read_bytes()[:5] == b"%PDF-":
        raise ValueError(f"{path} is not a PDF")
    reader = PdfReader(path)
    start, end = source["page_start"], source["page_end"]
    if start < 1 or end > len(reader.pages) or start > end:
        raise ValueError(f"Invalid page range {start}-{end} for {path} ({len(reader.pages)} pages)")
    excerpts: list[Excerpt] = []
    current_article: str | None = None
    current_section: str | None = None
    ocr_failed_pages: list[int] = []
    ocr_pages: list[int] = []
    empty_pages: list[int] = []
    for page_no in range(start, end + 1):
        page = reader.pages[page_no - 1]
        text = page.extract_text() or ""
        if len(text.strip()) < 40:
            if getattr(page, "images", None):
                ocr_text = _ocr_page_images(page)
                if len(ocr_text.strip()) >= 40:
                    text = ocr_text
                    ocr_pages.append(page_no)
                else:
                    ocr_failed_pages.append(page_no)
                    continue
            else:
                empty_pages.append(page_no)
                continue
        if source.get("article_headings"):
            matches = list(ARTICLE.finditer(text))
            boundaries = [0] + [match.start() for match in matches] + [len(text)]
            for index in range(len(boundaries) - 1):
                segment = text[boundaries[index]:boundaries[index + 1]]
                if index > 0:
                    current_article = _normalize_article(matches[index - 1].group(1))
                current_section = _latest_section_before(segment, current_section)
                for chunk in split_text(segment):
                    if len(chunk) >= 40:
                        excerpts.append(Excerpt(chunk, page_no, current_article, current_section))
        else:
            current_section = _latest_section_before(text, current_section)
            for chunk in split_text(text):
                if len(chunk) >= 40:
                    excerpts.append(Excerpt(chunk, page_no, None, current_section))
    if ocr_pages:
        print(f"{path.name}: applied OCR to pages {ocr_pages}")
    if empty_pages:
        print(f"{path.name}: skipped empty pages {empty_pages}")
    if ocr_failed_pages:
        raise ValueError(f"Pages without usable text in {path}: {ocr_failed_pages}. OCR is required before ingestion.")
    if not excerpts:
        raise ValueError(f"No usable text in {path}. OCR is required before ingestion.")
    return excerpts


def obtain_pdf(source: dict, overrides: dict[str, Path], cache_dir: Path) -> Path:
    path = overrides.get(source["id"], cache_dir / source["file_name"])
    if path.exists():
        return path
    cache_dir.mkdir(parents=True, exist_ok=True)
    try:
        with httpx.Client(timeout=90, follow_redirects=True, verify=False) as client:
            response = client.get(source["official_url"])
            response.raise_for_status()
            if not response.content.startswith(b"%PDF-"):
                raise ValueError("The official URL did not return a PDF")
            path.write_bytes(response.content)
    except (httpx.HTTPError, ValueError) as exc:
        raise RuntimeError(
            f"Could not fetch {source['id']}: {type(exc).__name__}. Download its official URL in a browser "
            f"and save it as {path}, or use --file {source['id']}=path/to/file.pdf"
        ) from exc
    return path


def ingest_source(source: dict, path: Path, reindex: bool = False, batch_size: int = EMBED_BATCH_SIZE) -> tuple[int, bool]:
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    with SessionLocal() as session:
        previous = session.scalar(
            select(SourceDocument).where(
                SourceDocument.official_url == source["official_url"],
                SourceDocument.version == source["version"],
                SourceDocument.content_sha256 == digest,
            )
        )
        if previous and not reindex:
            return len(previous.excerpts), False

    excerpts = extract_pdf(path, source)
    effective_from = date.fromisoformat(source["effective_from"]) if source.get("effective_from") else None
    effective_until = date.fromisoformat(source["effective_until"]) if source.get("effective_until") else None
    with SessionLocal.begin() as session:
        document = session.scalar(select(SourceDocument).where(
            SourceDocument.official_url == source["official_url"],
            SourceDocument.version == source["version"],
            SourceDocument.content_sha256 == digest,
        )) if reindex else None
        if document:
            document.title = source["title"]
            document.authority = source.get("authority")
            document.domain = source.get("domain", "fiscal")
            document.text_type = source.get("text_type")
            document.language = source.get("language", "fr")
            document.edition_year = source["edition_year"]
            document.effective_from = effective_from
            document.effective_until = effective_until
            document.excerpts.clear()
            session.flush()
        else:
            document = SourceDocument(
                title=source["title"],
                official_url=source["official_url"],
                authority=source.get("authority"),
                domain=source.get("domain", "fiscal"),
                text_type=source.get("text_type"),
                language=source.get("language", "fr"),
                version=source["version"],
                edition_year=source["edition_year"],
                effective_from=effective_from,
                effective_until=effective_until,
                content_sha256=digest,
            )
            session.add(document)
            session.flush()

        for start in range(0, len(excerpts), batch_size):
            batch = excerpts[start:start + batch_size]
            vectors = embed_passages([excerpt.body for excerpt in batch])
            if len(vectors) != len(batch) or any(len(vector) != 384 for vector in vectors):
                raise RuntimeError("Embedding model returned unexpected dimensions")
            session.add_all(
                SourceExcerpt(
                    document_id=document.id,
                    article=excerpt.article,
                    section=excerpt.section,
                    page=excerpt.page,
                    section_order=start + offset,
                    body=excerpt.body,
                    embedding=vectors[offset],
                )
                for offset, excerpt in enumerate(batch)
            )
            session.flush()
    return len(excerpts), True


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=PROJECT_ROOT / "corpus" / "manifest.json")
    parser.add_argument("--id", action="append", help="Import only a selected source ID; repeatable")
    parser.add_argument("--file", action="append", default=[], help="Use local PDF: source-id=path/to/file.pdf")
    parser.add_argument("--reindex", action="store_true", help="Replace excerpts for the same PDF after parser or embedding changes")
    args = parser.parse_args()
    overrides = {key: Path(value) for key, value in (item.split("=", 1) for item in args.file)}
    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    for source in manifest["sources"]:
        if args.id and source["id"] not in args.id:
            continue
        if (source.get("requires_ocr") or source.get("manual_only")) and source["id"] not in overrides:
            reason = "OCR required (scanned PDF)" if source.get("requires_ocr") else "manual import required"
            print(f"{source['id']}: skipped ({reason})")
            continue
        path = obtain_pdf(source, overrides, PROJECT_ROOT / "corpus" / "cache")
        count, created = ingest_source(source, path, reindex=args.reindex)
        print(f"{source['id']}: {'reindexed' if args.reindex else 'imported' if created else 'unchanged'} ({count} excerpts)")


if __name__ == "__main__":
    main()
