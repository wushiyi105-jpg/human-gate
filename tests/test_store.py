import json
import sqlite3
import tempfile
import threading
import unittest
from pathlib import Path

from app import domain
from app.store import Store


def _record(store):
    payload = {
        "action": "批量发送续费提醒",
        "requester": "agent-sales",
        "recipients": "120",
        "template": "renewal-reminder-v3",
        "risk": "high",
        "context": "面向 30 天内到期客户，周二 10:00 发送，已配置退订链接和频控。",
        "evidence": "名单抽样 20 条通过；模板由品牌组复核；退订率基线 0.4%。",
    }
    return store.save(domain.KIND, payload, domain.create(payload))


def _pending(store, request_id=None, ttl=600):
    item = store.get(request_id) if request_id else None
    if not item:
        item = _record(store)
    messages = [{"role": "user", "content": "hello"}]
    return store.create_pending(
        request_id=item["id"],
        capability="judge",
        payload={},
        messages=messages,
        preview="preview",
        request={"model": "test-model"},
        request_digest=domain.digest({"request": 1}),
        config_digest=store.config_digest(),
        send_digest=domain.digest(messages),
        request_snapshot={"action": "send"},
        config_snapshot=store.config_snapshot(),
        approval_version=item["approval_version"],
        ttl_seconds=ttl,
    )


class StoreTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "app.db"
        self.store = Store(self.path)

    def tearDown(self):
        self.tmp.cleanup()

    def test_migration_is_versioned_and_adds_columns(self):
        with self.store._db() as conn:
            version = conn.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0]
            record_columns = {row[1] for row in conn.execute("PRAGMA table_info(records)")}
            pending_columns = {row[1] for row in conn.execute("PRAGMA table_info(ai_pending)")}
        self.assertEqual(version, 3)
        self.assertIn("updated_at", record_columns)
        self.assertIn("approval_version", record_columns)
        self.assertTrue(
            {"request_digest", "config_digest", "send_digest", "attempted_at", "step", "tool_history", "approval_version", "claim_token"} <= pending_columns
        )

    def test_upgrades_legacy_records_table(self):
        legacy = Path(self.tmp.name) / "legacy.db"
        conn = sqlite3.connect(legacy)
        try:
            with conn:
                conn.execute(
                    "CREATE TABLE records (id TEXT PRIMARY KEY, kind TEXT NOT NULL, "
                    "payload TEXT NOT NULL, result TEXT NOT NULL, created_at TEXT NOT NULL)"
                )
                conn.execute(
                    "INSERT INTO records VALUES ('old', 'approval_request', '{}', '{}', '2026-01-01T00:00:00+00:00')"
                )
        finally:
            conn.close()
        store = Store(legacy)
        with store._db() as conn:
            version = conn.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0]
        self.assertEqual(version, 3)
        self.assertEqual(store.get("old")["id"], "old")

    def test_settings_encrypt_key_and_never_return_plaintext(self):
        saved = self.store.save_settings(
            {
                "mode": "byok",
                "base_url": "https://example.test/v1",
                "model_name": "demo-model",
                "timeout_seconds": "12",
                "max_output_tokens": "700",
                "daily_limit": "9",
            },
            api_key="sk-test-secret",
        )
        self.assertTrue(saved["api_key_saved"])
        self.assertNotIn("sk-test-secret", json.dumps(saved))
        self.assertEqual(self.store.get_api_key(), "sk-test-secret")
        with self.store._db() as conn:
            raw = conn.execute("SELECT value FROM settings WHERE key='api_key_ciphertext'").fetchone()[0]
        self.assertNotIn("sk-test-secret", raw)
        snapshot = self.store.config_snapshot()
        self.assertNotIn("sk-test-secret", json.dumps(snapshot))
        self.assertEqual(len(snapshot["key_fingerprint"]), 12)

    def test_config_digest_changes_with_model(self):
        first = self.store.config_digest()
        self.store.save_settings({"mode": "local", "model_name": "one"})
        second = self.store.config_digest()
        self.assertNotEqual(first, second)

    def test_pending_claim_consumes_budget_once(self):
        self.store.save_settings(
            {"mode": "byok", "base_url": "https://example.test/v1", "model_name": "m", "daily_limit": "1"},
            api_key="k",
        )
        p1 = _pending(self.store)
        p2 = _pending(self.store)
        claimed = self.store.claim_pending(
            p1["id"],
            p1["request_id"],
            1,
            request_digest=domain.digest({"request": 1}),
            config_digest=self.store.config_digest(),
            send_digest=domain.digest(p1["messages"]),
        )
        self.assertEqual(claimed["status"], "running")
        self.assertEqual(self.store.remote_attempts_today(), 1)
        with self.assertRaises(ValueError):
            self.store.claim_pending(
                p2["id"],
                p2["request_id"],
                1,
                request_digest=domain.digest({"request": 1}),
                config_digest=self.store.config_digest(),
                send_digest=domain.digest(p2["messages"]),
            )
        self.assertEqual(self.store.get_pending(p2["id"])["status"], "pending")

    def test_stale_confirmation_marks_request_stale(self):
        pending = _pending(self.store)
        with self.assertRaises(ValueError):
            self.store.claim_pending(
                pending["id"],
                pending["request_id"],
                20,
                request_digest="different",
                config_digest=domain.digest({"config": 1}),
                send_digest=domain.digest(pending["messages"]),
            )
        self.assertEqual(self.store.get_pending(pending["id"])["status"], "stale")

    def test_expired_confirmation_cannot_be_claimed(self):
        pending = _pending(self.store, ttl=-1)
        with self.assertRaises(ValueError):
            self.store.claim_pending(
                pending["id"],
                pending["request_id"],
                20,
                request_digest=domain.digest({"request": 1}),
                config_digest=self.store.config_digest(),
                send_digest=domain.digest(pending["messages"]),
            )
        self.assertEqual(self.store.get_pending(pending["id"])["status"], "expired")

    def test_cancel_only_pending(self):
        pending = _pending(self.store)
        self.assertTrue(self.store.cancel_pending(pending["id"], pending["request_id"]))
        self.assertFalse(self.store.cancel_pending(pending["id"], pending["request_id"]))
        self.assertEqual(self.store.get_pending(pending["id"])["status"], "cancelled")

    def test_concurrent_different_roles_both_commit(self):
        item = _record(self.store)
        barrier = threading.Barrier(2)
        outcomes = []

        def approve(reviewer, role):
            barrier.wait()
            try:
                outcomes.append(
                    self.store.act_request(
                        item["id"],
                        "approve",
                        {"reviewer": reviewer, "role": role, "note": "已核对名单、模板、退订和发送窗口。"},
                    )
                )
            except ValueError as exc:
                outcomes.append(exc)

        threads = [
            threading.Thread(target=approve, args=("security-li", "security")),
            threading.Thread(target=approve, args=("owner-wang", "owner")),
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        final = self.store.get(item["id"])
        self.assertEqual(final["result"]["status"], "approved")
        self.assertEqual(len(final["result"]["approvals"]), 2)
        self.assertEqual({a["role"] for a in final["result"]["approvals"]}, {"security", "owner"})
        self.assertEqual(len(final["result"]["receipt"]), 64)

    def test_concurrent_same_role_only_one_wins(self):
        item = _record(self.store)
        barrier = threading.Barrier(2)
        outcomes = []

        def approve(reviewer):
            barrier.wait()
            try:
                outcomes.append(
                    self.store.act_request(
                        item["id"],
                        "approve",
                        {"reviewer": reviewer, "role": "security", "note": "已核对名单、模板、退订和发送窗口。"},
                    )
                )
            except ValueError as exc:
                outcomes.append(exc)

        threads = [threading.Thread(target=approve, args=(name,)) for name in ("security-li", "security-zhao")]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        final = self.store.get(item["id"])
        self.assertEqual(final["result"]["status"], "review")
        self.assertEqual(len(final["result"]["approvals"]), 1)
        self.assertEqual(sum(isinstance(item, ValueError) for item in outcomes), 1)

    def test_concurrent_approve_and_reject_never_overwrite(self):
        item = _record(self.store)
        barrier = threading.Barrier(2)
        outcomes = []

        def decide(action, reviewer, role, note):
            barrier.wait()
            try:
                outcomes.append(self.store.act_request(item["id"], action, {"reviewer": reviewer, "role": role, "note": note}))
            except ValueError as exc:
                outcomes.append(exc)

        threads = [
            threading.Thread(target=decide, args=("approve", "security-li", "security", "已核对名单与退订配置。")),
            threading.Thread(target=decide, args=("reject", "owner-wang", "owner", "名单抽样不足，退回补充。")),
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        final = self.store.get(item["id"])
        self.assertIn(final["result"]["status"], {"review", "approved", "rejected"})
        if final["result"]["status"] in {"approved", "rejected"}:
            self.assertEqual(len(final["result"]["receipt"]), 64)
            self.assertTrue(all(a["at"] for a in final["result"]["approvals"]))
        else:
            self.assertEqual(len(final["result"]["approvals"]), 1)

    def test_memo_cannot_overwrite_closed_receipt(self):
        item = _record(self.store)
        closed = self.store.act_request(
            item["id"],
            "reject",
            {"reviewer": "security-li", "role": "security", "note": "名单抽样不足，退回补充。"},
        )
        receipt = closed["result"]["receipt"]
        with self.assertRaises(ValueError):
            self.store.save_memo_request(item["id"], {"memo": "迟到的摘要", "run_id": "r"})
        self.assertEqual(self.store.get(item["id"])["result"]["receipt"], receipt)

    def test_record_run_and_dashboard(self):
        result = domain.create(
            {
                "action": "send",
                "requester": "agent",
                "recipients": "10",
                "template": "t",
                "risk": "low",
                "context": "a" * 30,
                "evidence": "",
            }
        )
        item = self.store.save(domain.KIND, {"action": "send"}, result)
        run = self.store.save_run(item["id"], "judge", {}, {"verdict": "review"}, provider="local")
        self.assertEqual(self.store.get_run(run["id"])["output"]["verdict"], "review")
        self.assertEqual(self.store.list_runs(item["id"])[0]["id"], run["id"])
        self.assertEqual(self.store.dashboard()["requests"], 1)


if __name__ == "__main__":
    unittest.main()
