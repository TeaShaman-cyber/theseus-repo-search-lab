-- Dedicated private database only. Apply as migration owner, not runtime.
-- No corpus tables or Session Search databases are touched.
BEGIN;
DO $$
BEGIN
  IF current_database() <> 'repo_search_feedback_issue162' THEN
    RAISE EXCEPTION 'wrong journal database';
  END IF;
END $$;
CREATE SCHEMA repo_search_journal;
REVOKE ALL ON SCHEMA repo_search_journal FROM PUBLIC;
CREATE TABLE repo_search_journal.requests (
  ref text PRIMARY KEY CHECK (ref ~ '^[0-9a-f]{32}$'),
  record jsonb NOT NULL,
  CHECK ((record @> jsonb_build_object('schema','theseus.repo-search.request-summary.v0','request_ref',ref)
    AND jsonb_typeof(record->'received_at') = 'string'
    AND NOT (record ?| ARRAY['query','notes','source_text','raw_error','sql'])) IS TRUE)
);
CREATE TABLE repo_search_journal.feedback (
  ref text PRIMARY KEY CHECK (ref ~ '^[0-9a-f]{32}$'),
  record jsonb NOT NULL,
  baseline_ref text GENERATED ALWAYS AS (record->>'baseline_request_ref') STORED
    NOT NULL REFERENCES repo_search_journal.requests(ref),
  result_ref text GENERATED ALWAYS AS (record->>'result_request_ref') STORED
    REFERENCES repo_search_journal.requests(ref),
  CHECK ((record @> jsonb_build_object('schema','theseus.repo-search.feedback.v0','feedback_ref',ref)
    AND jsonb_typeof(record->'received_at') = 'string'
    AND record->>'failure_class' IN ('OFF_TARGET','NO_HIT','QUERY_FAILED','PARTIAL','WRONG_ROUTE','OTHER')
    AND record->>'outcome' IN ('IMPROVED','REGRESSED','SAME','MIXED','UNKNOWN')
    AND (jsonb_typeof(record->'notes') = 'null' OR
        (jsonb_typeof(record->'notes') = 'string' AND char_length(record->>'notes') BETWEEN 1 AND 4000))
    ) IS TRUE)
);
REVOKE ALL ON ALL TABLES IN SCHEMA repo_search_journal FROM PUBLIC;
COMMIT;
