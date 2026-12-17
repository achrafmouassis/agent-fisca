"""Check demo retrieval and citations against official-source reference cases."""

import json
import os
import unittest

from app.chat import ChatRequest, answer
from app.config import settings
from app.ingest import PROJECT_ROOT


class ReferenceCaseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        test_url = os.getenv("FISCALAI_TEST_DATABASE_URL")
        if not test_url or settings.database_url != test_url:
            raise unittest.SkipTest("Set FISCALAI_TEST_DATABASE_URL to the isolated DATABASE_URL")
        if settings.chat_provider != "demo":
            raise unittest.SkipTest("Reference assertions in this suite apply to demo mode")
        cls.cases = json.loads((PROJECT_ROOT / "corpus" / "reference_cases.json").read_text(encoding="utf-8"))["cases"]

    def test_reference_cases(self) -> None:
        for case in self.cases:
            with self.subTest(case=case["id"]):
                response = answer(ChatRequest(question=case["question"]))
                self.assertEqual(response.status, case["expected_status"])
                if case["expected_status"] == "answer":
                    self.assertTrue(response.simulated)
                    self.assertIn(case["expected_phrase"], response.text)
                    self.assertEqual(response.citations[0].article, case["expected_article"])
                    self.assertEqual(response.citations[0].page, case["expected_page"])
                    self.assertEqual(response.citations[0].edition_year, case["year"])
                else:
                    self.assertEqual(response.citations, [])


if __name__ == "__main__":
    unittest.main()
