"""Fixed reviewed links for exact accepted split-projection generations."""
import logging
from pathlib import Path

from .accepted_catalog import AcceptedCorpus
from .errors import RepoSearchError
from .generated_source_links import SourceLinks, load_source_links

LINK_ROOT = Path(__file__).with_name("reviewed-links")
_LOG = logging.getLogger(__name__)

# A code-pinned declaration index lets the reader skip a sidecar when none of
# this request's ordinary-source misses can be recovered from that manifest.
# The sidecar remains the evidence source; tests require exact index parity.
LINKED_NODE_IDS = {
    "openai-matrix-exponent": frozenset({"lean:OAI.LinearAlgebra.MatrixExponent.Wire.bit"}),
    "mathlib-order": frozenset({
        "lean:CompleteLattice.toCompleteSemilatticeInf",
        "lean:CompleteSemilatticeInf.toInfSet",
        "lean:OrderHom.instFunLike",
        "lean:OrderHom.instPreorder",
        "lean:OrderHom.mk",
    }),
    "veil": frozenset({"lean:Veil.Transitions.successes"}),
    "clrs-lean": frozenset({
        "lean:CLRS.Chapter02.MergeSortExecution.mk",
        "lean:CLRS.Chapter02.MergeSortExecution.work",
        "lean:CLRS.Chapter02.mergeSortWithCost.eq_def",
    }),
}
# (artifact identity, split projection pin, independently reviewed sidecar SHA-256)
PINS = {
    "openai-matrix-exponent": (
        "db43e3627eeb6d8ffb1c2a1b8db69c46eea2cc354994d2205429d3259e5f78b0",
        "6c848a462e1d9d26ba440ce44e0ad062e9a1470d90e907a1811fee10dcd591ea",
        "a8bf87119124817587fcdf05d8814c77297ccda290b8c11c747999050fca6410",
    ),
    "mathlib-order": (
        "53a4fd233b552f7c3236efb4e7e597ba59d0fd9ab95762f057b6444ce89b4042",
        "60dd568bc052ed201bdeb3a208844160e9ced5e6567ed1d4504111638689d7d7",
        "4e024fe4a6e8b63116afa69d04ac5a9c23a81396b986e0ce38aa4cca1222d5fc",
    ),
    "veil": (
        "81071f68ec2fbf1eb31f86ce5b01b7e6b19fa2fd0808da49c67044842b6812b5",
        "d00b26843b7745fea116a3a788e249989b74ab8489ddaf6d896b8954ab1b3b82",
        "893d13dd204329827b4a664efab3052c50790feb2760052a478ca762bff48319",
    ),
    "clrs-lean": (
        "330a626b36463b97354271588e49dbbae28659b8e48e410f74a8a621e1f44034",
        "7f3b99a1843a3dea7104df5e47724458d5259ddf4ed609718d3b165071ac6933",
        "f407ad494a3fd4e86761ed0b7a29bcaa635bd968f865009fc4bfd939302db3c2",
    ),
}


def reviewed_source_links(item: AcceptedCorpus, missing_node_ids: frozenset[str]) -> SourceLinks | None:
    pin = PINS.get(item.source_id)
    if pin is None or pin[:2] != (item.artifact_identity, item.split_projection_sha256):
        return None
    indexed_node_ids = LINKED_NODE_IDS.get(item.source_id, frozenset())
    if not indexed_node_ids.intersection(missing_node_ids):
        return None
    try:
        return load_source_links(
            LINK_ROOT / (item.source_id + ".json"), expected_sha256=pin[2]
        )
    except RepoSearchError as exc:
        # An absent/unreadable optional sidecar must not take down ordinary
        # context. No sidecar bytes are used; unresolved declarations remain
        # visible through the existing degraded/missing-source contract.
        if isinstance(exc.__cause__, OSError):
            _LOG.warning(
                "reviewed source-link sidecar unavailable for %s; using ordinary context",
                item.source_id,
            )
            return None
        # Integrity/format failures remain fail-closed. Never expose a path.
        raise RepoSearchError(
            "BLOCKED_SOURCE_LINK_INTEGRITY",
            "reviewed source-link sidecar failed integrity validation",
        ) from exc
