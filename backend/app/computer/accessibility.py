"""AT-SPI accessibility client (Phase 6 computer control).

Runs atspi_helper.py under /usr/bin/python3 (the venv has no gi/Atspi) via
subprocess: [/usr/bin/python3, atspi_helper.py, <cmd>, <json_args>].
Helper stdout is a single JSON envelope {"ok", "result", "error"}.
Element refs ("ref") are index paths from the desktop root.

API:
  list_applications() -> [{name, windows:[{name, elements_count}]}]
  find_elements(query{name?, role?}, limit=20)
      -> [{path:[ints], name, role, actions:[...], has_editable_text}]
  click_element(ref), set_text(ref, text), get_text(ref)
"""
from __future__ import annotations

import asyncio
import json
import shutil
from pathlib import Path

SYSTEM_PYTHON = "/usr/bin/python3"
HELPER = Path(__file__).with_name("atspi_helper.py")
TIMEOUT_S = 30.0


async def run_helper(command: str, args: dict | None = None, timeout: float = TIMEOUT_S) -> object:
    if not Path(SYSTEM_PYTHON).exists():
        raise RuntimeError(f"system python not found at {SYSTEM_PYTHON} (needed for AT-SPI)")
    if not HELPER.exists():
        raise RuntimeError(f"atspi helper missing: {HELPER}")
    proc = await asyncio.create_subprocess_exec(
        SYSTEM_PYTHON, str(HELPER), command, json.dumps(args or {}),
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    try:
        out, err = await asyncio.wait_for(proc.communicate(), timeout=timeout)
    except asyncio.TimeoutError:
        proc.kill()
        raise RuntimeError(f"atspi helper '{command}' timed out after {timeout}s")
    text = out.decode("utf-8", "replace").strip()
    if not text:
        raise RuntimeError(
            f"atspi helper '{command}' produced no output "
            f"(stderr: {err.decode('utf-8', 'replace')[-500:]})")
    try:
        envelope = json.loads(text.splitlines()[-1])
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"atspi helper '{command}' bad JSON output: {text[:500]}") from exc
    if not envelope.get("ok"):
        raise RuntimeError(f"atspi helper '{command}' failed: {envelope.get('error') or 'unknown error'}")
    return envelope.get("result")


async def list_applications() -> list[dict]:
    if shutil.which(SYSTEM_PYTHON) is None and not Path(SYSTEM_PYTHON).exists():
        raise RuntimeError(f"{SYSTEM_PYTHON} not available for AT-SPI helper")
    result = await run_helper("list_apps", {})
    return list(result or [])


async def find_elements(query: dict | None = None, limit: int = 20) -> list[dict]:
    args = dict(query or {})
    args["limit"] = int(limit)
    return list(await run_helper("find", args) or [])


def _ref_args(ref) -> dict:
    return {"path": [int(i) for i in ref]}


async def click_element(ref) -> dict:
    return await run_helper("click", _ref_args(ref))


async def set_text(ref, text: str) -> dict:
    args = _ref_args(ref)
    args["text"] = str(text)
    return await run_helper("set_text", args)


async def get_text(ref) -> dict:
    return await run_helper("get_text", _ref_args(ref))
