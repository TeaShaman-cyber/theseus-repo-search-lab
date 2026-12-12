"""Fixed read-only projection templates shared by local and remote readers."""

_FIELDS = "id, source_revision, source_path, source_start_line, source_end_line, declaration_hint, text"
_ASCII_UPPER = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
_ASCII_LOWER = "abcdefghijklmnopqrstuvwxyz"
# Match SQLite LIKE's ASCII-only case folding, including literal backslashes.
_SUFFIX = ("translate(id, '" + _ASCII_UPPER + "', '" + _ASCII_LOWER +
           "') COLLATE \"C\" LIKE translate(%s, '" + _ASCII_UPPER + "', '" +
           _ASCII_LOWER + "') ESCAPE ''")


def _lookup_statements() -> dict[str, str]:
    result = {
        "SELECT count(*) FROM nodes": "SELECT count(*) FROM nodes",
        ("SELECT n.id,n.kind,p.kind,n.source_path FROM nodes n "
         "LEFT JOIN nodes p ON p.id=substr(n.id,1,length(n.id)-length(n.name)-1) "
         "AND substr(n.id,-length(n.name)-1)='.'||n.name "
         "ORDER BY n.id LIMIT 2000 OFFSET ?"):
            ("SELECT n.id,n.kind,p.kind,n.source_path FROM nodes n "
             "LEFT JOIN nodes p ON p.id=substr(n.id,1,length(n.id)-length(n.name)-1) "
             "AND right(n.id,length(n.name)+1)='.'||n.name "
             'ORDER BY n.id COLLATE "C" LIMIT 2000 OFFSET %s'),
        "SELECT id FROM nodes WHERE id = ?": "SELECT id FROM nodes WHERE id = %s",
        "SELECT id FROM nodes WHERE id LIKE ? ORDER BY id":
            'SELECT id FROM nodes WHERE ' + _SUFFIX + ' ORDER BY id COLLATE "C"',
        "SELECT id FROM nodes WHERE name = ? ORDER BY id":
            'SELECT id FROM nodes WHERE name = %s ORDER BY id COLLATE "C"',
        "SELECT id, name, source_path, source_start_line, source_end_line, source_revision, module FROM nodes WHERE id = ?":
            "SELECT id, name, source_path, source_start_line, source_end_line, source_revision, module FROM nodes WHERE id = %s",
    }
    result.update({
        "SELECT id FROM nodes WHERE id LIKE ? OR name = ? ORDER BY id":
            'SELECT id FROM nodes WHERE ' + _SUFFIX + ' OR name = %s ORDER BY id COLLATE "C"',
        "SELECT id FROM nodes WHERE name = ? OR id LIKE ? ESCAPE '^' ORDER BY id":
            'SELECT id FROM nodes WHERE name = %s OR ' + _SUFFIX.replace("ESCAPE ''", "ESCAPE '^'") + ' ORDER BY id COLLATE "C"',
        "SELECT id, source_commit, source_path, source_start_line, source_end_line, declaration_hint, text, content_sha256 FROM sources WHERE id = ?":
            "SELECT id, source_revision, source_path, source_start_line, source_end_line, declaration_hint, text, content_sha256 FROM sources WHERE id = %s",
    })
    for predicate in (
        "source_path = ? AND source_start_line = ? AND source_end_line = ? AND declaration_hint IN (?, ?)",
        "source_path = ? AND source_start_line <= ? AND source_end_line >= ?",
        "source_path = ?",
        "source_path = ? AND declaration_hint = ?",
    ):
        query = (f"SELECT {_FIELDS} FROM sources WHERE id = "
                 "(SELECT CASE WHEN count(*) = 1 THEN min(id) END FROM "
                 f"(SELECT id FROM sources WHERE {predicate} LIMIT 2))")
        result[query] = query.replace("?", "%s")
    for size in range(1, 51):
        marks = ",".join("?" for _ in range(size))
        for query in (
            ("SELECT id, name, source_path, source_start_line, source_end_line FROM nodes "
             f"WHERE name IN ({marks}) ORDER BY id"),
            ("SELECT id, name, source_path, source_start_line, source_end_line FROM nodes "
             f"WHERE name IN ({marks}) OR id IN ({marks}) ORDER BY id"),
            ("SELECT id, source_path, source_start_line, source_end_line "
             f"FROM nodes WHERE id IN ({marks}) ORDER BY id"),
        ):
            result[query] = query.replace("?", "%s").replace("ORDER BY id", 'ORDER BY id COLLATE "C"')
    # Exact legacy templates only; no caller-provided SQL substitution.
    result.update({k.replace("source_revision", "source_commit"): v
                   for k, v in tuple(result.items()) if "source_revision" in k})
    return result


LOOKUPS = _lookup_statements()

