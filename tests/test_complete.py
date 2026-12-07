"""Complete End-to-End Test Suite for BriefReady (Danish Shaikh - QA & Delivery).

Validates:
- API Contract & Error Handling (Darshan Neve)
- EvidenceLock & ScopeRadar Rules + Labelled Test Set (Darshan Bhoge & Danish Shaikh)
- Same-Origin Static Frontend Serving (Aditya Deshmukh)
- Optional AI EvidenceLock & Fallback
- ClarifyLoop Lite
"""

import json
from pathlib import Path
import unittest

from fastapi.testclient import TestClient

from app.ai_step import validate_ai_candidate
from app.config import settings
from app.main import app


class TestBriefReadyComplete(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.client = TestClient(app)
        labelled_path = Path(__file__).parent / "labelled_requests.json"
        cls.labelled_cases = json.loads(labelled_path.read_text(encoding="utf-8"))

    def test_frontend_static_assets_served(self) -> None:
        root = self.client.get("/")
        self.assertEqual(root.status_code, 200)
        self.assertIn("BriefReady", root.text)

        css = self.client.get("/static/styles.css")
        self.assertEqual(css.status_code, 200)

        js = self.client.get("/static/app.js")
        self.assertEqual(js.status_code, 200)

    def test_health_and_samples(self) -> None:
        h = self.client.get("/api/health")
        self.assertEqual(h.status_code, 200)
        self.assertFalse(h.json()["stores_requests"])

        s = self.client.get("/api/samples")
        self.assertEqual(s.status_code, 200)
        self.assertGreaterEqual(len(s.json()["samples"]), 3)

    def test_oversized_and_short_inputs(self) -> None:
        short_res = self.client.post("/api/review", json={"text": "hey"})
        self.assertEqual(short_res.status_code, 400)

        big_res = self.client.post(
            "/api/review", json={"text": "x" * (settings.MAX_REQUEST_CHARS + 1)}
        )
        self.assertEqual(big_res.status_code, 413)

    def test_labelled_request_suite(self) -> None:
        for case in self.labelled_cases:
            with self.subTest(case=case["id"]):
                res = self.client.post("/api/review", json={"text": case["text"]})
                self.assertEqual(res.status_code, case["expected_status"])
                if case["expected_status"] != 200:
                    continue

                data = res.json()
                self.assertEqual(data["original_text"], case["text"])

                # EvidenceLock invariant on every finding
                for f in data["findings"]:
                    if f["label"] in ("Confirmed", "Unclear"):
                        ev = f["evidence"]
                        self.assertIsNotNone(ev)
                        self.assertEqual(
                            case["text"][ev["start"] : ev["end"]],
                            ev["quote"],
                        )
                    else:
                        self.assertIsNone(f["evidence"])

                checklist_str = " ".join(c["task"].lower() for c in data["checklist"])
                for item in case.get("must_confirm_in_checklist", []):
                    self.assertIn(item.lower(), checklist_str)
                for item in case.get("must_not_be_in_checklist", []):
                    self.assertNotIn(item.lower(), checklist_str)

                exclusions_str = " ".join(data["brief"]["exclusions"]).lower()
                for item in case.get("must_be_in_exclusions", []):
                    self.assertIn(item.lower(), exclusions_str)

                unclear_quotes = " ".join(
                    (f["evidence"]["quote"] if f["evidence"] else f["title"]).lower()
                    for f in data["findings"]
                    if f["label"] == "Unclear"
                )
                for item in case.get("must_have_unclear", []):
                    self.assertIn(item.lower(), unclear_quotes)

                missing_cats = {
                    f["category"]
                    for f in data["findings"]
                    if f["label"] == "Missing"
                }
                for cat in case.get("must_have_missing_categories", []):
                    self.assertIn(cat, missing_cats)

    def test_clarify_loop_lite(self) -> None:
        res = self.client.post(
            "/api/clarify",
            json={
                "original_text": "Build a restaurant website.",
                "question_category": "Budget",
                "question_text": "What is your budget range?",
                "client_answer": "Rs 20,000",
            },
        )
        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertEqual(body["resolved_value"], "Rs 20,000")
        self.assertEqual(body["source"], "user_provided")
        self.assertTrue(body["original_text_unchanged"])

    def test_ai_fallback_and_evidencelock(self) -> None:
        res = self.client.post(
            "/api/review",
            json={"text": "Build a modern website for my cafe.", "use_ai": True},
        )
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["metadata"]["ai_status"], "fallback_to_rules")

        # Hallucinated quote rejected
        self.assertIsNone(
            validate_ai_candidate(
                {"quote": "payment gateway", "category": "Features & Scope"},
                "Build a modern website for my cafe.",
                1,
                set(),
            )
        )


if __name__ == "__main__":
    unittest.main()
