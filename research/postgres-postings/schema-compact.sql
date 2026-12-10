CREATE SCHEMA rs_postings_candidate;
CREATE TABLE rs_postings_candidate.meta(key text PRIMARY KEY,value text NOT NULL);
CREATE TABLE rs_postings_candidate.nodes(id text PRIMARY KEY,name text NOT NULL,kind text NOT NULL,module text NOT NULL,source_path text,source_start_line integer,source_end_line integer,source_revision text NOT NULL);
CREATE TABLE rs_postings_candidate.sources(doc integer PRIMARY KEY,id text UNIQUE NOT NULL,source_revision text NOT NULL,source_path text NOT NULL,source_start_line integer NOT NULL,source_end_line integer NOT NULL,declaration_hint text,text text NOT NULL,content_sha256 text NOT NULL);
CREATE TABLE rs_postings_candidate.lengths(doc integer PRIMARY KEY REFERENCES rs_postings_candidate.sources(doc), tokens integer NOT NULL CHECK(tokens>=0));
CREATE TABLE rs_postings_candidate.postings(term text COLLATE "C" NOT NULL,doc integer NOT NULL,field smallint NOT NULL CHECK(field IN (0,1)),positions integer[] NOT NULL CHECK(cardinality(positions)>0));
