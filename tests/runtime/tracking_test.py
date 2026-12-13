"""Runtime tracking checkpoint wiring (`AC-TRACK-28`, `AC-TRACK-41`, `AC-TRACK-44`)."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from clave.runtime.inference import (
    InferenceError,
    ScriptedPredictor,
    match_waste_object,
)
from clave.runtime.loop import RuntimeSettings, _offer_waste_objects
from clave.tracker.belt_frame import Footprint
from clave.tracker.evidence import Role
from clave.tracker.track import WasteObject

ROOT = Path(__file__).resolve().parents[2]


def test_runtime_settings_name_a_tracking_checkpoint() -> None:
    """AC-TRACK-28: sitl.yml names the tracking candidate like the others."""
    settings = RuntimeSettings.load(ROOT / "configs" / "runtime" / "sitl.yml")
    assert settings.tracking == "association-mlp"
    assert settings.tracking_checkpoint == Path(
        "configs/checkpoints/association-mlp.yml"
    )
    assert settings.perception
    assert settings.policy


def test_match_waste_object_uses_footprint_gate() -> None:
    """AC-TRACK-41: identity comes from WasteObject, not associate()."""
    footprint = Footprint(
        center=np.asarray((0.0, 0.0, 0.93), dtype=np.float64),
        major_extent=0.10,
        minor_extent=0.06,
        yaw=0.0,
    )
    waste = WasteObject(
        track_id=7,
        observed_at_nanos=1,
        valid_until_nanos=2,
        footprint=footprint,
        height=0.05,
        material="M-06",
        material_confidence=1.0,
        density=None,
        mass=None,
        codes=(),
        evidence=frozenset({Role.DETECTION}),
        simulated=frozenset(),
    )
    hit = match_waste_object(np.asarray((0.02, 0.0, 0.93), dtype=np.float64), (waste,))
    assert hit is not None
    assert hit.track_id == 7
    miss = match_waste_object(np.asarray((5.0, 0.0, 0.93), dtype=np.float64), (waste,))
    assert miss is None


def test_offer_waste_objects_ignores_scripted_predictor() -> None:
    """Scripted predictors have no set_waste_objects; the helper returns."""
    _offer_waste_objects(
        ROOT,
        ScriptedPredictor(),
        (),
        0.0,
        0.08,
        0.25,
        1.0,
    )


def test_offer_waste_objects_settles_tracks_for_a_stub_predictor() -> None:
    """AC-TRACK-41: settled WasteObjects are handed to the predictor."""
    from clave.data.examples import ObjectLabel
    from clave.tracker.association import SimulatorIdentity

    class _StubPredictor:
        def __init__(self) -> None:
            self.associator = SimulatorIdentity()
            self.waste: tuple[WasteObject, ...] | None = None

        def set_waste_objects(self, objects: tuple[WasteObject, ...]) -> None:
            self.waste = objects

    predictor = _StubPredictor()
    labels = (
        ObjectLabel(
            object_id=3,
            material_class="M-06",
            channel="CH-FERROUS",
            position=np.asarray((-0.5, 0.0, 0.93), dtype=np.float64),
            in_reachable_window=True,
        ),
    )
    _offer_waste_objects(ROOT, predictor, labels, 1.0, 0.08, 0.25, 1.0)
    assert predictor.waste is not None
    assert len(predictor.waste) == 1
    assert predictor.waste[0].track_id == 1


def test_missing_tracking_checkpoint_fails_closed(tmp_path: Path) -> None:
    """AC-TRACK-44: naming a tracking candidate without weights fails closed."""
    pytest.importorskip("torch")
    from clave.runtime.inference import CheckpointPredictor

    with pytest.raises(InferenceError, match="absent|does not exist|tracking"):
        CheckpointPredictor(
            checkpoints=tmp_path,
            perception="resnet50-baseline",
            policy="behavior-cloning-baseline",
            presence_floor=0.3,
            association_radius=0.12,
            tracking="association-mlp",
        )


def test_checkpoint_predictor_skips_associate_when_tracking(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """AC-TRACK-41: with tracking configured, associate() is not called."""
    pytest.importorskip("torch")
    from clave.runtime.inference import CheckpointPredictor
    from clave.tracker.learned_association import AssociationScorer, save_associator

    save_associator(AssociationScorer().eval(), tmp_path / "association-mlp.best.pt")

    class _Stub:
        def eval(self) -> _Stub:
            return self

        def __call__(self, *args: object, **kwargs: object) -> object:
            import torch

            del args, kwargs
            return torch.ones((1, 11))

        def load_state_dict(self, state: object) -> None:
            del state

    def _fake_load(checkpoints: Path, candidate: str) -> _Stub:
        del checkpoints, candidate
        return _Stub()

    monkeypatch.setattr("clave.runtime.inference._load", _fake_load)
    predictor = CheckpointPredictor(
        checkpoints=tmp_path,
        perception="resnet50-baseline",
        policy="behavior-cloning-baseline",
        presence_floor=0.0,
        association_radius=0.12,
        tracking="association-mlp",
    )

    called = {"associate": False}

    def _boom(*args: object, **kwargs: object) -> None:
        del args, kwargs
        called["associate"] = True
        raise AssertionError("associate() must not run when tracking is set")

    monkeypatch.setattr("clave.runtime.inference.associate", _boom)

    footprint = Footprint(
        center=np.asarray((0.1, 0.0, 0.93), dtype=np.float64),
        major_extent=0.10,
        minor_extent=0.06,
        yaw=0.0,
    )
    waste = WasteObject(
        track_id=3,
        observed_at_nanos=1,
        valid_until_nanos=2,
        footprint=footprint,
        height=None,
        material="M-01",
        material_confidence=1.0,
        density=None,
        mass=None,
        codes=(),
        evidence=frozenset({Role.DETECTION}),
        simulated=frozenset(),
    )
    predictor.set_waste_objects((waste,))

    def _act(image: object, state: object) -> object:
        import torch

        del image, state
        return torch.tensor([0.1, 0.0, 0.93])

    monkeypatch.setattr(predictor, "_act", _act)
    frame = np.zeros((24, 32, 3), dtype=np.uint8)
    prediction = predictor.predict(frame, (), (), 1.0)
    assert called["associate"] is False
    assert prediction is not None
    assert prediction.object_id == 3
