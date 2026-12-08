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
from unittest.mock import patch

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
        body = h.json()
        self.assertFalse(body["stores_requests"])
        self.assertEqual(body["ai_provider"], "gemini")
        self.assertTrue(bool(body["ai_model"]))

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

        empty_res = self.client.post(
            "/api/clarify",
            json={
                "original_text": "Build a restaurant website.",
                "question_category": "Budget",
                "question_text": "What is your budget range?",
                "client_answer": "   ",
            },
        )
        self.assertEqual(empty_res.status_code, 400)

        huge_res = self.client.post(
            "/api/clarify",
            json={
                "original_text": "Build a restaurant website.",
                "question_category": "Budget",
                "question_text": "What is your budget range?",
                "client_answer": "x" * 2001,
            },
        )
        self.assertEqual(huge_res.status_code, 413)

    def test_conflict_dual_evidence_and_evidencelock(self) -> None:
        text = "Build an online store with shopping cart. Include payments. Remove payments."
        res = self.client.post("/api/review", json={"text": text})
        self.assertEqual(res.status_code, 200)
        data = res.json()
        conflict_findings = [
            f for f in data["findings"] if "conflicting" in f["title"].lower()
        ]
        self.assertEqual(len(conflict_findings), 1)
        cf = conflict_findings[0]
        self.assertEqual(cf["label"], "Unclear")
        self.assertIsNotNone(cf["evidence"])
        self.assertGreaterEqual(len(cf["additional_evidence"]), 1)
        for sp in [cf["evidence"], *cf["additional_evidence"]]:
            self.assertEqual(text[sp["start"] : sp["end"]], sp["quote"])
        self.assertIn("Include payments", cf["detail"])
        self.assertIn("Remove payments", cf["detail"])

    def test_boundary_max_length_special_chars_and_determinism(self) -> None:
        # Exact max-length boundary (10,000 chars) should succeed
        base = "Build a user-friendly website with online booking. Budget is $1,500. "
        max_text = base + ("a" * (settings.MAX_REQUEST_CHARS - len(base)))
        self.assertEqual(len(max_text), settings.MAX_REQUEST_CHARS)
        max_res = self.client.post("/api/review", json={"text": max_text})
        self.assertEqual(max_res.status_code, 200)

        # Empty string -> 422
        empty_res = self.client.post("/api/review", json={"text": ""})
        self.assertEqual(empty_res.status_code, 422)

        # Special characters & HTML injection safety + repeated requirement deduplication
        special_text = (
            "Build a <script>alert(1)</script> website with online booking & café menu! "
            "Need online booking again. Affordable budget & user-friendly layout. 🚀"
        )
        r1 = self.client.post("/api/review", json={"text": special_text})
        r2 = self.client.post("/api/review", json={"text": special_text})
        self.assertEqual(r1.status_code, 200)
        self.assertEqual(r1.json(), r2.json())
        d = r1.json()
        self.assertEqual(d["original_text"], special_text)
        self.assertEqual(len(d["scope_radar"]["categories"]), 8)

        # Deduplicated online booking in checklist
        booking_items = [c for c in d["checklist"] if "booking" in c["task"].lower()]
        self.assertEqual(len(booking_items), 1)

        # Subjective terms ("Affordable", "user-friendly") flagged Unclear with exact EvidenceLock
        unclear_quotes = [
            f["evidence"]["quote"].lower()
            for f in d["findings"]
            if f["label"] == "Unclear" and f["evidence"] is not None
        ]
        self.assertIn("affordable", unclear_quotes)
        self.assertIn("user-friendly", unclear_quotes)
        for f in d["findings"]:
            if f["evidence"] is not None:
                ev = f["evidence"]
                self.assertEqual(special_text[ev["start"] : ev["end"]], ev["quote"])

    def test_ai_fallback_on_provider_error(self) -> None:
        with patch.object(settings, "AI_API_KEY", "test-key"), patch.object(
            settings, "AI_PROVIDER", "gemini"
        ), patch("app.ai_step._call_gemini_api", side_effect=TimeoutError("timeout")):
            res = self.client.post(
                "/api/review",
                json={"text": "Build a modern website for my cafe.", "use_ai": True},
            )
        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertFalse(body["metadata"]["ai_used"])
        self.assertEqual(body["metadata"]["ai_status"], "fallback_to_rules")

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

    def test_ai_active_with_mocked_gemini_and_dedup(self) -> None:
        sample_text = "Build a modern website for my cafe with table reservations and loyalty cards."
        mock_candidates = [
            {
                "category": "Features & Scope",
                "label": "Confirmed",
                "polarity": "required",
                "title": "Loyalty cards",
                "detail": "Support customer loyalty cards",
                "quote": "loyalty cards",
            },
            {
                "category": "Unknown Category",
                "label": "Confirmed",
                "polarity": "required",
                "title": "Duplicate loyalty",
                "detail": "Duplicate quote should be skipped",
                "quote": "loyalty cards",
            },
            {
                "category": "Features & Scope",
                "label": "Confirmed",
                "polarity": "required",
                "title": "Invented auth",
                "detail": "Invented quote should be rejected",
                "quote": "OAuth login",
            },
        ]
        with patch.object(settings, "AI_API_KEY", "test-key"), patch.object(
            settings, "AI_PROVIDER", "gemini"
        ), patch("app.ai_step._call_gemini_api", return_value=mock_candidates):
            res = self.client.post(
                "/api/review",
                json={"text": sample_text, "use_ai": True},
            )
        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertTrue(body["metadata"]["ai_used"])
        self.assertEqual(body["metadata"]["ai_status"], "active")
        self.assertEqual(len(body["ai_suggestions"]), 1)
        suggestion = body["ai_suggestions"][0]
        self.assertEqual(suggestion["evidence"]["quote"], "loyalty cards")
        self.assertEqual(
            sample_text[suggestion["evidence"]["start"] : suggestion["evidence"]["end"]],
            "loyalty cards",
        )
        self.assertTrue(suggestion["needs_review"])

    def test_round1_example_and_question_priority_order(self) -> None:
        text = "Build a modern website quickly"
        res = self.client.post("/api/review", json={"text": text})
        self.assertEqual(res.status_code, 200)
        data = res.json()

        unclear_quotes = {
            f["evidence"]["quote"].lower()
            for f in data["findings"]
            if f["label"] == "Unclear" and f["evidence"] is not None
        }
        self.assertIn("modern", unclear_quotes)
        self.assertIn("quickly", unclear_quotes)

        priorities = [q["priority"] for q in data["questions"]]
        self.assertIn("High", priorities)
        self.assertIn("Medium", priorities)
        self.assertIn("Low", priorities)
        rank = {"High": 0, "Medium": 1, "Low": 2}
        self.assertEqual(priorities, sorted(priorities, key=lambda p: rank[p]))


if __name__ == "__main__":
    unittest.main()
