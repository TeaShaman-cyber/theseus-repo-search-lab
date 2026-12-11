"""Shared reserve request admission bounds."""

def query_allowed(query: object) -> bool:
    try:
        return (isinstance(query, str) and bool(query.strip()) and len(query) <= 512
                and len(query.encode("utf-8")) <= 2048 and "\x00" not in query
                and len(query.split()) <= 16)
    except UnicodeError:
        return False
