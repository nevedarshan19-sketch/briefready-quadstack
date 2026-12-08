# Sample Requests & Expected Evaluation Outcomes

All sample cases below are verified against `POST /api/review` in `tests/test_complete.py` and `tests/labelled_requests.json`.

## 1. Round 1 Worked Example (Minimal Vague Request)
- **Input:** `"Build a modern website quickly"`
- **Expected:**
  - `Confirmed`: Project deliverable (`"Build a modern website"`)
  - `Unclear`: `"modern"` (Design & References), `"quickly"` (Timeline)
  - `Missing`: Features & Scope (pages), Budget, Content & Responsibilities, Acceptance Criteria
  - **Priorities:** `High` (pages, budget, timeline, content), `Medium` (design references), `Low` (acceptance criteria)

## 2. Restaurant Website (Clear + Negation + Vague)
- **Input:** `"Build a modern restaurant website with online booking. Budget is Rs 15,000. Deliver it ASAP. Online payments are not required."`
- **Expected:**
  - `Checklist`: includes `"online booking"`, **excludes** `"online payments"`
  - `Exclusions`: includes `"Online payments are not required"`
  - `Confirmed Budget`: `"Rs 15,000"`
  - `Unclear`: `"modern"`, `"ASAP"`

## 3. Gym App (Ambiguous Comparison + Missing Decisions)
- **Input:** `"Make an app for my gym like Uber. It should be simple and fast. Launch soon."`
- **Expected:**
  - `Unclear`: `"like Uber"`, `"simple"`, `"fast"`, `"soon"`
  - `Missing`: Target platform (Android/iOS/Web), User accounts/roles, Budget, Content & Responsibilities, Acceptance Criteria

## 4. Bakery Logo & Social Posts (Exclusion + Flexible Budget)
- **Input:** `"Need a logo and 5 Instagram posts for my bakery by Friday. Budget is flexible. Do not use red."`
- **Expected:**
  - `Checklist`: `"a logo"`, `"5 Instagram posts"`
  - `Exclusions`: `"Do not use red"`
  - `Unclear`: `"by Friday"`, `"Budget is flexible"`

## 5. Conflicting Requirements (Dual-Quote EvidenceLock)
- **Input:** `"Build an online store with shopping cart. Include payments. Remove payments."`
- **Expected:**
  - `Unclear`: Conflict finding on `Payments` with primary span `"Include payments"` and `additional_evidence` span `"Remove payments"`, both verified by `original_text[start:end] == quote`.
  - `High` priority client question asking whether payments should be included or excluded.

## 6. Unstated Assumptions Guard
- **Input:** `"Build an online store."`
- **Expected:**
  - `Checklist` must **not** invent `"login"` or `"payments"`; missing items remain `"To be confirmed"`.
