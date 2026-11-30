-- Add the trademark_watch scope to corvus-context (Context DB, CORVUS_CONTEXT_DB_URL).
-- Optional. Until this is applied, the weekly job skips the Context DB write (logged as a warning)
-- and still records proof of run in tm_watch.runs + muninn_observability_signals.
-- After it is applied, each run publishes a new version readable via get_corvus_context(scope='trademark_watch').
INSERT INTO context_scopes (scope_key, display_name, description, sort_order)
SELECT
  'trademark_watch',
  'Trademark Watch',
  'Weekly automated trademark screening for the Corvus marks and Muninn: latest run summaries, dead-run warnings, open escalate/watch items, maintenance deadlines. Written by the corvus-tm-watch-weekly cron. Screening notes, not legal advice.',
  90
WHERE NOT EXISTS (SELECT 1 FROM context_scopes WHERE scope_key = 'trademark_watch');
