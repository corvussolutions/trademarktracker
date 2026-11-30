"""Postgres access, migration and seeding. All state lives here; Render's disk is ephemeral."""
from __future__ import annotations

import json
import logging
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

import psycopg2
import psycopg2.extras

from . import seed

log = logging.getLogger(__name__)
SCHEMA_SQL = Path(__file__).with_name("schema.sql")


ROOTS = Path(__file__).resolve().parents[1] / "certs" / "render_postgres_roots.pem"
_LOOPBACK = {"localhost", "127.0.0.1", "::1", ""}


def tls_params(url: str) -> dict[str, str]:
    """Muninn's DB TLS rule (munnin-2.0/dbtls.py), decided by the host, never by the URL:
    Render external (*.render.com) -> verify-full against certs/render_postgres_roots.pem;
    any other network host (incl. Render internal dpg-...-a, self-signed) -> at least require;
    loopback / local socket -> as the URL says (tests)."""
    host = (psycopg2.extensions.parse_dsn(url).get("host") or "").lower().rstrip(".")
    if host.endswith(".render.com"):
        return {"sslmode": "verify-full", "sslrootcert": str(ROOTS)}
    if host in _LOOPBACK or host.startswith("/"):
        return {}
    mode = psycopg2.extensions.parse_dsn(url).get("sslmode", "")
    return {} if mode in ("require", "verify-ca", "verify-full") else {"sslmode": "require"}


def raw_connect(url: str, **kwargs):
    return psycopg2.connect(url, **tls_params(url), **kwargs)


@contextmanager
def connect(url: str) -> Iterator[psycopg2.extensions.connection]:
    conn = raw_connect(url, cursor_factory=psycopg2.extras.RealDictCursor)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def migrate(conn) -> None:
    with conn.cursor() as cur:
        cur.execute(SCHEMA_SQL.read_text())
    conn.commit()


def seed_all(conn) -> None:
    """Idempotent: upserts marks/terms/entities from seed.py. Deletes only design/letter codes no longer in seed.py."""
    with conn.cursor() as cur:
        for m in seed.MARKS:
            cur.execute(
                """
                INSERT INTO tm_watch.marks (key, display_name, type, status, reg_no, serial_no, registered_on,
                    filed_on, first_use_on, classes, goods_services_registered, design_description,
                    watch_scope_text, classes_primary, classes_related, active, updated_at)
                VALUES (%(key)s, %(display_name)s, %(type)s, %(status)s, %(reg_no)s, %(serial_no)s, %(registered_on)s,
                    %(filed_on)s, %(first_use_on)s, %(classes)s, %(goods_services_registered)s, %(design_description)s,
                    %(watch_scope_text)s, %(classes_primary)s, %(classes_related)s, TRUE, NOW())
                ON CONFLICT (key) DO UPDATE SET
                    display_name = EXCLUDED.display_name, type = EXCLUDED.type, status = EXCLUDED.status,
                    reg_no = EXCLUDED.reg_no, serial_no = EXCLUDED.serial_no, registered_on = EXCLUDED.registered_on,
                    filed_on = EXCLUDED.filed_on, first_use_on = EXCLUDED.first_use_on, classes = EXCLUDED.classes,
                    goods_services_registered = EXCLUDED.goods_services_registered,
                    design_description = EXCLUDED.design_description, watch_scope_text = EXCLUDED.watch_scope_text,
                    classes_primary = EXCLUDED.classes_primary, classes_related = EXCLUDED.classes_related,
                    updated_at = NOW()
                """,
                m,
            )
            # Design and letter codes follow seed.py exactly (codes removed there are removed here);
            # terms are add-only so terms added directly in the DB survive.
            cur.execute("DELETE FROM tm_watch.watch_terms WHERE mark_key = %s AND kind IN ('design_code', 'letter_code') "
                        "AND NOT (term = ANY(%s))",
                        (m["key"], list(m.get("design_codes", [])) + list(m.get("letter_codes", []))))
            rows = [(m["key"], t, "term") for t in m.get("terms", [])]
            rows += [(m["key"], c, "design_code") for c in m.get("design_codes", [])]
            rows += [(m["key"], c, "letter_code") for c in m.get("letter_codes", [])]
            for r in rows:
                cur.execute(
                    "INSERT INTO tm_watch.watch_terms (mark_key, term, kind) VALUES (%s, %s, %s) "
                    "ON CONFLICT (mark_key, term, kind) DO NOTHING",
                    r,
                )
        for e in seed.SEED_ENTITIES:
            cur.execute(
                """
                INSERT INTO tm_watch.seed_entities (name, kind, match_terms, domains, note)
                VALUES (%(name)s, %(kind)s, %(match_terms)s, %(domains)s, %(note)s)
                ON CONFLICT (name) DO UPDATE SET kind = EXCLUDED.kind, match_terms = EXCLUDED.match_terms,
                    domains = EXCLUDED.domains, note = EXCLUDED.note
                """,
                e,
            )
    conn.commit()


def load_watch_config(conn) -> dict[str, Any]:
    """Watch config as stored in the DB (DB is editable; seed only adds)."""
    with conn.cursor() as cur:
        cur.execute("SELECT * FROM tm_watch.marks WHERE active ORDER BY key")
        marks = {r["key"]: dict(r) for r in cur.fetchall()}
        for m in marks.values():
            m.update(terms=[], design_codes=[], letter_codes=[])
        cur.execute("SELECT mark_key, term, kind FROM tm_watch.watch_terms")
        for r in cur.fetchall():
            m = marks.get(r["mark_key"])
            if not m:
                continue
            {"term": m["terms"], "design_code": m["design_codes"], "letter_code": m["letter_codes"]}.get(
                r["kind"], []
            ).append(r["term"])
        cur.execute("SELECT * FROM tm_watch.seed_entities")
        entities = [dict(r) for r in cur.fetchall()]
    return {"marks": marks, "entities": entities}


def jsonb(v: Any) -> psycopg2.extras.Json:
    return psycopg2.extras.Json(v, dumps=lambda o: json.dumps(o, default=str))
