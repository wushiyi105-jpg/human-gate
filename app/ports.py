"""Small, explicit ports for the approval and model boundaries.

The web and SQLite layers depend on these protocols rather than concrete
implementations, so use cases can be exercised with fake adapters in tests.
"""
from __future__ import annotations

from typing import Any, Protocol

from .model import ModelResult


class ApprovalStorePort(Protocol):
    def save(self, kind: str, payload: dict[str, Any], result: dict[str, Any]) -> dict[str, Any]: ...

    def get(self, rid: str) -> dict[str, Any] | None: ...

    def list(self, kind: str | None = None, limit: int = 100) -> list[dict[str, Any]]: ...

    def act_request(self, rid: str, action: str, form: dict[str, Any]) -> dict[str, Any]: ...

    def save_memo_request(self, rid: str, form: dict[str, Any]) -> dict[str, Any]: ...

    def adopt_analysis_request(self, rid: str, form: dict[str, Any]) -> dict[str, Any]: ...


class ModelGatewayPort(Protocol):
    def complete(
        self,
        *,
        base_url: str,
        api_key: str,
        model: str,
        messages: list[dict[str, str]],
        max_tokens: int,
        timeout: float,
    ) -> ModelResult: ...
