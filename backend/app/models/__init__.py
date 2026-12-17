"""Model manager (Phase 2): verified model downloads into
``~/.local/share/bhai-ai/models/`` (settings.models_dir).

Catalog, resumable downloader, sha256 verifier and the ModelManager
singleton used by the ``/api/models`` endpoints and the voice stack.
"""
from app.models.manager import ModelManager, get_manager
from app.models.registry import CATALOG, ModelFile, ModelSpec, get_spec

__all__ = ["CATALOG", "ModelFile", "ModelManager", "ModelSpec", "get_manager", "get_spec"]
