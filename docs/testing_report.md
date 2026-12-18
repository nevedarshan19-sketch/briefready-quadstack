# Technical Testing Report — BriefReady Sigma

**Team:** QuadStack  
**Date:** 18 December 2026  
**Environment:** macOS (darwin), Python 3.11.17, local `.venv`, deterministic rules only (no AI key used for the measurements below)  
**Reproduce:** `python -m pytest -q`, `python -m unittest discover -s tests -v`, and `python -m tests.measure_round3 > docs/round3_metrics.json`

> All numbers in this report were produced by the running application and the scripts in `tests/`. They are not hardcoded.

## 1. Summary

| Metric | Result |
| --- | ---: |
| Automated tests | **48 / 48 passed** |
| Labelled request cases | **13 / 13 passed** |
| EvidenceLock violations (labelled + samples) | **0** |
| Public samples reviewed | **7 / 7 succeeded** |
| Findings checked for exact spans | **90** |
| Canonical ScopeRadar categories | **8** |
| Category weights | **sum to 100** |
| Clarifications preserving `original_text` | **7 / 7 samples** |
| Review latency (deterministic) | mean **2.35 ms**, median **2.00 ms**, max **5.70 ms** |

## 2. Test inventory

`tests/test_complete.py` contains 34 tests:

1. Frontend static assets served
2. Health and samples
3. Oversized and short inputs
4. Eight canonical weighted categories
5. EvidenceLock invariant on every finding
6. Labelled request suite (13 cases)
7. Conflict dual evidence + EvidenceLock
8. Generalized contradiction across sentences
9. Target users, technical, and data categories
10. Hinglish currency and negation
11. ClarifyLoop full cycle
12. ClarifyLoop batch + history payload
13. Clarify validation and legacy shape
14. Boundary max length, special characters, determinism
15. No unstated assumptions
16. Project-type context is deterministic and grounded
17. Project type survives clarification
18. AI fallback on provider error
19. AI fallback and EvidenceLock
20. AI invalid evidence only falls back
21. AI active with mocked Gemini and dedup
22. AI legacy category normalization
23. Round 1 example and question priority order
24. Round 3 mobile regression request
25. Round 3 website/exclusion negation cases
26. Round 3 answered details are not asked again
27. Round 3 uncertain deadline and contradictions
28. Round 3 missing audience and empty input
29. Round 3 duplicate answers and refresh safety
30. Section 5B explicit exclusion variants (`No website required`, `Billing is not included`, `Do not implement payments`, `We only need Android, not iOS`, `No admin dashboard for now`)
31. Section 7 all eight project scenarios (mobile + exclusions, e-commerce + payments, company website + no payments, logo design + multiple deliverables, contradictory platforms, unspecified deadline/budget, explicit exclusions, long ambiguous multi-domain brief)
32. ClarifyLoop plural keyword stemming (`notifications` -> `Notification requirements`) and negated tech/security guard
33. Excluded feature without pre-exclusion regression (`span.end` TypeError fix)
34. Frontend cold-start resilience and ScopeRadar category-why contract

`tests/test_round3_stabilization.py` adds 8 focused tests:

35. Required eight project scenarios
36. Empty categories never receive full coverage
37. Partial and complete categories are distinct
38. Unclear categories are labelled unclear
39. Duplicate and contradictory clarification answers
40. Ten consecutive updates are cumulative and monotonic
41. Missing security decisions have no evidence
42. AI timeout falls back without inventing evidence

`tests/test_round4_final.py` adds 6 final-QA tests:

43. ClarifyLoop payload limits and error envelopes (short/large original text, oversized question, batch count, total payload)
44. Irrelevant answer is recorded as `Needs Review` and never inflates coverage
45. Full demo sample exercises confirmed/unclear/missing findings, dual-evidence conflict, and exact spans
46. Overlapping feature patterns do not double-count conflicts (`Online payments` vs `Payments`)
47. Export builders contain original request, weighted coverage, unresolved warnings, status sections, and status helpers
48. Unexpected server errors return the JSON `500 INTERNAL_ERROR` envelope without echoing request text

### Labelled cases (`tests/labelled_requests.json`)

1. Clear request + negation + vague terms (restaurant)
2. Ambiguous gym app with missing decisions
3. Bakery exclusions + flexible budget
4. Conflicting payments (dual evidence)
5. No unstated assumptions (`"Build an online store."`)
6. Target users + technical integration detected
7. Data/privacy requirement detected
8. Long-request generalized contradiction
9. Hinglish negation + `₹` budget
10. Invalid empty input
11. Round 3 mobile app with website/billing exclusions
12. Round 3 website exclusion does not mix scope
13. Round 3 billing out of scope

All 13 pass their assertions and the EvidenceLock invariant.

## 3. ScopeRadar measurements

Every review returns exactly 8 categories, and the weights sum to 100. The overall score equals `round(Σ(score × weight) / 100)`, asserted directly in test 4.

Measured sample scores (deterministic rules):

| Sample | Score | Findings | Checklist | Questions |
| --- | ---: | ---: | ---: | ---: |
| `restaurant_website` | 36 | 13 | 2 | 9 |
| `clinic_demo` | 65 | 13 | 4 | 6 |
| `gym_app` | 39 | 15 | 1 | 12 |
| `bakery_branding` | 49 | 12 | 3 | 7 |
| `conflict_store` | 25 | 12 | 2 | 10 |
| `tech_and_privacy` | 70 | 12 | 3 | 4 |
| `long_contradiction` | 30 | 13 | 2 | 10 |

The scores differ by design: more business categories are covered when the request states users, stack/integrations, privacy, budget, and timeline.

## 4. ClarifyLoop measurements

For each sample, the first priority question was answered with a deterministic, question-relevant answer (for example `"Home, Menu, About, Contact"` for the pages question or `"Rs 25,000"` for budget) and posted to `/api/clarify`.

| Sample | Score before | Score after | Δ | Questions resolved | Original text unchanged |
| --- | ---: | ---: | ---: | ---: | --- |
| `restaurant_website` | 36 | 42 | +6 | 1 | yes |
| `clinic_demo` | 65 | 70 | +5 | 1 | yes |
| `gym_app` | 39 | 39 | 0 | 1 | yes |
| `bakery_branding` | 49 | 52 | +3 | 1 | yes |
| `conflict_store` | 25 | 30 | +5 | 1 | yes |
| `tech_and_privacy` | 70 | 81 | +11 | 1 | yes |
| `long_contradiction` | 30 | 35 | +5 | 1 | yes |

Across all 7 samples: `original_text_unchanged = true`, a change log was returned, and no sample's coverage decreased. `gym_app` resolves its question while its Functional Requirements score stays in the same partial band, so the delta is legitimately 0.

Unrelated answers are tested separately: an off-topic answer to the budget question is stored with `status: "needs_review"`, `applied_to_brief: false`, leaves the budget as `To be confirmed`, keeps the question open, and leaves the overall score unchanged. Its recorded `source` is `user_provided` and it carries no quote/offset fields.

## 5. EvidenceLock verification

The measurement script checks, for every finding:

- `original_text[start:end] == quote` for `evidence` and `additional_evidence`.
- `Confirmed` / `Unclear` findings have evidence.
- `Missing` findings have no evidence.

Result: **0 violations** across 13 labelled cases and 7 samples (90 findings checked).

## 6. Conflict and contradiction verification

- Specific conflict: `"Include payments. Remove payments."` → one Unclear finding with two exact spans containing the contrasting directives.
- Generalized contradiction: `"supports user profiles"` vs `"should not have profiles"` in different sentences → Unclear finding about `profile` with dual evidence.
- Negation binding avoids a false positive on the subject: in `"Patients should not have profiles"`, the negation binds to `profiles`, not to `patients`.

## 7. Validation and error handling

- Empty text → `422 VALIDATION_ERROR`.
- Text under 5 characters → `400 INPUT_TOO_SHORT`.
- Text over 10,000 characters → `413 INPUT_TOO_LARGE`.
- Clarify with no answers → `400 NO_CLARIFICATIONS`.
- Clarify blank answer → `400 EMPTY_ANSWER`.
- Clarify answer over 2,000 chars → `413 ANSWER_TOO_LARGE`.
- More than 50 answers → `413 TOO_MANY_CLARIFICATIONS`.
- Clarify `original_text` under 5 / over 10,000 chars → `400 INPUT_TOO_SHORT` / `413 INPUT_TOO_LARGE`.
- Clarify question text over 500 chars → `413 QUESTION_TEXT_TOO_LARGE`.
- Clarify category over 100 chars → `413 CATEGORY_TOO_LARGE`.
- Clarify total payload over 60,000 chars → `413 PAYLOAD_TOO_LARGE`.
- Unexpected exception → JSON `500 INTERNAL_ERROR` without echoing or storing request text.

## 8. Determinism and safety

- The same request returns byte-identical JSON on repeated calls (asserted).
- HTML/script input is preserved as text and rendered safely.
- Deliberate repetition (`"Need online booking again"`) is deduplicated in the checklist.

## 9. What was not measured (and why)

To avoid unsupported claims, this report does **not** publish:

- A live AI accuracy percentage. The AI path is validated structurally with mocked providers (exact-quote gate, dedup, fallback, legacy-category normalization). A measured model-accuracy figure would require a labelled AI corpus and repeated live calls, which is outside this round's deterministic test scope.
- Load or concurrency performance. All latency numbers are local, single-process, deterministic rule runs.
- Live Render latency. The live service is verified separately with the deployment checklist; free-instance cold starts (30–60 s) make latency comparisons noisy.

## 10. Round 2 → Round 4 comparison

| Metric | Round 2 | Round 3 | Final QA pass |
| --- | ---: | ---: | ---: |
| Automated tests | 11 | 42 | **48** |
| Labelled cases | 6 | 13 | **13** |
| ScopeRadar categories | 8 product | 8 business, weighted | **8 business, weighted** |
| ClarifyLoop | echo only | full re-evaluation + change log + history | **+ `Needs Review` safety + statuses + full exports** |
| Contradiction scope | fixed features | generalized cross-sentence | **+ dedupe of overlapping feature patterns** |
| Public samples | 6 | 6 | **7 incl. `clinic_demo`** |
| Measured metrics script | none | `tests/measure_round3.py` | **question-relevant answers** |

Raw data: [`round3_metrics.json`](round3_metrics.json).
