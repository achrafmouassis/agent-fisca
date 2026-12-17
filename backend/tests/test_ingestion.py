"""Acceptance checks against an explicitly isolated database and official PDFs."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from pypdf import PdfWriter
from sqlalchemy import func, select

from app.config import settings
from app.db import SessionLocal
from app.ingest import PROJECT_ROOT, extract_pdf, ingest_source
from app.models import SourceDocument, SourceExcerpt


MANIFEST = json.loads((PROJECT_ROOT / "corpus" / "manifest.json").read_text(encoding="utf-8"))["sources"]


class IngestionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        test_url = os.getenv("FISCALAI_TEST_DATABASE_URL")
        if not test_url or settings.database_url != test_url:
            raise unittest.SkipTest("Set FISCALAI_TEST_DATABASE_URL to the isolated DATABASE_URL")

    def test_provenance_and_article_page_are_preserved(self) -> None:
        with SessionLocal() as session:
            for source in MANIFEST:
                document = session.scalar(select(SourceDocument).where(
                    SourceDocument.official_url == source["official_url"],
                    SourceDocument.version == source["version"],
                ))
                self.assertIsNotNone(document)
                self.assertEqual(document.edition_year, source["edition_year"])
                self.assertEqual(document.effective_from, None)
                self.assertEqual(document.effective_until, None)
                self.assertEqual(len(document.content_sha256), 64)
                self.assertTrue(document.official_url.startswith("https://www.finances.gov.ma/"))
                excerpts = session.scalars(select(SourceExcerpt).where(SourceExcerpt.document_id == document.id)).all()
                self.assertTrue(excerpts)
                self.assertTrue(all(source["page_start"] <= item.page <= source["page_end"] for item in excerpts))
            code = session.scalar(select(SourceDocument).where(SourceDocument.version == "2026 edition"))
            self.assertIsNotNone(session.scalar(select(SourceExcerpt).where(
                SourceExcerpt.document_id == code.id, SourceExcerpt.article == "Article 87", SourceExcerpt.page == 143
            )))
            pages = set(session.scalars(select(SourceExcerpt.page).where(SourceExcerpt.document_id == code.id)).all())
            self.assertEqual(pages, set(range(1, 766)))

    def test_second_ingestion_keeps_document_and_excerpt_counts(self) -> None:
        with SessionLocal() as session:
            before = (session.scalar(select(func.count()).select_from(SourceDocument)), session.scalar(select(func.count()).select_from(SourceExcerpt)))
        for source in MANIFEST:
            count, created = ingest_source(source, PROJECT_ROOT / "corpus" / "cache" / source["file_name"])
            self.assertFalse(created)
            self.assertGreater(count, 0)
        with SessionLocal() as session:
            after = (session.scalar(select(func.count()).select_from(SourceDocument)), session.scalar(select(func.count()).select_from(SourceExcerpt)))
        self.assertEqual(before, after)

    def test_same_pdf_bytes_can_have_a_distinct_historical_version(self) -> None:
        source = {**MANIFEST[0], "version": "acceptance-test-version", "page_start": 143, "page_end": 143}
        path = PROJECT_ROOT / "corpus" / "cache" / source["file_name"]
        try:
            count, _ = ingest_source(source, path)
            self.assertGreater(count, 0)
            with SessionLocal() as session:
                original = session.scalar(select(SourceDocument).where(SourceDocument.version == MANIFEST[0]["version"]))
                historical = session.scalar(select(SourceDocument).where(SourceDocument.version == source["version"]))
                self.assertIsNotNone(original)
                self.assertIsNotNone(historical)
                self.assertNotEqual(original.id, historical.id)
                self.assertEqual(original.content_sha256, historical.content_sha256)
        finally:
            with SessionLocal.begin() as session:
                historical = session.scalar(select(SourceDocument).where(SourceDocument.version == source["version"]))
                if historical is not None:
                    session.delete(historical)

class ExtractionTests(unittest.TestCase):
    def test_image_only_pdf_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "blank.pdf"
            writer = PdfWriter()
            writer.add_blank_page(width=300, height=300)
            with path.open("wb") as file:
                writer.write(file)
            with self.assertRaisesRegex(ValueError, "OCR is required"):
                extract_pdf(path, {"page_start": 1, "page_end": 1, "article_headings": True})

    def test_scanned_page_with_image_uses_ocr_and_preserves_page_number(self) -> None:
        fake_pages = [
            SimpleNamespace(extract_text=lambda: "Page 1 text " * 10, images=[]),
            SimpleNamespace(extract_text=lambda: "", images=[SimpleNamespace(name="Im1.jpg", data=b"fake-img")]),
            SimpleNamespace(extract_text=lambda: "", images=[]),
        ]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "mixed.pdf"
            path.write_bytes(b"%PDF-1.4\n")
            with patch("app.ingest.PdfReader") as reader_cls, patch(
                "app.ingest._ocr_page_images",
                return_value="Concernant les obligations de déclaration prévues à l'article 270 du CGI.",
            ):
                reader_cls.return_value.pages = fake_pages
                excerpts = extract_pdf(path, {"page_start": 1, "page_end": 3, "article_headings": False})
        self.assertEqual([e.page for e in excerpts], [1, 2])
        self.assertIn("article 270 du CGI", excerpts[1].body)


if __name__ == "__main__":
    unittest.main()
