"""Complete End-to-End Test Suite for BriefReady Sigma (QA & Delivery).

Validates:
- API contract & error handling
- EvidenceLock exact-span invariant on every finding
- Eight canonical, weighted ScopeRadar categories
- Labelled regression set (negation, ambiguity, conflicts, Hinglish, business categories)
- Generalized contradiction detection across long requests
- Full ClarifyLoop cycle (link -> re-evaluate -> update brief -> changes -> history)
- Optional AI EvidenceLock, legacy-category normalization, and fallback
"""

import json
from pathlib import Path
import re
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.ai_step import validate_ai_candidate
from app.categories import CATEGORY_WEIGHTS, SCOPERADAR_CATEGORIES
from app.config import settings
from app.main import app


class TestBriefReadyComplete(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.client = TestClient(app)
        labelled_path = Path(__file__).parent / "labelled_requests.json"
        cls.labelled_cases = json.loads(labelled_path.read_text(encoding="utf-8"))

    # ------------------------------------------------------------------
    # Surface & contract
    # ------------------------------------------------------------------
    def test_frontend_static_assets_served(self) -> None:
        root = self.client.get("/")
        self.assertEqual(root.status_code, 200)
        self.assertIn("BriefReady", root.text)

        css = self.client.get("/static/styles.css")
        self.assertEqual(css.status_code, 200)

        js = self.client.get("/static/app.js")
        self.assertEqual(js.status_code, 200)
        self.assertIn("clarifyHistoryBox", js.text)

        # Round 3 premium shell: required navigation, theme toggle, and the
        # exact untouched initial state.
        self.assertIn('id="themeToggleBtn"', root.text)
        self.assertIn("How it works", root.text)
        self.assertIn("Documentation", root.text)
        self.assertIn("0 / 10,000", root.text)
        self.assertIn("Waiting for review", root.text)
        self.assertIn("0% Coverage", root.text)
        self.assertIn('id="reviewBtnText">Analyse Request', root.text)
        self.assertIn('id="intelConfirmedValue">0', root.text)
        self.assertIn('id="intelUnclearValue">0', root.text)
        self.assertIn('id="intelMissingValue">0', root.text)
        self.assertIn('id="intelContradictionsValue">0', root.text)
        self.assertIn('id="projectTypeText"', root.text)
        self.assertIn("project_type_label", js.text)
        self.assertIn("banner-warning", js.text)

        # Tab contract: every tab is a real panel, and Brief/Checklist carry
        # their required context blocks (never invented content).
        for tab in ("findings", "brief", "checklist", "questions"):
            self.assertIn(f'id="tabBtn-{tab}"', root.text)
            self.assertIn(f'id="tab-{tab}"', root.text)
        self.assertIn('id="briefUnclearList"', root.text)
        self.assertIn('id="briefEvidenceList"', root.text)
        self.assertIn('id="checklistAcceptanceText"', root.text)
        self.assertIn("resolvedFindingIds", js.text)
        self.assertIn("submittedClarifications", js.text)
        self.assertIn("Array.from(submittedClarifications.values())", js.text)

        # The tab strip must stay below the measured header, otherwise the
        # sticky header swallows clicks on non-active tabs.
        self.assertIn("--header-actual-h", css.text)
        self.assertIn("syncHeaderOffset", js.text)
        self.assertIn("top: calc(var(--header-actual-h)", css.text)

    def test_health_and_samples(self) -> None:
        h = self.client.get("/api/health")
        self.assertEqual(h.status_code, 200)
        body = h.json()
        self.assertFalse(body["stores_requests"])
        self.assertEqual(body["ai_provider"], "gemini")
        self.assertTrue(bool(body["ai_model"]))

        s = self.client.get("/api/samples")
        self.assertEqual(s.status_code, 200)
        self.assertGreaterEqual(len(s.json()["samples"]), 5)

    def test_oversized_and_short_inputs(self) -> None:
        short_res = self.client.post("/api/review", json={"text": "hey"})
        self.assertEqual(short_res.status_code, 400)

        big_res = self.client.post(
            "/api/review", json={"text": "x" * (settings.MAX_REQUEST_CHARS + 1)}
        )
        self.assertEqual(big_res.status_code, 413)

    def test_scope_radar_has_eight_canonical_weighted_categories(self) -> None:
        text = "Build a modern restaurant website with online booking. Budget is Rs 15,000."
        data = self.client.post("/api/review", json={"text": text}).json()
        radar = data["scope_radar"]

        names = [c["category"] for c in radar["categories"]]
        self.assertEqual(names, SCOPERADAR_CATEGORIES)
        self.assertEqual(len(names), 8)
        self.assertEqual(sum(CATEGORY_WEIGHTS.values()), 100)
        self.assertEqual(
            sum(c["weight"] for c in radar["categories"]),
            100,
        )
        self.assertGreaterEqual(radar["overall_score"], 0)
        self.assertLessEqual(radar["overall_score"], 100)

        expected = round(
            sum(c["score"] * c["weight"] for c in radar["categories"]) / 100
        )
        self.assertEqual(radar["overall_score"], expected)

    def test_evidencelock_invariant_on_every_finding(self) -> None:
        text = (
            "Build a React restaurant website with online booking. Include payments. "
            "Remove payments. Budget is Rs 15,000. Do not use red. Deliver ASAP."
        )
        data = self.client.post("/api/review", json={"text": text}).json()
        for f in data["findings"]:
            if f["label"] in ("Confirmed", "Unclear"):
                ev = f["evidence"]
                self.assertIsNotNone(ev)
                self.assertEqual(text[ev["start"] : ev["end"]], ev["quote"])
                for extra in f.get("additional_evidence", []):
                    self.assertEqual(text[extra["start"] : extra["end"]], extra["quote"])
            else:
                self.assertIsNone(f["evidence"])

    # ------------------------------------------------------------------
    # Labelled regression suite
    # ------------------------------------------------------------------
    def test_labelled_request_suite(self) -> None:
        for case in self.labelled_cases:
            with self.subTest(case=case["id"]):
                res = self.client.post("/api/review", json={"text": case["text"]})
                self.assertEqual(res.status_code, case["expected_status"])
                if case["expected_status"] != 200:
                    continue

                data = res.json()
                self.assertEqual(data["original_text"], case["text"])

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

                confirmed_cats = {
                    f["category"]
                    for f in data["findings"]
                    if f["label"] == "Confirmed"
                }
                for cat in case.get("must_have_confirmed_categories", []):
                    self.assertIn(cat, confirmed_cats)

    # ------------------------------------------------------------------
    # Contradiction & business-category coverage
    # ------------------------------------------------------------------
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

    def test_generalized_contradiction_across_sentences(self) -> None:
        text = (
            "We need a customer portal for patients. The portal must support user profiles. "
            "Patients should not have profiles. Add appointment booking for clinics."
        )
        data = self.client.post("/api/review", json={"text": text}).json()
        contradictions = [
            f for f in data["findings"] if "contradiction" in f["title"].lower()
        ]
        self.assertGreaterEqual(len(contradictions), 1)
        cf = contradictions[0]
        self.assertEqual(cf["label"], "Unclear")
        self.assertGreaterEqual(len(cf["additional_evidence"]), 1)
        for sp in [cf["evidence"], *cf["additional_evidence"]]:
            self.assertEqual(text[sp["start"] : sp["end"]], sp["quote"])
        self.assertIn("profile", cf["title"].lower())

    def test_target_users_technical_and_data_categories(self) -> None:
        text = (
            "Build a React booking platform for students with Stripe payment gateway "
            "integration. Store personal data securely with GDPR compliance. "
            "Budget is \u20b980,000. Deliver in 6 weeks."
        )
        data = self.client.post("/api/review", json={"text": text}).json()
        confirmed = {f["category"] for f in data["findings"] if f["label"] == "Confirmed"}
        self.assertIn("Target Users", confirmed)
        self.assertIn("Technical & Integrations", confirmed)
        self.assertIn("Data, Security & Privacy", confirmed)

        self.assertIn("students", data["brief"]["target_users"].lower())
        self.assertTrue(
            "stripe" in data["brief"]["technical_requirements"].lower()
            or "react" in data["brief"]["technical_requirements"].lower()
        )
        self.assertIn("gdpr", data["brief"]["data_security"].lower())

    def test_hinglish_currency_and_negation(self) -> None:
        text = "Restaurant ke liye website chahiye. Online payments nahi chahiye. Budget \u20b925,000."
        data = self.client.post("/api/review", json={"text": text}).json()
        exclusions = " ".join(data["brief"]["exclusions"]).lower()
        self.assertIn("payments", exclusions)
        self.assertIn("25,000", data["brief"]["budget"])
        self.assertNotIn("payments", " ".join(c["task"] for c in data["checklist"]).lower())

    # ------------------------------------------------------------------
    # ClarifyLoop full cycle
    # ------------------------------------------------------------------
    def test_clarify_loop_full_cycle(self) -> None:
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
                        "client_answer": "Rs 20,000",
                    }
                ],
            },
        )
        self.assertEqual(res.status_code, 200)
        body = res.json()

        self.assertTrue(body["original_text_unchanged"])
        self.assertEqual(body["original_text"], text)
        self.assertEqual(body["clarifications"][0]["source"], "user_provided")
        self.assertEqual(body["clarifications"][0]["brief_field"], "budget")
        self.assertIn(budget_q["id"], body["clarifications"][0]["linked_question_ids"])
        self.assertEqual(body["updated_brief"]["budget"], "Rs 20,000")
        self.assertEqual(body["changes"][0]["before"], "To be confirmed")
        self.assertEqual(body["changes"][0]["after"], "Rs 20,000")

        remaining_ids = {q["id"] for q in body["remaining_questions"]}
        self.assertNotIn(budget_q["id"], remaining_ids)

        self.assertGreaterEqual(body["summary"]["score_after"], score_before)
        budget_cat = next(
            c
            for c in body["updated_scope_radar"]["categories"]
            if c["category"] == "Timeline, Budget & Constraints"
        )
        self.assertGreater(budget_cat["score"], 0)

    def test_clarify_loop_batch_and_history_payload(self) -> None:
        text = "Build a restaurant website."
        review = self.client.post("/api/review", json={"text": text}).json()
        budget_q = next(q for q in review["questions"] if "budget" in q["question"].lower())
        timeline_q = next(q for q in review["questions"] if "date" in q["question"].lower())

        res = self.client.post(
            "/api/clarify",
            json={
                "original_text": text,
                "clarifications": [
                    {
                        "question_id": budget_q["id"],
                        "question_category": budget_q["category"],
                        "question_text": budget_q["question"],
                        "client_answer": "Rs 25,000",
                    },
                    {
                        "question_id": timeline_q["id"],
                        "question_category": timeline_q["category"],
                        "question_text": timeline_q["question"],
                        "client_answer": "15 March 2026",
                    },
                ],
            },
        )
        body = res.json()
        self.assertEqual(body["version"], 2)
        self.assertEqual(len(body["changes"]), 2)
        self.assertEqual(len(body["clarifications"]), 2)
        self.assertEqual(body["summary"]["questions_resolved"], 2)
        self.assertEqual(body["updated_brief"]["budget"], "Rs 25,000")
        self.assertEqual(body["updated_brief"]["timeline"], "15 March 2026")
        self.assertTrue(body["resolved_categories"])

    def test_clarify_validation_and_legacy_shape(self) -> None:
        # Backward-compatible single-answer shape still works.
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
        self.assertEqual(res.json()["clarifications"][0]["source"], "user_provided")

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

        none_res = self.client.post(
            "/api/clarify", json={"original_text": "Build a restaurant website."}
        )
        self.assertEqual(none_res.status_code, 400)

    # ------------------------------------------------------------------
    # Boundaries & determinism
    # ------------------------------------------------------------------
    def test_boundary_max_length_special_chars_and_determinism(self) -> None:
        base = "Build a user-friendly website with online booking. Budget is $1,500. "
        max_text = base + ("a" * (settings.MAX_REQUEST_CHARS - len(base)))
        self.assertEqual(len(max_text), settings.MAX_REQUEST_CHARS)
        max_res = self.client.post("/api/review", json={"text": max_text})
        self.assertEqual(max_res.status_code, 200)

        empty_res = self.client.post("/api/review", json={"text": ""})
        self.assertEqual(empty_res.status_code, 422)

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

        booking_items = [c for c in d["checklist"] if "booking" in c["task"].lower()]
        self.assertEqual(len(booking_items), 1)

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

    def test_no_unstated_assumptions(self) -> None:
        text = "Build an online store."
        d = self.client.post("/api/review", json={"text": text}).json()
        checklist = " ".join(c["task"].lower() for c in d["checklist"])
        self.assertNotIn("login", checklist)
        self.assertNotIn("payments", checklist)
        self.assertNotIn("shopping cart", checklist)

    def test_project_type_context_is_deterministic_and_grounded(self) -> None:
        cases = [
            ("Build a modern restaurant website with online booking.", "website", "Website"),
            ("Make a mobile app for my gym.", "application", "Application"),
            (
                "Need a logo and 5 Instagram posts for my bakery.",
                "logo_design",
                "Logo / Design",
            ),
            (
                "Build a marketing website and design a logo.",
                "mixed",
                "Mixed scope",
            ),
            ("We need something for our launch.", "unknown", "Unspecified"),
        ]
        for text, key, label in cases:
            with self.subTest(project_type=key):
                res = self.client.post("/api/review", json={"text": text})
                self.assertEqual(res.status_code, 200)
                data = res.json()
                radar = data["scope_radar"]
                self.assertEqual(radar["project_type"], key)
                self.assertEqual(radar["project_type_label"], label)
                self.assertEqual(data["original_text"], text)

                reason = radar["project_type_reason"]
                quoted = re.findall(r'"([^"]+)"', reason)
                if key == "unknown":
                    self.assertIn("No explicit", reason)
                    self.assertEqual(quoted, [])
                else:
                    self.assertTrue(quoted)
                    for phrase in quoted:
                        self.assertIn(phrase.lower(), text.lower())

                high = [q for q in data["questions"] if q["priority"] == "High"]
                if key != "unknown":
                    self.assertTrue(high)
                for q in high:
                    self.assertIn("Scope context:", q["why_it_matters"])
                for q in data["questions"]:
                    if q["priority"] != "High":
                        self.assertNotIn("Scope context:", q["why_it_matters"])

    def test_project_type_survives_clarification(self) -> None:
        text = "Build a modern restaurant website with online booking. Budget is Rs 15,000."
        review = self.client.post("/api/review", json={"text": text}).json()
        self.assertEqual(review["scope_radar"]["project_type"], "website")

        question = review["questions"][0]
        res = self.client.post(
            "/api/clarify",
            json={
                "original_text": text,
                "clarifications": [
                    {
                        "question_id": question["id"],
                        "question_category": question["category"],
                        "question_text": question["question"],
                        "client_answer": "Rs 20,000, paid 50% upfront.",
                    }
                ],
            },
        )
        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertEqual(body["original_text"], text)
        self.assertEqual(body["updated_scope_radar"]["project_type"], "website")
        self.assertEqual(body["updated_scope_radar"]["project_type_label"], "Website")

    # ------------------------------------------------------------------
    # Optional AI
    # ------------------------------------------------------------------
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
        self.assertIn("fell back", body["metadata"]["ai_notice"].lower())
        self.assertEqual(body["ai_suggestions"], [])

    def test_ai_fallback_and_evidencelock(self) -> None:
        res = self.client.post(
            "/api/review",
            json={"text": "Build a modern website for my cafe.", "use_ai": True},
        )
        self.assertEqual(res.status_code, 200)
        self.assertIn(
            res.json()["metadata"]["ai_status"], ("fallback_to_rules", "active")
        )

        self.assertIsNone(
            validate_ai_candidate(
                {"quote": "payment gateway", "category": "Functional Requirements"},
                "Build a modern website for my cafe.",
                1,
                set(),
            )
        )

    def test_ai_invalid_evidence_only_falls_back(self) -> None:
        with patch.object(settings, "AI_API_KEY", "test-key"), patch.object(
            settings, "AI_PROVIDER", "gemini"
        ), patch(
            "app.ai_step._call_gemini_api",
            return_value=[
                {
                    "category": "Functional Requirements",
                    "label": "Confirmed",
                    "polarity": "required",
                    "title": "Invented auth",
                    "detail": "Invented quote must fail EvidenceLock",
                    "quote": "OAuth login",
                }
            ],
        ):
            res = self.client.post(
                "/api/review",
                json={"text": "Build a modern website for my cafe.", "use_ai": True},
            )
        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertFalse(body["metadata"]["ai_used"])
        self.assertEqual(body["metadata"]["ai_status"], "fallback_to_rules")
        self.assertEqual(body["ai_suggestions"], [])
        self.assertIn("EvidenceLock", body["metadata"]["ai_notice"])

    def test_ai_active_with_mocked_gemini_and_dedup(self) -> None:
        sample_text = "Build a modern website for my cafe with table reservations and loyalty cards."
        mock_candidates = [
            {
                "category": "Functional Requirements",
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
                "category": "Functional Requirements",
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
        self.assertEqual(suggestion["source"], "ai_suggestion")
        self.assertTrue(suggestion["needs_review"])
        self.assertIn("EvidenceLock", body["metadata"]["ai_notice"])
        suggestion = body["ai_suggestions"][0]
        self.assertEqual(suggestion["evidence"]["quote"], "loyalty cards")
        self.assertEqual(suggestion["category"], "Functional Requirements")
        self.assertEqual(
            sample_text[suggestion["evidence"]["start"] : suggestion["evidence"]["end"]],
            "loyalty cards",
        )
        self.assertTrue(suggestion["needs_review"])

    def test_ai_legacy_category_normalization(self) -> None:
        text = "Build a website with online payments."
        finding = validate_ai_candidate(
            {
                "category": "Features & Scope",
                "label": "Confirmed",
                "polarity": "required",
                "title": "Payments",
                "detail": "Online payments",
                "quote": "online payments",
            },
            text,
            1,
            set(),
        )
        self.assertIsNotNone(finding)
        self.assertEqual(finding.category, "Functional Requirements")

    # ------------------------------------------------------------------
    # Prioritization
    # ------------------------------------------------------------------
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


    # ------------------------------------------------------------------
    # Round 3: critical intelligence regression
    # ------------------------------------------------------------------
    MOBILE_REGRESSION = (
        "Launch by next month maybe. Need an iOS and Android app for personal "
        "trainers with workout logs and chat. Do not build a website or handle "
        "billing yet. Keep the UI clean and modern."
    )

    def _review(self, text: str) -> dict:
        res = self.client.post("/api/review", json={"text": text})
        self.assertEqual(res.status_code, 200, res.text)
        return res.json()

    def test_round3_mobile_regression_request(self) -> None:
        text = self.MOBILE_REGRESSION
        data = self._review(text)
        radar = data["scope_radar"]

        # 1) Project type must ignore the excluded website mention.
        self.assertEqual(radar["project_type"], "application")
        self.assertEqual(radar["project_type_label"], "Application")

        findings = data["findings"]
        by_title = {f["title"]: f for f in findings}

        # EvidenceLock: every quote is an exact slice of the untouched text.
        for f in findings:
            if f["label"] in ("Confirmed", "Unclear"):
                ev = f["evidence"]
                self.assertIsNotNone(ev, f["title"])
                self.assertEqual(text[ev["start"] : ev["end"]], ev["quote"])
                for extra in f.get("additional_evidence", []):
                    self.assertEqual(
                        text[extra["start"] : extra["end"]], extra["quote"]
                    )

        # 2) Platforms and mobile features are confirmed, with exact evidence.
        for platform in ("iOS platform", "Android platform"):
            self.assertEqual(by_title[platform]["label"], "Confirmed")
            self.assertIn(
                by_title[platform]["evidence"]["quote"].lower(),
                text.lower(),
            )
        for feature in ("Workout logging", "In-app chat"):
            self.assertEqual(by_title[feature]["label"], "Confirmed")
            self.assertIn(
                by_title[feature]["evidence"]["quote"].lower(), text.lower()
            )
            detail = by_title[f"{feature} details not specified"]
            self.assertEqual(detail["label"], "Unclear")
            self.assertTrue(detail["needs_review"])

        # 3) Exclusions are first-class, with their own exact evidence.
        exclusions = [
            f for f in findings if f.get("polarity") == "excluded"
        ]
        excluded_titles = {f["title"] for f in exclusions}
        self.assertIn("Website excluded", excluded_titles)
        self.assertIn("Billing excluded", excluded_titles)
        for f in exclusions:
            self.assertEqual(f["label"], "Confirmed")
            self.assertTrue(
                text[f["evidence"]["start"] : f["evidence"]["end"]]
                == f["evidence"]["quote"]
            )
        website_ex = next(f for f in exclusions if f["title"] == "Website excluded")
        self.assertIn(website_ex["evidence"]["quote"].lower(), text.lower())
        self.assertIn("website", website_ex["evidence"]["quote"].lower())

        # 4) Confirmed requirements and exclusions reach the brief/checklist.
        brief = data["brief"]
        self.assertIn("personal trainer", brief["target_users"].lower())
        functional = " ".join(brief["functional_requirements"]).lower()
        self.assertIn("workout logs", functional)
        self.assertIn("chat", functional)
        self.assertNotIn("website", functional)
        self.assertIn("website", " ".join(brief["exclusions"]).lower())
        self.assertIn("billing", " ".join(brief["exclusions"]).lower())
        checklist_tasks = " ".join(c["task"].lower() for c in data["checklist"])
        self.assertIn("workout logs", checklist_tasks)
        self.assertIn("chat", checklist_tasks)
        self.assertNotIn("website", checklist_tasks)

        # 5) Questions stay in the mobile domain, cover the real decisions, and
        # never ask about website pages/hosting/menus or an excluded feature.
        questions = [q["question"] for q in data["questions"]]
        lowered = [q.lower() for q in questions]
        for forbidden in ("website", "web site", "hosting", "pages", "menu", "catalog"):
            self.assertFalse(
                any(forbidden in q for q in lowered),
                f"mobile question mentions {forbidden!r}: {questions}",
            )
        for topic in (
            "roles",
            "workout log",
            "chat",
            "permissions",
            "notifications",
            "history",
            "privacy",
            "due date",
        ):
            self.assertTrue(
                any(topic in q for q in lowered),
                f"missing mobile question about {topic!r}",
            )
        self.assertEqual(len(questions), len(set(lowered)), "duplicate questions")
        for q in data["questions"]:
            self.assertTrue(q["why_it_matters"].strip())

        # 6) Exclusions are decisions, not gaps: they do not become missing
        # findings and they do not inflate confirmed coverage.
        for f in findings:
            if f["label"] == "Missing":
                self.assertNotIn("website", f["title"].lower())
                self.assertNotIn("billing", f["title"].lower())
        timeline = next(
            c for c in radar["categories"]
            if c["category"] == "Timeline, Budget & Constraints"
        )
        self.assertGreaterEqual(timeline["excluded_count"], 2)
        functional_cat = next(
            c for c in radar["categories"]
            if c["category"] == "Functional Requirements"
        )
        self.assertGreaterEqual(functional_cat["confirmed_count"], 4)

        # 7) The uncertain deadline is not treated as confirmed.
        vague = [f for f in findings if f["label"] == "Unclear" and "timeline" in f["title"].lower()]
        self.assertTrue(vague)
        self.assertEqual(brief["timeline"], "To be confirmed")

    def test_round3_website_and_exclusion_negation_cases(self) -> None:
        # A normal website request still classifies as a website, and a
        # trailing negation stays an exclusion.
        text = (
            "Build a modern restaurant website with online booking. "
            "Budget is Rs 15,000. Deliver it ASAP. Online payments are not required."
        )
        data = self._review(text)
        self.assertEqual(data["scope_radar"]["project_type"], "website")
        exclusions = [
            f for f in data["findings"] if f.get("polarity") == "excluded"
        ]
        self.assertTrue(any("payment" in f["title"].lower() for f in exclusions))
        self.assertIn("online payments", " ".join(data["brief"]["exclusions"]).lower())

        # Excluding the website must not reclassify an app as mixed.
        text = "Build an iOS app for personal trainers with workout logs. Do not build a website."
        data = self._review(text)
        self.assertEqual(data["scope_radar"]["project_type"], "application")
        self.assertTrue(
            any(
                f["title"] == "Website excluded"
                for f in data["findings"]
            )
        )
        self.assertFalse(
            any("pages" in f["title"].lower() for f in data["findings"])
        )

        # Every supported negation form produces a first-class exclusion.
        cases = {
            "Need a fitness app for personal trainers. Exclude billing.": "billing",
            "Build an iOS app for personal trainers without a website.": "website",
            "Build a restaurant website. No need for online payments.": "online payments",
            "Need a booking app for clients. Out of scope: billing.": "billing",
            "Need a booking app for clients. Billing not yet.": "billing",
        }
        for case_text, object_name in cases.items():
            case = self._review(case_text)
            excluded = [
                f for f in case["findings"] if f.get("polarity") == "excluded"
            ]
            self.assertTrue(
                any(object_name in f["evidence"]["quote"].lower() for f in excluded),
                case_text,
            )
            self.assertNotEqual(case["scope_radar"]["project_type"], "mixed")

        # A negation elsewhere in the sentence must not exclude a positive
        # object after a contrast ("don't have a budget yet, but need a website").
        contrast = self._review(
            "We don't have a budget yet, but need a restaurant website with online booking."
        )
        self.assertEqual(contrast["scope_radar"]["project_type"], "website")
        self.assertFalse(
            any(
                f.get("polarity") == "excluded"
                and "website" in f["title"].lower()
                for f in contrast["findings"]
            )
        )

    def test_round3_answered_details_are_not_asked_again(self) -> None:
        data = self._review(
            "Need an iOS app for personal trainers with workout logs capturing "
            "exercises, sets, reps, weights, duration and notes, plus chat with "
            "one-to-one messages and attachments."
        )
        questions = " ".join(q["question"].lower() for q in data["questions"])
        self.assertNotIn("which data should each workout log capture", questions)
        self.assertNotIn("what should chat support", questions)
        self.assertFalse(
            any(
                "details not specified" in f["title"].lower()
                for f in data["findings"]
            )
        )

    def test_round3_uncertain_deadline_and_contradictions(self) -> None:
        data = self._review("Build a restaurant website. Launch by next month maybe.")
        timeline_findings = [
            f for f in data["findings"] if "timeline" in f["title"].lower()
        ]
        self.assertTrue(timeline_findings)
        self.assertTrue(
            all(f["label"] == "Unclear" for f in timeline_findings)
        )
        self.assertEqual(data["brief"]["timeline"], "To be confirmed")
        self.assertTrue(
            any("date" in q["question"].lower() for q in data["questions"])
        )

        text = (
            "We need a customer portal for patients. The portal must support "
            "user profiles. Patients should not have profiles."
        )
        data = self._review(text)
        contradictions = [
            f for f in data["findings"] if "contradiction" in f["title"].lower()
        ]
        self.assertTrue(contradictions)
        for cf in contradictions:
            self.assertEqual(cf["label"], "Unclear")
            self.assertGreaterEqual(len(cf["additional_evidence"]), 1)
            for span in [cf["evidence"], *cf["additional_evidence"]]:
                self.assertEqual(
                    text[span["start"] : span["end"]], span["quote"]
                )

    def test_round3_missing_audience_and_empty_input(self) -> None:
        data = self._review("Build a website with online booking.")
        audience = [
            f for f in data["findings"] if f["category"] == "Target Users"
        ]
        self.assertTrue(audience)
        self.assertTrue(all(f["label"] == "Missing" for f in audience))
        for f in audience:
            self.assertIsNone(f["evidence"])

        for payload in ({}, {"text": ""}, {"text": "   "}):
            res = self.client.post("/api/review", json=payload)
            self.assertIn(res.status_code, (400, 422))
            self.assertNotEqual(res.status_code, 500)

        # Empty and one-word requests never crash.
        short = self.client.post("/api/review", json={"text": "hey"})
        self.assertEqual(short.status_code, 400)

    def test_round3_duplicate_answers_and_refresh_safety(self) -> None:
        text = "Build a restaurant website."
        first = self._review(text)
        # Repeated refreshes are deterministic and stateless.
        second = self._review(text)
        self.assertEqual(first, second)
        self.assertFalse(self.client.get("/api/health").json()["stores_requests"])

        budget_q = next(
            q for q in first["questions"] if "budget" in q["question"].lower()
        )
        item = {
            "question_id": budget_q["id"],
            "question_category": budget_q["category"],
            "question_text": budget_q["question"],
            "client_answer": "Rs 25,000",
        }
        res = self.client.post(
            "/api/clarify",
            json={"original_text": text, "clarifications": [item, item]},
        )
        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertEqual(len(body["changes"]), 1)
        self.assertEqual(len(body["clarifications"]), 1)
        self.assertEqual(body["summary"]["questions_resolved"], 1)
        self.assertEqual(body["updated_brief"]["budget"], "Rs 25,000")

        # Replaying the same cumulative answer must not duplicate it.
        replay = self.client.post(
            "/api/clarify",
            json={"original_text": text, "clarifications": [item]},
        ).json()
        self.assertEqual(replay["updated_brief"]["budget"], "Rs 25,000")

    # ------------------------------------------------------------------
    # Section 5B & Section 7: Full Round 3 Scenarios & Regressions
    # ------------------------------------------------------------------
    def test_section5b_explicit_exclusion_variants(self) -> None:
        cases = [
            ("No website required.", "website"),
            ("Billing is not included.", "billing"),
            ("Do not implement payments.", "payments"),
            ("We only need Android, not iOS.", "ios"),
            ("No admin dashboard for now.", "admin"),
        ]
        for case_text, expected_word in cases:
            with self.subTest(text=case_text):
                data = self._review(case_text)
                exclusions = [
                    f for f in data["findings"] if f.get("polarity") == "excluded"
                ]
                self.assertTrue(exclusions, f"Expected exclusion for {case_text!r}")
                excl_text = " ".join(data["brief"]["exclusions"]).lower()
                self.assertIn(expected_word, excl_text)
                checklist_str = " ".join(c["task"].lower() for c in data["checklist"])
                self.assertNotIn(expected_word, checklist_str)

        # Specifically verify Android is confirmed and iOS is excluded in "We only need Android, not iOS."
        android_only = self._review("We only need Android, not iOS.")
        titles = {f["title"]: f for f in android_only["findings"]}
        self.assertEqual(titles["Android platform"]["label"], "Confirmed")
        self.assertEqual(titles["Android platform"]["polarity"], "required")
        self.assertEqual(titles["iOS excluded"]["label"], "Confirmed")
        self.assertEqual(titles["iOS excluded"]["polarity"], "excluded")

    def test_section7_all_eight_project_scenarios(self) -> None:
        # Scenario 1: Personal trainer iOS/Android app with workout logs & chat, no website/billing
        s1_text = (
            "Need an iOS and Android app for personal trainers with workout logs and chat. "
            "No website or billing required."
        )
        s1 = self._review(s1_text)
        self.assertEqual(s1["scope_radar"]["project_type"], "application")
        self.assertIn("workout logs", " ".join(c["task"].lower() for c in s1["checklist"]))
        self.assertIn("website", " ".join(s1["brief"]["exclusions"]).lower())
        self.assertIn("billing", " ".join(s1["brief"]["exclusions"]).lower())

        # Scenario 2: E-commerce website with payment integration
        s2 = self._review("E-commerce website with payment integration and shopping cart for retail customers.")
        self.assertEqual(s2["scope_radar"]["project_type"], "website")
        s2_tasks = " ".join(c["task"].lower() for c in s2["checklist"])
        self.assertIn("payment", s2_tasks)
        self.assertIn("shopping cart", s2_tasks)

        # Scenario 3: Company website with no payment system
        s3 = self._review("Company website with no payment system.")
        self.assertEqual(s3["scope_radar"]["project_type"], "website")
        self.assertIn("payment", " ".join(s3["brief"]["exclusions"]).lower())
        self.assertNotIn("payment", " ".join(c["task"].lower() for c in s3["checklist"]))

        # Scenario 4: Logo design with multiple deliverables
        s4 = self._review("Logo design with multiple deliverables for my bakery.")
        self.assertEqual(s4["scope_radar"]["project_type"], "logo_design")
        self.assertIn("logo", " ".join(c["task"].lower() for c in s4["checklist"]))
        self.assertTrue(
            any("multiple deliverables" in (f["evidence"]["quote"].lower() if f["evidence"] else "")
                for f in s4["findings"] if f["label"] == "Unclear")
        )

        # Scenario 5: Mobile app with contradictory platform requirements
        s5_text = "Build a mobile app for students. Must support iOS and Android. Do not build for iOS."
        s5 = self._review(s5_text)
        ios_conflicts = [
            f for f in s5["findings"]
            if f["label"] == "Unclear" and "ios" in f["title"].lower()
        ]
        self.assertTrue(ios_conflicts)
        self.assertGreaterEqual(len(ios_conflicts[0]["additional_evidence"]), 1)
        for sp in [ios_conflicts[0]["evidence"], *ios_conflicts[0]["additional_evidence"]]:
            self.assertEqual(s5_text[sp["start"] : sp["end"]], sp["quote"])

        # Scenario 6: Project with unspecified deadline and budget
        s6 = self._review("Build a portfolio website with online booking.")
        missing_titles = " ".join(
            f["title"].lower() for f in s6["findings"] if f["label"] == "Missing"
        )
        self.assertIn("budget", missing_titles)
        self.assertIn("delivery date", missing_titles)
        self.assertEqual(s6["brief"]["budget"], "To be confirmed")
        self.assertEqual(s6["brief"]["timeline"], "To be confirmed")

        # Scenario 7: Project with explicit exclusions (and negated deliverable first)
        s7 = self._review("Do not build a website. Need an Android app. No admin dashboard for now.")
        self.assertEqual(s7["scope_radar"]["project_type"], "application")
        s7_excl = " ".join(s7["brief"]["exclusions"]).lower()
        self.assertIn("website", s7_excl)
        self.assertIn("admin dashboard", s7_excl)
        self.assertNotIn("website", " ".join(c["task"].lower() for c in s7["checklist"]))

        # Scenario 8: Long, ambiguous, multi-domain client brief + ClarifyLoop resolution
        s8_text = (
            "We want to build a modern, scalable, user-friendly platform for small business owners "
            "that works like Uber and connects a mobile app with a clean landing page. "
            "Maybe add push notifications and login later if possible. "
            "Budget is flexible and we want it ASAP. Do not use dark mode. "
            "Include online booking. Exclude online booking for guests."
        )
        s8 = self._review(s8_text)
        self.assertEqual(s8["scope_radar"]["project_type"], "mixed")
        self.assertTrue(any(f["label"] == "Unclear" for f in s8["findings"]))
        self.assertTrue(any(f.get("polarity") == "excluded" for f in s8["findings"]))
        for f in s8["findings"]:
            if f["evidence"]:
                self.assertEqual(
                    s8_text[f["evidence"]["start"] : f["evidence"]["end"]],
                    f["evidence"]["quote"],
                )

    def test_clarify_loop_resolves_notifications_and_negated_tech(self) -> None:
        # Plural keyword stemming in ClarifyLoop ("notifications" -> "Notification requirements")
        mobile_text = "Need an iOS app for personal trainers with workout logs."
        rev = self._review(mobile_text)
        notif_q = next(
            q for q in rev["questions"] if "notifications" in q["question"].lower()
        )
        clar = self.client.post(
            "/api/clarify",
            json={
                "original_text": mobile_text,
                "clarifications": [
                    {
                        "question_id": notif_q["id"],
                        "question_category": notif_q["category"],
                        "question_text": notif_q["question"],
                        "client_answer": "Send push notifications for workout reminders.",
                    }
                ],
            },
        )
        self.assertEqual(clar.status_code, 200)
        body = clar.json()
        self.assertTrue(body["clarifications"][0]["linked_finding_ids"])
        self.assertGreater(
            body["summary"]["score_after"], body["summary"]["score_before"]
        )

        # Negated tech & security phrases must not be confirmed
        neg_tech = self._review("Build a website. Do not use Stripe. No GDPR compliance needed.")
        confirmed_cats = {
            f["category"] for f in neg_tech["findings"] if f["label"] == "Confirmed"
        }
        self.assertNotIn("Technical & Integrations", confirmed_cats)
        self.assertNotIn("Data, Security & Privacy", confirmed_cats)

    def test_excluded_feature_without_pre_exclusion_does_not_crash(self) -> None:
        # Regression test for span.end() TypeError in feature_specs excluded branch
        res = self.client.post(
            "/api/review",
            json={"text": "Build an app for trainers. Progress tracking is not required."},
        )
        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertTrue(
            any(
                f.get("polarity") == "excluded" and "progress" in f["title"].lower()
                for f in body["findings"]
            )
        )

    def test_frontend_cold_start_and_radar_why_contracts(self) -> None:
        html = self.client.get("/").text
        js = self.client.get("/static/app.js").text
        self.assertIn('id="retryHealthBtn"', html)
        self.assertIn('id="loadingSub"', html)
        self.assertIn("fetchWithTimeout", js)
        self.assertIn("CATEGORY_WHY_IT_MATTERS", js)
        self.assertIn("Waking Render server", js)


if __name__ == "__main__":
    unittest.main()
