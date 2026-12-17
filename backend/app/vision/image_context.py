"""Image preparation + vision-model description (Phase 5).

Provider message contract (lead's providers interface): user content is a
list of parts, e.g.
    [{"type": "text", "text": "..."},
     {"type": "image", "data": <base64>, "mime": "image/png"}]
Adapters translate that shape to their wire format.

Capability gate: if the provider reports capabilities.vision == False and it
is not Ollama, describe() raises BEFORE any model call. Ollama providers are
attempted anyway because vision support is model-dependent there (many
current Ollama models, e.g. qwen3.5, are multimodal) and the Ollama adapter
reports vision=False conservatively per-model.
"""
from __future__ import annotations

import base64
import io
import shutil
import subprocess
from pathlib import Path


def prepare(image_path, max_dim: int = 1280) -> tuple[str, str]:
    """Downscale (longest edge) and return (base64_png, "image/png")."""
    p = Path(image_path)
    try:
        from PIL import Image
        with Image.open(p) as im:
            im = im.convert("RGB")
            im.thumbnail((max_dim, max_dim))
            buf = io.BytesIO()
            im.save(buf, format="PNG")
            return base64.b64encode(buf.getvalue()).decode(), "image/png"
    except ImportError:
        ffmpeg = shutil.which("ffmpeg")
        if not ffmpeg:
            raise RuntimeError(
                "cannot resize image: Pillow not installed and ffmpeg missing; "
                "run `uv pip install pillow`")
        scale = f"scale='min({int(max_dim)},iw)':-1"
        proc = subprocess.run(
            [ffmpeg, "-hide_banner", "-loglevel", "error", "-i", str(p),
             "-vf", scale, "-f", "image2pipe", "-vcodec", "png", "-"],
            capture_output=True, timeout=60)
        if proc.returncode != 0 or not proc.stdout:
            raise RuntimeError(
                f"ffmpeg resize failed: {proc.stderr.decode('utf-8', 'replace')[-500:]}")
        return base64.b64encode(proc.stdout).decode(), "image/png"


def _vision_capability_blocked(provider, provider_name: str, model: str) -> str | None:
    """Return an error message if the provider clearly cannot do vision."""
    name = (getattr(provider, "name", "") or provider_name or "").lower()
    caps = getattr(provider, "capabilities", None)
    vision = None
    if caps is not None:
        vision = getattr(caps, "vision", None)
        if isinstance(caps, dict):
            vision = caps.get("vision")
    if vision is False and name != "ollama":
        return (f"model {model or '?'} on provider {name or '?'} does not support images; "
                "install a vision model (e.g. a multimodal Ollama model) or pick another provider")
    return None


async def describe(question: str, image_path, provider_name: str = "", model: str = "",
                   provider=None, provider_factory=None) -> str:
    """Ask a vision-capable provider about an image.

    Exactly one of `provider` / `provider_factory` should be given; a factory
    receives the provider name and returns a provider (repo settings factory
    pattern). Falls back to app.providers.registry.get_provider(provider_name).
    """
    if provider is None:
        if provider_factory is not None:
            provider = provider_factory(provider_name) if callable(provider_factory) else provider_factory
        else:
            from app.providers.registry import get_provider
            provider = get_provider(provider_name or getattr(provider, "name", "ollama"), {})
    if hasattr(provider, "chat") is False:
        raise RuntimeError("describe(): resolved object has no chat() method")
    blocked = _vision_capability_blocked(provider, provider_name, model)
    if blocked:
        raise RuntimeError(blocked)

    b64, mime = prepare(image_path)
    messages = [{
        "role": "user",
        "content": [
            {"type": "text", "text": question},
            {"type": "image", "data": b64, "mime": mime},
        ],
    }]
    chunks: list[str] = []
    async for chunk in provider.chat(messages, model=model or "", stream=False):
        chunks.append(str(chunk))
    answer = "".join(chunks).strip()
    if not answer:
        raise RuntimeError("vision model returned an empty answer")
    return answer
