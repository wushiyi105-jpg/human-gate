import http.client
import json
import tempfile
import threading
import unittest
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from app import domain, server
from app.store import Store


def dual_package(request_data: dict, variant: str) -> dict:
    """Return two materially different packages for the same business request."""
    if variant == "A":
        findings = [
            "名单来源与抽样过程未在材料中给出导出时间和筛选条件，需补充可复核记录。",
            "120 位客户的退订名单交集尚未核对，存在向已退订客户再次发送的风险。",
            "模板 renewal-reminder-v3 的变量替换与退订链接需要逐项预览确认。",
        ]
        verification = [
            "导出 30 天内到期客户名单，记录导出时间、筛选条件和抽样 20 条明细。",
            "将收件人与退订名单求交集，确认交集数量为零并保存比对结果。",
            "预览 renewal-reminder-v3 的全部变量和退订链接，保存模板版本截图。",
        ]
        memo = (
            "审批摘要（模型输出 A）：本次拟执行批量续费提醒，触达 120 位客户，模板锁定为 renewal-reminder-v3，"
            "风险级别为 high。本包把名单来源与退订交集列为首要核验项：审批人应要求申请人提供名单导出时间、"
            "筛选条件、抽样 20 条明细和退订名单的交集结果，确认交集为零且抽样样本可回溯到原始客户记录。"
            "随后核对模板变量替换、退订链接和发送窗口，确保预览文案与实际发送一致；最后确认投诉升级路径和"
            "停止条件已写入执行单。任何一项无法追溯时应退回补充材料，而不是直接放行。"
            "本摘要只提供采用建议，不代替人工批准、会签或回执。"
        )
        checklist = ["名单来源可追溯", "退订交集为零", "模板变量已预览", "投诉升级路径已确认"]
        suggested = "已核对名单来源、退订交集、模板预览和投诉升级路径，同意按声明范围进入会签复核。"
    else:
        findings = [
            "发送窗口与频控阈值只在上下文中声明，缺少执行单中的具体数值和停止条件。",
            "投诉升级路径未指定责任人和响应时限，出现批量投诉时缺少处置依据。",
            "高风险会签要求 security 与 owner 双角色，当前审批记录尚未体现两名不同审批人。",
        ]
        verification = [
            "在执行单中补充周二 10:00 窗口、每小时发送上限和连续失败停止阈值。",
            "指定投诉升级责任人和 30 分钟响应时限，并附客服排班表。",
            "核对 security 与 owner 会签人均为不同自然人，保存审批记录导出。",
        ]
        memo = (
            "审批摘要（模型输出 B）：本次拟执行批量续费提醒，触达 120 位客户，模板锁定为 renewal-reminder-v3，"
            "风险级别为 high。本包把频控阈值与投诉升级列为首要核验项：审批人应要求申请人在执行单中写明"
            "周二 10:00 的发送窗口、每小时发送上限、连续失败停止阈值和人工暂停方式，避免批量外发失控。"
            "同时指定投诉升级责任人和 30 分钟响应时限，附客服排班表与异常工单入口；最后核对 security 与 owner "
            "会签人确为两名不同自然人。上述数值或责任人缺失时应退回补充材料，不能以口头说明替代执行单。"
            "本摘要只提供采用建议，不代替人工批准、会签或回执。"
        )
        checklist = ["频控数值已写入", "停止条件已明确", "投诉责任人已指定", "双角色会签人已核对"]
        suggested = "已核对频控数值、停止条件、投诉责任人和双角色会签人，同意按声明范围进入会签复核。"
    return {
        "title": f"{request_data['action']} 模型审批包 {variant}",
        "risk_assessment": {
            "level": request_data["risk"],
            "rationale": (
                f"请求声明为 {request_data['risk']}，涉及 {request_data['recipients']} 位客户的外部触达，"
                "并锁定模板版本，需按程序风险策略保留对应角色会签；模型只解释风险构成，不改变政策。"
            ),
        },
        "findings": findings,
        "verification_items": verification,
        "memo": memo,
        "checklist": checklist,
        "suggested_note": suggested,
        "note": "模型只形成审批分析包，不能批准、会签或签发回执。",
    }


class DualPackageModel(BaseHTTPRequestHandler):
    generate_calls = 0

    def _json(self, payload):
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        body = json.loads(self.rfile.read(length) or b"{}")
        user = json.loads(body["messages"][1]["content"])
        if user.get("task") != "generate":
            raise AssertionError(f"unexpected task: {user.get('task')}")
        DualPackageModel.generate_calls += 1
        variant = "A" if DualPackageModel.generate_calls % 2 else "B"
        content = json.dumps(dual_package(user["request"], variant), ensure_ascii=False)
        self._json(
            {
                "choices": [{"message": {"content": content}}],
                "usage": {"prompt_tokens": 42, "completion_tokens": 28},
            }
        )

    def log_message(self, *args):
        return


class ServerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        server.STORE = Store(Path(self.tmp.name) / "app.db")
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        self.port = self.httpd.server_port

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        server.STORE = None
        self.tmp.cleanup()

    def get(self, path):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        conn.request("GET", path)
        response = conn.getresponse()
        data = response.read().decode("utf-8")
        status = response.status
        conn.close()
        return status, data

    def post(self, path, data):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        body = urllib.parse.urlencode(data)
        conn.request(
            "POST",
            path,
            body=body,
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        response = conn.getresponse()
        text = response.read().decode("utf-8")
        status = response.status
        location = response.getheader("Location")
        conn.close()
        return status, location, text

    def create_request(self):
        status, location, _ = self.post(
            "/requests/create",
            {
                "action": "批量发送续费提醒",
                "requester": "agent-sales",
                "recipients": "120",
                "template": "renewal-reminder-v3",
                "risk": "high",
                "context": "面向 30 天内到期客户，周二 10:00 发送，已配置退订链接和频控。",
                "evidence": "名单抽样 20 条通过；模板由品牌组复核；退订率基线 0.4%。",
            },
        )
        self.assertEqual(status, 303)
        return location.rsplit("/", 1)[-1].split("?", 1)[0]

    def test_landing_and_workbench(self):
        status, body = self.get("/")
        self.assertEqual(status, 200)
        self.assertIn("让高风险动作", body)
        status, body = self.get("/app")
        self.assertEqual(status, 200)
        self.assertIn("决策台", body)

    def test_create_detail_and_two_person_approval(self):
        request_id = self.create_request()
        status, body = self.get(f"/app/requests/{request_id}")
        self.assertEqual(status, 200)
        self.assertIn("批量发送续费提醒", body)
        self.assertIn("待审批", body)
        status, _, _ = self.post(
            f"/app/requests/{request_id}/act",
            {
                "action": "approve",
                "reviewer": "security-li",
                "role": "security",
                "note": "已核对名单抽样、退订与频控配置。",
            },
        )
        self.assertEqual(status, 303)
        status, body = self.get(f"/app/requests/{request_id}")
        self.assertIn("会签中", body)
        status, _, _ = self.post(
            f"/app/requests/{request_id}/act",
            {
                "action": "approve",
                "reviewer": "owner-wang",
                "role": "owner",
                "note": "同意在周二 10:00 窗口执行并监控退订率。",
            },
        )
        self.assertEqual(status, 303)
        status, body = self.get(f"/app/requests/{request_id}")
        self.assertIn("已放行", body)
        self.assertIn("闸门已关闭", body)
        status, body = self.get(f"/app/requests/{request_id}/export")
        data = json.loads(body)
        receipt = data["request"]["result"]
        self.assertEqual(len(receipt["receipt"]), 64)
        self.assertEqual(receipt["receipt_payload"]["boundary"]["tamper_proof"], False)
        self.assertEqual(
            receipt["receipt"],
            domain.digest(receipt["receipt_payload"]),
        )

    def test_create_routes_to_core_package_preview_when_model_configured(self):
        server.STORE.save_settings(
            {
                "mode": "byok",
                "base_url": "https://example.test/v1",
                "model_name": "core-model",
                "timeout_seconds": "5",
                "max_output_tokens": "512",
                "daily_limit": "20",
            },
            api_key="sk-synthetic",
        )
        status, location, _ = self.post(
            "/requests/create",
            {
                "action": "批量发送续费提醒",
                "requester": "agent-sales",
                "recipients": "120",
                "template": "renewal-reminder-v3",
                "risk": "high",
                "context": "面向 30 天内到期客户，周二 10:00 发送，已配置退订链接和频控。",
                "evidence": "名单抽样 20 条通过；模板由品牌组复核；退订率基线 0.4%。",
            },
        )
        self.assertEqual(status, 303)
        self.assertIn("/app/ai/pending/", location)
        pending_id = location.rsplit("/", 1)[-1]
        pending = server.STORE.get_pending(pending_id)
        self.assertIsNotNone(pending)
        self.assertEqual(pending["capability"], "generate")
        self.assertIn("审批分析包", pending["preview"])
        self.assertEqual(len(server.STORE.list_runs()), 0)

    def test_export_contains_receipt_and_no_key(self):
        request_id = self.create_request()
        status, body = self.get(f"/app/requests/{request_id}/export")
        self.assertEqual(status, 200)
        data = json.loads(body)
        self.assertEqual(data["request"]["result"]["status"], "pending")
        self.assertFalse(data["boundary"]["model_sent"])
        self.assertFalse(data["boundary"]["identity_authenticated"])
        self.assertFalse(data["boundary"]["receipt_tamper_proof"])
        self.assertIn("receipt_verification", data["boundary"])
        self.assertNotIn("sk-", body)

    def test_legacy_memo_is_exported_as_unlabelled_not_model(self):
        request_id = self.create_request()
        item = server.STORE.get(request_id)
        result = dict(item["result"])
        result["memo"] = "升级前保存的历史摘要"
        server.STORE.update_result(request_id, result, expected_version=0)
        status, body = self.get(f"/app/requests/{request_id}/export")
        self.assertEqual(status, 200)
        provenance = json.loads(body)["provenance"]
        self.assertTrue(provenance["legacy_unlabelled_memo"])
        self.assertFalse(provenance["formal_model_package"])
        self.assertEqual(provenance["memo_source"], "")

    def test_local_ai_runs_without_network(self):
        server.STORE.save_settings(
            {
                "mode": "local",
                "base_url": "https://api.openai.com/v1",
                "model_name": "local-rules",
                "timeout_seconds": "20",
                "max_output_tokens": "900",
                "daily_limit": "20",
            }
        )
        request_id = self.create_request()
        status, location, _ = self.post(f"/ai/{request_id}/judge", {})
        self.assertEqual(status, 303)
        self.assertIn("/app/ai/runs/", location)
        run_id = location.rsplit("/", 1)[-1]
        status, body = self.get(f"/app/ai/runs/{run_id}")
        self.assertEqual(status, 200)
        self.assertIn("判断", body)
        self.assertIn("本地规则", body)

    def test_two_independent_requests_adopt_distinct_model_packages(self):
        synthetic = ThreadingHTTPServer(("127.0.0.1", 0), DualPackageModel)
        synthetic_thread = threading.Thread(target=synthetic.serve_forever, daemon=True)
        synthetic_thread.start()
        self.addCleanup(synthetic.server_close)
        self.addCleanup(synthetic.shutdown)
        DualPackageModel.generate_calls = 0
        self.addCleanup(setattr, DualPackageModel, "generate_calls", 0)
        server.STORE.save_settings(
            {
                "mode": "byok",
                "base_url": f"http://127.0.0.1:{synthetic.server_port}/v1",
                "model_name": "dual-package-model",
                "timeout_seconds": "5",
                "max_output_tokens": "512",
                "daily_limit": "20",
            },
            api_key="sk-synthetic-dual",
        )
        form = {
            "action": "批量发送续费提醒",
            "requester": "agent-sales",
            "recipients": "120",
            "template": "renewal-reminder-v3",
            "risk": "high",
            "context": "面向 30 天内到期客户，周二 10:00 发送，已配置退订链接和频控。",
            "evidence": "名单抽样 20 条通过；模板由品牌组复核；退订率基线 0.4%。",
        }
        records = []
        for _ in range(2):
            status, location, _ = self.post("/requests/create", form)
            self.assertEqual(status, 303)
            self.assertIn("/app/ai/pending/", location)
            pending_id = location.rsplit("/", 1)[-1].split("?", 1)[0]
            status, location, _ = self.post(f"/ai/pending/{pending_id}/confirm", {})
            self.assertEqual(status, 303)
            run_id = location.rsplit("/", 1)[-1].split("?", 1)[0]
            status, raw = self.get(f"/api/runs/{run_id}")
            self.assertEqual(status, 200)
            run = json.loads(raw)
            request_id = run["request_id"]
            package = run["output"]
            status, _, _ = self.post(
                f"/app/requests/{request_id}/memo",
                {"run_id": run_id, "memo": package["memo"]},
            )
            self.assertEqual(status, 303)
            for reviewer, role, note in (
                ("security-li", "security", "已核对名单来源、退订与频控配置。"),
                ("owner-wang", "owner", "同意按声明窗口执行并监控投诉与退订。"),
            ):
                status, _, _ = self.post(
                    f"/app/requests/{request_id}/act",
                    {"action": "approve", "reviewer": reviewer, "role": role, "note": note},
                )
                self.assertEqual(status, 303)
            status, body = self.get(f"/app/requests/{request_id}/export")
            self.assertEqual(status, 200)
            records.append(
                {
                    "request_id": request_id,
                    "run_id": run_id,
                    "package_digest": package["_meta"]["package_digest"],
                    "export": json.loads(body),
                }
            )

        first, second = records
        self.assertEqual(DualPackageModel.generate_calls, 2)
        self.assertNotEqual(first["request_id"], second["request_id"])
        self.assertNotEqual(first["run_id"], second["run_id"])
        self.assertNotEqual(first["package_digest"], second["package_digest"])
        self.assertEqual(
            first["export"]["request"]["result"]["request_digest"],
            second["export"]["request"]["result"]["request_digest"],
        )
        first_package = first["export"]["provenance"]["analysis_package"]
        second_package = second["export"]["provenance"]["analysis_package"]
        self.assertNotEqual(first_package["findings"], second_package["findings"])
        self.assertNotEqual(first_package["verification_items"], second_package["verification_items"])
        for record in records:
            exported = record["export"]
            result = exported["request"]["result"]
            provenance = exported["provenance"]
            self.assertEqual(result["status"], "approved")
            self.assertEqual(provenance["memo_source"], "model")
            self.assertTrue(provenance["formal_model_package"])
            self.assertEqual(provenance["analysis_digest"], record["package_digest"])
            self.assertEqual(provenance["run_id"], record["run_id"])
            self.assertEqual(result["memo_source_run"], record["run_id"])
            self.assertEqual(result["analysis_digest"], record["package_digest"])
            self.assertEqual(result["analysis"]["request_digest"], result["request_digest"])
            self.assertEqual(result["analysis"]["approval_version"], 0)
            self.assertEqual(result["approval_version"], 3)
            self.assertEqual(result["receipt_payload"]["analysis"]["package_digest"], record["package_digest"])
            self.assertNotIn("sk-", json.dumps(exported))

    def test_settings_and_health(self):
        status, body = self.get("/app/settings/ai")
        self.assertEqual(status, 200)
        self.assertIn("模型设置", body)
        status, _, _ = self.post(
            "/settings/ai",
            {
                "mode": "local",
                "base_url": "https://api.openai.com/v1",
                "model_name": "gpt-4o-mini",
                "timeout_seconds": "20",
                "max_output_tokens": "900",
                "daily_limit": "20",
            },
        )
        self.assertEqual(status, 303)
        status, body = self.get("/health")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["version"], "0.4.1")

    def test_missing_page_is_404(self):
        status, body = self.get("/app/requests/000000000000")
        self.assertEqual(status, 404)
        self.assertIn("请求没有完成", body)


if __name__ == "__main__":
    unittest.main()
