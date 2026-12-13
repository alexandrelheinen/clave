"""AC-TRACK-27..29: tracking stage and registry description without torch."""

from clave.candidates.base import Stage
from clave.candidates.registry import REGISTRY, by_stage, specs
from clave.candidates.tracking import ASSOCIATION_MLP


def test_tracking_stage_admits_a_candidate() -> None:
    """AC-TRACK-27: Stage.TRACKING exists and holds the association MLP."""
    assert Stage.TRACKING.value == "tracking"
    tracking = by_stage(Stage.TRACKING)
    assert ASSOCIATION_MLP in tracking
    assert ASSOCIATION_MLP.stage is Stage.TRACKING


def test_tracking_candidate_is_in_the_registry() -> None:
    """AC-TRACK-27: the registry lists association-mlp."""
    names = {spec.name for spec in specs()}
    assert "association-mlp" in names


def test_tracking_candidate_describes_without_loading() -> None:
    """AC-TRACK-29: reading the registry never builds the model."""
    assert ASSOCIATION_MLP.requires is None
    assert ASSOCIATION_MLP.source == "clave.tracker.learned_association"
    for candidate, forward_for in REGISTRY:
        if candidate.spec.name == "association-mlp":
            assert callable(candidate.build)
            assert callable(forward_for)
            return
    raise AssertionError("association-mlp missing from REGISTRY")
