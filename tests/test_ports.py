import json
import tempfile
import unittest
from pathlib import Path
from typing import Any

from app import ai, domain
from app.adapters import HttpModelGateway, SqliteApprovalStore
from app.model import ModelResult
from app.store import Store
from app.use_cases import ApprovalUseCase


def _payload():
    return {
        "action": "批量发送续费提醒",
        "requester": "agent-sales",
        "recipients": "120",
        "template": "renewal-reminder-v3",
        "risk": "high",
        "context": "面向 30 天内到期客户，周二 10:00 发送，已配置退订链接和频控。",
        "evidence": "名单抽样 20 条通过；模板由品牌组复核；退订率基线 0.4%。",
    }


class FakeApprovalStore:
    def __init__(self):
        self.records: dict[str, dict[str, Any]] = {}
        self.operations: list[tuple[str, str]] = []

    def save(self, kind: str, payload: dict[str, Any], result: dict[str, Any]) -> dict[str, Any]:
        rid = f"{len(self.records) + 1:012x}"
        record = {
            "id": rid,
            "kind": kind,
            "payload": payload,
            "result": result,
            "approval_version": int(result.get("approval_version", 0)),
        }
        self.records[rid] = record
        return record

    def get(self, rid: str) -> dict[str, Any] | None:
        return self.records.get(rid)

    def list(self, kind: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
        return list(self.records.values())[:limit]

    def act_request(self, rid: str, action: str, form: dict[str, Any]) -> dict[str, Any]:
        self.operations.append(("act", rid))
        record = self.records[rid]
        result = domain.act(record, action, form)
        record["result"] = result
        record["approval_version"] = result["approval_version"]
        return record

    def save_memo_request(self, rid: str, form: dict[str, Any]) -> dict[str, Any]:
        self.operations.append(("memo", rid))
        record = self.records[rid]
        result = domain.save_memo(record, form)
        record["result"] = result
        record["approval_version"] = result["approval_version"]
        return record

    def adopt_analysis_request(self, rid: str, form: dict[str, Any]) -> dict[str, Any]:
        self.operations.append(("adopt", rid))
        raise AssertionError("fake adapter does not store model runs")


class FakeModelGateway:
    def __init__(self):
        self.calls = 0

    def complete(self, **kwargs) -> ModelResult:
        self.calls += 1
        return ModelResult(
            content=json.dumps({"verdict": "ready", "reason": "齐全", "evidence": ["ok"], "route": ["security"]}),
            input_tokens=3,
            output_tokens=2,
            latency_ms=1,
        )


class PortsTest(unittest.TestCase):
    def test_approval_use_case_is_driven_by_a_fake_store_port(self):
        fake = FakeApprovalStore()
        use_case = ApprovalUseCase(fake)
        item = use_case.create(_payload())
        self.assertEqual(item["result"]["status"], "pending")
        reviewed = use_case.decide(
            item["id"],
            "approve",
            {"reviewer": "security-li", "role": "security", "note": "已核对名单抽样、退订与频控配置。"},
        )
        self.assertEqual(reviewed["result"]["status"], "review")
        use_case.save_memo(item["id"], {"memo": "摘要草稿", "manual": "1"})
        self.assertEqual(fake.get(item["id"])["result"]["memo"], "摘要草稿")
        closed = use_case.decide(
            item["id"],
            "approve",
            {"reviewer": "owner-wang", "role": "owner", "note": "同意在声明窗口执行并监控退订率。"},
        )
        self.assertEqual(closed["result"]["status"], "approved")
        self.assertEqual(fake.operations, [("act", item["id"]), ("memo", item["id"]), ("act", item["id"])])

    def test_sqlite_adapter_and_model_gateway_ports_cover_confirm(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp) / "app.db")
            store.save_settings(
                {
                    "mode": "byok",
                    "base_url": "https://example.test/v1",
                    "model_name": "port-model",
                    "timeout_seconds": "5",
                    "max_output_tokens": "256",
                    "daily_limit": "20",
                },
                api_key="sk-port",
            )
            payload = _payload()
            request = store.save(domain.KIND, payload, domain.create(payload))
            adapter = SqliteApprovalStore(store)
            use_case = ApprovalUseCase(adapter)
            self.assertEqual(use_case.create(_payload())["kind"], domain.KIND)
            pending = ai.preview(store, request, "judge")
            gateway = FakeModelGateway()
            result = ai.confirm(store, pending["pending"], request, gateway=gateway)
            self.assertEqual(gateway.calls, 1)
            self.assertEqual(result["kind"], "run")
            self.assertEqual(result["run"]["output"]["verdict"], "ready")
            self.assertIsInstance(HttpModelGateway(), HttpModelGateway)


if __name__ == "__main__":
    unittest.main()
