SET threads=1;
SET memory_limit='256MB';
SET max_temp_directory_size='64MB';
CREATE TEMP TABLE edge_entries AS
SELECT * FROM read_csv('edges.csv', header=true, columns={'dependent':'INTEGER','dependency':'INTEGER'});
CREATE TEMP TABLE edges AS SELECT DISTINCT dependent, dependency FROM edge_entries;
CREATE TEMP TABLE seeds AS
SELECT * FROM read_csv('seeds.csv', header=true, columns={'proof_id':'INTEGER','node_id':'INTEGER'});
CREATE TEMP TABLE expected AS
SELECT * FROM read_csv('closure.csv', header=true, columns={'proof_id':'INTEGER','node_id':'INTEGER'});
CREATE TEMP TABLE reached AS
WITH RECURSIVE walk(proof_id,node_id) AS (
  SELECT proof_id,node_id FROM seeds
  UNION
  SELECT w.proof_id,e.dependency FROM walk w JOIN edges e ON w.node_id=e.dependent
)
SELECT proof_id,node_id FROM walk;
CREATE TEMP TABLE missing AS SELECT * FROM expected EXCEPT SELECT * FROM reached;
CREATE TEMP TABLE extra AS SELECT * FROM reached EXCEPT SELECT * FROM expected;
CREATE TEMP TABLE sizes AS SELECT proof_id,count(*) AS n FROM reached GROUP BY proof_id;
CREATE TEMP TABLE pair_overlaps AS
SELECT a.proof_id AS a,b.proof_id AS b,count(*) AS n
FROM reached a JOIN reached b ON a.node_id=b.node_id AND a.proof_id<b.proof_id
GROUP BY a.proof_id,b.proof_id;
SELECT
 (SELECT count(*) FROM edge_entries) AS edge_entries,
 (SELECT count(*) FROM edges) AS distinct_edges,
 (SELECT count(*) FROM missing) AS missing,
 (SELECT count(*) FROM extra) AS extra,
 (SELECT count(*) FROM reached) AS closure_entries,
 (SELECT count(DISTINCT proof_id) FROM reached) AS proofs,
 (SELECT list(struct_pack(a:=a.proof_id,b:=b.proof_id,intersection:=coalesce(o.n,0),union_size:=a.n+b.n-coalesce(o.n,0)) ORDER BY a.proof_id,b.proof_id)
  FROM sizes a JOIN sizes b ON a.proof_id<b.proof_id
  LEFT JOIN pair_overlaps o ON a.proof_id=o.a AND b.proof_id=o.b) AS pairs;
