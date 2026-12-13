"""Debug-run associator resolution without a tracking checkpoint."""

from __future__ import annotations

from pathlib import Path

from clave.sim.debug_run import _resolve_associator
from clave.tracker.association import SimulatorIdentity

ROOT = Path(__file__).resolve().parents[2]


def test_debug_keeps_simulator_identity_when_tracking_unset() -> None:
    """Without a tracking key, the debug run uses SimulatorIdentity."""
    associator = _resolve_associator(ROOT, {})
    assert isinstance(associator, SimulatorIdentity)
    assert associator.name == "simulator-identity"


def test_debug_keeps_simulator_identity_when_tracking_blank() -> None:
    """An empty tracking value is treated as unset."""
    associator = _resolve_associator(ROOT, {"tracking": ""})
    assert isinstance(associator, SimulatorIdentity)
