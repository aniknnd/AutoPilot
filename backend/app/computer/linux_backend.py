"""X11 backend via python-xlib (Phase 6). Works on XWayland-root sessions.

All methods are synchronous (short X calls); async callers use
asyncio.to_thread. Raises RuntimeError with a clear message when DISPLAY is
missing or python-xlib is unavailable.
"""
from __future__ import annotations

import os


def _display():
    if not os.environ.get("DISPLAY"):
        raise RuntimeError(
            "DISPLAY is not set: X11 backend unavailable. On this Wayland "
            "desktop, XWayland usually provides DISPLAY=:0; start from a "
            "graphical session or set DISPLAY explicitly.")
    try:
        from Xlib.display import Display
    except ImportError as exc:
        raise RuntimeError(
            "python-xlib is not installed; run `uv pip install python-xlib` "
            "from backend/") from exc
    try:
        return Display()
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(
            f"cannot open DISPLAY {os.environ.get('DISPLAY')!r}: {exc}") from exc


def _require_x11_input():
    if os.environ.get("XDG_SESSION_TYPE", "").lower() == "wayland":
        raise RuntimeError(
            "Global mouse/keyboard injection is unavailable in this Wayland session. "
            "This backend uses XTest, which only targets X11/XWayland clients. "
            "Log out and choose an Xorg/X11 session to control the whole desktop.")


class X11Backend:
    """Thin synchronous wrapper over one Display connection per call batch."""

    def __init__(self, display=None) -> None:
        self._display = display

    def _d(self):
        return self._display or _display()

    def _close(self, d):
        if self._display is None:
            try:
                d.close()
            except Exception:
                pass

    # -- windows ------------------------------------------------------------
    def list_windows(self) -> list[dict]:
        from Xlib import X
        d = self._d()
        try:
            root = d.screen().root
            windows = []
            try:
                tree = root.query_tree()
                children = list(tree.children)
            except Exception:
                children = []
            net_pid = d.intern_atom("_NET_WM_PID")
            for win in children:
                try:
                    title = win.get_wm_name() or ""
                except Exception:
                    title = ""
                pid = None
                try:
                    prop = win.get_property(net_pid, X.AnyPropertyType, 0, 1)
                    if prop is not None and prop.value:
                        pid = int(prop.value[0])
                except Exception:
                    pid = None
                windows.append({"id": int(win.id), "title": title, "pid": pid})
            return windows
        finally:
            self._close(d)

    def focus_window(self, window_id: int) -> dict:
        from Xlib import X
        from Xlib.protocol import event as xevent
        d = self._d()
        try:
            root = d.screen().root
            win = d.create_resource_object("window", int(window_id))
            active = d.intern_atom("_NET_ACTIVE_WINDOW")
            msg = xevent.ClientMessage(
                window=root, client_type=active, data=(32, [1, X.CurrentTime, int(window_id), 0, 0]))
            root.send_event(msg, propagate=False,
                            event_mask=X.SubstructureRedirectMask | X.SubstructureNotifyMask)
            try:
                win.set_input_focus(X.RevertToParent, X.CurrentTime)
            except Exception:
                pass
            d.flush()
            return {"focused": int(window_id)}
        finally:
            self._close(d)

    # -- pointer ---------------------------------------------------------------
    def move(self, x: int, y: int) -> dict:
        _require_x11_input()
        from Xlib import X
        from Xlib.ext import xtest
        d = self._d()
        try:
            xtest.fake_input(d, X.MotionNotify, x=int(x), y=int(y))
            d.sync()
            return {"moved": [int(x), int(y)]}
        finally:
            self._close(d)

    def click(self, x: int, y: int, button: int = 1) -> dict:
        _require_x11_input()
        from Xlib import X
        from Xlib.ext import xtest
        d = self._d()
        try:
            root = d.screen().root
            xtest.fake_input(d, X.MotionNotify, x=int(x), y=int(y))
            d.sync()
            xtest.fake_input(d, X.ButtonPress, detail=int(button))
            d.sync()
            xtest.fake_input(d, X.ButtonRelease, detail=int(button))
            d.sync()
            return {"clicked": [int(x), int(y)], "button": int(button)}
        finally:
            self._close(d)

    def scroll(self, x: int, y: int, direction: str = "down", steps: int = 3) -> dict:
        _require_x11_input()
        buttons = {"up": 4, "down": 5, "left": 6, "right": 7}
        button = buttons.get(str(direction).lower(), 5)
        from Xlib import X
        from Xlib.ext import xtest
        d = self._d()
        try:
            xtest.fake_input(d, X.MotionNotify, x=int(x), y=int(y))
            d.sync()
            for _ in range(max(1, int(steps))):
                xtest.fake_input(d, X.ButtonPress, detail=button)
                d.sync()
                xtest.fake_input(d, X.ButtonRelease, detail=button)
                d.sync()
            return {"scrolled": [int(x), int(y)], "direction": direction, "steps": int(steps)}
        finally:
            self._close(d)

    # -- keyboard ---------------------------------------------------------------
    def type_text(self, text: str) -> dict:
        _require_x11_input()
        from Xlib import X, XK
        from Xlib.ext import xtest
        d = self._d()
        try:
            for ch in str(text):
                if ch == "\n":
                    keycode = d.keysym_to_keycode(XK.XK_Return)
                    codes = [(keycode, 0)]
                elif ch == "\t":
                    codes = [(d.keysym_to_keycode(XK.XK_Tab), 0)]
                else:
                    sym = XK.string_to_keysym(ch)
                    if not sym:
                        continue
                    codes = d.keysym_to_keycodes(sym) or []
                    if not codes:
                        kc = d.keysym_to_keycode(sym)
                        codes = [(kc, 0)] if kc else []
                if not codes:
                    continue
                keycode, shift = codes[0][0], (codes[0][1] if len(codes[0]) > 1 else 0)
                # python-xlib returns modifier mask bits; ShiftMask==1.
                need_shift = bool(shift & X.ShiftMask) if isinstance(shift, int) else bool(shift)
                shift_code = d.keysym_to_keycode(XK.XK_Shift_L)
                if need_shift and shift_code:
                    xtest.fake_input(d, X.KeyPress, detail=shift_code)
                xtest.fake_input(d, X.KeyPress, detail=int(keycode))
                xtest.fake_input(d, X.KeyRelease, detail=int(keycode))
                if need_shift and shift_code:
                    xtest.fake_input(d, X.KeyRelease, detail=shift_code)
                d.sync()
            return {"typed_chars": len(str(text))}
        finally:
            self._close(d)


def get_backend() -> X11Backend:
    return X11Backend()


def available() -> bool:
    return bool(os.environ.get("DISPLAY"))
