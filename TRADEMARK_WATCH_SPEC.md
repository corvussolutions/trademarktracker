# Corvus Trademark Watch: Build Spec

Status: v1 spec, 2026-11-29. Build in Claude Code, deploy as Render cron jobs alongside Muninn.

## 1. Purpose

Replace the work behind Sprout Law's monthly Trademark Monitoring Reports ("knockout reports") with an automated watch that:

1. Finds new USPTO filings, web mentions and businesses that could conflict with the four Corvus marks.
2. Surfaces only what is NEW since the last run.
3. Triages each new hit as `clear`, `watch` or `escalate`.
4. Puts results in Muninn's morning brief and emails only when something needs an attorney.
5. Proves it ran, every run, so a quiet month can be told apart from a dead job.

### Non-goals

- No legal advice and no automated legal action. The system never sends a cease and desist, files an opposition or contacts Sprout. Escalations produce an attorney-ready summary that Scott forwards himself.
- No change to Sprout renewals during the parallel-run period (section 9).

## 2. The four marks

### 2a. Registered rights (source of truth)

Source: USPTO registration certificates. All four: owner Corvus Empowerment Solutions LLC (Georgia LLC), 133 S. Perry Street, Suite 206 #6294, Lawrenceville, GA 30046. Principal Register, service marks, Class 41 only. Goods/services copied exactly from the certificates.

| Key | Mark | Type | Reg. No. | Registered | Serial No. | Filed | First use | Class 41 services (as registered) |
|---|---|---|---|---|---|---|---|---|
| `corvus` | Corvus | Standard characters | 7,905,313 | 2025-08-19 | 98-895,483 | 2024-12-10 | 2024-10-21 | Educational services, namely, providing coaching in the fields of lifestyle, career, health, money, family, personal development |
| `corvus_effect` | The Corvus Effect | Standard characters | 7,905,977 | 2025-08-19 | 98-900,335 | 2024-12-12 | 2024-11-13 | Entertainment services, namely, providing podcasts in the field of lifestyle, career, health, money, family, personal development |
| `corvus_logo` | Logo (capital R with bird) | Design | 7,930,114 | 2025-09-02 | 98-931,522 | 2024-12-31 | 2024-10-21 | Education services, namely, providing coaching in the field of lifestyle, career, health, money, family, personal development; Entertainment services, namely, providing podcasts in the field of lifestyle, career, health, money, family, personal development |
| `corvus_roost` | The Corvus Roost | Standard characters | 7,958,029 | 2025-09-23 | 98-967,027 | 2025-01-15 | 2024-10-21 | Educational services, namely, providing coaching in the fields of lifestyle, career, health, money, family, personal development |

Logo design description (as registered): "The mark consists of a capital R with the interior of the letter formed from the image of a bird."

### 2b. Sprout's search scope (wider than the registrations)

Sprout's 11/04/2026 knockout reports searched broader classes and different service wording than what is registered: CORVUS in 041/044/045 (wellness consulting, career coaching, personal growth consulting); CORVUS EFFECT in 041/045 (group coaching, leadership forums, personal growth consulting); CORVUS ROOST in 041 (courses, masterclasses, leadership, career management); the logo in 041 (classes, seminars, courses, podcasts). This is a reasonable watch scope: conflicts in adjacent classes matter even though the registrations are Class 41 only. The watch configuration below keeps Sprout's wider scope. Triage (section 7) compares hits against BOTH the registered services (2a) and this adjacent scope, and says which one a hit touches.

Note that Sprout searched "CORVUS EFFECT" and "CORVUS ROOST"; the registered marks include "The." Matching ignores a leading "THE".

Owner to EXCLUDE from all hits (our own filings): `Corvus Empowerment Solutions LLC` (also match on `Scott Raven` as applicant/attorney-of-record fallback).

### 2c. Business-nature classes (beyond the registrations)

The business has shifted toward productizing Muninn as SaaS (an AI chief of staff for independents), with the consulting offer frozen. The registrations (Class 41 coaching/podcasts) do not cover that. Watch these classes because they match what the business now does, not what is registered:

| Class | Why it matters now | Watch weight |
|---|---|---|
| 042 | SaaS, AI software services, platform as a service. Muninn's core class. | Primary |
| 009 | Downloadable software, mobile apps, downloadable courses and podcasts. Muninn if it ships an app; also course/podcast downloads. | Primary |
| 035 | Business management consulting, business operations, administrative and executive support ("chief of staff" services). Also the class the Business Operations Architect consulting work falls in. | Primary |
| 045 | Personal growth and motivation consulting (Sprout already searched it). | Related |
| 038 | Online forums, chat rooms, communication platforms (if Muninn adds community or messaging features). | Related |
| 044 | Wellness and health consulting (Sprout searched it). Now furthest from the business. | Related (downgraded from Sprout's scope) |

Watch weight drives pre-filtering and triage: a primary-class hit can reach `escalate`; a related-class hit tops out at `watch` unless the mark is near-identical.

### 2d. Unregistered name to watch: MUNINN

Muninn is the product name but is not registered or covered by any Corvus registration. Watch it as a fifth item, flagged `unregistered`. Any MUNINN or HUGINN filing in 009, 035 or 042 is `escalate` regardless of tier, because it could block a future filing. The first baseline run doubles as a rough clearance picture of who already uses the name (not a substitute for an attorney's clearance search).

### Watch configuration (seed data, store in DB, editable)

```yaml
# Shared class sets (section 2c)
business_primary: &bp ["042", "009", "035"]

corvus:
  terms: [CORVUS, KORVUS, CORVIS, CORVOS, CORVID]   # spelling and sound-alike variants
  classes_primary: ["041", *bp]                      # 041 registered; 042/009/035 business nature
  classes_related: ["045", "038", "044"]
corvus_effect:
  terms: [CORVUS EFFECT, KORVUS EFFECT, CORVUS AFFECT, RAVEN EFFECT]
  classes_primary: ["041", "009"]                    # podcasts: 041 services, 009 downloadable
  classes_related: ["042", "035", "045", "038"]
corvus_roost:
  terms: [CORVUS ROOST, RAVEN ROOST, RAVENS ROOST, CROW ROOST, CORVID ROOST]
  classes_primary: ["041"]
  classes_related: ["042", "009", "035", "045", "038"]
corvus_logo:
  design_codes: ["03.15"]       # Birds. VERIFY against the current USPTO Design Search Code Manual.
  letter_codes: []              # TODO: stylized letter "R" codes; verify in the Design Search Code Manual
  require_both: false           # v1: bird code alone + a primary class qualifies as a candidate
  classes_primary: ["041", *bp]
  classes_related: ["045", "038"]
muninn:                          # unregistered (section 2d)
  status: unregistered
  terms: [MUNINN, MUNIN, MUNNIN, HUGINN, HUGIN, HUGINN AND MUNINN]
  classes_primary: *bp
  classes_related: ["041", "038", "045"]
```

Web search (section 5) adds `"Muninn" AI`, `"Muninn" chief of staff`, `"Muninn" software`, and `"Corvus" AI software` / `"Corvus" chief of staff` to the query set.

Any single-word CORVUS hit in a primary class is always a candidate, regardless of other words in the mark.

Normalization: uppercase, strip punctuation, drop a leading "THE" before matching (registered marks are "The Corvus Effect" and "The Corvus Roost").

Podcast coverage: The Corvus Effect and the logo are registered for podcasts. Add podcast-related terms to triage context for those two marks, and treat any CORVUS-formative podcast name as at least `watch`.

### Known baseline (not new, do not alert)

Seen in the 11/2026 knockout reports and judged "nothing new" by Sprout. Seed as `known` so they appear in history but never alert unless their status changes (e.g., a new USPTO filing by the same party):

- Corvus Coaching (life coach, nowthenmagazine.com)
- Corvus Innovation (executive career coaching, corvusinnovation.com)
- Corvus Consulting, LLC (defense consulting, corvus-consulting-llc.com)
- Corvus Wellness (massage therapy, corvuswellness.ca)

Seed the noise list too (mark as `noise`, never triaged by the LLM): Marvel "Corvus Glaive" / "Corvus and Proxima", Warhammer "Corvus Corax", Epic Seven "Dark Corvus", Corvus Insurance, Corvus Coffee, Corvus Pharmaceuticals, Corvus Robotics, Corvus Energy, Corvus Cycles, blackcrows Corvus ski, Corvus Airlines, Wikipedia genus page.

## 3. Architecture

```
Render cron: tm-uspto-daily   (daily, 07:15 ET)   -> USPTO daily applications feed
Render cron: tm-web-weekly    (Mon 06:45 ET)      -> web + social search
Render cron: tm-biz-monthly   (1st, 06:30 ET)     -> business listings (phase 3, optional)
        |
        v
 Postgres (existing Muninn DB, schema `tm_watch`)
        |
        v
 Triage step (deterministic pre-filter -> Anthropic API on candidates only)
        |
        +--> Context DB entry -> morning brief  (every run, including "0 new")
        +--> Email to Scott   (escalate tier only)
```

- Language: Python 3.12 (match Muninn's stack if different; follow existing repo conventions).
- One shared package, three entrypoints. Each cron is idempotent: re-running the same day does not duplicate hits.
- Render's filesystem does not survive between runs. All state lives in Postgres.

## 4. Phase 1: USPTO daily feed (build first)

Source: USPTO Open Data Portal (data.uspto.gov), bulk product "Trademark Full Text XML Data (No Images): Daily Applications." Covers new applications, publications for opposition, registrations, cancellations and amendments.

Access: since 2026-06-18 the ODP requires a USPTO.gov account; the API requires an API key. Scott creates the account and key; store as `USPTO_ODP_API_KEY`.

Steps per run:

1. Determine which daily files are unprocessed (track `source_file_date` in `runs`). Backfill up to 14 days if the job missed days.
2. Download, stream-parse the XML (do not load whole file into memory; test peak memory against one real file before choosing the Render instance size).
3. For each case file extract: serial no., registration no., mark text, filing date, status code, status date, publication date, classes, goods/services text, design codes, owner name, owner location, attorney, and the event type (new filing / published / registered / other).
4. Pre-filter (deterministic, no LLM):
   - Drop if owner matches our exclusion list.
   - Word marks: normalized mark text (uppercase, strip punctuation) contains any watch term, OR fuzzy match (Levenshtein ratio >= 0.85 or Double Metaphone equal) on the CORVUS token.
   - Logo: any configured design code present.
   - Keep only if a class intersects primary or related classes.
5. Upsert candidates into `hits` keyed by (`source`='uspto', `external_id`=serial). If the hit exists and the status changed, record a status event and re-triage.
6. Opposition window: when event type is "published for opposition," set `action_deadline = publication_date + 30 days` and force tier to at least `watch`. If primary-class overlap, force `escalate`. (Extensions of time to oppose exist; the attorney decides. The system only reports the base deadline.)
7. Include a TSDR link for each hit: `https://tsdr.uspto.gov/#caseNumber={serial}&caseType=SERIAL_NO&searchType=statusSearch`.

## 5. Phase 2: Web and social search

Do NOT use Google Custom Search JSON API (closed to new customers; discontinued 2027-01-01). Use Brave Search API, or another SERP API behind a small adapter interface so the provider can be swapped. Key: `SEARCH_API_KEY`, `SEARCH_PROVIDER`.

Query set per mark (mirrors the knockout report sections):

- Common law: `"{mark}"`
- Class context: `"{mark}" coaching`, `"{mark}" consulting`, `"{mark}" leadership`, `"{mark}" podcast`, `"{mark}" workshop`, `"{mark}" wellness`
- Social: `"{mark}" site:instagram.com`, `site:linkedin.com`, `site:youtube.com`, `site:facebook.com`, `site:tiktok.com`
- Logo has no text query; skip in phase 2.

Per result: canonicalize URL, dedupe on canonical URL, drop noise-list domains, skip our own domains (corvussolutions.co, podcast listings for The Corvus Effect, @corvusbizops). Upsert into `hits` with `source`='web'.

Budget: cap queries per run in config (`SEARCH_MAX_QUERIES`, default 60). Log the count in `runs`.

## 5b. Our own registrations: status and maintenance deadlines

Low effort, high value. Once a week, `tm-uspto-daily` also checks the status of our four registrations (via the ODP / TSDR status endpoint, by registration number) and writes any change (new office action, cancellation, assignment, post-registration filing) to the brief as `escalate`.

Store and surface the maintenance deadlines (computed from the registration date, per the certificates):

| Mark | Reg. No. | Section 8 declaration window (years 5-6) | Grace period ends | Section 8 + 9 renewal window (years 9-10) |
|---|---|---|---|---|
| Corvus | 7,905,313 | 2030-08-19 to 2031-08-19 | 2032-02-19 | 2034-08-19 to 2035-08-19 |
| The Corvus Effect | 7,905,977 | 2030-08-19 to 2031-08-19 | 2032-02-19 | 2034-08-19 to 2035-08-19 |
| Logo | 7,930,114 | 2030-09-02 to 2031-09-02 | 2032-03-02 | 2034-09-02 to 2035-09-02 |
| The Corvus Roost | 7,958,029 | 2030-09-23 to 2031-09-23 | 2032-03-23 | 2034-09-23 to 2035-09-23 |

The brief shows a reminder when a window opens and monthly while it is open. Missing the declaration cancels the registration. Compute dates in code from `registered_on`; the table is for test fixtures.

## 6. Phase 3 (optional): Business listings

Sprout's report includes business-database listings (D&B-style). Cheaper substitutes: OpenCorporates API (paid) or state Secretary of State searches, Georgia first. Build only if phases 1-2 are stable and Scott decides it is worth the cost. Same `hits` table, `source`='business'.

## 7. Triage

Only candidates that pass the pre-filter, are not `known`, and are not `noise` reach the LLM.

Model: Anthropic API, model name in `TRIAGE_MODEL` env var. Structured JSON output:

```json
{
  "tier": "clear | watch | escalate",
  "mark_similarity": "low | medium | high",
  "services_relatedness": "low | medium | high",
  "affected_marks": ["corvus", "corvus_effect"],
  "reason": "one or two sentences, plain English",
  "confidence": 0.0
}
```

Rubric given to the model (likelihood-of-confusion factors, simplified):

- Similarity of the marks in sight, sound and meaning to any of the four marks.
- Relatedness of goods/services to the filed descriptions in section 2.
- Overlap in customers and channels (coaching, consulting, leadership, personal development, podcasts, courses for business owners and professionals).
- `escalate`: high similarity AND related services, or any USPTO filing published for opposition in a primary class.
- `watch`: one factor high, the other medium; or a new use in an adjacent class.
- `clear`: unrelated industry or only a shared dictionary word.

The model is told it is producing a screening note for an attorney, not a legal opinion. Low confidence (< 0.6) bumps `clear` to `watch`.

Scott's dispositions override triage and are stored (section 8). A hit Scott marks `known` or `noise` never alerts again unless a new USPTO event occurs.

## 8. Data model (schema `tm_watch`)

- `marks` (key, display_name, type, reg_no, serial_no, registered_on, classes, goods_services_registered, watch_scope_text, active)
- `watch_terms` (mark_key, term, kind: term | design_code | letter_code, class_scope)
- `runs` (id, job, started_at, finished_at, status: ok | partial | failed, source_file_date, items_scanned, candidates, new_hits, error_text)
- `hits` (id, source, external_id, mark_text, owner, url, classes, goods_services, design_codes, status, action_deadline, first_seen_run, last_seen_run, raw jsonb)
- `hit_events` (hit_id, run_id, event: new | status_change | republished, detail)
- `triage` (hit_id, run_id, tier, mark_similarity, services_relatedness, affected_marks, reason, confidence, model)
- `dispositions` (hit_id, decided_at, decision: known | noise | watch | sent_to_attorney | resolved, note)

## 9. Delivery and proof of run

Every run, success or failure, writes a `runs` row and one Context DB entry for the morning brief:

```
Trademark watch (USPTO daily, 2026-12-02): ran OK. 4,812 filings scanned, 3 candidates, 0 new. Next deadline: none.
```

Escalations add an email to scott@corvussolutions.co (no subject-line conventions required beyond a plain "Trademark watch: needs attorney review"). Body is attorney-ready: mark, serial/URL, owner, classes, goods/services, which Corvus mark it may conflict with, triage reason, deadline, TSDR link. Scott forwards to Sprout if he agrees.

Dead-run detection: the morning brief checks `runs` and shows a warning if `tm-uspto-daily` has no `ok` run in the last 3 days, or `tm-web-weekly` none in 10 days. A missing run must be visible; silence is never treated as "clear."

Integration point: use the existing corvus-context write path (whatever Muninn already uses to put items in the brief). Do not invent a new channel.

## 10. Config (Render env vars)

`DATABASE_URL`, `USPTO_ODP_API_KEY`, `SEARCH_PROVIDER`, `SEARCH_API_KEY`, `SEARCH_MAX_QUERIES`, `ANTHROPIC_API_KEY`, `TRIAGE_MODEL`, `ALERT_EMAIL_TO`, email sender credentials (reuse Muninn's), `CONTEXT_DB_*` (reuse Muninn's), `DRY_RUN` (true = no email, no Context DB write; print to log).

## 11. Parallel run with Sprout (validation)

Run for 2-3 monthly Sprout cycles before any renewal decision.

- Each month, compare Sprout's email and knockout PDF against the system's hits for the same window.
- Success: (a) every item Sprout flags is also caught; (b) the system surfaces any USPTO filing Sprout's report shows; (c) no missed runs; (d) false `escalate` rate low enough that Scott does not start ignoring alerts.
- Record each month's comparison as a `dispositions` note or a short entry in the Context DB.

Renewal timing: the CORVUS monitoring renewed 10/2026; the other three renewed around 7-8/2026.

## 12. Build order and acceptance tests

1. Schema + seed (marks, terms, known, noise). Test: seed is idempotent.
2. USPTO downloader + streaming parser. Test: one real daily file parses; peak memory recorded.
3. Pre-filter. Tests with fixtures: our own filing is excluded; "KORVUS COACHING" in 041 is a candidate; "CORVUS" in class 012 (vehicles) is dropped; a bird-design mark in 041 is a candidate for `corvus_logo`.
4. Upsert + events + opposition deadline. Test: re-running the same file creates no duplicates; a status change creates one `hit_events` row.
4b. Own-registration status check + maintenance deadlines (section 5b). Test: deadlines computed from `registered_on` match the section 5b table.
5. Run log + Context DB write + dead-run warning. Test: forced failure writes a `failed` run and shows in the brief.
6. Triage with `DRY_RUN=true`, then live. Test: fixtures for each tier.
7. Email escalation. Test: only `escalate` sends.
8. Deploy `tm-uspto-daily` to Render. First live run = baseline: record everything, alert on nothing.
9. Phase 2 web search, same pattern, same baseline-first rule.
10. Phase 3 only on Scott's go.

## 13. Open items for Scott

- Create the USPTO.gov account and ODP API key.
- Search provider choice and budget.
- Which Render Postgres instance holds the Context DB, and whether this job may write to it.
- Sprout's per-mark annual price (decides whether phases 2-3 are worth building).
- Confirm keeping Sprout's wider watch scope (041/044/045) even though all four registrations are Class 41 only (section 2b). Default: keep it.
- Raise with Sprout (monitoring is not protection): (a) clearance search and possible filing for MUNINN in 042/009 before wider launch; (b) whether CORVUS should be filed in 042 and 035 to match the business as it now operates.

Resolved 2026-11-29: registration and serial numbers for all four marks (section 2a, from the certificates). Podcast coverage confirmed for The Corvus Effect and the logo.
