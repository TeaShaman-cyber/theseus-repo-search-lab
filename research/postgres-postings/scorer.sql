WITH
q AS MATERIALIZED (
 SELECT ordinal::integer AS phrase, terms, jsonb_array_length(terms) AS n
 FROM jsonb_array_elements(convert_from(decode(:'phrases_hex','hex'),'UTF8')::jsonb) WITH ORDINALITY AS j(terms,ordinal)
),
stats AS MATERIALIZED (
 SELECT count(*)::double precision AS n, avg(tokens)::double precision AS avgdl
 FROM rs_postings_candidate.lengths
),
phrase_field AS (
 SELECT q.phrase,p.doc,cardinality(p.positions)::bigint AS tf
 FROM q JOIN rs_postings_candidate.postings p ON p.term=q.terms->>0
 WHERE q.n=1
 UNION ALL
 SELECT q.phrase,p.doc,count(*) AS tf
 FROM q JOIN rs_postings_candidate.postings p ON p.term=q.terms->>0
 CROSS JOIN LATERAL unnest(p.positions) AS start(pos)
 WHERE q.n>1 AND NOT EXISTS (
   SELECT 1 FROM jsonb_array_elements_text(q.terms) WITH ORDINALITY AS t(term,ordinal)
   WHERE t.ordinal>1 AND NOT EXISTS (
     SELECT 1 FROM rs_postings_candidate.postings next
     WHERE next.term=t.term AND next.doc=p.doc AND next.field=p.field
       AND next.positions @> ARRAY[(start.pos+t.ordinal-1)::integer]
   )
 )
 GROUP BY q.phrase,p.doc,p.field
),
hits AS MATERIALIZED (
 SELECT phrase,doc,sum(tf)::double precision AS tf
 FROM phrase_field GROUP BY phrase,doc
),
idf AS (
 SELECT phrase, CASE WHEN ln((stats.n-count(*)+0.5)/(count(*)+0.5))<=0
 THEN 0.000001::double precision ELSE ln((stats.n-count(*)+0.5)/(count(*)+0.5)) END AS weight
 FROM hits CROSS JOIN stats GROUP BY phrase,stats.n
),
ranked AS (
 SELECT h.doc,-sum(i.weight*h.tf*2.2/(h.tf+1.2*(0.25+0.75*l.tokens/stats.avgdl)) ORDER BY h.phrase) AS score
 FROM hits h JOIN idf i USING(phrase) JOIN rs_postings_candidate.lengths l USING(doc) CROSS JOIN stats
 GROUP BY h.doc
 HAVING :'mode'='OR' OR count(*)=(SELECT count(*) FROM q)
),
top_hits AS (
 SELECT s.id,r.score,s.source_path,s.source_start_line
 FROM ranked r JOIN rs_postings_candidate.sources s USING(doc)
 ORDER BY r.score,s.source_path COLLATE "C",s.source_start_line,s.id COLLATE "C" LIMIT 20
)
SELECT json_build_object('count',(SELECT count(*) FROM ranked),'rows',coalesce((SELECT json_agg(json_build_array(id,score) ORDER BY score,source_path COLLATE "C",source_start_line,id COLLATE "C") FROM top_hits),'[]'::json));
