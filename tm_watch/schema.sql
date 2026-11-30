-- Corvus Trademark Watch schema (spec section 8). Idempotent: safe to run every job start.
CREATE SCHEMA IF NOT EXISTS tm_watch;

CREATE TABLE IF NOT EXISTS tm_watch.marks (
    key                        TEXT PRIMARY KEY,
    display_name               TEXT NOT NULL,
    type                       TEXT NOT NULL,              -- standard_characters | design | unregistered
    status                     TEXT NOT NULL DEFAULT 'registered',
    reg_no                     TEXT,
    serial_no                  TEXT,
    registered_on              DATE,
    filed_on                   DATE,
    first_use_on               DATE,
    classes                    TEXT[] NOT NULL DEFAULT '{}',
    goods_services_registered  TEXT,
    design_description         TEXT,
    watch_scope_text           TEXT,
    classes_primary            TEXT[] NOT NULL DEFAULT '{}',
    classes_related            TEXT[] NOT NULL DEFAULT '{}',
    active                     BOOLEAN NOT NULL DEFAULT TRUE,
    updated_at                 TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS tm_watch.watch_terms (
    id           BIGSERIAL PRIMARY KEY,
    mark_key     TEXT NOT NULL REFERENCES tm_watch.marks(key),
    term         TEXT NOT NULL,
    kind         TEXT NOT NULL CHECK (kind IN ('term', 'design_code', 'letter_code', 'web_query')),
    class_scope  TEXT[],
    UNIQUE (mark_key, term, kind)
);

-- Known third parties (seeded baseline) and noise. Matched against web hits and USPTO owners.
CREATE TABLE IF NOT EXISTS tm_watch.seed_entities (
    id           BIGSERIAL PRIMARY KEY,
    name         TEXT NOT NULL UNIQUE,
    kind         TEXT NOT NULL CHECK (kind IN ('known', 'noise', 'own')),
    match_terms  TEXT[] NOT NULL DEFAULT '{}',   -- normalized phrases matched in mark text / title / owner
    domains      TEXT[] NOT NULL DEFAULT '{}',   -- hostnames (subdomains match)
    note         TEXT
);

CREATE TABLE IF NOT EXISTS tm_watch.runs (
    id                BIGSERIAL PRIMARY KEY,
    job               TEXT NOT NULL,
    started_at        TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    finished_at       TIMESTAMPTZ,
    status            TEXT NOT NULL DEFAULT 'running' CHECK (status IN ('running', 'ok', 'partial', 'failed')),
    source_file_date  DATE,
    items_scanned     INTEGER NOT NULL DEFAULT 0,
    candidates        INTEGER NOT NULL DEFAULT 0,
    new_hits          INTEGER NOT NULL DEFAULT 0,
    queries_used      INTEGER NOT NULL DEFAULT 0,
    baseline          BOOLEAN NOT NULL DEFAULT FALSE,
    dry_run           BOOLEAN NOT NULL DEFAULT FALSE,
    summary           TEXT,
    error_text        TEXT
);
CREATE INDEX IF NOT EXISTS runs_job_started_idx ON tm_watch.runs (job, started_at DESC);

-- Which USPTO daily files have been processed (backfill tracking; spec 4.1).
CREATE TABLE IF NOT EXISTS tm_watch.source_files (
    source         TEXT NOT NULL,
    file_name      TEXT NOT NULL,
    file_date      DATE,
    run_id         BIGINT REFERENCES tm_watch.runs(id),
    items_scanned  INTEGER,
    processed_at   TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (source, file_name)
);

CREATE TABLE IF NOT EXISTS tm_watch.hits (
    id               BIGSERIAL PRIMARY KEY,
    source           TEXT NOT NULL CHECK (source IN ('uspto', 'web', 'business', 'registration')),
    external_id      TEXT NOT NULL,
    mark_text        TEXT,
    owner            TEXT,
    url              TEXT,
    classes          TEXT[] NOT NULL DEFAULT '{}',
    goods_services   TEXT,
    design_codes     TEXT[] NOT NULL DEFAULT '{}',
    status           TEXT,
    status_date      DATE,
    event_type       TEXT,
    publication_date DATE,
    action_deadline  DATE,
    matched_marks    TEXT[] NOT NULL DEFAULT '{}',
    first_seen_run   BIGINT REFERENCES tm_watch.runs(id),
    last_seen_run    BIGINT REFERENCES tm_watch.runs(id),
    raw              JSONB,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (source, external_id)
);

CREATE TABLE IF NOT EXISTS tm_watch.hit_events (
    id          BIGSERIAL PRIMARY KEY,
    hit_id      BIGINT NOT NULL REFERENCES tm_watch.hits(id),
    run_id      BIGINT REFERENCES tm_watch.runs(id),
    event       TEXT NOT NULL,
    detail      TEXT,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS hit_events_hit_idx ON tm_watch.hit_events (hit_id, created_at DESC);

CREATE TABLE IF NOT EXISTS tm_watch.triage (
    id                    BIGSERIAL PRIMARY KEY,
    hit_id                BIGINT NOT NULL REFERENCES tm_watch.hits(id),
    run_id                BIGINT REFERENCES tm_watch.runs(id),
    tier                  TEXT NOT NULL CHECK (tier IN ('clear', 'watch', 'escalate')),
    mark_similarity       TEXT,
    services_relatedness  TEXT,
    affected_marks        TEXT[] NOT NULL DEFAULT '{}',
    scope_touched         TEXT,           -- registered | adjacent | business | unregistered
    reason                TEXT,
    confidence            NUMERIC,
    model                 TEXT,
    overrides             TEXT[] NOT NULL DEFAULT '{}',   -- deterministic rules applied after the model
    created_at            TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS triage_hit_idx ON tm_watch.triage (hit_id, created_at DESC);

CREATE TABLE IF NOT EXISTS tm_watch.dispositions (
    id          BIGSERIAL PRIMARY KEY,
    hit_id      BIGINT REFERENCES tm_watch.hits(id),
    decided_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    decision    TEXT NOT NULL CHECK (decision IN ('known', 'noise', 'watch', 'sent_to_attorney', 'resolved', 'note')),
    decided_by  TEXT NOT NULL DEFAULT 'scott',
    note        TEXT
);
CREATE INDEX IF NOT EXISTS dispositions_hit_idx ON tm_watch.dispositions (hit_id, decided_at DESC);

-- Escalation emails sent (prevents re-alerting the same hit for the same event).
CREATE TABLE IF NOT EXISTS tm_watch.alerts (
    id        BIGSERIAL PRIMARY KEY,
    hit_id    BIGINT REFERENCES tm_watch.hits(id),
    run_id    BIGINT REFERENCES tm_watch.runs(id),
    channel   TEXT NOT NULL DEFAULT 'email',
    subject   TEXT,
    sent_at   TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Last-known status of our own registrations (spec 5b).
CREATE TABLE IF NOT EXISTS tm_watch.registration_status (
    mark_key     TEXT PRIMARY KEY REFERENCES tm_watch.marks(key),
    status_code  TEXT,
    status_text  TEXT,
    status_date  DATE,
    fingerprint  TEXT,
    raw          JSONB,
    checked_at   TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- One-row-per-component view for the morning / Sunday brief (spec 9).
-- The brief can render this with a single SELECT; dead-run warnings are computed here so a
-- missing run is visible even when the job never started.
CREATE OR REPLACE VIEW tm_watch.brief_status AS
WITH jobs(job, max_gap_days) AS (
    VALUES ('tm-registrations', 10), ('tm-uspto', 10), ('tm-web', 10), ('tm-triage', 10)
),
last_any AS (
    SELECT DISTINCT ON (job) job, status, summary, started_at
    FROM tm_watch.runs ORDER BY job, started_at DESC
),
last_ok AS (
    SELECT job, MAX(started_at) AS last_ok_at FROM tm_watch.runs WHERE status = 'ok' GROUP BY job
)
SELECT
    j.job,
    a.status        AS last_status,
    a.started_at    AS last_run_at,
    o.last_ok_at,
    a.summary       AS last_summary,
    CASE
        WHEN o.last_ok_at IS NULL OR o.last_ok_at < NOW() - make_interval(days => j.max_gap_days)
        THEN format('WARNING: trademark watch job %s has no OK run in the last %s days (last OK: %s). Silence is not "clear".',
                    j.job, j.max_gap_days, COALESCE(to_char(o.last_ok_at AT TIME ZONE 'America/New_York', 'YYYY-MM-DD'), 'never'))
    END AS dead_run_warning
FROM jobs j
LEFT JOIN last_any a ON a.job = j.job
LEFT JOIN last_ok  o ON o.job = j.job;

-- 'rescreen' (added Dec 2026): re-triage after the pre-filter rules change. Constraint kept separate so it
-- can be widened on existing databases.
ALTER TABLE tm_watch.hit_events DROP CONSTRAINT IF EXISTS hit_events_event_check;
ALTER TABLE tm_watch.hit_events ADD CONSTRAINT hit_events_event_check
    CHECK (event IN ('new', 'status_change', 'republished', 'rescreen'));
