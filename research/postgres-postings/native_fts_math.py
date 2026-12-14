"""Experimental, bounded symbol-preserving lexical projection; not a Lean parser."""
import re

# Longest ASCII operators first. No ASCII/Unicode equivalence is assumed.
OPERATORS = ("<->", "↔", "->", "→", "=>", "⇒", "<=", ">=", "!=", "==", ":=",
             "≤", "≥", "≠", "=", "<", ">", "∀", "∃", "¬", "∧", "∨", "∈", "∉",
             "⊆", "⊂", "∪", "∩", "∑", "∏", "+", "-", "*", "/", "×", "÷", "^")
PREFIX = "zzrs"
BOUNDARY = PREFIX + "boundary"
TOKEN = re.compile("|".join(re.escape(s) for s in OPERATORS)
                   + r"|[^\W_]+(?:['_′][^\W_]+)*['′]*|['′]", re.UNICODE)


def math_tokens(text: str) -> list[str]:
    result = []
    for m in TOKEN.finditer(text):
        value = m.group()
        # Escape reserved namespace and encode special identifier characters,
        # rather than relying on either database's punctuation tokenization.
        if (value in OPERATORS or "'" in value or "′" in value
                or "_" in value or value.casefold().startswith(PREFIX)):
            result.append(PREFIX + "x" + value.encode("utf-8").hex())
        else:
            result.append(value)
    return result


def project_field(text: str) -> str:
    return " ".join(math_tokens(text))


def project_document(hint: str, body: str) -> str:
    return project_field(hint) + " " + BOUNDARY + " " + project_field(body)


def run_native_math(conn):
    """Bounded synthetic native membership/score control, without corpus downloads."""
    import json

    from native_fts_pilot import fts_query
    from native_fts_relevance import phrase_panel

    phrase_panel(conn)
    rows = [
        (1, "a b", "a ≤ b"), (2, "a", "≥ b"), (3, "", "a ≥ b"),
        (4, "", "a ≥ b'"), (5, "", "a = b"), (6, "", "a ≠ b"),
        (7, "", "∀ x, P x"), (8, "", "∃ x, P x"),
        (9, "", "P → Q"), (10, "", "P ↔ Q"), (11, "", "a ≥ b"),
    ]
    conn.execute("CREATE TABLE math_docs(doc integer PRIMARY KEY,hint text,body text,projection text)")
    with conn.cursor() as cur:
        cur.executemany("INSERT INTO math_docs VALUES (%s,%s,%s,%s)",
                        [(i,h,b,project_document(h,b)) for i,h,b in rows])
    conn.execute("""CREATE INDEX math_old ON math_docs USING fts
        (to_ftsdoc('simple',translate(hint || ' ' || body,'./','  '))) WITH (positions=on)""")
    conn.execute("""CREATE INDEX math_symbols ON math_docs USING fts
        (to_ftsdoc('simple',projection)) WITH (positions=on)""")
    conn.execute("VACUUM ANALYZE math_docs")
    cases = (("a ≥ b",[3,11]),("a ≤ b",[1]),("a = b",[5]),("a ≠ b",[6]),
             ("∀ x, P x",[7]),("∃ x, P x",[8]),("P → Q",[9]),("P ↔ Q",[10]))
    for expression, expected in cases:
        query = fts_query(re.findall(r"\w+",expression),"AND")
        symbol_query = fts_query([" ".join(math_tokens(expression))],"AND")
        pattern = r"(?<![[:alnum:]_'′])"+re.escape(expression).replace(r"\ ", " ")+r"(?![[:alnum:]_'′])"
        # This is exhaustive candidate filtering, not post-filtering a bounded
        # fts_search result. Use corpus statistics for heap-side scoring.
        statement = """WITH st AS MATERIALIZED (
            SELECT ndocs,avgdl,fts_index_df('math_old'::regclass,to_ftsquery('simple',%s)) AS dfs
            FROM fts_index_stats('math_old'::regclass)
        ) SELECT doc,fts_bm25(to_ftsdoc('simple',translate(hint || ' ' || body,'./','  ')),
            to_ftsquery('simple',%s),st.ndocs,st.avgdl,st.dfs) AS score
          FROM math_docs CROSS JOIN st
          WHERE to_ftsdoc('simple',translate(hint || ' ' || body,'./','  ')) @@@ to_ftsquery('simple',%s)
            AND (hint ~ %s OR body ~ %s) ORDER BY score DESC,doc LIMIT %s"""
        filtered = [r[0] for r in conn.execute(
            statement,(query,query,query,pattern,pattern,2)).fetchall()]
        symbol_ids = [r[0] for r in conn.execute("""SELECT doc FROM math_docs
            WHERE to_ftsdoc('simple',projection) @@@ to_ftsquery('simple',%s) ORDER BY doc""",
            (symbol_query,)).fetchall()]
        if sorted(filtered) != expected or symbol_ids != expected:
            raise ValueError("native mathematical discriminator mismatch")
        print(json.dumps({"kind":"math_control","expression":expression,
                          "expected":expected,"prelimit_literal":filtered,"symbolic":symbol_ids},
                         ensure_ascii=False),flush=True)
