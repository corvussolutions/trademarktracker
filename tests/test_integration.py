"""Integration tests against a real Postgres (set TEST_DATABASE_URL; skipped otherwise).
External services (USPTO ODP, TSDR, search, Anthropic, Gmail) are mocked."""
import os
import shutil
from datetime import date
from pathlib import Path

import pytest

TEST_DB = os.getenv("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not TEST_DB, reason="TEST_DATABASE_URL not set")

FIX = Path(__file__).parent / "fixtures" / "daily_sample.xml"


@pytest.fixture()
def env(monkeypatch, tmp_path):
    import psycopg2
    conn = psycopg2.connect(TEST_DB)
    conn.autocommit = True
    with conn.cursor() as cur:
        cur.execute("DROP SCHEMA IF EXISTS tm_watch CASCADE")
        cur.execute("CREATE TABLE IF NOT EXISTS muninn_observability_signals (id serial primary key, behavior_type text, "
                    "behavior_name text, signal_status text, context jsonb, error_message text, execution_time_ms int, "
                    "trigger_type text, signal_date timestamptz default now())")
        cur.execute("TRUNCATE muninn_observability_signals")
    conn.close()
    for k, v in {"DATABASE_URL": TEST_DB, "USPTO_ODP_API_KEY": "k", "SEARCH_API_KEY": "k",
                 "ANTHROPIC_API_KEY": "k", "TOKEN_JSON": "{}", "DRY_RUN": "false"}.items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("BASELINE", raising=False)
    monkeypatch.delenv("CORVUS_CONTEXT_DB_URL", raising=False)

    from tm_watch import deliver, jobs, registrations, triage, uspto, web

    state = {"files": [uspto.DailyFile("apc261127.zip", "https://x/apc261127.zip", date(2026, 11, 27))],
             "status": {}, "emails": [], "search": {}, "triage_calls": 0, "fail_uspto": False}

    def list_files(self, start, end):
        if state["fail_uspto"]:
            raise RuntimeError("forced failure")
        return state["files"]

    def download(self, f):
        p = tmp_path / f"copy_{f.file_name}.xml"
        shutil.copy(FIX, p)
        return str(p)

    monkeypatch.setattr(uspto.OdpClient, "list_daily_files", list_files)
    monkeypatch.setattr(uspto.OdpClient, "download", download)

    def fetch_status(reg_no, key, base):
        code = state["status"].get(reg_no, "700")
        return {"status_code": code, "status_text": "Registered" if code == "700" else "Office action",
                "status_date": "2025-08-19", "event_count": 5, "last_event": None, "owner": "Corvus",
                "fingerprint": f"fp-{code}"}
    monkeypatch.setattr(registrations, "fetch_status", fetch_status)

    class FakeSearch:
        def search(self, q, count):
            return [web.SearchResult(t, u, s, q) for (t, u, s) in state["search"].get(q, [])]
    monkeypatch.setattr(web, "get_provider", lambda name, key: FakeSearch())

    def fake_triage(self, hit, info):
        state["triage_calls"] += 1
        tier = "escalate" if "MUNINN" in (hit.get("mark_text") or "").upper() or "KORVUS" in (hit.get("mark_text") or "") else "clear"
        res = triage.TriageResult(tier, "high", "high", list(hit.get("matched_marks") or []), "registered",
                                  "fake", 0.9, "fake-model")
        return triage.apply_overrides(res, hit, info)
    monkeypatch.setattr(triage.Triager, "__init__", lambda self, *a, **k: None)
    monkeypatch.setattr(triage.Triager, "triage", fake_triage)
    monkeypatch.setattr(deliver, "send_email", lambda *a, **k: state["emails"].append(a))
    monkeypatch.setattr(jobs, "today_et", lambda: date(2026, 11, 30))
    return state


CLEAR = "Trademark watch: weekly report, nothing needs action"
ATTORNEY = "Trademark watch: needs attorney review"


def subjects(env):
    return [e[2] for e in env["emails"]]


def q(sql, *args):
    import psycopg2
    import psycopg2.extras
    conn = psycopg2.connect(TEST_DB, cursor_factory=psycopg2.extras.RealDictCursor)
    try:
        with conn.cursor() as cur:
            cur.execute(sql, args)
            return cur.fetchall() if cur.description else None
    finally:
        conn.commit()
        conn.close()


def test_seed_idempotent(env):
    from tm_watch import db
    with db.connect(TEST_DB) as conn:
        db.migrate(conn); db.seed_all(conn)
        counts1 = q("SELECT (SELECT COUNT(*) FROM tm_watch.marks) m, (SELECT COUNT(*) FROM tm_watch.watch_terms) t, "
                    "(SELECT COUNT(*) FROM tm_watch.seed_entities) e")[0]
        db.migrate(conn); db.seed_all(conn)
    assert q("SELECT (SELECT COUNT(*) FROM tm_watch.marks) m, (SELECT COUNT(*) FROM tm_watch.watch_terms) t, "
             "(SELECT COUNT(*) FROM tm_watch.seed_entities) e")[0] == counts1
    from tm_watch import seed
    assert counts1["m"] == 5 + len(seed.RENAME_CANDIDATES)


def test_weekly_baseline_then_live(env):
    from tm_watch import jobs
    env["search"]['"Corvus"'] = [
        ("Corvus Insurance | Cyber", "https://www.corvusinsurance.com", "cyber insurance"),
        ("Corvus Solutions", "https://corvussolutions.co/", "our own site"),
        ("Corvus Academy leadership coaching", "https://corvusacademy.example/?utm_source=x", "Corvus Academy coaching"),
    ]
    # First run = baseline: everything recorded, nothing emailed.
    assert jobs.weekly() == 0
    hits = q("SELECT source, external_id, action_deadline FROM tm_watch.hits ORDER BY source, external_id")
    ids = {h["external_id"] for h in hits}
    assert {"99111111", "99444444", "99555555"} <= ids          # candidates
    assert not {"99222222", "99333333"} & ids                    # class 012 dropped, own filing excluded
    assert "https://corvusacademy.example/" in ids and not any("corvussolutions" in i for i in ids)
    pub = next(h for h in hits if h["external_id"] == "99555555")
    assert str(pub["action_deadline"]) == "2026-12-24"
    assert subjects(env) == [CLEAR]                              # every run reports; baseline lists nothing
    assert "Nothing needs attorney review" in env["emails"][0][3]
    assert q("SELECT COUNT(*) n FROM tm_watch.runs WHERE baseline")[0]["n"] == 2
    noise = q("SELECT h.external_id FROM tm_watch.dispositions d JOIN tm_watch.hits h ON h.id = d.hit_id WHERE d.decision = 'noise'")
    assert [r["external_id"] for r in noise] == ["https://corvusinsurance.com/"]
    calls_after_baseline = env["triage_calls"]
    assert calls_after_baseline == 4   # 3 USPTO + Corvus Academy; noise not triaged
    obs = q("SELECT signal_status FROM muninn_observability_signals")
    assert [o["signal_status"] for o in obs] == ["success"]

    # Same file again: already processed, no duplicates, no new triage, no email.
    assert jobs.weekly() == 0
    assert q("SELECT COUNT(*) n FROM tm_watch.hits WHERE source='uspto'")[0]["n"] == 3
    assert env["triage_calls"] == calls_after_baseline
    assert subjects(env) == [CLEAR, CLEAR]

    # Re-processing the same file (forced) creates no duplicate hits or events.
    q("DELETE FROM tm_watch.source_files")
    assert jobs.weekly() == 0
    assert q("SELECT COUNT(*) n FROM tm_watch.hit_events")[0]["n"] == 5   # 3 USPTO + 2 web
    assert env["triage_calls"] == calls_after_baseline

    # Status change on an existing hit -> one status_change event, re-triage, and an email (no longer baseline).
    q("DELETE FROM tm_watch.source_files")
    q("UPDATE tm_watch.hits SET status = '630', status_date = '2026-11-01' WHERE external_id = '99111111'")
    assert jobs.weekly() == 0
    ev = q("SELECT event FROM tm_watch.hit_events e JOIN tm_watch.hits h ON h.id = e.hit_id WHERE h.external_id = '99111111' ORDER BY e.id")
    assert [e["event"] for e in ev] == ["new", "status_change"]
    assert subjects(env)[:-1] == [CLEAR] * (len(env["emails"]) - 1)
    _, to, subject, text, _ = env["emails"][-1]
    assert subject == "Trademark watch: needs attorney review" and "KORVUS COACHING" in text and "tsdr.uspto.gov" in text
    assert "MUNINN" not in text   # baseline escalation, already suppressed


def test_registration_change_escalates(env):
    from tm_watch import jobs
    assert jobs.weekly(("registrations",)) == 0
    assert subjects(env) == [CLEAR]
    env["status"]["7905313"] = "601"
    assert jobs.weekly(("registrations",)) == 0
    assert subjects(env) == [CLEAR, ATTORNEY] and "OUR REGISTRATION CHANGED" in env["emails"][1][3]


def test_forced_failure_visible_in_brief(env):
    from tm_watch import jobs
    env["fail_uspto"] = True
    assert jobs.weekly(("uspto",)) == 1
    run = q("SELECT status, error_text FROM tm_watch.runs WHERE job = 'tm-uspto'")[0]
    assert run["status"] == "failed" and "forced failure" in run["error_text"]
    row = q("SELECT dead_run_warning, last_status FROM tm_watch.brief_status WHERE job = 'tm-uspto'")[0]
    assert row["last_status"] == "failed" and "no OK run" in row["dead_run_warning"]
    assert q("SELECT signal_status FROM muninn_observability_signals")[0]["signal_status"] == "failure"
    assert subjects(env) == ["Trademark watch: run had problems"] and "forced failure" in env["emails"][0][3]


def test_crash_still_sends_failure_email(env, monkeypatch):
    from tm_watch import db, jobs

    def boom(url):
        raise RuntimeError("database unreachable")
    monkeypatch.setattr(db, "connect", boom)
    assert jobs.weekly() == 1
    assert subjects(env) == ["Trademark watch: run FAILED"] and "database unreachable" in env["emails"][0][3]


def test_dry_run_sends_nothing(env, monkeypatch):
    from tm_watch import jobs
    monkeypatch.setenv("DRY_RUN", "true")
    monkeypatch.setenv("BASELINE", "false")
    assert jobs.weekly(("uspto",)) == 0
    assert env["emails"] == []
    assert q("SELECT COUNT(*) n FROM muninn_observability_signals")[0]["n"] == 0


def test_triage_cap_prefers_live_events_over_baseline_backlog(env, monkeypatch):
    """With a cap smaller than the backlog, a live (non-baseline) event is triaged before baseline hits,
    and the summary reports how many are still pending."""
    from tm_watch import jobs
    monkeypatch.setenv("TRIAGE_MAX_PER_RUN", "1")
    assert jobs.weekly() == 0                       # baseline: 1 of 3 USPTO hits triaged
    assert env["triage_calls"] == 1
    assert "2 still pending" in q("SELECT summary FROM tm_watch.runs WHERE job = 'tm-triage'")[0]["summary"]

    # A live status change on a not-yet-triaged hit jumps the queue.
    untriaged = q("SELECT h.id, h.external_id FROM tm_watch.hits h WHERE NOT EXISTS "
                  "(SELECT 1 FROM tm_watch.triage t WHERE t.hit_id = h.id) ORDER BY h.id DESC LIMIT 1")[0]
    q("DELETE FROM tm_watch.source_files")
    q("UPDATE tm_watch.hits SET status = 'old', status_date = '2026-01-01' WHERE id = %s", untriaged["id"])
    assert jobs.weekly() == 0
    latest = q("SELECT hit_id FROM tm_watch.triage ORDER BY created_at DESC, id DESC LIMIT 1")[0]
    assert latest["hit_id"] == untriaged["id"]


def test_rescreen_marks_dropped_hits_noise_and_requeues_kept(env):
    from tm_watch import db, jobs
    assert jobs.weekly() == 0
    # Simulate a hit kept under an older, looser rule: an eagle-only design code.
    q("UPDATE tm_watch.hits SET raw = jsonb_set(raw, '{design_codes}', '[\"031501\"]') WHERE external_id = '99444444'")
    q("INSERT INTO tm_watch.watch_terms (mark_key, term, kind) VALUES ('corvus_logo', '03.15', 'design_code')")
    with db.connect(TEST_DB) as conn:
        c = jobs.rescreen(conn, apply=False)
    assert c["dropped"] == 1 and not q("SELECT 1 FROM tm_watch.dispositions WHERE note LIKE 'rescreen%%'")
    with db.connect(TEST_DB) as conn:
        c = jobs.rescreen(conn, apply=True)
    assert c == {"checked": 3, "dropped": 1, "kept": 2, "retriage": 2, "own_web": 0, "human_skipped": 0}   # KORVUS + MUNINN escalated earlier
    assert not q("SELECT 1 FROM tm_watch.watch_terms WHERE term = '03.15'")   # stale code removed by seed sync
    noise = q("SELECT h.external_id FROM tm_watch.dispositions d JOIN tm_watch.hits h ON h.id = d.hit_id "
              "WHERE d.note LIKE 'rescreen%%'")
    assert [n["external_id"] for n in noise] == ["99444444"]
    calls = env["triage_calls"]
    assert jobs.weekly() == 0
    assert env["triage_calls"] == calls + 2 and set(subjects(env)) == {CLEAR}   # re-triaged, baseline: not listed


def test_rescreen_never_overwrites_a_human_decision(env):
    from tm_watch import db, jobs
    assert jobs.weekly() == 0
    q("UPDATE tm_watch.hits SET raw = jsonb_set(raw, '{design_codes}', '[\"031501\"]') WHERE external_id = '99444444'")
    q("INSERT INTO tm_watch.dispositions (hit_id, decision, note, decided_by) "
      "SELECT id, 'sent_to_attorney', 'x', 'scott' FROM tm_watch.hits WHERE external_id = '99444444'")
    with db.connect(TEST_DB) as conn:
        c = jobs.rescreen(conn, apply=True)
    assert c["dropped"] == 1 and c["human_skipped"] == 1
    d = q("SELECT d.decision FROM tm_watch.dispositions d JOIN tm_watch.hits h ON h.id = d.hit_id "
          "WHERE h.external_id = '99444444' ORDER BY d.id")
    assert [r["decision"] for r in d] == ["sent_to_attorney"]
