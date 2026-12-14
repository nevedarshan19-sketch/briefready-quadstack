"""Round 3 stabilization regressions for ScopeRadar, ClarifyLoop, and EvidenceLock.

These tests exercise the required project scenarios plus the failure modes that
previously produced inflated coverage or mixed source provenance.
"""

import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.config import settings
from app.main import app


class TestRound3Stabilization(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.client = TestClient(app)

    def _review(self, text: str, use_ai: bool = False) -> dict:
        res = self.client.post(
            "/api/review", json={"text": text, "use_ai": use_ai}
        )
        self.assertEqual(res.status_code, 200, res.text)
        return res.json()

    def _clarify(self, text: str, items: list) -> dict:
        res = self.client.post(
            "/api/clarify",
            json={"original_text": text, "clarifications": items},
        )
        self.assertEqual(res.status_code, 200, res.text)
        return res.json()

    def _assert_evidence_lock(self, text: str, findings: list) -> None:
        for finding in findings:
            if finding["label"] in ("Confirmed", "Unclear"):
                self.assertIsNotNone(finding["evidence"], finding["title"])
                span = finding["evidence"]
                self.assertEqual(text[span["start"] : span["end"]], span["quote"])
                for extra in finding.get("additional_evidence", []):
                    self.assertEqual(
                        text[extra["start"] : extra["end"]], extra["quote"]
                    )
            if finding["label"] == "Missing":
                self.assertIsNone(finding["evidence"], finding["title"])
                self.assertEqual(finding.get("additional_evidence"), [])

    def _assert_radar_math(self, radar: dict) -> None:
        categories = radar["categories"]
        self.assertEqual(len(categories), 8)
        self.assertEqual(sum(c["weight"] for c in categories), 100)
        expected = round(
            sum(c["score"] * c["weight"] for c in categories) / 100
        )
        self.assertEqual(radar["overall_score"], expected)

    def _assert_no_empty_complete(self, radar: dict) -> None:
        for category in radar["categories"]:
            total_decisions = (
                category["confirmed_count"]
                + category["unclear_count"]
                + category["missing_count"]
                + category["excluded_count"]
                + category.get("user_provided_count", 0)
            )
            if category["score"] == 100:
                self.assertGreater(total_decisions, 0, category["category"])
                self.assertTrue(
                    category["confirmed_count"] > 0
                    or category["excluded_count"] > 0
                    or category.get("user_provided_count", 0) > 0,
                    category["category"],
                )

    # ------------------------------------------------------------------
    # Required eight project scenarios
    # ------------------------------------------------------------------
    def test_required_project_scenarios(self) -> None:
        scenarios = {
            "trainer_app": (
                "Launch by next month maybe. Need an iOS and Android app for "
                "personal trainers with workout logs and chat. Do not build a "
                "website or handle billing yet. Keep the UI clean and modern."
            ),
            "ecommerce_with_payments": (
                "Build an online store with product pages, cart, and Razorpay "
                "payment integration. Budget is Rs 80,000. Launch in 6 weeks."
            ),
            "company_site_no_payments": (
                "Build a company website with Home, About, Services, and Contact "
                "pages. No payment system is required."
            ),
            "logo_deliverables": (
                "Design a logo, brand guidelines, and 5 Instagram posts for a "
                "bakery. Budget is Rs 20,000. Deliver by 20 January 2027."
            ),
            "contradictory_platforms": (
                "Need an iOS app for personal trainers. iOS is not required, but "
                "Android is also needed."
            ),
            "vague_deadline_budget": (
                "Build a website with online booking. Launch soon. Budget is "
                "flexible."
            ),
            "explicit_exclusions": (
                "Build an iOS app for personal trainers with chat. No admin "
                "dashboard for now. Do not implement payments."
            ),
            "long_ambiguous": (
                "We need a customer portal for patients. The portal must support "
                "profiles and appointment booking. Patients should not have "
                "profiles. Do not include online payments. Include online payments "
                "for deposits. Launch soon. Budget is flexible. Make it modern."
            ),
        }

        for name, text in scenarios.items():
            with self.subTest(scenario=name):
                data = self._review(text)
                self.assertEqual(data["original_text"], text)
                self._assert_evidence_lock(text, data["findings"])
                self._assert_radar_math(data["scope_radar"])
                self._assert_no_empty_complete(data["scope_radar"])

                questions = [q["question"].lower() for q in data["questions"]]
                self.assertEqual(len(questions), len(set(questions)))
                for question in data["questions"]:
                    self.assertTrue(question["why_it_matters"].strip())

                excluded_titles = {
                    f["title"].lower()
                    for f in data["findings"]
                    if f.get("polarity") == "excluded"
                }
                checklist = " ".join(
                    item["task"].lower() for item in data["checklist"]
                )
                for excluded in excluded_titles:
                    self.assertNotIn(excluded.replace(" excluded", ""), checklist)

        trainer = self._review(scenarios["trainer_app"])
        self.assertEqual(trainer["scope_radar"]["project_type"], "application")
        self.assertIn("website", " ".join(trainer["brief"]["exclusions"]).lower())
        self.assertIn("billing", " ".join(trainer["brief"]["exclusions"]).lower())

        store = self._review(scenarios["ecommerce_with_payments"])
        self.assertEqual(store["scope_radar"]["project_type"], "website")

        company = self._review(scenarios["company_site_no_payments"])
        self.assertTrue(
            any(
                "payment" in f["title"].lower()
                for f in company["findings"]
                if f.get("polarity") == "excluded"
            )
        )

        logo = self._review(scenarios["logo_deliverables"])
        self.assertEqual(logo["scope_radar"]["project_type"], "logo_design")

        conflict = self._review(scenarios["contradictory_platforms"])
        platform_conflicts = [
            f
            for f in conflict["findings"]
            if "conflicting statements" in f["title"].lower()
            and "ios" in f["title"].lower()
        ]
        self.assertTrue(platform_conflicts)
        self.assertGreaterEqual(
            len(platform_conflicts[0]["additional_evidence"]), 1
        )

        vague = self._review(scenarios["vague_deadline_budget"])
        self.assertEqual(vague["brief"]["timeline"], "To be confirmed")
        self.assertEqual(vague["brief"]["budget"], "To be confirmed")

        exclusions = self._review(scenarios["explicit_exclusions"])
        excluded_text = " ".join(exclusions["brief"]["exclusions"]).lower()
        self.assertIn("admin", excluded_text)
        self.assertIn("payment", excluded_text)

    # ------------------------------------------------------------------
    # ScopeRadar accuracy
    # ------------------------------------------------------------------
    def test_empty_categories_never_receive_full_coverage(self) -> None:
        text = "Build a restaurant website."
        data = self._review(text)
        self._assert_no_empty_complete(data["scope_radar"])

        page_question = next(
            q
            for q in data["questions"]
            if "pages" in q["question"].lower()
        )
        item = {
            "question_id": page_question["id"],
            "question_category": page_question["category"],
            "question_text": page_question["question"],
            "client_answer": "Home, Menu, About, Contact",
        }
        clarified = self._clarify(text, [item])
        functional = next(
            c
            for c in clarified["updated_scope_radar"]["categories"]
            if c["category"] == "Functional Requirements"
        )

        # The answer is visible as user-provided coverage, never as 0/0/0.
        self.assertEqual(functional["confirmed_count"], 0)
        self.assertEqual(functional["unclear_count"], 0)
        self.assertEqual(functional["missing_count"], 0)
        self.assertGreaterEqual(functional["user_provided_count"], 1)
        self.assertLess(functional["score"], 100)
        self.assertEqual(functional["status"], "partial")
        self.assertIn("user-provided", functional["coverage_explanation"].lower())
        self.assertNotIn(
            "Functional Requirements", clarified.get("completed_categories", [])
        )
        self.assertEqual(clarified["summary"]["categories_completed"], 1)
        self._assert_no_empty_complete(clarified["updated_scope_radar"])
        self._assert_radar_math(clarified["updated_scope_radar"])

    def test_partial_and_complete_categories_are_distinct(self) -> None:
        text = (
            "Build a restaurant website with online booking. "
            "Budget is Rs 15,000. Launch soon."
        )
        data = self._review(text)
        functional = next(
            c
            for c in data["scope_radar"]["categories"]
            if c["category"] == "Functional Requirements"
        )
        self.assertEqual(functional["status"], "partial")
        self.assertGreater(functional["score"], 0)
        self.assertLess(functional["score"], 100)
        self.assertGreater(functional["confirmed_count"], 0)
        self.assertGreater(functional["missing_count"], 0)
        self.assertIn("incomplete", functional["coverage_explanation"].lower())

        objective = next(
            c
            for c in data["scope_radar"]["categories"]
            if c["category"] == "Objective & Business Goals"
        )
        self.assertEqual(objective["status"], "complete")
        self.assertEqual(objective["score"], 100)
        self.assertGreater(objective["confirmed_count"], 0)

        page_question = next(
            q for q in data["questions"] if "pages" in q["question"].lower()
        )
        login_question = next(
            q for q in data["questions"] if "login" in q["question"].lower()
        )
        clarified = self._clarify(
            text,
            [
                {
                    "question_id": page_question["id"],
                    "question_category": page_question["category"],
                    "question_text": page_question["question"],
                    "client_answer": "Home, Menu, About, Contact",
                },
                {
                    "question_id": login_question["id"],
                    "question_category": login_question["category"],
                    "question_text": login_question["question"],
                    "client_answer": "Customers can browse; staff need a login.",
                },
            ],
        )
        functional_after = next(
            c
            for c in clarified["updated_scope_radar"]["categories"]
            if c["category"] == "Functional Requirements"
        )
        self.assertEqual(functional_after["status"], "complete")
        self.assertEqual(functional_after["score"], 100)
        self.assertGreater(functional_after["confirmed_count"], 0)
        self.assertGreaterEqual(functional_after["score"], functional["score"])

    def test_unclear_categories_are_labelled_unclear(self) -> None:
        text = (
            "Build a modern website for a bakery that feels user-friendly "
            "and launches quickly."
        )
        data = self._review(text)
        unclear = [
            c
            for c in data["scope_radar"]["categories"]
            if c["status"] == "unclear"
        ]
        self.assertTrue(unclear)
        for category in unclear:
            self.assertGreater(category["unclear_count"], 0)
            self.assertEqual(category["confirmed_count"], 0)
            self.assertEqual(
                category.get("user_provided_count", 0), 0
            )
            self.assertLess(category["score"], 100)
            explanation = category["coverage_explanation"].lower()
            self.assertTrue(
                "unclear" in explanation or "ambiguous" in explanation,
                category["coverage_explanation"],
            )
        self._assert_radar_math(data["scope_radar"])
        self._assert_no_empty_complete(data["scope_radar"])

    # ------------------------------------------------------------------
    # ClarifyLoop safety
    # ------------------------------------------------------------------
    def test_duplicate_and_contradictory_answers(self) -> None:
        text = "Build a restaurant website with online booking."
        data = self._review(text)
        budget_q = next(
            q for q in data["questions"] if "budget" in q["question"].lower()
        )

        def item(answer: str) -> dict:
            return {
                "question_id": budget_q["id"],
                "question_category": budget_q["category"],
                "question_text": budget_q["question"],
                "client_answer": answer,
            }

        single = self._clarify(text, [item("Rs 25,000")])
        duplicate = self._clarify(
            text, [item("Rs 25,000"), item("Rs 25,000")]
        )
        self.assertEqual(single["summary"]["user_provided_answers"], 1)
        self.assertEqual(duplicate["summary"]["user_provided_answers"], 1)
        self.assertEqual(
            single["summary"]["score_after"],
            duplicate["summary"]["score_after"],
        )
        self.assertEqual(duplicate["summary"]["conflicting_answers"], 0)

        contradictory = self._clarify(
            text, [item("Rs 25,000"), item("Rs 50,000")]
        )
        self.assertEqual(contradictory["summary"]["conflicting_answers"], 1)
        self.assertEqual(len(contradictory["conflicting_answers"]), 1)
        self.assertEqual(
            len(contradictory["conflicting_answers"][0]["answers"]), 2
        )
        self.assertEqual(
            contradictory["summary"]["score_after"],
            single["summary"]["score_after"],
        )
        self.assertIn("25,000", contradictory["updated_brief"]["budget"])
        self.assertIn("50,000", contradictory["updated_brief"]["budget"])
        self.assertEqual(contradictory["original_text"], text)
        self.assertTrue(contradictory["original_text_unchanged"])

        for answer in contradictory["clarification_answers"]:
            self.assertEqual(answer["source"], "user_provided")
            self.assertNotIn("quote", answer)
            self.assertNotIn("start", answer)
            self.assertNotIn("end", answer)

    def test_ten_consecutive_updates_are_cumulative_and_monotonic(self) -> None:
        text = (
            "Launch by next month maybe. Need an iOS and Android app for personal "
            "trainers with workout logs and chat. Do not build a website or handle "
            "billing yet. Keep the UI clean and modern."
        )
        initial = self._review(text)
        initial_score = initial["scope_radar"]["overall_score"]
        questions = initial["questions"][:10]
        self.assertEqual(len(questions), 10)

        cumulative = []
        previous_after = initial_score
        for index, question in enumerate(questions):
            item = {
                "question_id": question["id"],
                "question_category": question["category"],
                "question_text": question["question"],
                "client_answer": f"Confirmed detail {index + 1}",
            }
            cumulative.append(item)
            result = self._clarify(text, cumulative)

            self.assertEqual(result["original_text"], text)
            self.assertTrue(result["original_text_unchanged"])
            self.assertEqual(
                result["summary"]["score_before"], initial_score
            )
            self.assertEqual(
                result["summary"]["score_after"],
                result["updated_scope_radar"]["overall_score"],
            )
            self.assertEqual(
                result["summary"]["score_delta"],
                result["summary"]["score_after"]
                - result["summary"]["score_before"],
            )
            self.assertGreaterEqual(result["summary"]["score_after"], previous_after)
            previous_after = result["summary"]["score_after"]

            self.assertEqual(len(result["clarifications"]), index + 1)
            self.assertEqual(len(result["clarification_answers"]), index + 1)
            self.assertEqual(result["version"], index + 1)
            self._assert_radar_math(result["updated_scope_radar"])
            self._assert_no_empty_complete(result["updated_scope_radar"])

            brief_parts = []
            for value in result["updated_brief"].values():
                if isinstance(value, list):
                    brief_parts.extend(str(part) for part in value)
                else:
                    brief_parts.append(str(value))
            answer_text = " | ".join(brief_parts)
            for previous in cumulative:
                self.assertIn(previous["client_answer"], answer_text)

            for requirement in result["original_requirements"]:
                self.assertEqual(requirement["source"], "original_text")
                self.assertEqual(
                    text[requirement["start"] : requirement["end"]],
                    requirement["quote"],
                )
            for recommendation in result["recommendations"]:
                self.assertEqual(recommendation["status"], "recommendation_only")
                self.assertFalse(recommendation["confirmed"])

    # ------------------------------------------------------------------
    # EvidenceLock and brief source separation
    # ------------------------------------------------------------------
    def test_missing_security_decisions_have_no_evidence(self) -> None:
        text = "Build a restaurant website with online booking."
        data = self._review(text)
        security = next(
            c
            for c in data["scope_radar"]["categories"]
            if c["category"] == "Data, Security & Privacy"
        )
        self.assertGreaterEqual(security["missing_count"], 1)
        self.assertEqual(security["confirmed_count"], 0)
        self.assertEqual(security["score"], 0)

        security_findings = [
            f
            for f in data["findings"]
            if f["category"] == "Data, Security & Privacy"
        ]
        self.assertTrue(security_findings)
        for finding in security_findings:
            self.assertEqual(finding["label"], "Missing")
            self.assertIsNone(finding["evidence"])
        self.assertTrue(
            any(
                "privacy" in q["question"].lower()
                or "data" in q["question"].lower()
                for q in data["questions"]
            )
        )

    def test_ai_timeout_falls_back_without_inventing_evidence(self) -> None:
        text = "Build a modern website for my cafe."
        with patch.object(settings, "AI_API_KEY", "test-key"), patch.object(
            settings, "AI_PROVIDER", "gemini"
        ), patch(
            "app.ai_step._call_gemini_api", side_effect=TimeoutError("timeout")
        ):
            res = self.client.post(
                "/api/review", json={"text": text, "use_ai": True}
            )
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertFalse(data["metadata"]["ai_used"])
        self.assertEqual(data["metadata"]["ai_status"], "fallback_to_rules")
        self.assertIn("fell back", data["metadata"]["ai_notice"].lower())
        self.assertEqual(data["ai_suggestions"], [])
        self._assert_evidence_lock(text, data["findings"])


if __name__ == "__main__":
    unittest.main()
