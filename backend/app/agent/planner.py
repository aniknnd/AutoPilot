"""Agent tool schemas + JSON fallback protocol parsing (Phase 7).

TOOL_SCHEMAS is the canonical tool catalogue (name/description/parameters).
TOOL_LEVELS maps each tool to its PermissionManager level. ask_mcp's level
comes from the server config (default MEDIUM) at execution time.

JSON fallback (providers without native tool calling): the model is asked to
reply with exactly one JSON object — {"tool": name, "args": {...}} or
{"final": "answer"} — parsed by extract_json_action().
"""
from __future__ import annotations

import json
import re


def _schema(name, description, properties, required=None):
    return {
        "name": name,
        "description": description,
        "parameters": {
            "type": "object",
            "properties": properties,
            "required": required or [],
        },
    }


TOOL_SCHEMAS: list[dict] = [
    _schema("list_windows", "List open applications/windows on the desktop.", {}),
    _schema("open_application", "Open a desktop application by desktop id or name.",
            {"desktop_id": {"type": "string"}, "name": {"type": "string"}}),
    _schema("click_element", "Click a UI element found by accessible name (and optional role).",
            {"name": {"type": "string"}, "role": {"type": "string"}}, ["name"]),
    _schema("move_mouse", "Move the desktop cursor to absolute screen coordinates.",
            {"x": {"type": "integer"}, "y": {"type": "integer"}}, ["x", "y"]),
    _schema("click_mouse", "Move the desktop cursor to screen coordinates and click.",
            {"x": {"type": "integer"}, "y": {"type": "integer"},
             "button": {"type": "integer"}}, ["x", "y"]),
    _schema("type_into", "Type text into a UI element found by name (editable text), "
            "falling back to X11 typing.",
            {"name": {"type": "string"}, "text": {"type": "string"}}, ["name", "text"]),
    _schema("read_screen", "Capture the screen and answer a question about it "
            "(vision model, OCR fallback).",
            {"question": {"type": "string"}}),
    _schema("list_files", "List a directory inside the allowed roots (home / repo).",
            {"path": {"type": "string"}}, ["path"]),
    _schema("read_file", "Read a text file inside the allowed roots.",
            {"path": {"type": "string"}}, ["path"]),
    _schema("write_file", "Write text to a file inside the allowed roots (creates parents).",
            {"path": {"type": "string"}, "content": {"type": "string"}}, ["path", "content"]),
    _schema("delete_path", "Delete a file or directory inside the allowed roots.",
            {"path": {"type": "string"}}, ["path"]),
    _schema("open_url", "Open an http/https URL in the default browser.",
            {"url": {"type": "string"}}, ["url"]),
    _schema("run_terminal", "Run a command as an argv list (no shell). Destructive "
            "commands are refused by policy.",
            {"argv": {"type": "array", "items": {"type": "string"}}}, ["argv"]),
    _schema("ask_mcp", "Call a tool on a configured MCP server.",
            {"server": {"type": "string"}, "tool": {"type": "string"},
             "args": {"type": "object"}}, ["server", "tool"]),
]

TOOL_LEVELS: dict[str, str] = {
    "list_windows": "low",
    "open_application": "medium",
    "click_element": "medium",
    "move_mouse": "medium",
    "click_mouse": "medium",
    "type_into": "medium",
    "read_screen": "low",
    "list_files": "low",
    "read_file": "low",
    "write_file": "medium",
    "delete_path": "high",
    "open_url": "medium",
    "run_terminal": "high",
    "ask_mcp": "medium",  # default; per-server config may override
}

TOOL_CATALOG = [
    {"name": s["name"], "description": s["description"], "level": TOOL_LEVELS[s["name"]]}
    for s in TOOL_SCHEMAS
]

GUI_TOOL_NAMES = frozenset({
    "list_windows", "open_application", "move_mouse", "click_mouse",
    "type_into", "read_screen",
})
_GUI_TASK_TERMS = re.compile(
    r"\b(?:mouse|cursor|click|tab|browser|chrome|chromium|firefox|window|"
    r"screen|desktop|scroll|button|drag|focus)\b",
    re.IGNORECASE,
)


def is_gui_task(task: str) -> bool:
    return bool(_GUI_TASK_TERMS.search(task))


def schemas_for_task(task: str) -> list[dict]:
    if not is_gui_task(task):
        return TOOL_SCHEMAS
    return [schema for schema in TOOL_SCHEMAS if schema["name"] in GUI_TOOL_NAMES]


def build_plan_prompt(task: str, history_text: str = "",
                      schemas: list[dict] | None = None) -> str:
    schemas = schemas if schemas is not None else TOOL_SCHEMAS
    tool_lines = "\n".join(
        f"- {s['name']}({', '.join(s['parameters'].get('required', []))}): {s['description']}"
        for s in schemas)
    return (
        "You are BhaiAI's desktop agent. Complete the task using tools when useful.\n\n"
        f"Available tools:\n{tool_lines}\n\n"
        "Rules:\n"
        "- Reply with EXACTLY ONE JSON object per turn and nothing else:\n"
        '  {"tool": "<tool name>", "args": {<arguments>}}\n'
        '  {"final": "<answer to the user>"}\n'
        "- Use tools for anything about files, windows, the screen, or the system; "
        "don't guess.\n"
        "- For desktop GUI tasks, operate the visible UI with the available desktop "
        "tools. Do not substitute terminal commands, shell, or direct URL launching "
        "for clicks. Inspect the screen, use mouse tools, then verify the visible result.\n"
        "- For visual interaction, inspect with read_screen first and use the "
        "original screenshot's pixel dimensions for cursor coordinates.\n"
        f"- Task: {task}\n"
        + (f"\nTranscript so far:\n{history_text}\n" if history_text else "")
    ).strip()


def _objects_in(text: str):
    decoder = json.JSONDecoder()
    for match in re.finditer(r"\{", text):
        try:
            obj, _end = decoder.raw_decode(text[match.start():])
        except (json.JSONDecodeError, ValueError):
            continue
        if isinstance(obj, dict):
            yield obj


def extract_json_action(text: str) -> dict | None:
    """Return the first {tool:...} / {final:...} object in text, else None."""
    if not text:
        return None
    for obj in _objects_in(text):
        if "tool" in obj or "final" in obj:
            return obj
    return None


def normalize_tool_result(text: str) -> dict:
    """Map extracted JSON to {"tool": name, "args": {...}} or {"final": str}."""
    obj = extract_json_action(text)
    if obj is None:
        return {"final": str(text).strip()}
    if "final" in obj and "tool" not in obj:
        return {"final": str(obj.get("final") or "")}
    args = obj.get("args") or obj.get("arguments") or {}
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except json.JSONDecodeError:
            args = {"value": args}
    if not isinstance(args, dict):
        args = {"value": args}
    return {"tool": str(obj.get("tool", "")), "args": args}
