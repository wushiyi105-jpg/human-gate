import json
import sqlite3
import subprocess
import sys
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
    observe_policy = "fixed"
    generate_suffix = ""
    delay = 0.0
    authorizations: ClassVar[list[str]] = []
    last_body: ClassVar[dict[str, object] | None] = None
    last_path = ""
    last_auth = ""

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
        type(self).last_body = body
        type(self).last_path = self.path
        type(self).last_auth = self.headers.get("Authorization", "")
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
                if type(self).observe_policy == "branch":
                    history = user.get("tool_history") or []
                    if not history:
                        action = "read_approvals"
                    elif history[-1]["tool"] == "read_approvals":
                        action = "read_policy" if not history[-1]["result"] else "finish"
                    else:
                        action = "finish"
                    if action == "finish":
                        result = {"action": "finish", "notes": [f"模型按观察结束 {step}"]}
                    else:
                        result = {"action": action, "reason": f"根据第 {step} 步观察选择 {action}"}
                elif type(self).observe_policy == "bad":
                    result = {"action": "delete_all", "reason": "未登记工具"}
                else:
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
                request_data = user["request"]
                memo = (
                    f"审批摘要：本次拟执行「{request_data['action']}」，申请人为 {request_data['requester']}，"
                    f"触达 {request_data['recipients']} 位客户，模板锁定为 {request_data['template']}，"
                    f"风险级别为 {request_data['risk']}。业务上下文显示：{request_data['context']}。"
                    f"依据材料为：{request_data.get('evidence') or '未提供'}。"
                    "审批人应先复核名单来源与抽样方法，确认收件人分层与退订名单一致；"
                    "再核对模板版本、发送窗口、频控阈值与退订入口是否已生效；"
                    "最后确认高风险依据、投诉升级路径和回滚方案已经写入执行单。"
                    "若任何一项无法追溯，应退回补充材料而不是直接放行。"
                    "本摘要只提供采用建议，不代替人工批准，也不构成会签或回执。"
                    f"{type(self).generate_suffix}"
                )
                result = {
                    "title": f"{request_data['action']} 模型审批包",
                    "risk_assessment": {
                        "level": request_data["risk"],
                        "rationale": (
                            f"请求声明为 {request_data['risk']}，涉及 {request_data['recipients']} 位客户的外部触达，"
                            "并锁定模板版本，需按程序风险策略保留对应角色会签；模型只解释风险构成，不改变政策。"
                        ),
                    },
                    "findings": [
                        f"触达规模为 {request_data['recipients']} 位，名单来源与抽样记录需要可复核。",
                        f"模板 {request_data['template']} 与实际发送文案必须一致，退订入口需要可用。",
                        "发送窗口、频控和投诉升级路径需要与执行单一致。",
                    ],
                    "verification_items": [
                        "核对收件人分层导出时间、抽样数量和退订名单。",
                        "核对模板版本、变量替换和退订链接的预览结果。",
                        "复核发送窗口、频控阈值和异常停止条件。",
                    ],
                    "memo": memo,
                    "checklist": ["名单抽样可追溯", "模板版本一致", "退订入口可用", "发送窗口与频控已声明"],
                    "suggested_note": "已核对名单、模板、退订与发送窗口，同意按声明范围进入会签复核。",
                    "note": "模型只形成审批分析包，不能批准、会签或签发回执。",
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


class PausingStore(Store):
    """Test adapter that can pause at the configuration snapshot boundary."""

    pause_after_config = False
    config_entered = threading.Event()
    config_release = threading.Event()
    pause_step_pending = False
    step_entered = threading.Event()
    step_release = threading.Event()

    def config_context(self):
        context = super().config_context()
        if self.pause_after_config:
            self.config_entered.set()
            self.config_release.wait(5)
        return context

    def finish_pending_and_create_next(self, claimed, output, **kwargs):
        if self.pause_step_pending and int(kwargs.get("next_pending", {}).get("step") or 0) == 1:
            self.step_entered.set()
            self.step_release.wait(5)
        return super().finish_pending_and_create_next(claimed, output, **kwargs)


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
        self.store = PausingStore(Path(self.tmp.name) / "app.db")
        PausingStore.pause_after_config = False
        PausingStore.pause_step_pending = False
        PausingStore.config_entered.clear()
        PausingStore.config_release.clear()
        PausingStore.step_entered.clear()
        PausingStore.step_release.clear()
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
        SyntheticModel.observe_policy = "fixed"
        SyntheticModel.generate_suffix = ""
        SyntheticModel.delay = 0.0
        SyntheticModel.authorizations = []
        SyntheticModel.last_body = None
        SyntheticModel.last_path = ""
        SyntheticModel.last_auth = ""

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

    def test_confirmed_request_matches_displayed_pending(self):
        pending = ai.preview(self.store, self.request, "judge")
        displayed = pending["pending"]["request_json"]
        outcome = self.confirm_once(pending)
        self.assertEqual(outcome["kind"], "run")
        body = SyntheticModel.last_body
        self.assertIsInstance(body, dict)
        self.assertTrue(SyntheticModel.last_path.endswith("/chat/completions"))
        self.assertEqual(body["model"], displayed["model"])
        self.assertEqual(body["messages"], displayed["messages"])
        self.assertEqual(body["max_tokens"], displayed["max_tokens"])
        self.assertEqual(SyntheticModel.last_auth, "Bearer sk-test")

    def test_preview_config_race_is_self_consistent_then_stale_without_send(self):
        PausingStore.pause_after_config = True
        result = []

        def preview():
            result.append(ai.preview(self.store, self.request, "judge"))

        thread = threading.Thread(target=preview)
        thread.start()
        self.assertTrue(PausingStore.config_entered.wait(2))
        self.store.save_settings({**self.settings, "model_name": "other-model"}, api_key="sk-other")
        PausingStore.config_release.set()
        thread.join()
        self.assertTrue(result)
        pending = result[0]["pending"]
        self.assertEqual(pending["request_json"]["model"], "test-model")
        self.assertEqual(pending["config_snapshot"]["model_name"], "test-model")
        self.assertEqual(pending["config_digest"], domain.digest(pending["config_snapshot"]))
        with self.assertRaises(ValueError):
            ai.confirm(self.store, pending, self.request)
        self.assertEqual(SyntheticModel.calls, 0)
        self.assertEqual(self.store.get_pending(pending["id"])["status"], "stale")

    def test_next_step_config_race_rejects_before_atomic_commit(self):
        SyntheticModel.observe_actions = ["read_approvals", "finish"]
        pending = ai.preview(self.store, self.request, "observe")
        PausingStore.pause_step_pending = True
        result = []

        def confirm():
            try:
                result.append(self.confirm_once(pending))
            except ValueError as exc:
                result.append(exc)

        thread = threading.Thread(target=confirm)
        thread.start()
        self.assertTrue(PausingStore.step_entered.wait(2))
        self.store.save_settings({**self.settings, "model_name": "other-model"}, api_key="sk-other")
        PausingStore.step_release.set()
        thread.join()
        self.assertEqual(SyntheticModel.calls, 1)
        self.assertTrue(result and isinstance(result[0], ValueError))
        self.assertEqual(self.store.get_pending(pending["pending"]["id"])["status"], "superseded")
        self.assertEqual(self.store.list_runs(self.request["id"]), [])
        self.assertEqual(self.store.list_pending(self.request["id"]), [])

    def test_next_pending_rejects_config_change_without_sending(self):
        SyntheticModel.observe_actions = ["read_approvals", "finish"]
        first = self.confirm_once(ai.preview(self.store, self.request, "observe"))
        self.assertEqual(first["kind"], "pending")
        self.store.save_settings({**self.settings, "model_name": "other-model"}, api_key="sk-other")
        with self.assertRaises(ValueError):
            ai.confirm(self.store, first["pending"], self.request)
        self.assertEqual(SyntheticModel.calls, 1)
        self.assertEqual(self.store.get_pending(first["pending"]["id"])["status"], "stale")

    def test_next_pending_rejects_approval_change_without_sending(self):
        SyntheticModel.observe_actions = ["read_approvals", "finish"]
        first = self.confirm_once(ai.preview(self.store, self.request, "observe"))
        self.assertEqual(first["kind"], "pending")
        self.store.act_request(
            self.request["id"],
            "approve",
            {"reviewer": "security-li", "role": "security", "note": "已核对名单抽样、退订与频控配置。"},
        )
        with self.assertRaises(ValueError):
            ai.confirm(self.store, first["pending"], self.request)
        self.assertEqual(SyntheticModel.calls, 1)
        self.assertEqual(self.store.get_pending(first["pending"]["id"])["status"], "stale")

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

    def test_step_save_and_next_pending_are_atomic(self):
        SyntheticModel.observe_actions = ["read_approvals", "finish"]
        pending = ai.preview(self.store, self.request, "observe")
        conn = sqlite3.connect(self.store.path)
        try:
            with conn:
                conn.execute(
                    "CREATE TRIGGER injected_next_failure BEFORE INSERT ON ai_pending "
                    "WHEN NEW.step = 1 BEGIN SELECT RAISE(ABORT, 'injected next insert'); END"
                )
        finally:
            conn.close()
        with self.assertRaises(sqlite3.IntegrityError):
            self.confirm_once(pending)
        self.assertEqual(SyntheticModel.calls, 1)
        self.assertEqual(self.store.get_pending(pending["pending"]["id"])["status"], "failed")
        self.assertEqual(self.store.list_runs(self.request["id"]), [])
        self.assertEqual(self.store.list_pending(self.request["id"]), [])

    def test_restart_recovers_completed_step_and_next_pending_without_send(self):
        SyntheticModel.observe_actions = ["read_approvals", "finish"]
        pending = ai.preview(self.store, self.request, "observe")
        first = self.confirm_once(pending)
        self.assertEqual(first["kind"], "pending")
        original_id = pending["pending"]["id"]
        next_id = first["pending"]["id"]

        restarted = Store(self.store.path)
        completed = restarted.get_pending(original_id)
        self.assertEqual(completed["status"], "completed")
        resumed = ai.confirm(restarted, completed, self.request)
        self.assertEqual(resumed["kind"], "pending")
        self.assertEqual(resumed["pending"]["id"], next_id)
        self.assertEqual(SyntheticModel.calls, 1)
        self.assertEqual(len(restarted.list_runs(self.request["id"])), 1)
        self.assertEqual(restarted.get_pending(original_id)["next_pending_id"], next_id)

    def test_fresh_process_recovers_completed_step_from_sqlite(self):
        SyntheticModel.observe_actions = ["read_approvals", "finish"]
        pending = ai.preview(self.store, self.request, "observe")
        first = self.confirm_once(pending)
        original_id = pending["pending"]["id"]
        next_id = first["pending"]["id"]
        root = Path(__file__).resolve().parents[1]
        script = (
            "import json\n"
            "from app.store import Store\n"
            f"store = Store({json.dumps(str(self.store.path))})\n"
            f"result = store.recover_confirmation({json.dumps(original_id)}, {json.dumps(self.request['id'])})\n"
            "print(json.dumps(result, ensure_ascii=True))\n"
        )
        completed = subprocess.run(
            [sys.executable, "-c", script],
            cwd=root,
            check=False,
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        recovered = json.loads(completed.stdout)
        self.assertEqual(recovered["kind"], "pending")
        self.assertEqual(recovered["pending"]["id"], next_id)
        self.assertEqual(SyntheticModel.calls, 1)

    def test_duplicate_completed_observe_confirmation_returns_same_run(self):
        SyntheticModel.observe_actions = ["read_approvals", "finish"]
        pending = ai.preview(self.store, self.request, "observe")
        first = self.confirm_once(pending)
        final = ai.confirm(self.store, first["pending"], self.request)
        self.assertEqual(final["kind"], "run")
        duplicate = ai.confirm(self.store, self.store.get_pending(first["pending"]["id"]), self.request)
        self.assertEqual(duplicate["kind"], "run")
        self.assertEqual(duplicate["run"]["id"], final["run"]["id"])
        self.assertEqual(SyntheticModel.calls, 2)
        self.assertEqual(len(self.store.list_runs(self.request["id"])), 2)

    def test_concurrent_recovery_returns_same_next_without_send(self):
        SyntheticModel.observe_actions = ["read_approvals", "finish"]
        pending = ai.preview(self.store, self.request, "observe")
        first = self.confirm_once(pending)
        original_id = pending["pending"]["id"]
        next_id = first["pending"]["id"]
        barrier = threading.Barrier(2)
        outcomes = []

        def resume():
            barrier.wait()
            outcomes.append(ai.confirm(self.store, self.store.get_pending(original_id), self.request))

        threads = [threading.Thread(target=resume) for _ in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(SyntheticModel.calls, 1)
        self.assertEqual({item["pending"]["id"] for item in outcomes}, {next_id})
        self.assertEqual(len(self.store.list_runs(self.request["id"])), 1)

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

    def test_observation_branch_uses_received_tool_result(self):
        SyntheticModel.observe_policy = "branch"

        first_pending = ai.preview(self.store, self.request, "observe")
        first_step = self.confirm_once(first_pending)
        self.assertEqual(first_step["kind"], "pending")
        self.assertEqual([item["tool"] for item in first_step["pending"]["tool_history"]], ["read_approvals"])
        self.assertEqual(first_step["pending"]["tool_history"][0]["result"], [])

        second_step = ai.confirm(self.store, first_step["pending"], self.request)
        self.assertEqual(second_step["kind"], "pending")
        self.assertEqual(
            [item["tool"] for item in second_step["pending"]["tool_history"]],
            ["read_approvals", "read_policy"],
        )
        final = ai.confirm(self.store, second_step["pending"], self.request)
        self.assertEqual(final["kind"], "run")
        self.assertEqual(
            [item["tool"] for item in final["run"]["output"]["steps"]],
            ["read_approvals", "read_policy"],
        )

        self.store.act_request(
            self.request["id"],
            "approve",
            {"reviewer": "security-li", "role": "security", "note": "已核对名单抽样、退订与频控配置。"},
        )
        approved_request = self.store.get(self.request["id"])
        second_pending = ai.preview(self.store, approved_request, "observe")
        second_first = ai.confirm(self.store, second_pending["pending"], approved_request)
        self.assertEqual(second_first["kind"], "pending")
        self.assertTrue(second_first["pending"]["tool_history"][0]["result"])
        second_final = ai.confirm(self.store, second_first["pending"], approved_request)
        self.assertEqual(second_final["kind"], "run")
        self.assertEqual([item["tool"] for item in second_final["run"]["output"]["steps"]], ["read_approvals"])
        self.assertEqual(SyntheticModel.calls, 5)

    def test_observe_unregistered_tool_is_rejected(self):
        SyntheticModel.observe_policy = "bad"
        pending = ai.preview(self.store, self.request, "observe")
        with self.assertRaises(ai.AIError):
            self.confirm_once(pending)
        self.assertEqual(self.store.get_pending(pending["pending"]["id"])["status"], "failed")
        self.assertEqual(self.store.list_runs(self.request["id"]), [])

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


    def test_generate_local_is_unavailable(self):
        self.store.save_settings({**self.settings, "mode": "local"})
        with self.assertRaises(ai.AIError):
            ai.preview(self.store, self.request, "generate")
        self.assertEqual(self.store.list_runs(self.request["id"]), [])

    def test_generate_package_is_adopted_with_model_provenance(self):
        pending = ai.preview(self.store, self.request, "generate")
        run = self.confirm_once(pending)["run"]
        adopted = self.store.adopt_analysis_request(
            self.request["id"], {"run_id": run["id"], "memo": run["output"]["memo"]}
        )
        result = adopted["result"]
        self.assertEqual(result["memo_source"], "model")
        self.assertEqual(result["memo_source_run"], run["id"])
        self.assertEqual(result["analysis_digest"], run["output"]["_meta"]["package_digest"])
        self.assertEqual(len(result["analysis"]["run_input_digest"]), 64)
        self.assertEqual(len(result["analysis"]["run_output_digest"]), 64)
        self.assertTrue(result["analysis"]["package"]["verification_items"])
        self.assertFalse(result["analysis"]["edited"])
        self.assertEqual(result["approval_version"], 1)
        self.assertTrue(any(item["kind"] == "analysis" for item in result["timeline"]))

    def test_edited_memo_is_traced_but_package_digest_is_kept(self):
        pending = ai.preview(self.store, self.request, "generate")
        run = self.confirm_once(pending)["run"]
        edited = run["output"]["memo"] + " 审批人补充：投诉升级联系人已确认。"
        adopted = self.store.adopt_analysis_request(self.request["id"], {"run_id": run["id"], "memo": edited})
        result = adopted["result"]
        self.assertTrue(result["analysis"]["edited"])
        self.assertEqual(result["analysis_digest"], run["output"]["_meta"]["package_digest"])
        self.assertIn("投诉升级联系人", result["memo"])
        self.assertEqual(result["analysis"]["package"]["memo"], run["output"]["memo"])

    def test_cross_request_run_id_is_rejected(self):
        pending = ai.preview(self.store, self.request, "generate")
        run = self.confirm_once(pending)["run"]
        other_payload = dict(self.payload)
        other_payload["action"] = "向另一批客户发送账单提醒"
        other = self.store.save(domain.KIND, other_payload, domain.create(other_payload))
        with self.assertRaises(ValueError):
            self.store.adopt_analysis_request(other["id"], {"run_id": run["id"]})
        self.assertEqual(self.store.get(other["id"])["result"]["memo_source"], "")

    def test_local_run_id_is_not_model_provenance(self):
        local_run = self.store.save_run(
            self.request["id"],
            "generate",
            {},
            {"title": "本地摘要", "memo": "本地规则草稿", "_meta": {"provider": "local"}},
            provider="local",
        )
        with self.assertRaises(ValueError):
            self.store.adopt_analysis_request(self.request["id"], {"run_id": local_run["id"]})
        self.assertEqual(self.store.get(self.request["id"])["result"]["memo_source"], "")

    def test_approval_version_change_invalidates_package(self):
        pending = ai.preview(self.store, self.request, "generate")
        run = self.confirm_once(pending)["run"]
        self.store.save_memo_request(
            self.request["id"], {"memo": "审批人先保存了手工备注", "manual": "1"}
        )
        with self.assertRaises(ValueError):
            self.store.adopt_analysis_request(self.request["id"], {"run_id": run["id"]})
        self.assertEqual(self.store.get(self.request["id"])["result"]["memo_source"], "manual")

    def test_closed_request_rejects_adoption(self):
        pending = ai.preview(self.store, self.request, "generate")
        run = self.confirm_once(pending)["run"]
        self.store.act_request(
            self.request["id"],
            "reject",
            {"reviewer": "security-li", "role": "security", "note": "名单抽样不足，退回补充。"},
        )
        with self.assertRaises(ValueError):
            self.store.adopt_analysis_request(self.request["id"], {"run_id": run["id"]})
        self.assertIsNone(self.store.get(self.request["id"])["result"]["receipt_payload"]["analysis"])

    def test_concurrent_adoption_has_single_winner(self):
        pending = ai.preview(self.store, self.request, "generate")
        run = self.confirm_once(pending)["run"]
        barrier = threading.Barrier(2)
        outcomes = []

        def adopt():
            barrier.wait()
            try:
                outcomes.append(self.store.adopt_analysis_request(self.request["id"], {"run_id": run["id"]}))
            except ValueError as exc:
                outcomes.append(exc)

        threads = [threading.Thread(target=adopt) for _ in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(sum(isinstance(item, dict) for item in outcomes), 1)
        final = self.store.get(self.request["id"])
        self.assertEqual(final["result"]["approval_version"], 1)
        self.assertEqual(
            len([item for item in final["result"]["timeline"] if item["kind"] == "analysis"]),
            1,
        )

    def test_adoption_write_failure_rolls_back(self):
        pending = ai.preview(self.store, self.request, "generate")
        run = self.confirm_once(pending)["run"]
        conn = sqlite3.connect(self.store.path)
        try:
            with conn:
                conn.execute(
                    "CREATE TRIGGER injected_adopt_failure BEFORE UPDATE ON records "
                    "WHEN NEW.approval_version = 1 BEGIN SELECT RAISE(ABORT, 'injected adopt'); END"
                )
        finally:
            conn.close()
        with self.assertRaises(sqlite3.IntegrityError):
            self.store.adopt_analysis_request(self.request["id"], {"run_id": run["id"]})
        final = self.store.get(self.request["id"])
        self.assertEqual(final["result"]["memo_source"], "")
        self.assertEqual(final["result"]["approval_version"], 0)
        self.assertEqual(final["result"]["memo"], "")

    def test_manual_memo_is_a_separate_labelled_source(self):
        saved = self.store.save_memo_request(self.request["id"], {"memo": "人工核对后填写的摘要"})
        result = saved["result"]
        self.assertEqual(result["memo_source"], "manual")
        self.assertEqual(result["memo_source_label"], "手工摘要（非模型）")
        self.assertIsNone(result["analysis"])
        self.assertEqual(result["memo_source_run"], "")

    def test_two_model_responses_produce_different_packages(self):
        SyntheticModel.generate_suffix = " 第一版判断：优先核对退订名单。"
        first = self.confirm_once(ai.preview(self.store, self.request, "generate"))["run"]
        SyntheticModel.generate_suffix = " 第二版判断：优先核对模板变量替换。"
        second = self.confirm_once(ai.preview(self.store, self.request, "generate"))["run"]
        self.assertNotEqual(first["output"]["memo"], second["output"]["memo"])
        self.assertNotEqual(
            first["output"]["_meta"]["package_digest"],
            second["output"]["_meta"]["package_digest"],
        )


if __name__ == "__main__":
    unittest.main()
