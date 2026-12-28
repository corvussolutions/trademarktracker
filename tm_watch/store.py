"""Run log, hit upserts, events, dispositions and pending-triage queries (spec 4.5, 8)."""
from __future__ import annotations

from datetime import date
from typing import Any

from .db import jsonb


# ---------------------------------------------------------------------------- runs

def start_run(cur, job: str, *, baseline: bool, dry_run: bool) -> int:
    cur.execute("INSERT INTO tm_watch.runs (job, baseline, dry_run) VALUES (%s, %s, %s) RETURNING id",
                (job, baseline, dry_run))
    return cur.fetchone()["id"]


def finish_run(cur, run_id: int, *, status: str, summary: str, error_text: str | None = None, **counts: Any) -> None:
    sets = ["finished_at = NOW()", "status = %(status)s", "summary = %(summary)s", "error_text = %(error_text)s"]
    for k in ("items_scanned", "candidates", "new_hits", "queries_used", "source_file_date"):
        if k in counts:
            sets.append(f"{k} = %({k})s")
    cur.execute(f"UPDATE tm_watch.runs SET {', '.join(sets)} WHERE id = %(id)s",
                dict(counts, id=run_id, status=status, summary=summary, error_text=error_text))


def has_ok_run(cur, job: str) -> bool:
    cur.execute("SELECT 1 FROM tm_watch.runs WHERE job = %s AND status IN ('ok', 'partial') LIMIT 1", (job,))
    return cur.fetchone() is not None


def is_baseline(cur, job: str, override: str) -> bool:
    if override in ("true", "1", "yes"):
        return True
    if override in ("false", "0", "no"):
        return False
    return not has_ok_run(cur, job)


# ---------------------------------------------------------------------------- source files

def processed_files(cur, source: str) -> set[str]:
    cur.execute("SELECT file_name FROM tm_watch.source_files WHERE source = %s", (source,))
    return {r["file_name"] for r in cur.fetchall()}


def mark_file_processed(cur, source: str, file_name: str, file_date: date | None, run_id: int, items: int) -> None:
    cur.execute(
        """INSERT INTO tm_watch.source_files (source, file_name, file_date, run_id, items_scanned)
           VALUES (%s, %s, %s, %s, %s)
           ON CONFLICT (source, file_name) DO UPDATE SET run_id = EXCLUDED.run_id,
               items_scanned = EXCLUDED.items_scanned, processed_at = NOW()""",
        (source, file_name, file_date, run_id, items),
    )


# ---------------------------------------------------------------------------- hits

HIT_FIELDS = ("mark_text", "owner", "url", "classes", "goods_services", "design_codes", "status", "status_date",
              "event_type", "publication_date", "action_deadline", "matched_marks")


def upsert_hit(cur, run_id: int, source: str, external_id: str, fields: dict[str, Any], raw: dict[str, Any]) -> tuple[int, str | None]:
    """Insert or update a hit. Returns (hit_id, event) where event is 'new', 'status_change' or None.
    Re-processing the same data produces no event, so runs are idempotent."""
    cur.execute("SELECT id, status, status_date FROM tm_watch.hits WHERE source = %s AND external_id = %s FOR UPDATE",
                (source, external_id))
    row = cur.fetchone()
    vals = {k: fields.get(k) for k in HIT_FIELDS}
    for k in ("classes", "design_codes", "matched_marks"):
        vals[k] = vals[k] or []
    if row is None:
        cur.execute(
            f"""INSERT INTO tm_watch.hits (source, external_id, {', '.join(HIT_FIELDS)}, first_seen_run, last_seen_run, raw)
                VALUES (%(source)s, %(external_id)s, {', '.join('%(' + k + ')s' for k in HIT_FIELDS)}, %(run)s, %(run)s, %(raw)s)
                RETURNING id""",
            dict(vals, source=source, external_id=external_id, run=run_id, raw=jsonb(raw)),
        )
        hit_id = cur.fetchone()["id"]
        add_event(cur, hit_id, run_id, "new", fields.get("event_type"))
        return hit_id, "new"

    hit_id = row["id"]
    event = None
    if source == "uspto" and (row["status"], row["status_date"]) != (vals["status"], vals["status_date"]):
        detail = f"status {row['status']} ({row['status_date']}) -> {vals['status']} ({vals['status_date']}); event {vals['event_type']}"
        add_event(cur, hit_id, run_id, "status_change", detail)
        event = "status_change"
    cur.execute(
        f"""UPDATE tm_watch.hits SET {', '.join(f'{k} = %({k})s' for k in HIT_FIELDS)},
                last_seen_run = %(run)s, raw = %(raw)s, updated_at = NOW()
            WHERE id = %(id)s""",
        dict(vals, run=run_id, raw=jsonb(raw), id=hit_id),
    )
    return hit_id, event


def add_event(cur, hit_id: int, run_id: int, event: str, detail: str | None) -> None:
    cur.execute("INSERT INTO tm_watch.hit_events (hit_id, run_id, event, detail) VALUES (%s, %s, %s, %s)",
                (hit_id, run_id, event, detail))


def add_disposition(cur, hit_id: int | None, decision: str, note: str | None, decided_by: str = "scott") -> None:
    cur.execute("INSERT INTO tm_watch.dispositions (hit_id, decision, note, decided_by) VALUES (%s, %s, %s, %s)",
                (hit_id, decision, note, decided_by))


PENDING_TRIAGE_FROM = """
FROM tm_watch.hits h
JOIN LATERAL (SELECT MAX(created_at) AS ev FROM tm_watch.hit_events WHERE hit_id = h.id) e ON TRUE
LEFT JOIN LATERAL (SELECT run_id FROM tm_watch.hit_events WHERE hit_id = h.id ORDER BY created_at DESC, id DESC LIMIT 1) le ON TRUE
LEFT JOIN tm_watch.runs er ON er.id = le.run_id
LEFT JOIN LATERAL (SELECT MAX(created_at) AS tr FROM tm_watch.triage WHERE hit_id = h.id) t ON TRUE
LEFT JOIN LATERAL (
    SELECT decision, decided_at FROM tm_watch.dispositions
    WHERE hit_id = h.id AND decision <> 'note' ORDER BY decided_at DESC LIMIT 1
) d ON TRUE
WHERE h.source = ANY(%(sources)s)
  AND e.ev IS NOT NULL
  AND (t.tr IS NULL OR e.ev > t.tr)
  -- known/noise never re-triage unless a newer event (e.g. a USPTO status change) arrived after the decision
  AND NOT (COALESCE(d.decision, '') IN ('known', 'noise') AND d.decided_at >= e.ev)
"""

# Live events (which can alert) before baseline backlog; within each, opposition-window and primary-class
# hits first, then oldest first. The per-run cap therefore never starves a live hit behind the backlog.
PENDING_TRIAGE_SQL = "SELECT h.*" + PENDING_TRIAGE_FROM + """
ORDER BY COALESCE(er.baseline, FALSE),
         (h.event_type = 'published') IS TRUE DESC,          -- IS TRUE: web hits (NULL) must not sort first
         (h.raw->'prefilter'->>'best_scope' = 'primary') IS TRUE DESC,
         e.ev
LIMIT %(limit)s
"""


def pending_triage(cur, sources: list[str], limit: int) -> list[dict]:
    cur.execute(PENDING_TRIAGE_SQL, {"sources": sources, "limit": limit})
    return [dict(r) for r in cur.fetchall()]


def count_pending_triage(cur, sources: list[str]) -> int:
    cur.execute("SELECT COUNT(*) AS n" + PENDING_TRIAGE_FROM, {"sources": sources})
    return cur.fetchone()["n"]


def save_triage(cur, hit_id: int, run_id: int, r) -> None:
    cur.execute(
        """INSERT INTO tm_watch.triage (hit_id, run_id, tier, mark_similarity, services_relatedness, affected_marks,
               scope_touched, reason, confidence, model, overrides)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
        (hit_id, run_id, r.tier, r.mark_similarity, r.services_relatedness, r.affected_marks, r.scope_touched,
         r.reason, r.confidence, r.model, r.overrides),
    )


UNALERTED_ESCALATIONS_SQL = """
SELECT h.*, t.tier, t.reason, t.affected_marks, t.scope_touched, t.mark_similarity, t.services_relatedness,
       t.confidence, t.overrides, ev.run_id AS last_event_run
FROM tm_watch.hits h
JOIN LATERAL (SELECT * FROM tm_watch.triage WHERE hit_id = h.id ORDER BY created_at DESC LIMIT 1) t ON TRUE
LEFT JOIN LATERAL (SELECT run_id FROM tm_watch.hit_events WHERE hit_id = h.id ORDER BY created_at DESC, id DESC LIMIT 1) ev ON TRUE
WHERE t.tier = 'escalate'
  AND NOT EXISTS (SELECT 1 FROM tm_watch.alerts a WHERE a.hit_id = h.id AND a.sent_at >= t.created_at)
  AND NOT EXISTS (SELECT 1 FROM tm_watch.dispositions d WHERE d.hit_id = h.id
                  AND d.decision IN ('known', 'noise', 'resolved', 'sent_to_attorney') AND d.decided_at >= t.created_at)
ORDER BY h.action_deadline NULLS LAST, h.id
"""


def unalerted_escalations(cur) -> list[dict]:
    cur.execute(UNALERTED_ESCALATIONS_SQL)
    return [dict(r) for r in cur.fetchall()]


def record_alert(cur, hit_id: int | None, run_id: int, subject: str) -> None:
    cur.execute("INSERT INTO tm_watch.alerts (hit_id, run_id, subject) VALUES (%s, %s, %s)", (hit_id, run_id, subject))


def candidate_hits_for_run(cur, run_id: int, keys: list[str]) -> list[dict]:
    """Hits triaged watch or escalate in this triage run that touch a rename candidate, for the email."""
    cur.execute(
        """SELECT h.id, h.source, h.mark_text, h.owner, h.url, h.classes, h.matched_marks,
                  t.tier, t.affected_marks, t.reason
           FROM tm_watch.triage t JOIN tm_watch.hits h ON h.id = t.hit_id
           WHERE t.run_id = %s AND t.tier IN ('watch', 'escalate')
             AND (h.matched_marks && %s::text[] OR t.affected_marks && %s::text[])
           ORDER BY h.source DESC, h.id""",
        (run_id, keys, keys))
    return [dict(r) for r in cur.fetchall()]


def tier_counts_for_run(cur, run_ids: list[int]) -> dict[str, int]:
    cur.execute("SELECT tier, COUNT(*) AS n FROM tm_watch.triage WHERE run_id = ANY(%s) GROUP BY tier", (run_ids,))
    return {r["tier"]: r["n"] for r in cur.fetchall()}
