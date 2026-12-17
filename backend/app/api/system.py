"""Diagnostics for the host machine (spec §16) — CPU/RAM/disk, session type."""
from __future__ import annotations

import os
import platform
import shutil
import subprocess

import psutil
from fastapi import APIRouter

from app.config import settings

router = APIRouter(tags=["system"])


def _gpu_hint() -> str:
    try:
        out = subprocess.run(
            ["lspci"], capture_output=True, text=True, timeout=3).stdout
        for line in out.splitlines():
            low = line.lower()
            if "vga" in low or "3d controller" in low or "display" in low:
                return line.split(":", 2)[-1].strip()
    except Exception:
        pass
    return "unknown (lspci unavailable)"


@router.get("/system")
async def system_info() -> dict:
    vm = psutil.virtual_memory()
    disk = shutil.disk_usage(settings.data_dir)
    return {
        "os": platform.system(),
        "os_release": platform.platform(),
        "machine": platform.machine(),
        "python": platform.python_version(),
        "cpu_count": psutil.cpu_count(logical=True),
        "cpu_percent": psutil.cpu_percent(interval=0.1),
        "ram_total_gb": round(vm.total / 2**30, 1),
        "ram_used_gb": round(vm.used / 2**30, 1),
        "disk_free_gb": round(disk.free / 2**30, 1),
        "gpu": _gpu_hint(),
        "session_type": os.environ.get("XDG_SESSION_TYPE", ""),
        "desktop": os.environ.get("XDG_CURRENT_DESKTOP", ""),
        "data_dir": str(settings.data_dir),
        "models_dir": str(settings.models_dir),
    }
