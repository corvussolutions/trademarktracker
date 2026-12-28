"""Job orchestration. The weekly Render cron runs `python -m tm_watch weekly`, which executes each
component (own registrations, USPTO feed, web search), triages new candidates, and delivers.
Each component writes its own tm_watch.runs row so one failing source does not hide the others."""
from __future__ import annotations

import html
import logging
import os
import resource
import sys
import time
import traceback
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from . import db, deliver, registrations, seed, store, uspto, web
from .config import Config
from .prefilter import evaluate_uspto, evaluate_web, match_entity, match_own_web
from .triage import Triager

log = logging.getLogger(__name__)
ET = ZoneInfo("America/New_York")


@dataclass
class ComponentResult:
    job: str
    status: str = "ok"
    summary: str = ""
    run_id: int | None = None
    baseline: bool = False
    error: str | None = None
    extra: dict = field(default_factory=dict)


def today_et() -> date:
    return datetime.now(ET).date()


def _peak_mb() -> float:
    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return rss / (1024 * 1024) if sys.platform == "darwin" else rss / 1024


def _prefilter_info(fr) -> dict:
    return {"matches": [asdict(m) for m in fr.matches], "best_scope": fr.best_scope}


# ---------------------------------------------------------------------------- components

def run_registrations(conn, cfg: Config, watch: dict, today: date) -> ComponentResult:
    job = "tm-registrations"
    res = ComponentResult(job)
    marks = {k: m for k, m in watch["marks"].items() if m.get("reg_no")}
    with conn.cursor() as cur:
        res.run_id = store.start_run(cur, job, baseline=False, dry_run=cfg.dry_run)
    conn.commit()
    changes, errors, checked = [], [], 0
    reminders = registrations.maintenance_reminders(marks, today)
    if not cfg.uspto_tsdr_api_key:
        errors.append("no USPTO_TSDR_API_KEY / USPTO_ODP_API_KEY set")
    else:
        for key, m in marks.items():
            try:
                st = registrations.fetch_status(m["reg_no"], cfg.uspto_tsdr_api_key, cfg.uspto_tsdr_base)
            except Exception as e:  # noqa: BLE001 - per-mark isolation
                errors.append(f"{m['display_name']}: {e}")
                continue
            checked += 1
            log.info("TSDR %s (Reg. %s): %s / %s / %s", m["display_name"], m["reg_no"],
                     st.get("status_code") or "-", st.get("status_text") or "-", st.get("status_date") or "-")
            with conn.cursor() as cur:
                cur.execute("SELECT * FROM tm_watch.registration_status WHERE mark_key = %s", (key,))
                prev = cur.fetchone()
                if prev and prev["fingerprint"] != st["fingerprint"]:
                    changes.append(dict(st, display_name=m["display_name"], reg_no=m["reg_no"],
                                        old_status=f"{prev['status_text']} ({prev['status_code']}, {prev['status_date']})"))
                cur.execute(
                    """INSERT INTO tm_watch.registration_status (mark_key, status_code, status_text, status_date, fingerprint, raw, checked_at)
                       VALUES (%s, %s, %s, %s, %s, %s, NOW())
                       ON CONFLICT (mark_key) DO UPDATE SET status_code = EXCLUDED.status_code, status_text = EXCLUDED.status_text,
                           status_date = EXCLUDED.status_date, fingerprint = EXCLUDED.fingerprint, raw = EXCLUDED.raw, checked_at = NOW()""",
                    (key, st["status_code"], st["status_text"], registrations_date(st["status_date"]), st["fingerprint"], db.jsonb(st)),
                )
            conn.commit()
    res.status = "ok" if not errors else ("partial" if checked else "failed")
    res.error = "; ".join(errors) or None
    nd = registrations.next_deadline(marks, today)
    chg = f"{len(changes)} status change(s) (ESCALATE)" if changes else "no status changes"
    res.summary = (f"Trademark watch (own registrations, {today}): {'ran OK' if res.status == 'ok' else res.status.upper()}. "
                   f"{checked}/{len(marks)} checked, {chg}. Next deadline: {nd}."
                   + (f" Errors: {res.error}" if res.error else ""))
    res.extra = {"changes": changes, "reminders": reminders}
    with conn.cursor() as cur:
        store.finish_run(cur, res.run_id, status=res.status, summary=res.summary, error_text=res.error,
                         items_scanned=checked, candidates=len(changes), new_hits=len(changes))
    conn.commit()
    return res


def registrations_date(s: str | None) -> date | None:
    return uspto._parse_date(s)


def run_uspto(conn, cfg: Config, watch: dict, today: date) -> ComponentResult:
    job = "tm-uspto"
    res = ComponentResult(job)
    with conn.cursor() as cur:
        res.baseline = store.is_baseline(cur, job, cfg.baseline_override)
        res.run_id = store.start_run(cur, job, baseline=res.baseline, dry_run=cfg.dry_run)
    conn.commit()
    scanned = candidates = new_hits = 0
    files_done: list[str] = []
    last_date = None
    try:
        cfg.require("uspto_odp_api_key")
        client = uspto.OdpClient(cfg.uspto_odp_api_key, cfg.uspto_odp_base, cfg.uspto_product)
        files = client.list_daily_files(today - timedelta(days=cfg.uspto_backfill_days), today)
        with conn.cursor() as cur:
            done = store.processed_files(cur, "uspto")
        todo = [f for f in files if f.file_name not in done]
        log.info("USPTO: %d files listed in window, %d unprocessed", len(files), len(todo))
        for f in todo:
            path = client.download(f)
            n = 0
            try:
                with conn.cursor() as cur:
                    for rec in uspto.iter_case_files(path, f.file_date):
                        n += 1
                        if not rec.get("serial"):
                            continue
                        fr = evaluate_uspto(rec, watch["marks"])
                        if not fr.keep:
                            continue
                        candidates += 1
                        deadline = uspto.opposition_deadline(rec["publication_date"]) if rec["event_type"] == "published" else None
                        ent = match_entity(watch["entities"], text=rec.get("mark_text") or "", owner=rec.get("owner") or "")
                        raw = dict(rec, prefilter=_prefilter_info(fr), source_file=f.file_name,
                                   seed_entity=ent["name"] if ent else None)
                        hit_id, event = store.upsert_hit(cur, res.run_id, "uspto", rec["serial"], {
                            "mark_text": rec.get("mark_text") or "(design mark)", "owner": rec.get("owner"),
                            "url": rec.get("tsdr_url"), "classes": rec.get("classes"),
                            "goods_services": rec.get("goods_services"), "design_codes": rec.get("design_codes"),
                            "status": rec.get("status_code"), "status_date": rec.get("status_date"),
                            "event_type": rec.get("event_type"), "publication_date": rec.get("publication_date"),
                            "action_deadline": deadline, "matched_marks": fr.mark_keys,
                        }, raw)
                        if event == "new":
                            new_hits += 1
                            # Noise parties are recorded but never triaged. Known parties are NOT suppressed on
                            # USPTO: a new filing by a known party is exactly the change worth reviewing.
                            if ent and ent["kind"] == "noise":
                                store.add_disposition(cur, hit_id, "noise", f"seed: {ent['name']}", decided_by="seed")
                    store.mark_file_processed(cur, "uspto", f.file_name, f.file_date, res.run_id, n)
                conn.commit()
            finally:
                os.unlink(path)
            scanned += n
            files_done.append(f.file_name)
            last_date = f.file_date or last_date
            log.info("USPTO %s: %d case files, peak RSS %.0f MB", f.file_name, n, _peak_mb())
        if not files:
            res.status = "partial"
            res.error = f"no daily files listed for {today - timedelta(days=cfg.uspto_backfill_days)}..{today}"
    except Exception as e:  # noqa: BLE001
        conn.rollback()
        res.status = "partial" if files_done else "failed"
        res.error = f"{type(e).__name__}: {e}"
        log.error("USPTO component failed: %s\n%s", e, traceback.format_exc())
    label = "BASELINE (recorded, no alerts)" if res.baseline else ("ran OK" if res.status == "ok" else res.status.upper())
    res.summary = (f"Trademark watch (USPTO daily feed, {len(files_done)} file(s) through {last_date or 'n/a'}): {label}. "
                   f"{scanned:,} filings scanned, {candidates} candidates, {new_hits} new."
                   + (f" Error: {res.error}" if res.error else ""))
    res.extra = {"peak_mb": round(_peak_mb()), "files": files_done}
    with conn.cursor() as cur:
        store.finish_run(cur, res.run_id, status=res.status, summary=res.summary, error_text=res.error,
                         items_scanned=scanned, candidates=candidates, new_hits=new_hits, source_file_date=last_date)
    conn.commit()
    return res


def run_web(conn, cfg: Config, watch: dict, today: date) -> ComponentResult:
    job = "tm-web"
    res = ComponentResult(job)
    with conn.cursor() as cur:
        res.baseline = store.is_baseline(cur, job, cfg.baseline_override)
        res.run_id = store.start_run(cur, job, baseline=res.baseline, dry_run=cfg.dry_run)
    conn.commit()
    used = scanned = candidates = new_hits = 0
    errors: list[str] = []
    try:
        cfg.require("search_api_key")
        provider = web.get_provider(cfg.search_provider, cfg.search_api_key)
        queries = web.build_queries(watch["marks"])[: cfg.search_max_queries]
        seen: set[str] = set()
        for mark_key, q in queries:
            try:
                results = provider.search(q, cfg.search_results_per_query)
            except Exception as e:  # noqa: BLE001 - one bad query must not stop the run
                errors.append(f"{q}: {e}")
                continue
            finally:
                used += 1
            with conn.cursor() as cur:
                for r in results:
                    scanned += 1
                    if not r.url:
                        continue
                    canon = web.canonical_url(r.url)
                    if canon in seen:
                        continue
                    seen.add(canon)
                    if match_own_web(watch["entities"], r.title, r.snippet, r.url):
                        continue
                    ent = match_entity(watch["entities"], text=r.title, url=r.url)
                    if ent and ent["kind"] == "own":
                        continue
                    fr = evaluate_web(r.title, r.snippet, watch["marks"], mark_key)
                    if not fr.keep:
                        continue
                    candidates += 1
                    raw = {"title": r.title, "snippet": r.snippet, "query": q, "url": r.url,
                           "prefilter": _prefilter_info(fr), "seed_entity": ent["name"] if ent else None}
                    hit_id, event = store.upsert_hit(cur, res.run_id, "web", canon, {
                        "mark_text": r.title[:500], "owner": web_host(r.url), "url": r.url,
                        "matched_marks": fr.mark_keys,
                    }, raw)
                    if event == "new":
                        new_hits += 1
                        if ent and ent["kind"] in ("known", "noise"):
                            store.add_disposition(cur, hit_id, ent["kind"], f"seed: {ent['name']}", decided_by="seed")
            conn.commit()
        res.status = "ok" if not errors else ("partial" if used > len(errors) else "failed")
    except Exception as e:  # noqa: BLE001
        conn.rollback()
        res.status = "failed"
        errors.append(f"{type(e).__name__}: {e}")
        log.error("Web component failed: %s\n%s", e, traceback.format_exc())
    res.error = "; ".join(errors[:5]) + (f" (+{len(errors) - 5} more)" if len(errors) > 5 else "") if errors else None
    label = "BASELINE (recorded, no alerts)" if res.baseline and res.status != "failed" else (
        "ran OK" if res.status == "ok" else res.status.upper())
    res.summary = (f"Trademark watch (web + social, {today}): {label}. {used}/{cfg.search_max_queries} queries, "
                   f"{scanned} results, {candidates} candidates, {new_hits} new."
                   + (f" Errors: {res.error}" if res.error else ""))
    with conn.cursor() as cur:
        store.finish_run(cur, res.run_id, status=res.status, summary=res.summary, error_text=res.error,
                         items_scanned=scanned, candidates=candidates, new_hits=new_hits, queries_used=used)
    conn.commit()
    return res


def web_host(url: str) -> str:
    from .prefilter import host_of
    return host_of(url)


def triage_pending(conn, cfg: Config, watch: dict, run_id: int) -> tuple[int, list[str]]:
    errors: list[str] = []
    with conn.cursor() as cur:
        pending = store.pending_triage(cur, ["uspto", "web"], cfg.triage_max_per_run)
    if not pending:
        return 0, errors
    if not cfg.anthropic_api_key:
        return 0, [f"{len(pending)} hits awaiting triage but ANTHROPIC_API_KEY is not set"]
    triager = Triager(cfg.anthropic_api_key, cfg.triage_model, watch["marks"], cfg.triage_effort, cfg.triage_fallbacks)
    done = 0
    for hit in pending:
        info = (hit.get("raw") or {}).get("prefilter") or {}
        try:
            r = triager.triage(hit, info)
        except Exception as e:  # noqa: BLE001 - left pending, retried next run
            errors.append(f"hit #{hit['id']}: {type(e).__name__}: {e}")
            continue
        with conn.cursor() as cur:
            store.save_triage(cur, hit["id"], run_id, r)
        conn.commit()
        done += 1
    return done, errors


# ---------------------------------------------------------------------------- weekly entrypoint

def weekly(components: tuple[str, ...] = ("registrations", "uspto", "web")) -> int:
    """Run the weekly job. If it crashes outright (database down, bug), still try to send a failure email,
    since the normal report never goes out in that case."""
    try:
        return _weekly(components)
    except Exception as e:  # noqa: BLE001
        log.exception("Weekly trademark watch crashed")
        _send_crash_email(e)
        return 1


def _send_crash_email(e: Exception) -> None:
    try:
        cfg = Config()
        body = (f"The weekly trademark watch stopped before finishing: {type(e).__name__}: {e}\n\n"
                "Check the corvus-tm-watch-weekly logs in Render.\n\n" + traceback.format_exc()[-3000:])
        if cfg.dry_run or not cfg.gmail_token_json:
            log.error("Crash email not sent (%s).", "DRY_RUN" if cfg.dry_run else "TOKEN_JSON unset")
            return
        deliver.send_email(cfg.gmail_token_json, cfg.alert_email_to, deliver.SUBJECT_CRASHED, body,
                           "<pre>" + html.escape(body) + "</pre>")
    except Exception:  # noqa: BLE001
        log.exception("Crash email could not be sent either")


def _weekly(components: tuple[str, ...]) -> int:
    cfg = Config()
    cfg.require("database_url")
    t0 = time.monotonic()
    today = today_et()
    with db.connect(cfg.database_url) as conn:
        db.migrate(conn)
        db.seed_all(conn)
        watch = db.load_watch_config(conn)

        results: list[ComponentResult] = []
        if "registrations" in components:
            results.append(run_registrations(conn, cfg, watch, today))
        if "uspto" in components:
            results.append(run_uspto(conn, cfg, watch, today))
        if "web" in components:
            results.append(run_web(conn, cfg, watch, today))

        # Triage is logged under its own run row so its failures are visible too.
        with conn.cursor() as cur:
            triage_run = store.start_run(cur, "tm-triage", baseline=False, dry_run=cfg.dry_run)
        conn.commit()
        n_triaged, triage_errors = triage_pending(conn, cfg, watch, triage_run)
        with conn.cursor() as cur:
            backlog = store.count_pending_triage(cur, ["uspto", "web"])
        run_ids = [r.run_id for r in results if r.run_id] + [triage_run]
        with conn.cursor() as cur:
            tiers = store.tier_counts_for_run(cur, [triage_run])
            tstatus = "ok" if not triage_errors else ("partial" if n_triaged else "failed")
            tsum = (f"Triage: {n_triaged} triaged (escalate {tiers.get('escalate', 0)}, watch {tiers.get('watch', 0)}, "
                    f"clear {tiers.get('clear', 0)}) with {cfg.triage_model}."
                    + (f" {backlog} still pending (cap TRIAGE_MAX_PER_RUN={cfg.triage_max_per_run})." if backlog else "")
                    + (f" Errors: {'; '.join(triage_errors[:3])}" if triage_errors else ""))
            store.finish_run(cur, triage_run, status=tstatus, summary=tsum,
                             error_text="; ".join(triage_errors) or None, items_scanned=n_triaged)
        conn.commit()

        # One email per run. Escalations lead it; otherwise it says nothing needs action, so silence means the
        # job did not run. An escalation whose triggering event came from a baseline run is recorded but not
        # listed; a later event on the same hit (e.g. status change) is.
        reg = next((r for r in results if r.job == "tm-registrations"), None)
        reg_changes = reg.extra.get("changes", []) if reg else []
        reminders = reg.extra.get("reminders", []) if reg else []
        with conn.cursor() as cur:
            esc = store.unalerted_escalations(cur)
            candidates = store.candidate_hits_for_run(cur, triage_run, sorted(seed.CANDIDATE_KEYS))
            cur.execute("SELECT id FROM tm_watch.runs WHERE baseline")
            baseline_runs = {r["id"] for r in cur.fetchall()}
        to_send = [h for h in esc if h["last_event_run"] not in baseline_runs]
        suppressed = [h for h in esc if h["last_event_run"] in baseline_runs]
        problems = [f"{r.job}: {r.status.upper()}: {r.error}" for r in results if r.status != "ok"]
        if triage_errors:
            problems.append(f"tm-triage: {len(triage_errors)} error(s): {'; '.join(triage_errors[:3])}")
        if backlog > cfg.triage_max_per_run:
            problems.append(f"Triage backlog is {backlog}, more than one run's cap ({cfg.triage_max_per_run}). "
                            "New hits wait a week or more; raise TRIAGE_MAX_PER_RUN or tighten the pre-filter.")
        n_esc = len(to_send) + len(reg_changes)
        esc_note = f"{n_esc} escalation(s)" if n_esc else "no escalations"
        if suppressed:
            esc_note += f", {len(suppressed)} baseline escalation(s) recorded, not listed"
        subject, text, html_body = deliver.format_weekly_report(
            [r.summary for r in results] + [tsum], to_send, reg_changes, watch["marks"], reminders,
            tiers.get("watch", 0), problems, candidates)
        if cfg.dry_run:
            log.info("DRY_RUN: would email %s, subject %r\n%s", cfg.alert_email_to, subject, text)
            email_note = f"DRY_RUN: would email ({esc_note})"
        elif not cfg.gmail_token_json:
            email_note = f"EMAIL NOT SENT: TOKEN_JSON unset ({esc_note})"
            log.error(email_note)
        else:
            try:
                deliver.send_email(cfg.gmail_token_json, cfg.alert_email_to, subject, text, html_body)
                with conn.cursor() as cur:
                    for h in to_send:
                        store.record_alert(cur, h["id"], triage_run, subject)
                    if reg_changes and not to_send:
                        store.record_alert(cur, None, triage_run, subject + " (registration change)")
                conn.commit()
                email_note = f"emailed report ({esc_note})"
            except Exception as e:  # noqa: BLE001
                email_note = f"EMAIL FAILED: {e}"
                log.error(email_note)
        if suppressed and not cfg.dry_run:
            with conn.cursor() as cur:
                for h in suppressed:
                    store.record_alert(cur, h["id"], triage_run, "baseline-suppressed")
            conn.commit()

        summaries = [r.summary for r in results] + [tsum, f"Email: {email_note}."]
        for line in summaries:
            log.info(line)
        for line in reminders:
            log.info("REMINDER: %s", line)

        worst = "failed" if any(r.status == "failed" for r in results) or tstatus == "failed" else (
            "partial" if any(r.status == "partial" for r in results) or tstatus == "partial" else "ok")
        ms = int((time.monotonic() - t0) * 1000)
        if cfg.dry_run:
            log.info("DRY_RUN: skipping observability signal and Context DB write.")
        else:
            deliver.log_observability(conn, worst, " | ".join(summaries),
                                      {"run_ids": run_ids, "components": [r.job for r in results],
                                       "escalations_emailed": len(to_send), "registration_changes": len(reg_changes)},
                                      None if worst == "ok" else "; ".join(filter(None, [r.error for r in results] + triage_errors))[:2000],
                                      ms)
            if cfg.context_db_url:
                deliver.write_context_scope(cfg.context_db_url, cfg.context_scope,
                                            deliver.build_context_markdown(conn, summaries, reminders))
    log.info("Weekly trademark watch finished: %s in %.1fs", worst, ms / 1000)
    # Non-zero exit surfaces a failed cron in Render's dashboard.
    return 0 if worst != "failed" else 1


# ---------------------------------------------------------------------------- rescreen

def rescreen(conn, apply: bool) -> dict[str, int]:
    """Re-run the current USPTO pre-filter over stored hits after a rule change.

    Hits that no longer pass get a 'noise' disposition (kept for the record, never re-triaged unless a newer
    USPTO event arrives). Hits that still pass get their pre-filter details refreshed, and those last triaged
    escalate/watch get a 'rescreen' event so the next run re-triages them under the new rules. The events
    belong to a baseline run, so re-triage never sends email."""
    db.migrate(conn)
    db.seed_all(conn)
    marks = db.load_watch_config(conn)["marks"]
    counts = {"checked": 0, "dropped": 0, "kept": 0, "retriage": 0, "own_web": 0, "human_skipped": 0}
    with conn.cursor() as cur:
        run_id = store.start_run(cur, "tm-rescreen", baseline=True, dry_run=not apply)
        cur.execute("""SELECT h.id, h.raw,
                              (SELECT tier FROM tm_watch.triage t WHERE t.hit_id = h.id ORDER BY created_at DESC LIMIT 1) tier,
                              (SELECT decision FROM tm_watch.dispositions d WHERE d.hit_id = h.id AND decision <> 'note'
                               ORDER BY decided_at DESC LIMIT 1) decision,
                              EXISTS (SELECT 1 FROM tm_watch.dispositions d WHERE d.hit_id = h.id
                                      AND d.decided_by NOT IN ('seed', 'tm-watch')) human_decided,
                              -- already queued by a rescreen this week: do not queue (and pay for) it twice
                              EXISTS (SELECT 1 FROM tm_watch.hit_events e WHERE e.hit_id = h.id AND e.event = 'rescreen'
                                      AND e.created_at > NOW() - INTERVAL '7 days') recent_rescreen
                       FROM tm_watch.hits h WHERE h.source = 'uspto'""")
        rows = cur.fetchall()
        for r in rows:
            counts["checked"] += 1
            raw = dict(r["raw"] or {})
            fr = evaluate_uspto(raw, marks)
            if not fr.keep:
                counts["dropped"] += 1
                if r["human_decided"]:
                    counts["human_skipped"] += 1     # a person already decided; report, never overwrite
                elif r["decision"] != "noise":
                    store.add_disposition(cur, r["id"], "noise",
                                          f"rescreen: no longer passes the pre-filter ({fr.drop_reason})", "tm-watch")
                continue
            counts["kept"] += 1
            raw["prefilter"] = _prefilter_info(fr)
            cur.execute("UPDATE tm_watch.hits SET raw = %s, matched_marks = %s WHERE id = %s",
                        (db.jsonb(raw), fr.mark_keys, r["id"]))
            if r["tier"] in ("escalate", "watch") and not r["recent_rescreen"]:
                counts["retriage"] += 1
                store.add_event(cur, r["id"], run_id, "rescreen", "pre-filter rules changed")
        cur.execute("""SELECT h.id, h.url, h.raw,
                              (SELECT decision FROM tm_watch.dispositions d WHERE d.hit_id = h.id AND decision <> 'note'
                               ORDER BY decided_at DESC LIMIT 1) decision,
                              EXISTS (SELECT 1 FROM tm_watch.dispositions d WHERE d.hit_id = h.id
                                      AND d.decided_by NOT IN ('seed', 'tm-watch')) human_decided
                       FROM tm_watch.hits h WHERE h.source = 'web'""")
        watch_entities = db.load_watch_config(conn)["entities"]
        for r in cur.fetchall():
            raw = r["raw"] or {}
            own = match_own_web(watch_entities, raw.get("title") or "", raw.get("snippet") or "", r["url"] or "")
            if own:
                counts["own_web"] += 1
                if r["human_decided"]:
                    counts["human_skipped"] += 1
                elif r["decision"] != "noise":
                    store.add_disposition(cur, r["id"], "noise", f"rescreen: own property ({own['name']})", "tm-watch")
        summary = (f"Rescreen: {counts['own_web']} web hits are our own properties (noise). "
                   f"{counts['checked']} USPTO hits checked, {counts['dropped']} no longer match (noise), "
                   f"{counts['kept']} still match, {counts['retriage']} queued for re-triage."
                   + (f" {counts['human_skipped']} with a human decision left unchanged." if counts["human_skipped"] else ""))
        store.finish_run(cur, run_id, status="ok", summary=summary, items_scanned=counts["checked"],
                         candidates=counts["kept"], new_hits=0)
    if apply:
        conn.commit()
    else:
        conn.rollback()
    log.info("%s%s", "" if apply else "DRY RUN (nothing saved): ", summary)
    return counts
