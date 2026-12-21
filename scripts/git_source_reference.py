"""Rehydrate only the canonical source member from its exact upstream Git revision."""
from __future__ import annotations

import re
import tempfile
from hashlib import sha256
from pathlib import Path
from typing import TYPE_CHECKING

from theseus_repo_search.artifact import SCHEMA, _json_line
from theseus_repo_search.model import ArtifactManifest
from theseus_repo_search.producer_config import LeanGitSource, load_lean_source
from theseus_repo_search.sources import scan_lean_sources

if TYPE_CHECKING:
    from scripts.producer_guard import (
        checkout_exact,
        verify_checked_out_commit,
        verify_tracked_source_clean,
    )
elif __package__:
    from .producer_guard import (
        checkout_exact,
        verify_checked_out_commit,
        verify_tracked_source_clean,
    )
else:
    from producer_guard import (
        checkout_exact,
        verify_checked_out_commit,
        verify_tracked_source_clean,
    )

SOURCE_REFERENCE_FORMAT = "tar.gz+git-source-v1"


def validate_git_reference(manifest: ArtifactManifest, source: LeanGitSource) -> None:
    if (manifest.schema != SCHEMA or not manifest.created_from_authoritative_commit
            or manifest.sources_sha256 is None or manifest.authority_receipt_sha256 is None
            or manifest.producer.kind != "lean-dep-viz"):
        raise ValueError("Git source reference requires authoritative exact graph and sources")
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", source.source_repo):
        raise ValueError("invalid GitHub repository reference")
    if any(part in (".", "..") for part in source.source_repo.split("/")):
        raise ValueError("invalid GitHub repository reference")
    if (manifest.source_repo, manifest.source_commit, manifest.source_subdir,
        manifest.scope.root_modules, manifest.scope.exclude_source_prefixes) != (
        source.source_repo, source.source_commit, source.source_subdir,
        source.root_modules, source.exclude_source_prefixes):
        raise ValueError("Git source reference differs from artifact authority")


def rehydrate_git_sources(manifest: ArtifactManifest, descriptor: Path) -> bytes:
    source = load_lean_source(descriptor)
    if not isinstance(source, LeanGitSource):
        raise TypeError("Git source reference requires Git descriptor")
    validate_git_reference(manifest, source)
    with tempfile.TemporaryDirectory(prefix="repo-search-git-source-") as tmp:
        checkout = Path(tmp) / "source"
        checkout_exact(f"https://github.com/{source.source_repo}.git", source.source_commit, checkout, quiet=True)
        verify_checked_out_commit(checkout, source.source_commit)
        verify_tracked_source_clean(checkout, source.source_subdir)
        # At most three known scanner policies, on the same verified checkout.
        # The immutable member hash selects the only acceptable byte sequence.
        for policy in ("current", "before-public", "before-347"):
            chunks = scan_lean_sources(
                source.resolve_source_root(checkout), source_commit=source.source_commit,
                tracked_only=True, exclude_prefixes=source.exclude_source_prefixes,
                legacy_source_reference=policy == "before-347",
                pre_public_source_reference=policy == "before-public",
            )
            data = b"".join(_json_line(chunk.to_dict()) for chunk in chunks)
            if sha256(data).hexdigest() == manifest.sources_sha256:
                return data
    raise ValueError("reconstructed source member hash mismatch")
