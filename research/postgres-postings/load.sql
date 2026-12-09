\set ON_ERROR_STOP on
BEGIN;
SET LOCAL statement_timeout='90s';
\i schema.sql
\copy rs_postings_candidate.meta FROM 'stage/meta.csv' WITH (FORMAT csv,NULL '\N')
\copy rs_postings_candidate.nodes FROM 'stage/nodes.csv' WITH (FORMAT csv,NULL '\N')
\copy rs_postings_candidate.sources FROM 'stage/sources.csv' WITH (FORMAT csv,NULL '\N')
\copy rs_postings_candidate.lengths FROM 'stage/lengths.csv' WITH (FORMAT csv,NULL '\N')
\copy rs_postings_candidate.postings FROM 'stage/postings.csv' WITH (FORMAT csv,NULL '\N')
ALTER TABLE rs_postings_candidate.postings ADD PRIMARY KEY(term,doc,field);
ALTER TABLE rs_postings_candidate.postings ADD FOREIGN KEY(doc) REFERENCES rs_postings_candidate.sources(doc);
ANALYZE rs_postings_candidate.postings;
ANALYZE rs_postings_candidate.sources;
ANALYZE rs_postings_candidate.lengths;
COMMIT;
