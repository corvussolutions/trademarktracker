# Corvus Trademark Watch

A weekly Render cron that does the work behind Sprout Law's monthly monitoring reports for the four
registered Corvus marks plus the unregistered MUNINN name. Spec: [TRADEMARK_WATCH_SPEC.md](TRADEMARK_WATCH_SPEC.md).
Registered rights are seeded from the USPTO certificates in this folder (`98895483.pdf`, `98900335.pdf`,
`98931522.pdf`, `98967027.pdf`): see `tm_watch/seed.py`.

## What one weekly run does

`python -m tm_watch weekly` (Render: `corvus-tm-watch-weekly`, Mondays 09:15 UTC)

1. **Migrate + seed** the `tm_watch` schema in the shared `corvus_logs` Postgres. Idempotent.
2. **Own registrations** (spec 5b): TSDR status for Reg. 7,905,313 / 7,905,977 / 7,930,114 / 7,958,029.
   Any change escalates. Section 8 and 8+9 maintenance windows are computed from `registered_on`.
3. **USPTO daily feed** (phase 1): lists the ODP daily-application files for the last
   `USPTO_BACKFILL_DAYS` (14), processes the ones not yet in `tm_watch.source_files`, stream-parses each,
   and pre-filters deterministically: owner exclusion, watch terms, fuzzy CORVUS, the logo's design codes
   (03.15.25 crows/ravens, or 27.03.03 animals forming letters together with a 03.15 bird code; from its TSDR record),
   then class scope. Published-for-opposition hits get `action_deadline = publication + 30 days`.
4. **Web + social search** (phase 2): 67 Brave queries (budget `SEARCH_MAX_QUERIES` = 75), dedupe by
   canonical URL, drop our own sites, mark seeded known/noise parties.
5. **Triage** (spec 7): each new hit or status change (up to `TRIAGE_MAX_PER_RUN`, 200; live events before
   baseline backlog, and the summary says how many are left) goes to Claude (`TRIAGE_MODEL`) for a structured
   `clear | watch | escalate` call. Deterministic overrides are applied afterwards: opposition floor,
   related-class cap, MUNINN in 009/035/042 always escalates, CORVUS podcast floor, and low confidence
   bumps a clear to watch. A word or sound-alike match published in this run's files gets at least watch;
   a watch-term match in a primary class gets escalate. Design-only matches get the model's own tier.
6. **Deliver** (spec 9): `tm_watch.runs` rows per component, a `muninn_observability_signals` row
   (`tm_watch_weekly`), an optional Context DB scope version, and one report email every run (escalations
   first; otherwise "nothing needs action" or "run had problems"). A crash sends "run FAILED".

**Muninn rename candidates** (`seed.RENAME_CANDIDATES`: Profectus, Incrementum, Auctus, Vǫxtr, Gróa, Ingwaz,
Berkano) are watched like Muninn in the USPTO feed, plus two web queries each ("<name>" AI / software). They are
not in use, so a hit on a candidate alone is capped at watch and never makes an attorney email; the weekly email
lists them under "Rename candidates". To add or drop a name, edit that list.

The first OK run for each source (dry or live) is the **baseline**: everything is recorded and triaged, nothing is
emailed. Later events on those hits (for example, a status change) do email.

## Deploy

1. Create a new GitHub repo from this folder and connect it to Render as a Blueprint (`render.yaml`).
2. Set the secrets: `CORVUS_LOGS_DB_URL` (the **external** URL, `...render.com`; connections use
   verify-full TLS against `certs/render_postgres_roots.pem`, matching the other Corvus services), `USPTO_ODP_API_KEY` (and `USPTO_TSDR_API_KEY` if TSDR
   needs its own key), `SEARCH_API_KEY` (Brave), `ANTHROPIC_API_KEY`, `TOKEN_JSON` (Muninn's Gmail
   token, which needs the `gmail.send` scope). The `corvus_db` env group supplies `CORVUS_CONTEXT_DB_URL`.
3. `render.yaml` now sets `DRY_RUN=false` (a Blueprint sync resets the dashboard value to the file's). For a
   fresh deploy, set it to `true` in the file first, then trigger the job by hand ("Trigger Run"). In the log, check the summary
   lines, the `peak RSS` line per USPTO file (size the instance from it), and the
   `DRY_RUN: would email` block.
4. Set `DRY_RUN=false`. A dry run that finishes OK already counts as the baseline (its hits and processed
   files are stored), so the next live run alerts on anything new. To redo the baseline, run with `BASELINE=true`.
5. Optional: apply `sql/add_trademark_watch_scope.sql` to the Context DB so each run publishes
   `get_corvus_context(scope='trademark_watch')`.

## Showing it in the brief

`tm_watch.brief_status` has one row per component (`tm-registrations`, `tm-uspto`, `tm-web`,
`tm-triage`) with `last_summary` and a `dead_run_warning`. The warning is non-null when a component has
had no OK run in 10 days, so a job that never started still shows up. The morning or Sunday brief only
needs:

```sql
SELECT last_summary, dead_run_warning FROM tm_watch.brief_status;
```

That one-query change to `morning-brief` / `sunday_morning_brief.py` is not part of this repo.

## Day-to-day

```bash
python -m tm_watch brief                                  # status, open escalate/watch items, deadlines
python -m tm_watch dispose 42 known "Sprout reviewed 12/2026"
python -m tm_watch dispose 43 sent_to_attorney
python -m tm_watch weekly --only uspto                    # run one component
python -m tm_watch parse-file apc261127.zip               # parse a real daily file locally, show peak memory
python -m tm_watch rescreen [--apply]                     # after changing pre-filter rules: re-check stored hits
```

`known` and `noise` dispositions stop re-alerting until a newer USPTO event arrives for that hit.

## Tests

```bash
python -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest                                          # unit tests
TEST_DATABASE_URL=postgresql://localhost/tmtest .venv/bin/python -m pytest   # + Postgres integration
```

The integration tests drop and recreate the `tm_watch` schema, so never point them at production.

## Not yet verified against live services

- **ODP bulk API response shape.** The listing endpoint (`/api/v1/datasets/products/TRTDXFAP`,
  header `X-API-KEY`) exists and returns 401 without a key. The parser walks the JSON for any
  `fileName` + `fileDownload*` entry rather than assuming exact field paths. Check the first run's
  "files listed" log line.
- **Daily XML structure.** Parsing follows the USPTO trademark daily-applications DTD and has been
  tested against a hand-built fixture. Run `parse-file` on one real file before going live.
- **TSDR status XML element names.** The first run stores a baseline fingerprint. If the status
  fields come back empty, adjust `registrations.fetch_status`.
- **Own podcast listings.** Add the Apple/Spotify URLs for The Corvus Effect as `own` entities in
  `seed.py`. They are not matched by title, so a third party's "Corvus Effect" show is still caught.
