"""Debug-run associator resolution without a tracking checkpoint."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from clave.sim.debug_run import _resolve_associator
from clave.storage.config import StorageConfigError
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


def test_debug_loads_a_verified_pin(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """AC-DATA-11: a matching local file is what the tracker loads."""
    payload = b"weights"
    digest = hashlib.sha256(payload).hexdigest()
    local = tmp_path / "runs" / "association-mlp.pt"
    local.parent.mkdir()
    local.write_bytes(payload)
    pin = tmp_path / "pin.yml"
    pin.write_text(
        "checkpoint:\n"
        "  candidate: association-mlp\n"
        "  key: checkpoints/association-mlp/x/association-mlp.pt\n"
        f"  sha256: {digest}\n"
        "  path: runs/association-mlp.pt\n"
    )
    seen: dict[str, Path] = {}

    def fake_load(path: Path) -> str:
        seen["path"] = path
        return "loaded"

    monkeypatch.setattr(
        "clave.tracker.learned_association.load_associator",
        fake_load,
    )
    assert (
        _resolve_associator(
            tmp_path,
            {"tracking": "association-mlp", "tracking_checkpoint": "pin.yml"},
        )
        == "loaded"
    )
    assert seen["path"] == local


def test_debug_names_missing_credentials_when_the_pin_is_absent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """AC-DATA-13: no local file and no credentials fails before load."""
    pin = tmp_path / "pin.yml"
    pin.write_text(
        "checkpoint:\n"
        "  candidate: association-mlp\n"
        "  key: checkpoints/association-mlp/x/association-mlp.pt\n"
        "  sha256: " + ("ab" * 32) + "\n"
        "  path: runs/association-mlp.pt\n"
    )

    def boom() -> None:
        raise StorageConfigError(
            "missing required Cloudflare R2 configuration: R2_BUCKET_NAME, "
            "R2_ACCESS_KEY_ID, R2_SECRET_ACCESS_KEY, R2_ENDPOINT_URL"
        )

    monkeypatch.setattr("clave.storage.checkpoint._load_r2", boom)

    def fake_load(path: Path) -> str:
        raise AssertionError(f"loaded {path}")

    monkeypatch.setattr(
        "clave.tracker.learned_association.load_associator",
        fake_load,
    )
    try:
        _resolve_associator(
            tmp_path,
            {"tracking": "association-mlp", "tracking_checkpoint": "pin.yml"},
        )
    except Exception as exc:
        message = str(exc)
    else:
        raise AssertionError("the missing checkpoint was accepted")
    assert "R2_BUCKET_NAME" in message
    assert "R2_ENDPOINT_URL" in message
