"""Round 4 final QA regressions.

Covers the final hardening pass:
- ClarifyLoop input limits and consistent error envelopes
- Irrelevant answers stay review-only and never inflate coverage
- Full demo sample exercises conflict + gaps + exact evidence
- No duplicate conflict findings for overlapping feature patterns
- Export builders contain the original request, per-category coverage,
  unresolved-item warnings, and explicit ClarifyLoop statuses
- Unexpected failures return the standard JSON 500 envelope
"""

import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.config import settings
from app.main import app


class TestRound4Final(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.client = TestClient(app)

    def test_clarify_input_limits_and_error_envelopes(self) -> None:
        text = "Build a restaurant website."
        base_item = {
            "question_category": "Timeline, Budget & Constraints",
            "question_text": "What is your budget range?",
            "client_answer": "Rs 20,000",
        }

        short = self.client.post(
            "/api/clarify",
            json={"original_text": "hey", "clarifications": [base_item]},
        )
        self.assertEqual(short.status_code, 400)
        self.assertEqual(short.json()["error_code"], "INPUT_TOO_SHORT")

        huge = self.client.post(
            "/api/clarify",
            json={
                "original_text": "x" * (settings.MAX_REQUEST_CHARS + 1),
                "clarifications": [base_item],
            },
        )
        self.assertEqual(huge.status_code, 413)
        self.assertEqual(huge.json()["error_code"], "INPUT_TOO_LARGE")

        long_question = dict(base_item, question_text="q" * 501)
        q_res = self.client.post(
            "/api/clarify",
            json={"original_text": text, "clarifications": [long_question]},
        )
        self.assertEqual(q_res.status_code, 413)
        self.assertEqual(q_res.json()["error_code"], "QUESTION_TEXT_TOO_LARGE")

        too_many = self.client.post(
            "/api/clarify",
            json={
                "original_text": text,
                "clarifications": [dict(base_item) for _ in range(51)],
            },
        )
        self.assertEqual(too_many.status_code, 413)
        self.assertEqual(too_many.json()["error_code"], "TOO_MANY_CLARIFICATIONS")

        many = [
            dict(
                base_item,
                question_id=f"q_{idx}",
                client_answer="a" * settings.MAX_ANSWER_CHARS,
            )
            for idx in range(50)
        ]
        payload = self.client.post(
            "/api/clarify",
            json={"original_text": text, "clarifications": many},
        )
        self.assertEqual(payload.status_code, 413)
        self.assertEqual(payload.json()["error_code"], "PAYLOAD_TOO_LARGE")

    def test_irrelevant_answer_needs_review_and_never_inflates(self) -> None:
        text = "Build a restaurant website."
        review = self.client.post("/api/review", json={"text": text}).json()
        budget_q = next(
            q for q in review["questions"] if q["category"] == "Timeline, Budget & Constraints"
        )
        score_before = review["scope_radar"]["overall_score"]

        res = self.client.post(
            "/api/clarify",
            json={
                "original_text": text,
                "clarifications": [
                    {
                        "question_id": budget_q["id"],
                        "question_category": budget_q["category"],
                        "question_text": budget_q["question"],
                        "client_answer": "Blue and green with a modern font.",
                    }
                ],
            },
        )
        self.assertEqual(res.status_code, 200)
        body = res.json()

        self.assertTrue(body["original_text_unchanged"])
        self.assertEqual(body["original_text"], text)
        applied = body["clarification_answers"][0]
        self.assertEqual(applied["status"], "needs_review")
        self.assertFalse(applied["applied_to_brief"])
        self.assertEqual(applied["source"], "user_provided")
        self.assertNotIn("quote", applied)
        self.assertEqual(body["updated_brief"]["budget"], "To be confirmed")
        self.assertEqual(body["summary"]["score_after"], score_before)
        self.assertEqual(body["summary"]["score_before"], score_before)
        self.assertIn(budget_q["id"], {q["id"] for q in body["remaining_questions"]})
        self.assertTrue(
            any(
                item["category"] == "Timeline, Budget & Constraints"
                for item in body["unresolved_decisions"]
            )
        )

    def test_demo_sample_exercises_evidence_conflict_and_gaps(self) -> None:
        samples = self.client.get("/api/samples").json()["samples"]
        demo = next(s for s in samples if s["id"] == "clinic_demo")
        res = self.client.post("/api/review", json={"text": demo["text"]})
        self.assertEqual(res.status_code, 200)
        data = res.json()
        text = data["original_text"]

        labels = [f["label"] for f in data["findings"]]
        self.assertIn("Confirmed", labels)
        self.assertIn("Unclear", labels)
        self.assertIn("Missing", labels)
        self.assertTrue(data["questions"])
        self.assertGreaterEqual(len(data["scope_radar"]["categories"]), 8)

        conflicts = [
            f for f in data["findings"] if "conflicting" in f["title"].lower()
        ]
        self.assertEqual(len(conflicts), 1)
        self.assertIn("online payments", conflicts[0]["title"].lower())
        self.assertEqual(len(conflicts[0]["additional_evidence"]), 1)

        for finding in data["findings"]:
            spans = []
            if finding.get("evidence"):
                spans.append(finding["evidence"])
            spans.extend(finding.get("additional_evidence") or [])
            for span in spans:
                self.assertEqual(text[span["start"] : span["end"]], span["quote"])

    def test_overlapping_feature_patterns_do_not_double_count(self) -> None:
        text = (
            "Include online payments for deposits. "
            "Online payments are not required."
        )
        data = self.client.post("/api/review", json={"text": text}).json()
        conflicts = [
            f for f in data["findings"] if "conflicting" in f["title"].lower()
        ]
        self.assertEqual(len(conflicts), 1)
        self.assertIn("Online payments", conflicts[0]["title"])

    def test_export_builders_include_required_sections_and_statuses(self) -> None:
        js = self.client.get("/static/app.js").text
        for required in (
            "ORIGINAL CLIENT REQUEST (VERBATIM",
            "SCOPERADAR CATEGORY COVERAGE (WEIGHTED)",
            "OPEN ITEMS / UNRESOLVED DECISIONS (NOT CONFIRMED)",
            "CLARIFICATION ANSWER STATUS",
            "Needs Review — recorded but NOT counted as confirmed coverage",
            "Original Client Request (verbatim — never modified)",
            "## Open Items / Unresolved Decisions (Not Confirmed)",
            "## Clarification Answer Status",
            "Not counted as confirmed coverage",
            "Clarification Answer Status",
            "Original Client Request (verbatim &mdash; never modified)",
            "Open Items / Unresolved Decisions (Not Confirmed)",
            "getClarificationStatusRows",
            "clarificationStatuses",
        ):
            self.assertIn(required, js)

        html = self.client.get("/").text
        self.assertIn("clarifyHistoryBox", html)
        self.assertIn("ClarifyLoop", html)

    def test_unexpected_errors_return_json_500_without_leaking_text(self) -> None:
        secret_text = "Build a secret internal restaurant website."
        failing_client = TestClient(app, raise_server_exceptions=False)
        with patch(
            "app.main.run_analysis", side_effect=RuntimeError("boom secret detail")
        ):
            res = failing_client.post("/api/review", json={"text": secret_text})
        self.assertEqual(res.status_code, 500)
        body = res.json()
        self.assertEqual(body["error_code"], "INTERNAL_ERROR")
        self.assertNotIn("boom secret detail", res.text)
        self.assertNotIn(secret_text, res.text)


if __name__ == "__main__":
    unittest.main()
