#!/usr/bin/python3
"""AT-SPI accessibility helper (system python — venv has no gi/Atspi).

Protocol (stdout is ONE JSON line):
  argv: <command> [json_args]
  -> {"ok": true, "result": ...} | {"ok": false, "error": "..."}

Commands:
  list_apps {}
    -> [{"name": str, "windows": [{"name": str, "elements_count": int}]}]
  find {"name": str?, "role": str?, "limit": int?}
    -> [{"path": [int,...], "name": str, "role": str,
         "actions": [str], "has_editable_text": bool}]
  click {"path": [int,...]} -> {"clicked": path, "action": str}
  set_text {"path": [int,...], "text": str} -> {"set": path, "chars": int}
  get_text {"path": [int,...]} -> {"path": [...], "text": str}

Element refs are index paths from the desktop root: desktop child index =
application index, then child indices down the tree. Walk is bounded to
MAX_NODES nodes / MAX_DEPTH depth. Interfaces are accessed defensively
(get_action_iface / query_action variants) because PyGObject naming varies.
"""
import json
import sys

MAX_NODES = 600
MAX_DEPTH = 6

import gi  # noqa: E402

gi.require_version("Atspi", "2.0")
from gi.repository import Atspi  # noqa: E402


def emit(ok, result=None, error=None):
    print(json.dumps({"ok": ok, "result": result, "error": error}), flush=True)


def _call(obj, names, *args):
    for name in names:
        fn = getattr(obj, name, None)
        if callable(fn):
            return fn(*args)
    raise AttributeError(names[0])


def _iface(obj, kind):
    """Best-effort interface accessor: {'action','editable_text','text'}."""
    if kind == "action":
        names = ("get_action_iface", "query_action", "queryAction")
    elif kind == "editable_text":
        names = ("get_editable_text_iface", "query_editable_text", "queryEditableText")
    else:
        names = ("get_text_iface", "query_text", "queryText")
    try:
        return _call(obj, names)
    except Exception:
        return None


def _actions(obj):
    iface = _iface(obj, "action")
    if iface is None:
        return []
    try:
        n = _call(iface, ("get_n_actions", "getNActions"))()
        names = []
        for i in range(int(n)):
            try:
                names.append(str(_call(iface, ("get_action_name", "getActionName"), i)))
            except Exception:
                names.append(f"action-{i}")
        return names
    except Exception:
        return []


def _has_editable(obj):
    return _iface(obj, "editable_text") is not None


def _element_info(obj, path):
    try:
        name = obj.get_name() or ""
    except Exception:
        name = ""
    try:
        role = obj.get_role_name() or ""
    except Exception:
        try:
            role = str(obj.get_role())
        except Exception:
            role = ""
    return {
        "path": list(path), "name": name, "role": role,
        "actions": _actions(obj), "has_editable_text": _has_editable(obj),
    }


def _children(obj):
    try:
        n = int(obj.get_n_children())
    except Exception:
        return []
    out = []
    for i in range(n):
        try:
            child = obj.get_child_at(i)
        except Exception:
            child = None
        out.append(child)
    return out


class Walker:
    def __init__(self):
        self.nodes = 0

    def walk(self, obj, path, depth, visit):
        """visit(obj, path) -> bool continue/stop whole walk."""
        if self.nodes >= MAX_NODES or depth > MAX_DEPTH:
            return False
        self.nodes += 1
        if visit(obj, path) is False:
            return False
        for idx, child in enumerate(_children(obj)):
            if child is None:
                continue
            if self.walk(child, path + [idx], depth + 1, visit) is False:
                return False
        return True


def _resolve(desktop, path):
    obj = desktop
    for idx in path:
        obj = obj.get_child_at(int(idx))
        if obj is None:
            raise IndexError(f"no element at path {path}")
    return obj


def cmd_list_apps(desktop, _args):
    apps = []
    for idx, app in enumerate(_children(desktop)):
        if app is None:
            continue
        try:
            name = app.get_name() or ""
        except Exception:
            name = ""
        windows = []
        for widx, win in enumerate(_children(app)):
            if win is None:
                continue
            walker = Walker()
            walker.walk(win, [idx, widx], 0, lambda o, p: True)
            try:
                wname = win.get_name() or ""
            except Exception:
                wname = ""
            windows.append({"name": wname, "elements_count": walker.nodes})
        apps.append({"name": name, "windows": windows})
    return apps


def cmd_find(desktop, args):
    want_name = (args.get("name") or "").lower()
    want_role = (args.get("role") or "").lower()
    limit = int(args.get("limit") or 20)
    results = []

    def visit(obj, path):
        if len(results) >= limit:
            return False
        info = _element_info(obj, path)
        if want_name and want_name not in info["name"].lower():
            return True
        if want_role and want_role != info["role"].lower():
            return True
        if info["name"] or info["actions"] or info["has_editable_text"]:
            results.append(info)
        return len(results) < limit

    Walker().walk(desktop, [], 0, visit)
    return results


def cmd_click(desktop, args):
    path = args["path"]
    obj = _resolve(desktop, path)
    iface = _iface(obj, "action")
    if iface is None:
        raise RuntimeError(f"element at {path} exposes no action interface")
    n = int(_call(iface, ("get_n_actions", "getNActions"))())
    names = _actions(obj)
    chosen = None
    for preferred in ("click", "press", "activate", "toggle"):
        if preferred in names:
            chosen = names.index(preferred)
            break
    if chosen is None:
        chosen = 0 if n > 0 else None
    if chosen is None:
        raise RuntimeError(f"element at {path} has no actions to perform")
    _call(iface, ("do_action", "doAction"), chosen)
    return {"clicked": path, "action": names[chosen] if chosen < len(names) else str(chosen)}


def cmd_set_text(desktop, args):
    path, text = args["path"], str(args.get("text", ""))
    obj = _resolve(desktop, path)
    iface = _iface(obj, "editable_text")
    if iface is None:
        raise RuntimeError(f"element at {path} is not editable-text capable")
    _call(iface, ("set_text_contents", "setTextContents"), text)
    return {"set": path, "chars": len(text)}


def cmd_get_text(desktop, args):
    path = args["path"]
    obj = _resolve(desktop, path)
    iface = _iface(obj, "text")
    text = ""
    if iface is not None:
        try:
            text = _call(iface, ("get_text", "getText"), 0, -1) or ""
        except Exception:
            text = ""
    if not text:
        try:
            text = obj.get_name() or ""
        except Exception:
            text = ""
    return {"path": path, "text": str(text)}


COMMANDS = {
    "list_apps": cmd_list_apps, "find": cmd_find, "click": cmd_click,
    "set_text": cmd_set_text, "get_text": cmd_get_text,
}


def main():
    if len(sys.argv) < 2 or sys.argv[1] not in COMMANDS:
        emit(False, error=f"usage: atspi_helper.py <{'|'.join(COMMANDS)}> [json_args]")
        return 1
    try:
        args = json.loads(sys.argv[2]) if len(sys.argv) > 2 else {}
    except Exception as exc:
        emit(False, error=f"bad json args: {exc}")
        return 1
    try:
        desktop = Atspi.get_desktop(0)
        if desktop is None:
            raise RuntimeError("Atspi.get_desktop(0) returned None (no AT-SPI bus?)")
        result = COMMANDS[sys.argv[1]](desktop, args)
        emit(True, result=result)
        return 0
    except Exception as exc:  # noqa: BLE001 - helper always emits JSON shape
        emit(False, error=f"{type(exc).__name__}: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
