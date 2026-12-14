"""Local physical optimization, deliberately outside the hashed generation layout."""
import re

from pg_reader.lookup_contract import REVERSE_ID
from psycopg import sql

INDEX = "rs_sources_path_extent_idx"
SUFFIX_INDEX = "rs_nodes_reverse_suffix_idx"
NAME_INDEX = "rs_nodes_name_idx"


def ensure_source_index(conn, schema: str) -> None:
    if re.fullmatch(r"rs_pg_[a-z2-7]{52}", schema) is None:
        raise ValueError("invalid generation schema")
    conn.execute(sql.SQL("CREATE INDEX IF NOT EXISTS {} ON {} USING btree "
                         "(source_path, source_start_line, source_end_line)").format(
        sql.Identifier(INDEX), sql.Identifier(schema, "sources")))
    row = conn.execute("""
        SELECT i.indisvalid AND i.indisready AND i.indislive
            AND NOT i.indisunique AND i.indpred IS NULL AND i.indexprs IS NULL
            AND i.indnkeyatts=3 AND i.indnatts=3 AND am.amname='btree'
            AND pg_get_indexdef(i.indexrelid,1,true)='source_path'
            AND pg_get_indexdef(i.indexrelid,2,true)='source_start_line'
            AND pg_get_indexdef(i.indexrelid,3,true)='source_end_line'
        FROM pg_index i JOIN pg_class idx ON idx.oid=i.indexrelid
        JOIN pg_am am ON am.oid=idx.relam
        WHERE i.indrelid=to_regclass(%s) AND i.indexrelid=to_regclass(%s)
        """, (schema + ".sources", schema + "." + INDEX)).fetchone()
    if row != (True,):
        raise ValueError("unexpected source index structure")


def ensure_suffix_index(conn, schema: str) -> None:
    if re.fullmatch(r"rs_pg_[a-z2-7]{52}", schema) is None:
        raise ValueError("invalid generation schema")
    conn.execute(sql.SQL("CREATE INDEX IF NOT EXISTS {} ON {} USING btree ("
                         + REVERSE_ID + ' COLLATE "C")').format(
        sql.Identifier(SUFFIX_INDEX), sql.Identifier(schema, "nodes")))
    row = conn.execute("""
        SELECT i.indisvalid AND i.indisready AND i.indislive
            AND NOT i.indisunique AND i.indpred IS NULL
            AND i.indnkeyatts=1 AND i.indnatts=1 AND am.amname='btree'
            AND i.indkey[0]=0 AND i.indoption[0]=0
            AND i.indcollation[0]=to_regcollation('pg_catalog."C"')
            AND opc.opcname='text_ops' AND opc.opcnamespace='pg_catalog'::regnamespace
            AND pg_get_expr(i.indexprs,i.indrelid)=%s
        FROM pg_index i JOIN pg_class idx ON idx.oid=i.indexrelid
        JOIN pg_am am ON am.oid=idx.relam
        JOIN pg_opclass opc ON opc.oid=i.indclass[0]
        WHERE i.indrelid=to_regclass(%s) AND i.indexrelid=to_regclass(%s)
        """, (REVERSE_ID, schema + ".nodes", schema + "." + SUFFIX_INDEX)).fetchone()
    if row != (True,):
        raise ValueError("unexpected suffix index structure")
    conn.execute(sql.SQL("ANALYZE {}").format(sql.Identifier(schema, "nodes")))


def ensure_name_index(conn, schema: str) -> None:
    if re.fullmatch(r"rs_pg_[a-z2-7]{52}", schema) is None:
        raise ValueError("invalid generation schema")
    conn.execute(sql.SQL("CREATE INDEX IF NOT EXISTS {} ON {} USING btree (name)").format(
        sql.Identifier(NAME_INDEX), sql.Identifier(schema, "nodes")))
    row = conn.execute("""
        SELECT i.indisvalid AND i.indisready AND i.indislive
            AND NOT i.indisunique AND i.indpred IS NULL AND i.indexprs IS NULL
            AND i.indnkeyatts=1 AND i.indnatts=1 AND am.amname='btree'
            AND a.attname='name' AND i.indoption[0]=0
            AND i.indcollation[0]=a.attcollation
            AND opc.opcname='text_ops' AND opc.opcnamespace='pg_catalog'::regnamespace
        FROM pg_index i JOIN pg_class idx ON idx.oid=i.indexrelid
        JOIN pg_am am ON am.oid=idx.relam
        JOIN pg_attribute a ON a.attrelid=i.indrelid AND a.attnum=i.indkey[0]
        JOIN pg_opclass opc ON opc.oid=i.indclass[0]
        WHERE i.indrelid=to_regclass(%s) AND i.indexrelid=to_regclass(%s)
        """, (schema + ".nodes", schema + "." + NAME_INDEX)).fetchone()
    if row != (True,):
        raise ValueError("unexpected name index structure")


def ensure_local_indexes(conn, schema: str) -> None:
    ensure_source_index(conn, schema)
    ensure_name_index(conn, schema)
    ensure_suffix_index(conn, schema)



def ensure_native_index(conn, identity: str) -> None:
    """Create the disposable native projection; caller owns verified transaction."""
    from pg_reader.native_fts import INDEX as NATIVE_INDEX
    from pg_reader.native_fts import require_native_index

    from theseus_repo_search.pg_generation import generation_schema

    schema = generation_schema(identity)
    conn.execute(sql.SQL("""
        CREATE INDEX IF NOT EXISTS {} ON {}
        USING fts (public.to_ftsdoc('simple',translate(coalesce(declaration_hint,'') || ' ' || text,'./','  ')))
        WITH (positions=on)
    """).format(sql.Identifier(NATIVE_INDEX), sql.Identifier(schema,"sources")))
    require_native_index(conn,identity)


def main() -> None:
    """Backfill only accepted GCE generations using the existing local owner route."""
    import argparse
    import json
    import os
    import shutil
    import time
    from pathlib import Path

    import psycopg
    from gce_catalog import routes_for
    from pg_reader.native_fts import INDEX as NATIVE_INDEX
    from pg_reader.reader import _identity
    from reserve_materialize import DATABASE_LIMIT, DISK_HEADROOM, LOAD_LOCK

    from theseus_repo_search.accepted_catalog import load_accepted_catalog
    from theseus_repo_search.pg_generation import generation_schema

    parser = argparse.ArgumentParser(description=__doc__)
    scope = parser.add_mutually_exclusive_group(required=True)
    scope.add_argument("--source")
    scope.add_argument("--all", action="store_true")
    parser.add_argument("--native-fts", action="store_true",
                        help="build the separate pg_fts projection; leave existing indexes intact")
    args = parser.parse_args()
    if any(key.startswith("PG") for key in os.environ):
        raise ValueError("ambient PostgreSQL configuration is not allowed")
    root = Path(__file__).resolve().parents[2]
    catalog = load_accepted_catalog(root / "producer/accepted-corpora.json")
    routes = routes_for(catalog)
    items = tuple(item for item in catalog.corpora if args.all or item.source_id == args.source)
    if not items:
        raise ValueError("source not in accepted catalog")
    with psycopg.connect(host="/var/run/postgresql", port=5432, user="postgres",
                         dbname="repo_search", autocommit=True, connect_timeout=5) as conn:
        if conn.execute("SELECT current_user,current_database(),inet_server_addr() IS NULL").fetchone() != (
                "postgres", "repo_search", True):
            raise ValueError("unexpected local loader connection")
        if conn.execute("SELECT pg_try_advisory_lock(%s)", (LOAD_LOCK,)).fetchone() != (True,):
            raise ValueError("another reserve load is active")
        data = Path(conn.execute("SHOW data_directory").fetchone()[0])
        conn.execute("SET ROLE repo_search_owner")
        for item in items:
            identity = routes[item.source_id][0].generation_id
            schema = generation_schema(identity)
            started = time.monotonic()
            with conn.transaction():
                conn.execute("SET LOCAL search_path = pg_catalog, pg_temp")
                conn.execute("SET LOCAL lock_timeout = '2s'")
                conn.execute("SET LOCAL statement_timeout = '90s'")
                conn.execute("SET LOCAL maintenance_work_mem = '32MB'")
                conn.execute("SET LOCAL max_parallel_maintenance_workers = 0")
                _identity(conn, schema, item, identity)
                before, heap = conn.execute(
                    "SELECT pg_database_size(current_database()),pg_relation_size(to_regclass(%s)) + pg_relation_size(to_regclass(%s))",
                    (schema + ".sources", schema + ".nodes")).fetchone()
                if before + heap > DATABASE_LIMIT or shutil.disk_usage(data).free < DISK_HEADROOM + 2 * heap:
                    raise ValueError("insufficient index headroom")
                if args.native_fts:
                    ensure_native_index(conn,identity)
                    after, native_size = conn.execute(
                        "SELECT pg_database_size(current_database()),pg_relation_size(to_regclass(%s))",
                        (schema + "." + NATIVE_INDEX,)).fetchone()
                    inventory = {"native_index_bytes":native_size,"engine":"pg_fts-1.18.5"}
                else:
                    ensure_local_indexes(conn, schema)
                    after, index_size, suffix_size, name_size = conn.execute(
                        "SELECT pg_database_size(current_database()),pg_relation_size(to_regclass(%s)),pg_relation_size(to_regclass(%s)),pg_relation_size(to_regclass(%s))",
                        (schema + "." + INDEX, schema + "." + SUFFIX_INDEX, schema + "." + NAME_INDEX)).fetchone()
                    inventory = {"index_bytes":index_size,"suffix_index_bytes":suffix_size,"name_index_bytes":name_size}
                if after > DATABASE_LIMIT or shutil.disk_usage(data).free < DISK_HEADROOM:
                    raise ValueError("index exceeds capacity")
            print(json.dumps({"status": "VERIFIED", "source_id": item.source_id,
                              "generation_id": identity, **inventory, "elapsed_ms": round((time.monotonic()-started)*1000)}, sort_keys=True), flush=True)


if __name__ == "__main__":
    main()
