"""Synthetic rows here are isolated from the production corpus manifest."""

import unittest
from datetime import date
from unittest.mock import patch

from app.chat import ChatRequest, ModelOutput, answer, build_prompt, detect_domains, effective_chat_provider, parse_legal_reference
from app.config import settings


ROW = {
    "id": 1,
    "body": "Synthetic test excerpt for a VAT retrieval check.",
    "article": "Article 1",
    "page": 7,
    "title": "Synthetic test document",
    "official_url": "https://example.test/source.pdf",
    "version": "test",
    "edition_year": 2026,
    "effective_from": None,
    "effective_until": None,
}


class ChatTests(unittest.TestCase):
    def test_edition_question_prompt_distinguishes_effective_date(self) -> None:
        prompt = build_prompt(
            "En 2026, quels taux de TVA figurent à l'article 99 ?",
            {"E1": {**ROW, "body": "Article 99.- A.- 20 % ; B.- 10 %."}},
        )
        self.assertIn("Décris les dispositions écrites", prompt)
        self.assertIn("sans conclure sur leur date d'application", prompt)
        self.assertIn("[E1] Synthetic test document", prompt)
        self.assertIn("Article 99.- A.- 20 % ; B.- 10 %.", prompt)

    def test_year_is_required(self) -> None:
        result = answer(ChatRequest(question="Quel régime de TVA s'applique à mon entreprise ?"))
        self.assertEqual(result.status, "needs_clarification")

    def test_general_fiscal_questions_use_the_2026_corpus(self) -> None:
        questions = (
            "Quels sont les taux de l'IS selon le bénéfice net et le type de société ? Citez l'article du CGI.",
            "Comment calcule-t-on l'IR sur les revenus salariaux ? Donnez un exemple chiffré.",
            "Quels sont les taux de TVA en vigueur et quelles opérations sont exonérées ?",
            "Comment calcule-t-on la TVA à payer (TVA collectée moins TVA déductible) ?",
            "Quel est le régime fiscal de l'auto-entrepreneur ?",
            "Quelle est la différence entre le régime du résultat net réel, le résultat net simplifié et le régime forfaitaire ?",
        )
        for question in questions:
            with self.subTest(question=question), patch("app.chat.retrieve", return_value=[ROW]) as search, patch.object(settings, "chat_provider", "extractive"):
                response = answer(ChatRequest(question=question))
                search.assert_called_once_with(question, 2026)
                self.assertEqual(response.status, "answer")
                self.assertIn("2026", response.text)

    def test_unrelated_question_stays_out_of_scope(self) -> None:
        result = answer(ChatRequest(question="Quel temps fera-t-il à Rabat en 2026 ?"))
        self.assertEqual(result.status, "insufficient_sources")

    def test_is_rate_requires_profit_not_just_revenue(self) -> None:
        result = answer(ChatRequest(question="Quel taux d'IS pour un CA supérieur à 1M en 2026 ?"))
        self.assertEqual(result.status, "needs_clarification")
        self.assertIn("bénéfice net", result.text)
        without_year = answer(ChatRequest(question="Quel taux d'IS pour un CA supérieur à 1M ?"))
        self.assertEqual(without_year.status, "needs_clarification")
        self.assertIn("exercice", without_year.text)
        self.assertIn("bénéfice net", without_year.text)

    def test_unknown_model_reference_is_displayed_without_citation(self) -> None:
        with patch("app.chat.retrieve", return_value=[ROW]), patch.object(settings, "chat_provider", "gemini"), patch.object(settings, "gemini_api_key", "test-only-key"), patch.object(settings, "gemini_model", "gemini-3.1-flash-lite"), patch(
            "app.chat.gemini_answer", return_value=ModelOutput(text="Unverified", source_ids=["E99"])
        ):
            result = answer(ChatRequest(question="Quelle TVA en 2026 pour une opération ?"))
        self.assertEqual(result.status, "answer")
        self.assertTrue(result.unverified)
        self.assertEqual(result.text, "Réponse non vérifiée : Unverified")
        self.assertEqual(result.citations, [])

    def test_citation_uses_stored_metadata(self) -> None:
        with patch("app.chat.retrieve", return_value=[ROW]), patch.object(settings, "chat_provider", "gemini"), patch.object(settings, "gemini_api_key", "test-only-key"), patch.object(settings, "gemini_model", "gemini-3.1-flash-lite"), patch(
            "app.chat.gemini_answer", return_value=ModelOutput(text="Test answer", source_ids=["E1"])
        ):
            result = answer(ChatRequest(question="Quelle TVA en 2026 pour une opération ?"))
        self.assertEqual(result.status, "answer")
        self.assertFalse(result.unverified)
        self.assertEqual(result.citations[0].url, "https://example.test/source.pdf#page=7")
        self.assertEqual(result.citations[0].article, "Article 1")
        self.assertEqual(result.citations[0].domain, "fiscal")

    def test_null_gemini_model_falls_back_to_extractive_mode(self) -> None:
        with patch.object(settings, "chat_provider", "gemini"), patch.object(settings, "gemini_api_key", "test-only-key"), patch.object(settings, "gemini_model", "null"):
            self.assertEqual(effective_chat_provider(), "extractive")
            with patch("app.chat.retrieve", return_value=[ROW]):
                result = answer(ChatRequest(question="Quelle TVA en 2026 pour une opération ?"))
        self.assertEqual(result.status, "answer")
        self.assertEqual(result.mode, "extractive")
        self.assertTrue(result.simulated)
        self.assertIn("Mode extractif local", result.text)
        self.assertEqual(len(result.citations), 1)

    def test_domain_detection_covers_fiscal_accounting_commercial_civil(self) -> None:
        self.assertEqual(detect_domains("Quelles conditions de déductibilité de la TVA en 2026 ?"), ["fiscal"])
        self.assertEqual(detect_domains("Que prévoit la loi 44-03 sur les obligations comptables ?"), ["comptable"])
        self.assertEqual(detect_domains("Que dit le DOC sur la force obligatoire des contrats ?"), ["civil"])
        self.assertEqual(detect_domains("Code de commerce sur le fonds de commerce"), ["commercial"])
        self.assertEqual(detect_domains("Obligations comptables et TVA d'un commerçant"), ["fiscal", "comptable", "commercial"])

    def test_partial_year_effective_date_asks_for_context(self) -> None:
        row = {**ROW, "effective_from": date(2026, 7, 1)}
        with patch("app.chat.retrieve", return_value=[row]):
            result = answer(ChatRequest(question="Quelle TVA en 2026 pour une opération ?"))
        self.assertEqual(result.status, "needs_clarification")

    def test_parse_legal_reference_distinguishes_article_law_and_bare_number(self) -> None:
        article_ref = parse_legal_reference("c’est quoi l’article 122 ?")
        self.assertIsNotNone(article_ref)
        self.assertEqual(article_ref.kind, "article")
        self.assertEqual(article_ref.article, "Article 122")
        self.assertFalse(article_ref.ambiguous)

        law_122 = parse_legal_reference("c’est quoi la loi 122 ?")
        self.assertIsNotNone(law_122)
        self.assertEqual(law_122.kind, "law")
        self.assertEqual(law_122.law_number, "122")
        self.assertTrue(law_122.ambiguous)

        law_17_88 = parse_legal_reference("c’est quoi la loi 17-88 ?")
        self.assertIsNotNone(law_17_88)
        self.assertEqual(law_17_88.kind, "law")
        self.assertEqual(law_17_88.law_number, "17-88")
        self.assertFalse(law_17_88.ambiguous)

        article_in_law = parse_legal_reference("c'est quoi l'article 2 de la loi 17-88 ?")
        self.assertIsNotNone(article_in_law)
        self.assertEqual(article_in_law.kind, "law")
        self.assertEqual(article_in_law.law_number, "17-88")

        bare_num = parse_legal_reference("c'est quoi 122 ?")
        self.assertIsNotNone(bare_num)
        self.assertEqual(bare_num.kind, "bare_number")
        self.assertTrue(bare_num.ambiguous)

    def test_article_identification_does_not_require_year(self) -> None:
        row = {**ROW, "article": "Article 122", "page": 206, "body": "Article 122.- Liquidation La taxe est liquidée."}
        with patch("app.chat.retrieve", return_value=[row]) as mock_retrieve, patch.object(settings, "chat_provider", "demo"):
            result = answer(ChatRequest(question="c’est quoi l’article 122 ?"))
        mock_retrieve.assert_called_once_with("c’est quoi l’article 122 ?", None)
        self.assertEqual(result.status, "answer")
        self.assertEqual(result.citations[0].article, "Article 122")
        self.assertEqual(result.citations[0].page, 206)

    def test_ambiguous_law_and_bare_number_ask_clarification_without_equating_to_article(self) -> None:
        with patch("app.chat.retrieve") as mock_retrieve:
            law_res = answer(ChatRequest(question="c’est quoi la loi 122 ?"))
            bare_res = answer(ChatRequest(question="c'est quoi 122 ?"))
        mock_retrieve.assert_not_called()
        self.assertEqual(law_res.status, "needs_clarification")
        self.assertEqual(law_res.citations, [])
        self.assertIn("article 122", law_res.text)
        self.assertIn("domaine", law_res.text)
        self.assertEqual(bare_res.status, "needs_clarification")
        self.assertEqual(bare_res.citations, [])
        self.assertIn("article", bare_res.text)
        self.assertIn("loi", bare_res.text)

    def test_absent_law_and_absent_article_return_insufficient_sources(self) -> None:
        with patch("app.chat.retrieve", return_value=[]):
            law_res = answer(ChatRequest(question="c’est quoi la loi 17-88 ?"))
            art_res = answer(ChatRequest(question="c'est quoi l'article 9999 ?"))
        self.assertEqual(law_res.status, "insufficient_sources")
        self.assertEqual(law_res.citations, [])
        self.assertIn("17-88", law_res.text)
        self.assertEqual(art_res.status, "insufficient_sources")
        self.assertEqual(art_res.citations, [])
        self.assertIn("9999", art_res.text)

    def test_applicability_with_reference_still_requires_year_and_is_profit_rule(self) -> None:
        app_res = answer(ChatRequest(question="L'article 122 s'applique-t-il à mon importation ?"))
        self.assertEqual(app_res.status, "needs_clarification")
        self.assertIn("année", app_res.text)
        is_res = answer(ChatRequest(question="Selon l'article 19, quel taux d'IS pour un CA de 2M en 2026 ?"))
        self.assertEqual(is_res.status, "needs_clarification")
        self.assertIn("bénéfice net", is_res.text)


if __name__ == "__main__":
    unittest.main()
