-- Run only against the dedicated private journal database as its owner.
-- This creates the authorization role without login or password.
-- Runtime credential provisioning is a separate, explicit operation.
BEGIN;
DO $$
BEGIN
  IF current_database() <> 'repo_search_feedback_issue162'
     OR current_user <> 'repo_search_journal_owner' THEN
    RAISE EXCEPTION 'wrong journal target';
  END IF;
END $$;
CREATE ROLE repo_search_journal_writer NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT;
COMMIT;
