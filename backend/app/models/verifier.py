"""sha256 verification for downloaded model files."""
from __future__ import annotations

import hashlib
from pathlib import Path

_CHUNK = 1024 * 1024


def sha256_file(path: str | Path) -> str:
    """Streaming sha256 hex digest of a file."""
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        while True:
            chunk = fh.read(_CHUNK)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def verify_file(path: str | Path, expected_sha256: str) -> str:
    """Verify ``path`` against ``expected_sha256``; return the actual digest.

    Empty expected hash = unpinned (gated repo blobs): digest is computed
    and returned without failing.  Mismatch raises ValueError.
    """
    actual = sha256_file(path)
    if expected_sha256 and actual.lower() != expected_sha256.lower():
        raise ValueError(
            f"sha256 mismatch for {path}: expected {expected_sha256}, got {actual}")
    return actual
