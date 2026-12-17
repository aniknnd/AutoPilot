#!/usr/bin/python3
"""XDG Desktop Portal screenshot helper (system python — needs PyGObject/Gio).

Standalone script run as: /usr/bin/python3 portal_capture.py <out_path>

Calls org.freedesktop.portal.Screenshot.Screenshot(parent_window, options)
with interactive=True (the portal itself asks the user for authorization,
so no extra app-level approval is needed) and handle_token to match the
Response signal. Waits for the Response, then copies the file:// URI result
to <out_path>.

Stdout: JSON {"ok": bool, "path": ..., "error": ...}
Exit code 0 on success, 1 on failure. Hard timeout 55s.
"""
import json
import os
import shutil
import sys
import tempfile
import urllib.parse
import uuid

import gi

gi.require_version("Gio", "2.0")
gi.require_version("GLib", "2.0")
from gi.repository import Gio, GLib  # noqa: E402

TIMEOUT_S = 55


def emit(ok, path=None, error=None):
    print(json.dumps({"ok": ok, "path": path, "error": error}), flush=True)


def main():
    if len(sys.argv) < 2:
        emit(False, error="usage: portal_capture.py <out_path>")
        return 1
    out_path = os.path.abspath(sys.argv[1])
    os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)

    token = "bhai_screenshot_" + uuid.uuid4().hex[:16]
    result = {"done": False, "uri": None, "error": None}
    loop = GLib.MainLoop()

    bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
    # Subscribe to the portal Response signal BEFORE issuing the request.
    def on_response(_conn, _sender, _path, _iface, _signal, params):
        try:
            _handle, results = params.unpack()
            response_code = results.get("response", 1)
            if response_code != 0:
                result["error"] = f"portal denied/cancelled (response={response_code})"
            else:
                uri = results.get("uri", "")
                result["uri"] = uri
        except Exception as exc:  # noqa: BLE001
            result["error"] = f"bad portal response: {exc}"
        result["done"] = True
        loop.quit()

    sub_id = bus.signal_subscribe(
        "org.freedesktop.portal.Desktop",
        "org.freedesktop.portal.Request",
        "Response",
        "/org/freedesktop/portal/desktop",
        None,
        Gio.DBusSignalFlags.NONE,
        on_response,
    )

    # Timeout watchdog.
    def on_timeout():
        result["error"] = f"portal screenshot timed out after {TIMEOUT_S}s"
        result["done"] = True
        loop.quit()
        return False

    GLib.timeout_add_seconds(TIMEOUT_S, on_timeout)

    options = GLib.Variant("a{sv}", {
        "handle_token": GLib.Variant("s", token),
        "interactive": GLib.Variant("b", True),
    })
    # Build (sa{sv}) explicitly using VariantBuilder + add_value to avoid
    # PyGObject KeyError(0) when nesting Variant inside tuple constructor.
    _builder = GLib.VariantBuilder.new(GLib.VariantType.new("(sa{sv})"))
    _builder.add_value(GLib.Variant("s", ""))
    _builder.add_value(options)
    _params = _builder.end()
    try:
        bus.call_sync(
            "org.freedesktop.portal.Desktop",
            "/org/freedesktop/portal/desktop",
            "org.freedesktop.portal.Screenshot",
            "Screenshot",
            _params,
            None,
            Gio.DBusCallFlags.NONE,
            50_000,
            None,
        )
    except Exception as exc:  # noqa: BLE001
        bus.signal_unsubscribe(sub_id)
        detail = repr(exc)
        try:
            detail += f" | message={exc.message!r} domain={exc.domain} code={exc.code}"
        except Exception:
            pass
        emit(False, error=f"portal Screenshot call failed: {detail}")
        return 1

    loop.run()
    bus.signal_unsubscribe(sub_id)

    if result["error"] or not result["uri"]:
        emit(False, error=result["error"] or "portal returned no uri")
        return 1

    uri = result["uri"]
    src = urllib.parse.unquote(urllib.parse.urlparse(uri).path) if uri.startswith("file://") else uri
    if not os.path.exists(src):
        emit(False, error=f"portal screenshot file not found: {src}")
        return 1
    # Copy (portal file may be cleaned up promptly).
    tmp_fd, tmp_path = tempfile.mkstemp(dir=os.path.dirname(out_path), suffix=".png")
    os.close(tmp_fd)
    shutil.copyfile(src, tmp_path)
    os.replace(tmp_path, out_path)
    emit(True, path=out_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
