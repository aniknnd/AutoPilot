"""Supervised terminal tool (Phase 7): argv-only, no shell, HIGH-gated by caller.

- argv must be a non-empty list of strings (a bare string is rejected).
- Destructive argv[0] basenames are refused outright by policy here, in
  addition to the caller's HIGH approval: rm, dd, mkfs*, shred, wipefs,
  fdisk, parted, mkswap, shutdown, reboot, halt, poweroff.
- stdout/stderr truncated to 10k chars each.
"""
from __future__ import annotations

import asyncio
from pathlib import Path

from app.tools import filesystem

BLOCKED_COMMANDS = {
    "rm", "dd", "shred", "wipefs", "fdisk", "parted", "mkswap",
    "shutdown", "reboot", "halt", "poweroff", "telinit",
}
MAX_OUTPUT_CHARS = 10000


def validate_argv(argv) -> list[str]:
    if isinstance(argv, (str, bytes)) or not isinstance(argv, (list, tuple)):
        raise ValueError(
            "run_command requires argv as a list of strings (no shell strings), "
            f"got {type(argv).__name__}")
    if not argv:
        raise ValueError("argv must not be empty")
    if not all(isinstance(a, str) for a in argv):
        raise ValueError("every argv element must be a string")
    return list(argv)


async def run_command(argv, timeout: float = 30, cwd=None) -> dict:
    argv = validate_argv(argv)
    base = Path(argv[0]).name
    if base in BLOCKED_COMMANDS or base.startswith("mkfs"):
        raise PermissionError(
            f"blocked destructive command refused by policy: {argv[0]!r} "
            "(run terminal commands manually if you really mean this)")
    cwd_path = None
    if cwd is not None:
        cwd_path = str(filesystem.resolve_path(cwd))
    proc = await asyncio.create_subprocess_exec(
        *argv,
        cwd=cwd_path,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    timed_out = False
    try:
        out_b, err_b = await asyncio.wait_for(proc.communicate(), timeout=float(timeout))
    except asyncio.TimeoutError:
        timed_out = True
        try:
            proc.kill()
        except ProcessLookupError:
            pass
        out_b, err_b = await b"", b""
        try:
            out_b, err_b = await asyncio.wait_for(proc.communicate(), timeout=5)
        except Exception:
            pass
    stdout = out_b.decode("utf-8", "replace")
    stderr = err_b.decode("utf-8", "replace")
    return {
        "argv": argv,
        "returncode": proc.returncode,
        "stdout": stdout[:MAX_OUTPUT_CHARS],
        "stderr": stderr[:MAX_OUTPUT_CHARS],
        "stdout_truncated": len(stdout) > MAX_OUTPUT_CHARS,
        "stderr_truncated": len(stderr) > MAX_OUTPUT_CHARS,
        "timed_out": timed_out,
        "cwd": cwd_path,
    }
