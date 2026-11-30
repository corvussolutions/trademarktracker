"""CLI.

  python -m tm_watch weekly [--only registrations,uspto,web]   # the Render cron entrypoint
  python -m tm_watch migrate                                   # create schema + seed (idempotent)
  python -m tm_watch brief                                     # print brief status + open items
  python -m tm_watch dispose <hit_id> <decision> ["note"]      # known|noise|watch|sent_to_attorney|resolved|note
  python -m tm_watch parse-file <daily.zip> [--limit N]        # parse a local USPTO file, report candidates + peak memory
  python -m tm_watch rescreen [--apply]                        # re-run the pre-filter over stored hits after a rule change
"""
from __future__ import annotations

import argparse
import logging
import sys

from . import db, jobs, store
from .config import Config


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    for noisy in ("httpx", "httpx2", "httpcore", "anthropic", "googleapiclient.discovery_cache"):
        logging.getLogger(noisy).setLevel(logging.WARNING)   # one line per API call drowns the summary
    p = argparse.ArgumentParser(prog="tm_watch")
    sub = p.add_subparsers(dest="cmd", required=True)
    w = sub.add_parser("weekly")
    w.add_argument("--only", default="registrations,uspto,web")
    sub.add_parser("migrate")
    sub.add_parser("brief")
    d = sub.add_parser("dispose")
    d.add_argument("hit_id", type=int)
    d.add_argument("decision", choices=["known", "noise", "watch", "sent_to_attorney", "resolved", "note"])
    d.add_argument("note", nargs="?", default=None)
    rs = sub.add_parser("rescreen")
    rs.add_argument("--apply", action="store_true", help="save the changes (default: report only)")
    pf = sub.add_parser("parse-file")
    pf.add_argument("path")
    pf.add_argument("--limit", type=int, default=0)
    a = p.parse_args(argv)

    if a.cmd == "weekly":
        return jobs.weekly(tuple(x.strip() for x in a.only.split(",") if x.strip()))

    if a.cmd == "parse-file":
        return _parse_file(a.path, a.limit)

    cfg = Config()
    cfg.require("database_url")
    with db.connect(cfg.database_url) as conn:
        if a.cmd == "migrate":
            db.migrate(conn)
            db.seed_all(conn)
            print("tm_watch schema migrated and seeded.")
        elif a.cmd == "rescreen":
            jobs.rescreen(conn, a.apply)
        elif a.cmd == "dispose":
            with conn.cursor() as cur:
                store.add_disposition(cur, a.hit_id, a.decision, a.note)
            print(f"Recorded {a.decision} for hit #{a.hit_id}.")
        elif a.cmd == "brief":
            from . import deliver, registrations
            with conn.cursor() as cur:
                cur.execute("SELECT last_summary FROM tm_watch.brief_status WHERE last_summary IS NOT NULL")
                summaries = [r["last_summary"] for r in cur.fetchall()]
            watch = db.load_watch_config(conn)
            reminders = registrations.maintenance_reminders(watch["marks"], jobs.today_et())
            print(deliver.build_context_markdown(conn, summaries, reminders))
    return 0


def _parse_file(path: str, limit: int) -> int:
    from . import seed, uspto
    from .prefilter import evaluate_uspto

    marks = {m["key"]: dict(m) for m in seed.MARKS}
    n = kept = 0
    for rec in uspto.iter_case_files(path):
        n += 1
        fr = evaluate_uspto(rec, marks)
        if fr.keep:
            kept += 1
            print(f"{rec['serial']}  {rec['mark_text']!r:40}  {','.join(rec['classes']):15}  "
                  f"{rec['event_type']:10}  {fr.mark_keys} {fr.best_scope}  {rec['owner']}")
        if limit and n >= limit:
            break
    print(f"\n{n:,} case files parsed, {kept} candidates, peak RSS {jobs._peak_mb():.0f} MB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
