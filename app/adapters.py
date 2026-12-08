"""Concrete adapters for the ports declared in :mod:`app.ports`."""
from __future__ import annotations

from typing import Any

from . import model as model_module
from .model import ModelResult
from .store import Store


class SqliteApprovalStore:
    """Approval store adapter backed by the local SQLite :class:`Store`."""

    def __init__(self, store: Store):
        self._store = store

    def save(self, kind: str, payload: dict[str, Any], result: dict[str, Any]) -> dict[str, Any]:
        return self._store.save(kind, payload, result)

    def get(self, rid: str) -> dict[str, Any] | None:
        return self._store.get(rid)

    def list(self, kind: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
        return self._store.list(kind, limit)

    def act_request(self, rid: str, action: str, form: dict[str, Any]) -> dict[str, Any]:
        return self._store.act_request(rid, action, form)

    def save_memo_request(self, rid: str, form: dict[str, Any]) -> dict[str, Any]:
        return self._store.save_memo_request(rid, form)

    def adopt_analysis_request(self, rid: str, form: dict[str, Any]) -> dict[str, Any]:
        return self._store.adopt_analysis_request(rid, form)


class HttpModelGateway:
    """OpenAI-compatible HTTP model adapter; it is only called after confirmation."""

    def complete(
        self,
        *,
        base_url: str,
        api_key: str,
        model: str,
        messages: list[dict[str, str]],
        max_tokens: int,
        timeout: float,
    ) -> ModelResult:
        return model_module.complete(
            base_url=base_url,
            api_key=api_key,
            model=model,
            messages=messages,
            max_tokens=max_tokens,
            timeout=timeout,
        )
