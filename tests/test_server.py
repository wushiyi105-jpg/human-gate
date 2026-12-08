import http.client
import json
import tempfile
import threading
import unittest
import urllib.parse
from http.server import ThreadingHTTPServer
from pathlib import Path

from app import domain, server
from app.store import Store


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
        self.assertEqual(json.loads(body)["version"], "0.4.0")

    def test_missing_page_is_404(self):
        status, body = self.get("/app/requests/000000000000")
        self.assertEqual(status, 404)
        self.assertIn("请求没有完成", body)


if __name__ == "__main__":
    unittest.main()
