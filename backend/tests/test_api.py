"""API contract and controlled provider failures using isolated synthetic rows."""

import unittest
from datetime import date
from unittest.mock import patch

from fastapi.testclient import TestClient
from google.genai import errors

from app.config import settings
from app.main import app


ROW = {
    "id": 11, "body": "Synthetic VAT excerpt for API verification.", "article": "Article 1", "page": 7,
    "title": "Synthetic test document", "official_url": "https://example.test/source.pdf",
    "version": "test", "edition_year": 2026, "effective_from": None, "effective_until": None,
}
QUESTION = "Quelle TVA en 2026 pour cette opération ?"


class ApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.client = TestClient(app)

    def post(self, question: str = QUESTION):
        return self.client.post("/api/chat", json={"question": question})

    def test_demo_answer_has_reconstructed_citation(self) -> None:
        with patch("app.chat.retrieve", return_value=[ROW]), patch.object(settings, "chat_provider", "extractive"):
            response = self.post()
        data = response.json()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(data["status"], "answer")
        self.assertTrue(data["simulated"])
        self.assertEqual(data["mode"], "extractive")
        self.assertEqual(data["citations"][0]["url"], "https://example.test/source.pdf#page=7")

    def test_ambiguity_and_uncovered_year(self) -> None:
        self.assertEqual(self.post("Quel est le taux de TVA ?").json()["status"], "needs_clarification")
        self.assertEqual(self.post("Quel est le taux de TVA en 2026 ?").json()["status"], "needs_clarification")
        self.assertEqual(self.post("Quelle TVA en 2024 ou 2026 pour cette opération ?").json()["status"], "needs_clarification")
        with patch("app.chat.retrieve", return_value=[]):
            self.assertEqual(self.post("Quelle TVA en 2025 pour cette opération ?").json()["status"], "insufficient_sources")

    def test_out_of_scope_and_validation(self) -> None:
        self.assertEqual(self.post("Quel temps fera-t-il à Rabat en 2026 ?").json()["status"], "insufficient_sources")
        self.assertEqual(self.post("        ").status_code, 422)

    def test_foreign_tax_question_explains_the_scope_without_searching(self) -> None:
        with patch("app.chat.retrieve") as search:
            result = self.post("Quel est le taux normal de TVA en France en 2026 ?").json()
        search.assert_not_called()
        self.assertEqual(result["status"], "insufficient_sources")
        self.assertIn("marocain", result["text"])

    def test_comparison_returns_citations_from_both_editions(self) -> None:
        old = {**ROW, "id": 10, "edition_year": 2025}
        with patch("app.chat.retrieve_comparison", return_value=[old, ROW]) as search, patch.object(settings, "chat_provider", "extractive"):
            question = "Qu'est-ce qui change dans le CGI 2026 par rapport à 2025 ?"
            result = self.post(question).json()
        search.assert_called_once_with(question, [2025, 2026], None)
        self.assertEqual(result["status"], "answer")
        self.assertEqual([citation["edition_year"] for citation in result["citations"]], [2025, 2026])

    def test_legal_reference_endpoints(self) -> None:
        article_row = {**ROW, "article": "Article 122", "page": 206, "body": "Article 122.- Liquidation"}
        with patch("app.chat.retrieve", return_value=[article_row]), patch.object(settings, "chat_provider", "demo"):
            found = self.post("c’est quoi l’article 122 ?").json()
        self.assertEqual(found["status"], "answer")
        self.assertEqual(found["citations"][0]["article"], "Article 122")

        with patch("app.chat.retrieve") as mock_retrieve:
            ambiguous_law = self.post("c’est quoi la loi 122 ?").json()
            ambiguous_num = self.post("c'est quoi 122 ?").json()
        mock_retrieve.assert_not_called()
        self.assertEqual(ambiguous_law["status"], "needs_clarification")
        self.assertEqual(ambiguous_num["status"], "needs_clarification")

        with patch("app.chat.retrieve", return_value=[]):
            absent_law = self.post("c’est quoi la loi 17-88 ?").json()
        self.assertEqual(absent_law["status"], "insufficient_sources")
        self.assertIn("17-88", absent_law["text"])

    def test_is_revenue_question_needs_clarification(self) -> None:
        result = self.post("Quel taux d'IS pour un CA supérieur à 1M en 2026 ?").json()
        self.assertEqual(result["status"], "needs_clarification")
        self.assertIn("bénéfice net", result["text"])

    def test_known_partial_period_needs_date(self) -> None:
        row = {**ROW, "effective_from": date(2026, 7, 1)}
        with patch("app.chat.retrieve", return_value=[row]), patch.object(settings, "chat_provider", "extractive"):
            self.assertEqual(self.post().json()["status"], "needs_clarification")
            self.assertEqual(self.post("Quelle TVA en juin 2026 pour cette opération ?").json()["status"], "insufficient_sources")
            self.assertEqual(self.post("Quelle TVA en août 2026 pour cette opération ?").json()["status"], "answer")

    def test_unknown_citation_displays_unverified_text(self) -> None:
        from app.chat import ModelOutput
        with patch("app.chat.retrieve", return_value=[ROW]), patch.object(settings, "chat_provider", "gemini"), patch.object(settings, "gemini_api_key", "test-only-key"), patch.object(settings, "gemini_model", "gemini-3.1-flash-lite"), patch("app.chat.gemini_answer", return_value=ModelOutput(text="Unverified", source_ids=["E99"])):
            result = self.post().json()
        self.assertEqual(result["status"], "answer")
        self.assertTrue(result["unverified"])
        self.assertEqual(result["text"], "Réponse non vérifiée : Unverified")
        self.assertEqual(result["citations"], [])
        self.assertFalse(result["simulated"])

    def test_missing_citation_displays_unverified_text(self) -> None:
        from app.chat import ModelOutput
        with patch("app.chat.retrieve", return_value=[ROW]), patch.object(settings, "chat_provider", "gemini"), patch.object(settings, "gemini_api_key", "test-only-key"), patch.object(settings, "gemini_model", "gemini-3.1-flash-lite"), patch("app.chat.gemini_answer", return_value=ModelOutput(text="Unverified", source_ids=[])):
            result = self.post().json()
        self.assertEqual(result["status"], "answer")
        self.assertTrue(result["unverified"])
        self.assertEqual(result["citations"], [])

    def test_invalid_model_output_is_controlled(self) -> None:
        with patch("app.chat.retrieve", return_value=[ROW]), patch.object(settings, "chat_provider", "gemini"), patch.object(settings, "gemini_api_key", "test-only-key"), patch.object(settings, "gemini_model", "gemini-3.1-flash-lite"), patch("app.chat.genai.Client") as client:
            client.return_value.__enter__.return_value.models.generate_content.return_value.text = "{invalid json"
            self.assertEqual(self.post().json()["status"], "insufficient_sources")

    def test_timeout_and_quota_fallback(self) -> None:
        with patch("app.chat.retrieve", return_value=[ROW]), patch.object(settings, "chat_provider", "gemini"), patch.object(settings, "gemini_api_key", "test-only-key"), patch.object(settings, "gemini_model", "gemini-3.1-flash-lite"), patch("app.chat.genai.Client") as client:
            call = client.return_value.__enter__.return_value.models.generate_content
            call.side_effect = TimeoutError()
            self.assertEqual(self.post().status_code, 504)
            call.side_effect = errors.APIError(429, {"error": {"message": "quota"}})
            response = self.post()
            self.assertEqual(response.status_code, 200)
            data = response.json()
            self.assertEqual((data["status"], data["mode"]), ("answer", "extractive"))
            self.assertIn("Quota Gemini atteint", data["text"])
            self.assertIn(ROW["body"], data["text"])
            self.assertEqual(data["citations"][0]["url"], "https://example.test/source.pdf#page=7")
            self.assertFalse(data["unverified"])


if __name__ == "__main__":
    unittest.main()
