from __future__ import annotations

import json
from typing import cast


def _reject_nonstandard_constant(value: str) -> None:
    raise ValueError(f"non-standard JSON constant: {value}")


def _unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON object key: {key}")
        result[key] = value
    return result


def strict_json_loads(text: str) -> object:
    return cast(
        object,
        json.loads(
            text,
            parse_constant=_reject_nonstandard_constant,
            object_pairs_hook=_unique_object,
        ),
    )


def require_string(value: object, field: str) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{field} must be a string")
    return value


def require_integer(value: object, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{field} must be an integer")
    return value


def require_fields(
    value: object, field: str, required: set[str], optional: frozenset[str] = frozenset(),
) -> dict[str, object]:
    """Closed object shape; semantics and value types remain separate."""
    if not isinstance(value, dict):
        raise TypeError(f"{field} must be an object")
    keys = set(value)
    if not required <= keys or not keys <= required | optional:
        raise ValueError(f"{field} has missing or unexpected fields")
    return value
