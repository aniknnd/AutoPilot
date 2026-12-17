"""Screen capture with backend fallback chain (Phase 5).

Order: xdg portal (Wayland-correct, user authorizes via portal dialog) ->
grim -> gnome-screenshot -> mss (XWayland root only, still a real image on
X11/XWayland sessions). PNGs land in <data_dir>/screenshots with timestamps.

Capturing is intentionally NOT gated by PermissionManager: the portal's own
dialog is the authorization on Wayland. Agent levels mark read_screen LOW.
"""
from __future__ import annotations

import asyncio
import shutil
import struct
import subprocess
import sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from app.config import settings

SYSTEM_PYTHON = "/usr/bin/python3"
PORTAL_HELPER = Path(__file__).with_name("portal_capture.py")


@dataclass
class CaptureResult:
    path: Path
    backend: str
    width: int = 0
    height: int = 0


_last_capture: dict | None = None


def _png_size(path: Path) -> tuple[int, int]:
    try:
        from PIL import Image
        with Image.open(path) as im:
            return im.size
    except Exception:
        try:
            with open(path, "rb") as fh:
                header = fh.read(24)
            if header[:8] == b"\x89PNG\r\n\x1a\n":
                w, h = struct.unpack(">II", header[16:24])
                return w, h
        except Exception:
            pass
    return 0, 0


def backends_status() -> dict[str, bool]:
    try:
        import mss  # noqa: F401
        mss_ok = True
    except Exception:
        mss_ok = False
    return {
        "portal": Path(SYSTEM_PYTHON).exists() and PORTAL_HELPER.exists(),
        "grim": shutil.which("grim") is not None,
        "gnome-screenshot": shutil.which("gnome-screenshot") is not None,
        "mss": mss_ok,
    }


def last_capture() -> dict | None:
    return _last_capture


async def _run(cmd: list[str], timeout: float) -> tuple[int, str]:
    proc = await asyncio.create_subprocess_exec(
        *cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    try:
        out, err = await asyncio.wait_for(proc.communicate(), timeout=timeout)
    except asyncio.TimeoutError:
        proc.kill()
        raise RuntimeError(f"command timed out after {timeout}s: {cmd[0]}")
    return proc.returncode or 0, (out + err).decode("utf-8", "replace")[-2000:]


def _capture_mss(out_path: Path) -> None:
    import mss  # imported lazily: may be absent in minimal installs
    with mss.mss() as sct:
        shot = sct.grab(sct.monitors[1])  # monitor 1 = full display
        sct.shot(output=str(out_path))


async def capture_screen(dest_dir: Path | None = None) -> CaptureResult:
    global _last_capture
    dest = Path(dest_dir) if dest_dir else settings.data_dir / "screenshots"
    dest.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")[:-3]
    out_path = dest / f"screen-{stamp}.png"
    status = backends_status()
    errors: list[str] = []

    # 1) Portal (Wayland) — helper runs under system python with Gio.
    if status["portal"]:
        helper_out = dest / (out_path.stem + ".portal.png")
        try:
            rc, output = await _run(
                [SYSTEM_PYTHON, str(PORTAL_HELPER), str(helper_out)], timeout=60)
            if rc == 0 and helper_out.exists() and helper_out.stat().st_size > 0:
                helper_out.replace(out_path)
                return _finish(out_path, "portal")
            errors.append(f"portal: {output.strip()}")
        except Exception as exc:  # noqa: BLE001
            errors.append(f"portal: {exc}")
        finally:
            if helper_out.exists() and helper_out != out_path:
                helper_out.unlink(missing_ok=True)

    # 2) grim (wlroots compositors).
    if status["grim"]:
        try:
            rc, output = await _run(["grim", str(out_path)], timeout=30)
            if rc == 0 and out_path.exists():
                return _finish(out_path, "grim")
            errors.append(f"grim: {output.strip()}")
        except Exception as exc:  # noqa: BLE001
            errors.append(f"grim: {exc}")

    # 3) gnome-screenshot.
    if status["gnome-screenshot"]:
        try:
            rc, output = await _run(
                ["gnome-screenshot", "-f", str(out_path)], timeout=30)
            if rc == 0 and out_path.exists():
                return _finish(out_path, "gnome-screenshot")
            errors.append(f"gnome-screenshot: {output.strip()}")
        except Exception as exc:  # noqa: BLE001
            errors.append(f"gnome-screenshot: {exc}")

    # 4) mss (X11/XWayland root window).
    if status["mss"]:
        try:
            await asyncio.to_thread(_capture_mss, out_path)
            if out_path.exists() and out_path.stat().st_size > 0:
                return _finish(out_path, "mss")
            errors.append("mss: produced no file")
        except Exception as exc:  # noqa: BLE001
            errors.append(f"mss: {exc}")

    raise RuntimeError(
        "all screen capture backends failed. Tried: " + "; ".join(errors or ["none available"])
        + ". On Wayland the portal backend needs /usr/bin/python3 with Gio "
          "(gi.repository) and a running D-Bus session; on X11 set DISPLAY.")


def _finish(out_path: Path, backend: str) -> CaptureResult:
    w, h = _png_size(out_path)
    result = CaptureResult(path=out_path, backend=backend, width=w, height=h)
    global _last_capture
    _last_capture = {
        "path": str(out_path), "name": out_path.name,
        "backend": backend, "width": w, "height": h,
        "captured_at": datetime.now().isoformat(timespec="seconds"),
    }
    return result


def status() -> dict:
    """Availability report for GET /api/screen/status."""
    return {"backends": backends_status(), "last_capture": _last_capture}
