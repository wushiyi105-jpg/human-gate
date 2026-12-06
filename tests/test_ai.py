import json
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from app import ai, domain, model
from app.store import Store


class SyntheticModel(BaseHTTPRequestHandler):
    calls = 0
    mode = "ok"

    def _json(self, code, payload):
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        body = json.loads(self.rfile.read(length) or b"{}")
        type(self).calls += 1
        if type(self).mode == "redirect":
            self.send_response(302)
            self.send_header("Location", "http://example.invalid/leak")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if type(self).mode == "bad":
            content = "not json"
        else:
            task = json.loads(body["messages"][1]["content"])["task"]
            if task == "judge":
                result = {"verdict": "review", "reason": "仍缺一位会签", "evidence": ["a"], "route": ["security"]}
            elif task == "explain":
                result = {
                    "narrative": "高风险需要双人会签。",
                    "policy": "安全与负责人",
                    "findings": ["f"],
                    "uncertainties": ["仍缺会签"],
                }
            elif task == "generate":
                result = {
                    "title": "审批包",
                    "memo": "审批摘要正文",
                    "checklist": ["c1", "c2", "c3", "c4"],
                    "suggested_note": "同意",
                    "note": "draft",
                }
            else:
                result = {"notes": ["模型候选解释"]}
            content = json.dumps(result, ensure_ascii=False)
        self._json(
            200,
            {
                "choices": [{"message": {"content": content}}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 5},
            },
        )

    def log_message(self, *args):
        return


class AITest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), SyntheticModel)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = f"http://127.0.0.1:{cls.server.server_port}/v1"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.tmp.name) / "app.db")
        self.store.save_settings(
            {
                "mode": "byok",
                "base_url": self.base,
                "model_name": "test-model",
                "timeout_seconds": "5",
                "max_output_tokens": "256",
                "daily_limit": "20",
            },
            api_key="sk-test",
        )
        self.payload = {
            "action": "批量发送续费提醒",
            "requester": "agent-sales",
            "recipients": "120",
            "template": "renewal-reminder-v3",
            "risk": "high",
            "context": "面向 30 天内到期客户，周二 10:00 发送，已配置退订链接和频控。",
            "evidence": "名单抽样 20 条通过；模板由品牌组复核；退订率基线 0.4%。",
        }
        self.request = self.store.save(domain.KIND, self.payload, domain.create(self.payload))
        SyntheticModel.calls = 0
        SyntheticModel.mode = "ok"

    def tearDown(self):
        self.tmp.cleanup()

    def test_preview_never_sends(self):
        pending = ai.preview(self.store, self.request, "judge")
        self.assertEqual(pending["kind"], "pending")
        self.assertEqual(SyntheticModel.calls, 0)
        self.assertNotIn("sk-test", json.dumps(pending["pending"]["request_json"]))
        messages = pending["pending"]["messages"]
        self.assertEqual(messages[0]["role"], "system")
        self.assertIn("read_request", messages[1]["content"])
        self.assertIn("read_policy", messages[1]["content"])

    def test_four_capabilities_confirm_once(self):
        cases = {
            "judge": {},
            "explain": {},
            "generate": {},
            "observe": {"output": "已发送 120 封，退订 0"},
        }
        for capability, payload in cases.items():
            with self.subTest(capability=capability):
                before = SyntheticModel.calls
                pending = ai.preview(self.store, self.request, capability, payload)
                self.assertEqual(SyntheticModel.calls, before)
                run = ai.confirm(self.store, pending["pending"], self.request)
                self.assertEqual(SyntheticModel.calls, before + 1)
                self.assertEqual(run["provider"], "byok")
                self.assertEqual(run["capability"], capability)
                self.assertEqual(self.store.get_pending(pending["pending"]["id"])["status"], "completed")
                if capability == "observe":
                    self.assertTrue(run["output"]["authoritative"])
                    self.assertEqual(run["output"]["next_action"], "await_approval")
                    self.assertEqual(run["output"]["model_notes"], ["模型候选解释"])

    def test_config_change_invalidates_confirmation_without_sending(self):
        pending = ai.preview(self.store, self.request, "judge")
        self.store.save_settings({"mode": "byok", "model_name": "other-model"})
        with self.assertRaises(ValueError):
            ai.confirm(self.store, pending["pending"], self.request)
        self.assertEqual(SyntheticModel.calls, 0)
        self.assertEqual(self.store.get_pending(pending["pending"]["id"])["status"], "stale")

    def test_bad_model_json_marks_pending_failed(self):
        SyntheticModel.mode = "bad"
        pending = ai.preview(self.store, self.request, "judge")
        with self.assertRaises(ai.AIError):
            ai.confirm(self.store, pending["pending"], self.request)
        self.assertEqual(self.store.get_pending(pending["pending"]["id"])["status"], "failed")
        self.assertEqual(self.store.list_runs(self.request["id"]), [])

    def test_redirect_is_refused(self):
        SyntheticModel.mode = "redirect"
        with self.assertRaises(model.ModelError):
            model.complete(
                base_url=self.base + "/redirect",
                api_key="sk-test",
                model="test-model",
                messages=[{"role": "user", "content": "hello"}],
                max_tokens=64,
                timeout=5,
            )


if __name__ == "__main__":
    unittest.main()
