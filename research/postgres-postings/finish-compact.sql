ALTER TABLE rs_postings_candidate.postings ADD PRIMARY KEY(term,doc,field) WITH (fillfactor=100);
ALTER TABLE rs_postings_candidate.postings ADD FOREIGN KEY(doc) REFERENCES rs_postings_candidate.sources(doc);
ANALYZE rs_postings_candidate.postings;
ANALYZE rs_postings_candidate.sources;
ANALYZE rs_postings_candidate.lengths;
