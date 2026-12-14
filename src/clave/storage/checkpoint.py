"""Fetch a pinned checkpoint and refuse it until the digest matches.

The key and the SHA-256 live in configuration (`AC-DATA-11` through
`AC-DATA-14`). This module reads them. It does not choose them.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from clave.errors import ClaveError
from clave.storage.config import R2Config, StorageConfigError

_SHA256 = re.compile(r"[0-9a-f]{64}")


class CheckpointError(ClaveError):
    """A pinned checkpoint is missing, mismatched, or unreachable."""


@dataclass(frozen=True)
class PinnedCheckpoint:
    """One checkpoint the launch is allowed to load.

    Attributes:
        candidate: Registry name.
        key: Object key in the existing R2 bucket, without the bucket name.
        sha256: Lower-case SHA-256 of the object bytes.
        path: Local cache path, relative to the repository root unless absolute.
    """

    candidate: str
    key: str
    sha256: str
    path: Path

    @classmethod
    def load(cls, path: Path) -> PinnedCheckpoint:
        """Read a pin.

        Args:
            path: YAML file with a `checkpoint` mapping.

        Returns:
            The pin.

        Raises:
            CheckpointError: If a field is missing or the digest is not
                64 hex characters.
        """
        raw = yaml.safe_load(path.read_text())
        block: Any = raw.get("checkpoint") if isinstance(raw, dict) else None
        if not isinstance(block, dict):
            raise CheckpointError(f"{path} is missing checkpoint")
        required = ("candidate", "key", "sha256", "path")
        missing = [name for name in required if not block.get(name)]
        if missing:
            raise CheckpointError(f"{path} is missing {', '.join(missing)}")
        digest = str(block["sha256"]).strip().lower()
        if _SHA256.fullmatch(digest) is None:
            raise CheckpointError(f"{path} sha256 is not 64 hex characters")
        return cls(
            candidate=str(block["candidate"]),
            key=str(block["key"]).lstrip("/"),
            sha256=digest,
            path=Path(str(block["path"])),
        )


def _sha256(data: bytes) -> str:
    """SHA-256 of an in-memory object."""
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: Path) -> str:
    """SHA-256 of a file, read in pieces."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while True:
            chunk = handle.read(1024 * 1024)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def _local(root: Path, pin: PinnedCheckpoint) -> Path:
    """Resolve the cache path against the repository root."""
    if pin.path.is_absolute():
        return pin.path
    return root / pin.path


def ensure_checkpoint(
    root: Path,
    pin: PinnedCheckpoint,
    *,
    fetch: Callable[[str], bytes] | None = None,
    load_credentials: Callable[[], R2Config] | None = None,
) -> Path:
    """Return the local checkpoint, downloading it only when it is absent.

    A file whose digest matches is returned without calling `fetch`. A file
    whose digest does not match is left where it is and refused. Downloaded
    bytes are hashed before they are written (`AC-DATA-11` through
    `AC-DATA-14`).

    Args:
        root: Repository root. A relative pin path is resolved against it.
        pin: Key, digest, and local path from configuration.
        fetch: Downloads one object key. None builds a client from R2
            credentials when a download is required.
        load_credentials: How to read R2 settings. None uses the process
            environment. Tests pass a stub so they never open a socket.

    Returns:
        The local file.

    Raises:
        CheckpointError: If the digest does not match, the download fails,
            or the credentials required to fetch are missing.
    """
    local = _local(root, pin)
    if local.is_file():
        observed = _sha256_file(local)
        if observed == pin.sha256:
            return local
        raise CheckpointError(
            f"{local} has SHA-256 {observed}, and the pin expects {pin.sha256}"
        )

    downloader = fetch if fetch is not None else _fetcher(load_credentials)
    try:
        payload = downloader(pin.key)
    except CheckpointError:
        raise
    except Exception as exc:
        raise CheckpointError(f"GET failed for {pin.key}: {exc}") from exc

    observed = _sha256(payload)
    if observed != pin.sha256:
        raise CheckpointError(
            f"{pin.key} has SHA-256 {observed}, and the pin expects {pin.sha256}"
        )
    local.parent.mkdir(parents=True, exist_ok=True)
    temporary = local.with_name(local.name + ".partial")
    temporary.write_bytes(payload)
    temporary.replace(local)
    return local


def prepare_pinned_checkpoint(root: Path, pin_path: Path | None) -> Path | None:
    """Ensure a pinned checkpoint when a launch names a pin file.

    Args:
        root: Repository root.
        pin_path: Pin file, relative to `root` unless absolute. None means
            the launch has no pin and must use whatever is already local.

    Returns:
        The local checkpoint, or None when `pin_path` is None.
    """
    if pin_path is None:
        return None
    resolved = pin_path if pin_path.is_absolute() else root / pin_path
    return ensure_checkpoint(root, PinnedCheckpoint.load(resolved))


def prepare_tracking_checkpoint(root: Path, pin_path: Path | None) -> Path | None:
    """Ensure the pinned tracker checkpoint when a launch names one.

    Args:
        root: Repository root.
        pin_path: Pin file, relative to `root` unless absolute. None means
            the launch has no pin and must use whatever is already local.

    Returns:
        The local checkpoint, or None when `pin_path` is None.
    """
    return prepare_pinned_checkpoint(root, pin_path)


def prepare_detection_checkpoint(root: Path, pin_path: Path | None) -> Path | None:
    """Ensure the pinned detection checkpoint when a launch names one.

    Same verify-or-fetch rules as tracking (`AC-DATA-15`).

    Args:
        root: Repository root.
        pin_path: Pin file, relative to `root` unless absolute. None means
            the launch has no pin.

    Returns:
        The local checkpoint, or None when `pin_path` is None.
    """
    return prepare_pinned_checkpoint(root, pin_path)


def _fetcher(
    load_credentials: Callable[[], R2Config] | None,
) -> Callable[[str], bytes]:
    """Build a downloader from R2 credentials, or fail naming the missing keys."""
    loader = load_credentials if load_credentials is not None else _load_r2

    try:
        config = loader()
    except StorageConfigError as exc:
        raise CheckpointError(str(exc)) from exc

    from clave.storage.r2 import R2Client, R2Error

    client = R2Client(config)

    def fetch(key: str) -> bytes:
        try:
            return client.get_object(key)
        except R2Error as exc:
            raise CheckpointError(str(exc)) from exc

    return fetch


def _load_r2() -> R2Config:
    """Read R2 credentials the way every other remote call does."""
    from clave.storage.config import load_r2_config

    return load_r2_config()
