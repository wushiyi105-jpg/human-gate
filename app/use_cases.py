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
        run_id = str(form.get("run_id", "")).strip()
        manual = str(form.get("manual", "")).strip() == "1"
        if run_id and manual:
            raise ValueError("一次只能选择模型采用或手工摘要其中一条路径")
        if run_id:
            return self.store.adopt_analysis_request(rid, form)
        if manual:
            return self.store.save_memo_request(rid, form)
        raise ValueError("请选择模型审批包采用，或显式选择手工摘要路径")
