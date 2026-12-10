# Deployment Verification Checklist — BriefReady Sigma

Use this checklist after every deploy. Replace `BASE` with the service URL.

```bash
BASE=https://briefready-quadstack.onrender.com
```

> Free Render instances sleep after inactivity. The first request may take 30–60 seconds. Run the health check twice before treating a timeout as a failure.

## 1. Service is live

```bash
curl -sS -o /dev/null -w "%{http_code}\n" $BASE/
curl -sS -o /dev/null -w "%{http_code}\n" $BASE/api/health
```

Expected: `200` and `200`.

```bash
curl -sS $BASE/api/health | python3 -m json.tool
```

Confirm:

- `"status": "ok"`
- `"stores_requests": false`
- `"max_request_chars": 10000`
- `"service": "BriefReady API"`
- `"nlp_engine"` is either `regex_fallback` or a `spacy:*` value
- `"ai_configured"` matches the intended environment

## 2. Static assets

```bash
curl -sS -o /dev/null -w "%{http_code}\n" $BASE/static/app.js
curl -sS -o /dev/null -w "%{http_code}\n" $BASE/static/styles.css
curl -sS $BASE/ | grep -o "BriefReady" | head -1
```

Expected: `200`, `200`, `BriefReady`.

## 3. Review endpoint

```bash
curl -sS -X POST $BASE/api/review \
  -H "Content-Type: application/json" \
  -d '{"text":"Build a modern restaurant website with online booking. Budget is Rs 15,000. Deliver it ASAP. Online payments are not required.","use_ai":false}' \
  | python3 -m json.tool
```

Confirm:

- HTTP `200`.
- `original_text` is exactly the input.
- `scope_radar.categories` has **8** entries.
- Category weights sum to **100**.
- `online booking` is in `checklist`.
- `online payments` is in `brief.exclusions` and not in `checklist`.
- Every `Confirmed`/`Unclear` finding has `evidence.quote` equal to `original_text[start:end]`.
- `questions` are sorted High → Medium → Low.

## 4. Conflict detection

```bash
curl -sS -X POST $BASE/api/review \
  -H "Content-Type: application/json" \
  -d '{"text":"Build an online store with shopping cart. Include payments. Remove payments."}' \
  | python3 -m json.tool
```

Confirm one Unclear conflict finding with two exact spans (`Include payments` and `Remove payments`).

## 5. Generalized contradiction

```bash
curl -sS -X POST $BASE/api/review \
  -H "Content-Type: application/json" \
  -d '{"text":"We need a customer portal for patients. The portal must support user profiles. Patients should not have profiles."}' \
  | python3 -m json.tool
```

Confirm an Unclear finding about `profile` with two exact spans from different sentences.

## 6. ClarifyLoop

1. Run the review from step 3 and copy a question `id` (for example `q_3`).
2. Post:

```bash
curl -sS -X POST $BASE/api/clarify \
  -H "Content-Type: application/json" \
  -d '{
    "original_text":"Build a restaurant website.",
    "clarifications":[{
      "question_id":"q_3",
      "question_category":"Timeline, Budget & Constraints",
      "question_text":"What is your budget range for this project?",
      "client_answer":"Rs 20,000"
    }]
  }' \
  | python3 -m json.tool
```

Confirm:

- `original_text_unchanged` is `true`.
- `clarifications[0].source` is `user_provided`.
- `updated_brief.budget` is `Rs 20,000`.
- `changes` has a before/after entry.
- `summary.score_after >= summary.score_before`.
- `remaining_questions` no longer contains the answered question id.
- `version` is `1`.

## 7. Validation and limits

```bash
# Short input -> 400
curl -sS -o /dev/null -w "%{http_code}\n" -X POST $BASE/api/review \
  -H "Content-Type: application/json" -d '{"text":"hey"}'

# Empty text -> 422
curl -sS -o /dev/null -w "%{http_code}\n" -X POST $BASE/api/review \
  -H "Content-Type: application/json" -d '{"text":""}'

# Empty clarify -> 400
curl -sS -o /dev/null -w "%{http_code}\n" -X POST $BASE/api/clarify \
  -H "Content-Type: application/json" \
  -d '{"original_text":"Build a site.","question_category":"Budget","client_answer":"   "}'
```

Expected: `400`, `422`, `400`.

## 8. Privacy and secrets

- Confirm the browser bundle contains no API key:

```bash
curl -sS $BASE/static/app.js | grep -i "api_key\|BRIEFREADY_AI" || echo "No key in bundle"
```

- Confirm `/api/health` never returns the key.
- Confirm `stores_requests` is `false`.

## 9. Optional AI (only if configured)

```bash
curl -sS -X POST $BASE/api/review \
  -H "Content-Type: application/json" \
  -d '{"text":"Build a modern website for my cafe with table reservations.","use_ai":true}' \
  | python3 -m json.tool
```

Confirm:

- `metadata.ai_status` is `active` or `fallback_to_rules`.
- If `active`, every `ai_suggestions[*].evidence.quote` is an exact substring.
- If `fallback_to_rules`, `metadata.ai_notice` explains why.

## 10. Sign-off

- [ ] `/` returns 200
- [ ] `/api/health` returns 200 and `stores_requests: false`
- [ ] static JS/CSS return 200
- [ ] review returns 8 weighted categories
- [ ] checklist excludes negated items
- [ ] conflict has dual exact evidence
- [ ] generalized contradiction is detected
- [ ] clarify re-evaluates and preserves original text
- [ ] validation errors use the documented codes
- [ ] no secret is exposed in the bundle or health response
- [ ] AI behavior matches configuration

Record the deploy commit and timestamp here when verifying:

```
Commit:        f905f5d
Verified at:   2026-12-10T17:52Z (approx.)
Verified by:   QuadStack release check
Result:        PASS
Notes:         /, /api/health, static assets 200; 8 weighted categories (sum 100);
               negated payments excluded; 0 EvidenceLock violations; conflict + generalized
               contradiction both detected with exact dual spans; clarify preserved original
               text and moved score 15 -> 22; validation codes 400/422/400/400;
               no secret in bundle; optional AI active with 3 exact-quote suggestions.
```
