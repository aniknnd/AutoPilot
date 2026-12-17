"""Agent orchestrator (Phase 7): plan -> tool loop with permission gating.

Strategy per step (max 12):
  1. If the provider exposes chat_with_tools (getattr, import of ToolCall
     attempted defensively — the lead's providers workstream extends
     base.py with it), use native tool calling.
  2. Otherwise JSON fallback: provider.chat() with a prompt asking for
     {"tool":..., "args":{...}} or {"final":...}, parsed via
     planner.extract_json_action / normalize_tool_result.
Tool results are fed back as messages; PermissionDenied is fed back as an
error result so the model can adapt. Events go through on_event(type, payload):
agent.plan, agent.action, agent.approval_required, agent.action_completed,
agent.error.
"""
from __future__ import annotations

import asyncio
import inspect
import json

try:  # Defensive: lead may add ToolCall to providers.base in parallel.
    from app.providers.base import ToolCall  # noqa: F401
except Exception:  # pragma: no cover
    ToolCall = None  # type: ignore

from app.agent.executor import ToolExecutor, normalize_call
from app.agent.planner import build_plan_prompt, normalize_tool_result, schemas_for_task
from app.security.approvals import PermissionDenied
from app.security.approvals import get_permission_manager

MAX_STEPS = 12
SYSTEM_PROMPT = (
    "You are BhaiAI's desktop agent. Use tools to inspect and act; "
    "verify effects before claiming success. For visual interaction, inspect "
    "with read_screen first and give move_mouse/click_mouse coordinates in the "
    "original screenshot's pixel dimensions. For a GUI task, operate the visible "
    "interface with the provided desktop tools; never replace a requested click "
    "with a terminal command or claim success based on a command's output. "
    "After acting, inspect the screen again to verify the visible result."
)


async def _emit(on_event, type_: str, payload: dict) -> None:
    if on_event is None:
        return
    try:
        result = on_event(type_, payload)
        if inspect.isawaitable(result):
            await result
    except Exception:
        pass


def _normalize_native_result(result) -> tuple[str, list]:
    """Best-effort unpack of chat_with_tools return shapes."""
    text, calls = "", []
    if result is None:
        return "", []
    if isinstance(result, tuple) and len(result) == 2:
        text, calls = result[0] or "", result[1] or []
    elif isinstance(result, dict):
        text = result.get("text") or result.get("content") or ""
        calls = result.get("tool_calls") or result.get("toolCalls") or []
        if not calls and result.get("tool_call"):
            calls = [result["tool_call"]]
    else:
        text = getattr(result, "text", None) or getattr(result, "content", None) or ""
        calls = getattr(result, "tool_calls", None) or getattr(result, "toolCalls", None) or []
        if not calls and getattr(result, "tool_call", None):
            calls = [result.tool_call]
    if isinstance(calls, dict):
        calls = [calls]
    return str(text or ""), list(calls or [])


class AgentOrchestrator:
    def __init__(self, permission_manager=None, executor: ToolExecutor | None = None,
                 max_steps: int = MAX_STEPS) -> None:
        self.permission_manager = permission_manager or get_permission_manager()
        self.executor = executor or ToolExecutor(self.permission_manager)
        self.max_steps = int(max_steps)

    async def run(self, task: str, provider, model: str = "", on_event=None,
                  history: list[dict] | None = None, ctx: dict | None = None) -> str:
        ctx = dict(ctx or {})
        ctx.setdefault("provider", provider)
        ctx.setdefault("model", model)
        await _emit(on_event, "agent.plan", {"task": task, "model": model,
                                             "provider": getattr(provider, "name", "")})
        use_native = callable(getattr(provider, "chat_with_tools", None))
        schemas = schemas_for_task(task)
        messages: list[dict] = [{"role": "system", "content": SYSTEM_PROMPT}]
        messages.extend(history or [])
        messages.append({"role": "user", "content": task})
        transcript = build_plan_prompt(task, schemas=schemas)
        executor_ctx = {
            **ctx, "on_event": on_event,
            "allowed_tools": {schema["name"] for schema in schemas},
        }

        final = ""
        for _step in range(self.max_steps):
            calls: list = []
            text = ""
            if use_native:
                try:
                    result = await provider.chat_with_tools(messages, schemas, model)
                    if inspect.isawaitable(result):
                        result = await result
                    text, calls = _normalize_native_result(result)
                except TypeError:
                    # Alternative signatures: (messages, tools) keyword forms.
                    try:
                        result = await provider.chat_with_tools(
                            messages=messages, tools=schemas, model=model)
                        if inspect.isawaitable(result):
                            result = await result
                        text, calls = _normalize_native_result(result)
                    except Exception as exc:  # noqa: BLE001
                        await _emit(on_event, "agent.error",
                                    {"detail": f"chat_with_tools failed, falling back: {exc}"})
                        use_native = False
                except Exception as exc:  # noqa: BLE001
                    await _emit(on_event, "agent.error",
                                {"detail": f"chat_with_tools failed, falling back: {exc}"})
                    use_native = False

            if not use_native:
                action = await self._json_turn(provider, model, messages, transcript)
                if action is None:
                    final = ""
                    break
                if "final" in action and "tool" not in action:
                    final = str(action.get("final") or "")
                    break
                calls = [{"name": action.get("tool"), "args": action.get("args") or {}}]
                text = ""

            if not calls:
                final = (text or "").strip()
                break

            # Execute each call; feed results back both ways providers expect.
            results_text: list[str] = []
            messages.append({"role": "assistant",
                             "content": text or None,
                             "tool_calls": [
                                 {"name": normalize_call(c)[0], "args": normalize_call(c)[1]}
                                 for c in calls]})
            for call in calls:
                tool_name, tool_args = normalize_call(call)
                try:
                    result_text = await self.executor.execute(
                        call, self.permission_manager, executor_ctx)
                except PermissionDenied as exc:
                    await _emit(on_event, "agent.error",
                                {"tool": tool_name, "detail": str(exc)})
                    result_text = f"Permission denied: {exc} (do not retry this tool; finish or pick another approach)"
                except Exception as exc:  # noqa: BLE001 - feed error to model
                    await _emit(on_event, "agent.error",
                                {"tool": tool_name, "detail": str(exc)})
                    result_text = f"Error running {tool_name}: {exc}"
                results_text.append(f"Tool {tool_name} result: {result_text}")
                transcript += f"\n\n{results_text[-1]}"
                messages.append({"role": "tool", "name": tool_name, "content": result_text})
            messages.append({"role": "user", "content": "\n".join(results_text)
                             + "\n\nContinue: reply with exactly one JSON object "
                               '{"tool": ..., "args": {...}} or {"final": "..."} '
                               "if the task is complete."})
        else:
            final = final or "Stopped: reached step limit without a final answer."
        if not final:
            final = "Task finished (no final answer text from model)."
        await _emit(on_event, "agent.action_completed",
                    {"tool": None, "result_preview": final[:1000], "done": True})
        return final

    async def _json_turn(self, provider, model: str, messages: list[dict],
                         transcript: str) -> dict | None:
        prompt_messages = [
            {"role": "system", "content": transcript},
        ] + messages[1:]
        chunks: list[str] = []
        try:
            agen = provider.chat(prompt_messages, model=model or "", stream=False)
            async for chunk in agen:
                chunks.append(str(chunk))
        except TypeError:
            agen = provider.chat(prompt_messages, model=model or "")
            async for chunk in agen:
                chunks.append(str(chunk))
        return normalize_tool_result("".join(chunks))
