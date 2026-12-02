-- The separately provisioned runtime role must NOT own these tables,
-- the schema, the database, or inherit any privileged role.
BEGIN;
DO $$
BEGIN
  IF current_database() <> 'repo_search_feedback_issue162' THEN
    RAISE EXCEPTION 'wrong journal database';
  END IF;
END $$;
GRANT USAGE ON SCHEMA repo_search_journal TO repo_search_journal_writer;
GRANT SELECT, INSERT ON repo_search_journal.requests, repo_search_journal.feedback TO repo_search_journal_writer;
COMMIT;
