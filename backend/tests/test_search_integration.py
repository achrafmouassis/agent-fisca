"""Search behavior against the isolated database of official imported excerpts."""

import os
import unittest

from app.chat import ChatRequest, answer, retrieve
from app.config import settings


class SearchIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        test_url = os.getenv("FISCALAI_TEST_DATABASE_URL")
        if not test_url or settings.database_url != test_url:
            raise unittest.SkipTest("Set FISCALAI_TEST_DATABASE_URL to the isolated DATABASE_URL")

    def test_paraphrase_finds_scope_article(self) -> None:
        rows = retrieve(
            "En 2026, une activité artisanale exercée au Maroc entre-t-elle dans le champ de la taxe sur la valeur ajoutée ?",
            2026,
        )
        self.assertTrue(rows)
        self.assertEqual(rows[0]["article"], "Article 87")
        self.assertEqual(rows[0]["page"], 143)

    def test_importation_scope_uses_article_87(self) -> None:
        result = answer(ChatRequest(question="Les importations au Maroc relèvent-elles de la TVA en 2026 ?"))
        self.assertEqual(result.status, "answer")
        self.assertEqual(result.citations[0].article, "Article 87")

    def test_uncovered_year_and_irrelevant_product_abstain(self) -> None:
        self.assertEqual(retrieve("Quel est le taux de TVA sur les livres en 2025 ?", 2025), [])
        result = answer(ChatRequest(question="Quel est le taux de TVA sur les chats en 2026 ?"))
        self.assertEqual(result.status, "insufficient_sources")
        self.assertEqual(result.citations, [])

    def test_unknown_effective_dates_are_not_invented(self) -> None:
        rows = retrieve("En 2026, quelles opérations sont soumises à la TVA selon l'article 87 ?", 2026)
        self.assertTrue(rows)
        self.assertIsNone(rows[0]["effective_from"])
        self.assertIsNone(rows[0]["effective_until"])

    def test_corporate_rate_retrieves_base_and_transition(self) -> None:
        rows = retrieve("Quel taux d'IS pour un bénéfice net de 2 millions de dirhams en 2026 ?", 2026)
        self.assertEqual((rows[0]["article"], rows[0]["page"]), ("Article 19", 49))
        self.assertIn(("Article 247", 476), {(row["article"], row["page"]) for row in rows})

    def test_personal_income_tax_is_in_scope(self) -> None:
        rows = retrieve("En 2026, quel barème de l'IR figure à l'article 73 ?", 2026)
        self.assertTrue(rows)
        self.assertEqual(rows[0]["article"], "Article 73")

    def test_article_122_identified_without_year(self) -> None:
        result = answer(ChatRequest(question="c’est quoi l’article 122 ?"))
        self.assertEqual(result.status, "answer")
        self.assertEqual(result.citations[0].article, "Article 122")
        self.assertEqual(result.citations[0].page, 206)

    def test_ambiguous_and_absent_legal_references(self) -> None:
        law_122 = answer(ChatRequest(question="c’est quoi la loi 122 ?"))
        self.assertEqual(law_122.status, "needs_clarification")
        self.assertEqual(law_122.citations, [])

        bare_122 = answer(ChatRequest(question="c'est quoi 122 ?"))
        self.assertEqual(bare_122.status, "needs_clarification")
        self.assertEqual(bare_122.citations, [])

        law_17_88 = answer(ChatRequest(question="c’est quoi la loi 17-88 ?"))
        self.assertEqual(law_17_88.status, "insufficient_sources")
        self.assertEqual(law_17_88.citations, [])
        self.assertIn("17-88", law_17_88.text)

        absent_art = answer(ChatRequest(question="c'est quoi l'article 9999 ?"))
        self.assertEqual(absent_art.status, "insufficient_sources")
        self.assertEqual(absent_art.citations, [])

    def test_identification_vs_applicability_with_article(self) -> None:
        ident = answer(ChatRequest(question="Que prévoit l'article 87 ?"))
        self.assertEqual(ident.status, "answer")
        self.assertEqual(ident.citations[0].article, "Article 87")

        app = answer(ChatRequest(question="L'article 87 s'applique-t-il à mon activité commerciale ?"))
        self.assertEqual(app.status, "needs_clarification")
        self.assertEqual(app.citations, [])

    def test_vat_deductibility_2026_covers_general_rule_and_exclusions(self) -> None:
        rows = retrieve("c'est quoi la condition de deductibile de tva 2026", 2026)
        articles = {row["article"] for row in rows}
        self.assertIn("Article 101", articles)
        self.assertIn("Article 106", articles)

    def test_doc_and_accounting_law_retrieval(self) -> None:
        doc_res = answer(ChatRequest(question="Que dit l'article 230 du DOC sur les contrats ?"))
        self.assertEqual(doc_res.status, "answer")
        self.assertEqual(doc_res.citations[0].domain, "civil")

        acc_res = answer(ChatRequest(question="Que prévoit la loi 44-03 sur les obligations comptables ?"))
        self.assertEqual(acc_res.status, "answer")
        self.assertEqual(acc_res.citations[0].domain, "comptable")


if __name__ == "__main__":
    unittest.main()
