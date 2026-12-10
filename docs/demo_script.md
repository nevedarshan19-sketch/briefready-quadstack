# BriefReady Sigma — 5-Minute Demo Script

**Goal:** show EvidenceLock, the 8-category weighted ScopeRadar, generalized contradiction detection, and the full ClarifyLoop — in under five minutes.

**Before you start**
- Open the live app and give it 30–60 s to wake (free Render instance).
- Confirm `GET /api/health` returns `"status": "ok"`.
- Keep a second tab on `/docs` in case the UI needs a fallback.
- Do not enable AI for the first run unless you have confirmed `ai_configured: true`. The deterministic core is the main story.

---

## 0. Opening (20 s)

> “Clients send vague messages. BriefReady turns them into an evidence-backed brief without inventing requirements. Every confirmed or unclear finding points to the exact words the client wrote.”

Show the workspace: original text on the left, findings and brief on the right.

---

## 1. EvidenceLock + negation (60 s)

Paste:

```
Build a modern restaurant website with online booking. Budget is Rs 15,000. Deliver it ASAP. Online payments are not required.
```

Click **Analyze Request**.

Point out:
- `online booking` is **Confirmed** and enters the checklist.
- `online payments` is an **Exclusion** and is **not** in the checklist.
- `modern` and `ASAP` are **Unclear** with exact highlighted quotes.
- Click a finding: the exact source phrase highlights in the untouched original text.

> “Nothing here is invented. If the client did not say it, it does not become a confirmed requirement.”

---

## 2. Weighted 8-category ScopeRadar (40 s)

Scroll to ScopeRadar.

Point out the eight business categories and the weights. Explain one partial score:

> “A covered category with two unresolved gaps scores 50, not 0 or 100. That is why the overall number moves when we clarify one decision.”

Mention critical gaps are listed separately.

---

## 3. Generalized contradiction (50 s)

Paste:

```
We need a customer portal for patients. The portal must support user profiles. Patients should not have profiles. Add appointment booking for clinics.
```

Click **Analyze Request**.

Point out the **Unclear** contradiction about `profile`, with two exact quotes from different sentences, plus a High-priority question.

> “This is not a hardcoded feature list. The engine compares positive and negative clauses across the whole request.”

---

## 4. Full ClarifyLoop (90 s)

Use the same request (or the tech sample). Go to **Client Questions**.

1. Pick the contradiction question and answer: `Include user profiles for patients`.
2. Click **Apply Answer**.
3. Show:
   - the brief field updates with a `user-provided` badge,
   - the answered question disappears,
   - ScopeRadar re-scores and the coverage delta appears in the toast,
   - the **ClarifyLoop History** panel shows `v1` with before → after,
   - the original text is still identical on the left.

> “The answer is linked to the question and open findings, the analysis is re-run, the brief and coverage update, and the history is append-only. The server stores nothing and the original text never changes.”

If you have time, apply a second answer and show `v2`.

---

## 5. Optional AI (30 s, only if configured)

Enable **Optional AI suggestions** and re-run a sample.

Point out:
- suggestions appear in a separate review queue,
- every suggestion has an exact quote,
- rule results are not overridden,
- if AI fails, the app falls back to rules and says so.

> “AI is optional. The deterministic evidence core is the default and the safety net.”

---

## 6. Close (20 s)

> “BriefReady Sigma: evidence-locked findings, a weighted business ScopeRadar, generalized contradiction detection, and a complete clarification loop — tested with 20 automated tests and 10 labelled cases, with zero EvidenceLock violations measured.”

Mention the repo, the testing report, and the deployment checklist.

---

## Fallback plan

- **Cold start:** talk through the architecture for 30 s while it wakes.
- **UI issue:** use `/docs` → `POST /api/review` with the same text.
- **AI issue:** leave AI off; the deterministic story is stronger and fully tested.
- **Clarify issue:** call `POST /api/clarify` from `/docs` with the documented payload and show the `changes` + `summary` JSON.

## Exact fallback payloads

`POST /api/review`

```json
{
  "text": "We need a customer portal for patients. The portal must support user profiles. Patients should not have profiles.",
  "use_ai": false
}
```

`POST /api/clarify`

```json
{
  "original_text": "We need a customer portal for patients. The portal must support user profiles. Patients should not have profiles.",
  "clarifications": [
    {
      "question_id": "<contradiction question id from the review response>",
      "question_category": "Functional Requirements",
      "question_text": "Please confirm the final decision about 'profile': include it or exclude it?",
      "client_answer": "Include user profiles for patients"
    }
  ]
}
```

> Using the fallback request above, the contradiction question is `q_3`; copy the exact `id` from `/api/review` rather than assuming an index.
