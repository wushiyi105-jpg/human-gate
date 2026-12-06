import json
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import ClassVar

from app import ai, domain, model
from app.store import Store


class SyntheticModel(BaseHTTPRequestHandler):
    calls = 0
    mode = "ok"
    observe_actions: ClassVar[list[str]] = []
    delay = 0.0
    authorizations: ClassVar[list[str]] = []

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
        type(self).authorizations.append(self.headers.get("Authorization", ""))
        if type(self).delay:
            time.sleep(type(self).delay)
        if type(self).mode == "redirect":
            self.send_response(302)
            self.send_header("Location", "http://example.invalid/leak")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if type(self).mode == "bad":
            content = "not json"
        else:
            user = json.loads(body["messages"][1]["content"])
            task = user["task"]
            if task == "observe":
                step = int(user.get("step", 0))
                actions = type(self).observe_actions
                if step < len(actions) and actions[step] != "finish":
                    result = {"action": actions[step], "reason": f"step {step} 选择 {actions[step]}"}
                else:
                    result = {"action": "finish", "notes": [f"模型候选解释 {step}"]}
            elif task == "judge":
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
        self.settings = {
            "mode": "byok",
            "base_url": self.base,
            "model_name": "test-model",
            "timeout_seconds": "5",
            "max_output_tokens": "256",
            "daily_limit": "20",
        }
        self.store.save_settings(self.settings, api_key="sk-test")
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
        SyntheticModel.observe_actions = []
        SyntheticModel.delay = 0.0
        SyntheticModel.authorizations = []

    def tearDown(self):
        self.tmp.cleanup()

    def confirm_once(self, pending):
        return ai.confirm(self.store, pending["pending"], self.request)

    def test_preview_never_sends(self):
        pending = ai.preview(self.store, self.request, "judge")
        self.assertEqual(pending["kind"], "pending")
        self.assertEqual(SyntheticModel.calls, 0)
        self.assertNotIn("sk-test", json.dumps(pending["pending"]["request_json"]))
        messages = pending["pending"]["messages"]
        self.assertEqual(messages[0]["role"], "system")
        self.assertIn("read_request", messages[1]["content"])
        self.assertIn("read_policy", messages[1]["content"])

    def test_three_capabilities_confirm_once(self):
        cases = {"judge": {}, "explain": {}, "generate": {}}
        for capability, payload in cases.items():
            with self.subTest(capability=capability):
                before = SyntheticModel.calls
                pending = ai.preview(self.store, self.request, capability, payload)
                self.assertEqual(SyntheticModel.calls, before)
                outcome = self.confirm_once(pending)
                self.assertEqual(outcome["kind"], "run")
                self.assertEqual(SyntheticModel.calls, before + 1)
                self.assertEqual(outcome["run"]["provider"], "byok")
                self.assertEqual(pending["pending"]["step"], 0)

    def test_observe_each_tool_needs_its_own_confirmation(self):
        SyntheticModel.observe_actions = ["read_approvals", "finish"]
        pending = ai.preview(self.store, self.request, "observe", {"output": "已发送 120 封，退订 0"})
        self.assertEqual(SyntheticModel.calls, 0)
        first = self.confirm_once(pending)
        self.assertEqual(first["kind"], "pending")
        self.assertEqual(first["pending"]["step"], 1)
        self.assertEqual([item["tool"] for item in first["pending"]["tool_history"]], ["read_approvals"])
        self.assertEqual(SyntheticModel.calls, 1)
        final = ai.confirm(self.store, first["pending"], self.request)
        self.assertEqual(final["kind"], "run")
        self.assertEqual(SyntheticModel.calls, 2)
        self.assertEqual([item["tool"] for item in final["run"]["output"]["steps"]], ["read_approvals"])
        self.assertEqual(final["run"]["output"]["model_notes"], ["模型候选解释 1"])
        self.assertTrue(final["run"]["output"]["authoritative"])

    def test_two_observations_drive_different_tool_paths(self):
        SyntheticModel.observe_actions = ["read_policy", "finish"]
        p1 = ai.preview(self.store, self.request, "observe")
        first = self.confirm_once(p1)
        end1 = ai.confirm(self.store, first["pending"], self.request)
        SyntheticModel.observe_actions = ["read_approvals", "finish"]
        p2 = ai.preview(self.store, self.request, "observe")
        second = self.confirm_once(p2)
        end2 = ai.confirm(self.store, second["pending"], self.request)
        self.assertEqual(end1["run"]["output"]["steps"][0]["tool"], "read_policy")
        self.assertEqual(end2["run"]["output"]["steps"][0]["tool"], "read_approvals")
        self.assertNotEqual(
            end1["run"]["output"]["steps"][0]["result"],
            end2["run"]["output"]["steps"][0]["result"],
        )

    def test_config_aba_invalidates_without_sending(self):
        pending = ai.preview(self.store, self.request, "judge")
        self.store.save_settings({**self.settings, "model_name": "other-model"}, api_key="sk-test")
        self.store.save_settings(self.settings, api_key="sk-test")
        with self.assertRaises(ValueError):
            self.confirm_once(pending)
        self.assertEqual(SyntheticModel.calls, 0)
        self.assertEqual(self.store.get_pending(pending["pending"]["id"])["status"], "stale")

    def test_key_or_endpoint_change_invalidates_without_sending(self):
        pending = ai.preview(self.store, self.request, "judge")
        self.store.save_settings(self.settings, api_key="sk-other")
        with self.assertRaises(ValueError):
            self.confirm_once(pending)
        self.assertEqual(SyntheticModel.calls, 0)
        self.assertEqual(self.store.get_pending(pending["pending"]["id"])["status"], "stale")

    def test_approval_change_invalidates_without_sending(self):
        pending = ai.preview(self.store, self.request, "observe")
        self.store.act_request(
            self.request["id"],
            "approve",
            {"reviewer": "security-li", "role": "security", "note": "已核对名单抽样、退订与频控配置。"},
        )
        with self.assertRaises(ValueError):
            self.confirm_once(pending)
        self.assertEqual(SyntheticModel.calls, 0)
        self.assertEqual(self.store.get_pending(pending["pending"]["id"])["status"], "stale")

    def test_cancelled_confirmation_never_sends(self):
        pending = ai.preview(self.store, self.request, "judge")
        self.assertTrue(self.store.cancel_pending(pending["pending"]["id"], self.request["id"]))
        with self.assertRaises(ValueError):
            self.confirm_once(pending)
        self.assertEqual(SyntheticModel.calls, 0)

    def test_concurrent_confirmation_sends_once(self):
        pending = ai.preview(self.store, self.request, "judge")
        barrier = threading.Barrier(2)
        outcomes = []

        def run():
            barrier.wait()
            try:
                outcomes.append(ai.confirm(self.store, pending["pending"], self.request))
            except ValueError as exc:
                outcomes.append(exc)

        threads = [threading.Thread(target=run) for _ in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(SyntheticModel.calls, 1)
        self.assertEqual(sum(isinstance(item, dict) for item in outcomes), 1)
        self.assertEqual(self.store.get_pending(pending["pending"]["id"])["status"], "completed")

    def test_config_change_during_call_does_not_write_stale_run(self):
        SyntheticModel.delay = 0.2
        pending = ai.preview(self.store, self.request, "judge")
        outcomes = []

        def run():
            try:
                outcomes.append(ai.confirm(self.store, pending["pending"], self.request))
            except ValueError as exc:
                outcomes.append(exc)

        thread = threading.Thread(target=run)
        thread.start()
        time.sleep(0.05)
        self.store.save_settings(self.settings, api_key="sk-other")
        thread.join()
        self.assertEqual(SyntheticModel.calls, 1)
        self.assertEqual(self.store.list_runs(self.request["id"]), [])
        self.assertEqual(self.store.get_pending(pending["pending"]["id"])["status"], "superseded")

    def test_bad_model_json_marks_pending_failed(self):
        SyntheticModel.mode = "bad"
        pending = ai.preview(self.store, self.request, "judge")
        with self.assertRaises(ai.AIError):
            self.confirm_once(pending)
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
