"""Approval use cases driven by the store port, independent of HTTP and SQLite."""
from __future__ import annotations

from typing import Any

from . import domain
from .ports import ApprovalStorePort


class ApprovalUseCase:
    def __init__(self, store: ApprovalStorePort):
        self.store = store

    def create(self, form: dict[str, Any]) -> dict[str, Any]:
        result = domain.create(form, existing=self.store.list(domain.KIND))
        return self.store.save(domain.KIND, form, result)

    def decide(self, rid: str, action: str, form: dict[str, Any]) -> dict[str, Any]:
        item = self.store.get(rid)
        if not item or item.get("kind") != domain.KIND:
            raise ValueError("审批请求不存在")
        return self.store.act_request(rid, action, form)

    def save_memo(self, rid: str, form: dict[str, Any]) -> dict[str, Any]:
        item = self.store.get(rid)
        if not item or item.get("kind") != domain.KIND:
            raise ValueError("审批请求不存在")
        return self.store.save_memo_request(rid, form)
