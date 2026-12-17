"""Regression tests for abstention and corpus retrieval."""

import unittest
from unittest.mock import patch

from app.chat import ChatRequest, answer, retrieve


class RelevanceTests(unittest.TestCase):
    def test_generic_tax_term_does_not_make_irrelevant_excerpt_sufficient(self) -> None:
        row = {"article": "Article 99", "lexical": 0.2, "semantic": 0.41}
        with patch("app.chat.embed_query", return_value=[0.0] * 384), patch("app.chat.SessionLocal") as session:
            session.return_value.__enter__.return_value.execute.return_value.mappings.return_value.all.return_value = [row]
            result = retrieve("Quel est le taux de TVA sur les chats en 2026 ?", 2026)
        self.assertEqual(result, [])

    def test_scope_question_prioritizes_scope_article(self) -> None:
        rows = [
            {"article": "Article 91", "lexical": 0.2, "semantic": 0.54},
            {"article": "Article 87", "lexical": 0.1, "semantic": 0.51},
        ]
        with patch("app.chat.embed_query", return_value=[0.0] * 384), patch("app.chat.SessionLocal") as session:
            session.return_value.__enter__.return_value.execute.return_value.mappings.return_value.all.return_value = rows
            result = retrieve("Les importations relèvent-elles de la TVA en 2026 ?", 2026)
        self.assertEqual(result[0]["article"], "Article 87")

    def test_explicit_article_excludes_unrelated_and_prefers_body_over_toc(self) -> None:
        rows = [
            {"article": "Article 122", "page": 749, "edition_year": 2026, "body": "ARTICLE 122.- LIQUIDATION .......... 207", "lexical": 0.1, "semantic": 0.8},
            {"article": "Article 121", "page": 206, "edition_year": 2026, "body": "Article 121.- Fait générateur", "lexical": 0.2, "semantic": 0.9},
            {"article": "Article 122", "page": 206, "edition_year": 2026, "body": "Article 122.- Liquidation La taxe est liquidée.", "lexical": 0.1, "semantic": 0.6},
        ]
        with patch("app.chat.embed_query", return_value=[0.0] * 384), patch("app.chat.SessionLocal") as session:
            session.return_value.__enter__.return_value.execute.return_value.mappings.return_value.all.return_value = rows
            result = retrieve("c’est quoi l’article 122 ?", None)
        self.assertEqual([row["article"] for row in result], ["Article 122", "Article 122"])
        self.assertEqual(result[0]["page"], 206)

    def test_absent_article_does_not_fallback_to_semantic_hits(self) -> None:
        row = {"article": "Article 121", "page": 206, "edition_year": 2026, "body": "Article 121.- Fait générateur", "lexical": 0.2, "semantic": 0.85}
        with patch("app.chat.embed_query", return_value=[0.0] * 384), patch("app.chat.SessionLocal") as session:
            session.return_value.__enter__.return_value.execute.return_value.mappings.return_value.all.return_value = [row]
            result = retrieve("c'est quoi l'article 9999 ?", None)
        self.assertEqual(result, [])

    def test_law_reference_requires_exact_law_number(self) -> None:
        row = {"article": None, "page": 10, "edition_year": 2026, "title": "CGI", "version": "2026", "body": "Loi 17-880 non pertinente", "lexical": 0.2, "semantic": 0.8}
        with patch("app.chat.embed_query", return_value=[0.0] * 384), patch("app.chat.SessionLocal") as session:
            session.return_value.__enter__.return_value.execute.return_value.mappings.return_value.all.return_value = [row]
            result = retrieve("c’est quoi la loi 17-88 ?", None)
        self.assertEqual(result, [])

    def test_vat_deductibility_returns_general_rule_and_exclusions(self) -> None:
        vat_rows = [
            {"id": 1, "article": "Article 101", "page": 185, "edition_year": 2026, "body": "Article 101.- Règle générale...", "lexical": 1.0, "semantic": 1.0},
            {"id": 2, "article": "Article 106", "page": 194, "edition_year": 2026, "body": "Article 106.- Opérations exclues du droit à déduction...", "lexical": 1.0, "semantic": 1.0},
            {"id": 3, "article": "Article 102", "page": 186, "edition_year": 2026, "body": "Article 102.- Régime des biens amortissables...", "lexical": 1.0, "semantic": 1.0},
        ]
        with patch("app.chat.embed_query", return_value=[0.0] * 384), patch("app.chat.SessionLocal") as session:
            session.return_value.__enter__.return_value.execute.return_value.mappings.return_value.all.return_value = vat_rows
            result = retrieve("c'est quoi la condition de deductibile de tva 2026", 2026)
        self.assertEqual([r["article"] for r in result], ["Article 101", "Article 106", "Article 102"])


if __name__ == "__main__":
    unittest.main()
