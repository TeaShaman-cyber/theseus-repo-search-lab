"""Exact-name variant of the pinned LeanDepViz source adapter."""
from __future__ import annotations

from scripts.adapt_leandepviz_lean436 import PINNED_UPSTREAM_SHA256
from scripts.adapt_leandepviz_lean436 import adapt_source as adapt_legacy


def adapt_source(source: bytes, *, expected_sha256: str = PINNED_UPSTREAM_SHA256) -> bytes:
    text = adapt_legacy(source, expected_sha256=expected_sha256).decode("utf-8")
    # Nodes and edges must share the same actual Lean Name. A module is
    # source ownership, not a namespace to prepend to a declaration.
    legacy = """    -- If name doesn't contain module prefix, prepend it
    let rawName := ppName n.name
    let fullName :=
      if rawName.contains '.' then
        rawName -- Already has namespace/module prefix
      else
        -- Top-level declaration - prepend module name
        if n.moduleName != "_unknown_" && !n.moduleName.isEmpty then
          s!"{n.moduleName}.{rawName}"
        else
          rawName
"""
    if text.count(legacy) != 1 or text.count("fullName := fullName") != 1:
        raise ValueError("unexpected legacy node identity export")
    if text.count("source := ppName e.source") != 1 or text.count("target := ppName e.target") != 1:
        raise ValueError("unexpected edge identity export")
    text = text.replace(legacy, "").replace("fullName := fullName", "fullName := ppName n.name")
    return text.encode("utf-8")
