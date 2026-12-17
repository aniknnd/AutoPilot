"""Sandboxed filesystem tools (Phase 7).

Allowed roots: the user's home directory and the repo root.
Repo root = Path(__file__).resolve().parents[3]:
  filesystem.py -> tools(0)/app(1)/backend(2)/<repo>(3)
Every path is resolve()d and must be inside a root, else PermissionError.
Write/delete permission levels are enforced by the caller (agent/API via
PermissionManager): write=MEDIUM, delete=HIGH; these functions are the
sandbox layer only.
"""
from __future__ import annotations

import shutil
from datetime import datetime, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
ALLOWED_ROOTS: list[Path] = [Path.home().resolve(), REPO_ROOT.resolve()]


def allowed_roots() -> list[Path]:
    # Read the module global dynamically so tests can monkeypatch ALLOWED_ROOTS.
    return list(ALLOWED_ROOTS)


def resolve_path(path) -> Path:
    p = Path(path).expanduser().resolve()
    roots = allowed_roots()
    for root in roots:
        if p == root or p.is_relative_to(root):
            return p
    raise PermissionError(
        f"path outside allowed roots: {p} (allowed roots: {[str(r) for r in roots]})")


def list_dir(path) -> list[dict]:
    p = resolve_path(path)
    if not p.exists():
        raise FileNotFoundError(f"path does not exist: {p}")
    if not p.is_dir():
        raise NotADirectoryError(f"not a directory: {p}")
    entries = []
    for child in sorted(p.iterdir(), key=lambda c: c.name.lower()):
        try:
            st = child.stat()
            entries.append({
                "name": child.name, "path": str(child),
                "is_dir": child.is_dir(), "is_file": child.is_file(),
                "size": st.st_size,
                "modified": datetime.fromtimestamp(st.st_mtime, timezone.utc).isoformat(),
            })
        except OSError:
            continue
    return entries


def read_file(path, max_chars: int = 20000) -> dict:
    p = resolve_path(path)
    if not p.exists():
        raise FileNotFoundError(f"file does not exist: {p}")
    if p.is_dir():
        raise IsADirectoryError(f"path is a directory: {p}")
    text = p.read_text(encoding="utf-8", errors="replace")
    truncated = len(text) > int(max_chars)
    return {
        "path": str(p), "content": text[: int(max_chars)],
        "truncated": truncated, "total_chars": len(text),
    }


def write_file(path, content: str) -> dict:
    p = resolve_path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    data = str(content)
    p.write_text(data, encoding="utf-8")
    return {
        "path": str(p), "bytes": p.stat().st_size,
        "chars_written": len(data), "verified": p.exists(),
    }


def delete_path(path) -> dict:
    """Real delete (dirs recursively). Caller must hold HIGH approval."""
    p = resolve_path(path)
    if p in allowed_roots():
        raise PermissionError(f"refusing to delete an allowed root itself: {p}")
    if not p.exists():
        raise FileNotFoundError(f"path does not exist: {p}")
    was_dir = p.is_dir()
    if was_dir:
        shutil.rmtree(p)
    else:
        p.unlink()
    return {"path": str(p), "was_dir": was_dir, "deleted": not p.exists()}
