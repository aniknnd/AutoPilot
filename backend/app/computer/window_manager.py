"""WindowManager facade merging AT-SPI apps + X11 windows (Phase 6)."""
from __future__ import annotations

import asyncio

from app.computer import accessibility, linux_backend


class WindowManager:
    def __init__(self, backend=None) -> None:
        self._backend = backend or linux_backend.get_backend()

    async def list_windows(self) -> dict:
        apps: list = []
        x11: list = []
        errors: dict[str, str] = {}
        try:
            apps = await accessibility.list_applications()
        except Exception as exc:  # noqa: BLE001 - report, don't fail whole call
            errors["accessibility"] = str(exc)
        try:
            x11 = await asyncio.to_thread(self._backend.list_windows)
        except Exception as exc:  # noqa: BLE001
            errors["x11"] = str(exc)
        flat = [
            {"source": "accessibility", "name": w.get("name", ""), "app": a.get("name", ""),
             "elements_count": w.get("elements_count")}
            for a in apps for w in (a.get("windows") or [])
        ] + [
            {"source": "x11", "id": w.get("id"), "title": w.get("title", ""), "pid": w.get("pid")}
            for w in x11
        ]
        return {"accessibility": apps, "x11": x11, "windows": flat, "errors": errors}

    async def activate(self, name_or_id) -> dict:
        """Focus a window by X11 id (int/str digits) or title/app name match."""
        # Numeric -> direct X11 focus.
        try:
            wid = int(name_or_id)
            return await asyncio.to_thread(self._backend.focus_window, wid)
        except (TypeError, ValueError):
            pass
        needle = str(name_or_id).lower()
        try:
            x11 = await asyncio.to_thread(self._backend.list_windows)
        except Exception as exc:  # noqa: BLE001
            raise RuntimeError(f"cannot list X11 windows to activate {name_or_id!r}: {exc}") from exc
        for win in x11:
            if needle in (win.get("title") or "").lower():
                return await asyncio.to_thread(self._backend.focus_window, int(win["id"]))
        # Fall back to matching an AT-SPI app/window name (informational:
        # AT-SPI has no standard activate verb; report the match).
        try:
            apps = await accessibility.list_applications()
        except Exception:
            apps = []
        for app in apps:
            names = [app.get("name", "")] + [w.get("name", "") for w in (app.get("windows") or [])]
            if any(needle in (n or "").lower() for n in names):
                return {"activated": False, "matched_accessibility": app.get("name", ""),
                        "detail": "matched app via AT-SPI; no X11 window title matched to focus"}
        raise RuntimeError(f"no window matching {name_or_id!r} found (X11 titles or AT-SPI apps)")
