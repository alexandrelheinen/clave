"""Adapters for the shortlisted tracking architectures.

The association MLP scores whether a cue belongs to an open track from
physical state alone. Imports stay inside the builder so reading the
registry never requires torch (`AC-TRACK-29`).
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from clave.candidates.base import Candidate, CandidateSpec, Stage

ASSOCIATION_MLP = CandidateSpec(
    name="association-mlp",
    stage=Stage.TRACKING,
    license="MIT, implemented in this project",
    source="clave.tracker.learned_association",
    requires=None,
)


def _build_association_mlp() -> Any:
    """Build the pairwise association scorer in train mode for the registry."""
    from clave.tracker.learned_association import AssociationScorer

    return AssociationScorer()


def forward_association_mlp(model: Any) -> Callable[[], Any]:
    """Return a callable running one association forward pass."""
    import torch

    from clave.tracker.learned_association import FEATURE_DIM

    features = torch.zeros((1, FEATURE_DIM), dtype=torch.float32)

    def run() -> Any:
        with torch.no_grad():
            return model(features)

    return run


TRACKING_CANDIDATES: tuple[tuple[Candidate, Callable[[Any], Callable[[], Any]]], ...] = (
    (Candidate(ASSOCIATION_MLP, _build_association_mlp), forward_association_mlp),
)
