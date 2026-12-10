# Sample Requests & Expected Evaluation Outcomes

All cases below are exercised by `POST /api/review` in `tests/test_complete.py` and `tests/labelled_requests.json`.

## 1. Round 1 Worked Example (Minimal Vague Request)
- **Input:** `"Build a modern website quickly"`
- **Expected:**
  - `Confirmed`: Objective & Business Goals (`"Build a modern website"`)
  - `Unclear`: `"modern"` (UI/UX), `"quickly"` (Timeline, Budget & Constraints)
  - `Missing`: Target Users, Technical & Integrations, Data/Security/Privacy, Deliverables & Acceptance, and parts of Functional Requirements
  - **Priorities:** `High`, `Medium`, and `Low` are all present and sorted.

## 2. Restaurant Website (Clear + Negation + Vague)
- **Input:** `"Build a modern restaurant website with online booking. Budget is Rs 15,000. Deliver it ASAP. Online payments are not required."`
- **Expected:**
  - `Checklist`: includes `"online booking"`, **excludes** `"online payments"`
  - `Exclusions`: includes `"Online payments are not required"`
  - `Confirmed budget`: `"Rs 15,000"`
  - `Unclear`: `"modern"`, `"ASAP"`

## 3. Gym App (Ambiguous Comparison + Missing Decisions)
- **Input:** `"Make an app for my gym like Uber. It should be simple and fast. Launch soon."`
- **Expected:**
  - `Unclear`: `"like Uber"`, `"simple"`, `"fast"`, `"soon"`
  - `Missing`: `Timeline, Budget & Constraints`, `Deliverables & Acceptance` (and other open categories)
  - `Confirmed`: Target Users (`"for my gym"`)

## 4. Bakery Logo & Social Posts (Exclusion + Flexible Budget)
- **Input:** `"Need a logo and 5 Instagram posts for my bakery by Friday. Budget is flexible. Do not use red."`
- **Expected:**
  - `Checklist`: `"a logo"`, `"5 Instagram posts"`
  - `Exclusions`: `"Do not use red"`
  - `Unclear`: `"by Friday"`, `"Budget is flexible"`

## 5. Conflicting Requirements (Dual-Quote EvidenceLock)
- **Input:** `"Build an online store with shopping cart. Include payments. Remove payments."`
- **Expected:**
  - `Unclear`: conflict finding on `Payments` with primary span `"Include payments"` and `additional_evidence` span `"Remove payments"`, both verified by `original_text[start:end] == quote`.
  - `High` priority question asking whether payments should be included or excluded.

## 6. Generalized Contradiction (Long Request)
- **Input:** `"We need a customer portal for patients. The portal must support user profiles. Patients should not have profiles."`
- **Expected:**
  - `Unclear`: contradiction about `profile` with two exact spans from different sentences.
  - Negation binds to `profiles`, not to `patients`.

## 7. Target Users, Technical & Data Coverage
- **Input:** `"Build a React booking platform for students with Stripe payment gateway integration. Store personal data securely with GDPR compliance. Budget is ₹80,000. Deliver in 6 weeks."`
- **Expected:**
  - `Confirmed`: Target Users, Technical & Integrations, Data/Security & Privacy.
  - `brief.target_users` includes `"students"`.
  - `brief.technical_requirements` includes `"Stripe"` or `"React"`.
  - `brief.data_security` includes `"personal data"` and `"GDPR"`.

## 8. Hinglish Negation + ₹ Budget
- **Input:** `"Restaurant ke liye website chahiye. Online payments nahi chahiye. Budget ₹25,000."`
- **Expected:**
  - `Exclusions` includes `"payments"`.
  - `Budget` includes `"25,000"`.
  - `"payments"` is **not** in the checklist.

## 9. Unstated Assumptions Guard
- **Input:** `"Build an online store."`
- **Expected:**
  - `Checklist` must **not** invent `"login"`, `"payments"`, or `"shopping cart"`; missing items remain `"To be confirmed"`.

## 10. ClarifyLoop Re-Evaluation
- **Input:** `"Build a restaurant website."`, then answer a generated question with `"Rs 20,000"`.
- **Expected:**
  - `original_text_unchanged: true`
  - `updated_brief.budget` becomes `"Rs 20,000"`
  - `changes` contains a before/after entry
  - `summary.score_after >= summary.score_before`
  - the answered question is absent from `remaining_questions`
