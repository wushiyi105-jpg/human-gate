import unittest

from app import domain


def payload(**overrides):
    data = {
        "action": "批量发送续费提醒",
        "requester": "agent-sales",
        "recipients": "120",
        "template": "renewal-reminder-v3",
        "risk": "high",
        "context": "面向 30 天内到期客户，周二 10:00 发送，已配置退订链接和频控。",
        "evidence": "名单抽样 20 条通过；模板由品牌组复核；退订率基线 0.4%。",
    }
    data.update(overrides)
    return data


class DomainTest(unittest.TestCase):
    def test_high_risk_requires_evidence(self):
        with self.assertRaises(ValueError):
            domain.create(payload(evidence="短"))

    def test_low_risk_single_operator_closes_with_receipt(self):
        created = domain.create(payload(risk="low", evidence=""))
        closed = domain.act(
            {"id": "a" * 12, "result": created},
            "approve",
            {"reviewer": "ops-chen", "role": "operator", "note": ""},
        )
        self.assertEqual(closed["status"], "approved")
        self.assertEqual(len(closed["receipt"]), 64)
        self.assertEqual(closed["policy"]["required_approvals"], 1)

    def test_high_risk_requires_two_distinct_roles(self):
        created = domain.create(payload())
        first = domain.act(
            {"id": "a" * 12, "result": created},
            "approve",
            {"reviewer": "security-li", "role": "security", "note": "已核对名单抽样、退订与频控配置。"},
        )
        self.assertEqual(first["status"], "review")
        with self.assertRaises(ValueError):
            domain.act(
                {"id": "a" * 12, "result": first},
                "approve",
                {"reviewer": "security-li", "role": "security", "note": "重复会签。"},
            )
        closed = domain.act(
            {"id": "a" * 12, "result": first},
            "approve",
            {"reviewer": "owner-wang", "role": "owner", "note": "同意在周二窗口执行并监控退订率。"},
        )
        self.assertEqual(closed["status"], "approved")
        self.assertEqual(len(closed["approvals"]), 2)

    def test_high_risk_rejects_two_security_approvals(self):
        created = domain.create(payload())
        first = domain.act(
            {"id": "a" * 12, "result": created},
            "approve",
            {"reviewer": "security-li", "role": "security", "note": "已核对名单抽样、退订与频控配置。"},
        )
        with self.assertRaisesRegex(ValueError, "角色"):
            domain.act(
                {"id": "a" * 12, "result": first},
                "approve",
                {"reviewer": "security-zhao", "role": "security", "note": "第二名安全角色也不够，需要业务负责人。"},
            )

    def test_high_risk_rejects_two_owner_approvals(self):
        created = domain.create(payload())
        first = domain.act(
            {"id": "a" * 12, "result": created},
            "approve",
            {"reviewer": "owner-wang", "role": "owner", "note": "同意在周二窗口执行并监控退订率。"},
        )
        with self.assertRaisesRegex(ValueError, "角色"):
            domain.act(
                {"id": "a" * 12, "result": first},
                "approve",
                {"reviewer": "owner-li", "role": "owner", "note": "第二名业务负责人也不够，需要安全角色。"},
            )

    def test_requester_cannot_approve(self):
        created = domain.create(payload(requester="agent-sales"))
        with self.assertRaises(ValueError):
            domain.act(
                {"id": "a" * 12, "result": created},
                "approve",
                {"reviewer": "agent-sales", "role": "security", "note": "自己批准自己。"},
            )

    def test_role_must_match_policy(self):
        created = domain.create(payload(risk="medium", evidence=""))
        with self.assertRaises(ValueError):
            domain.act(
                {"id": "a" * 12, "result": created},
                "approve",
                {"reviewer": "owner-wang", "role": "owner", "note": "角色不对。"},
            )

    def test_reject_requires_reason_and_closes(self):
        created = domain.create(payload(risk="low", evidence=""))
        with self.assertRaises(ValueError):
            domain.act(
                {"id": "a" * 12, "result": created},
                "reject",
                {"reviewer": "ops-chen", "role": "operator", "note": "短"},
            )
        closed = domain.act(
            {"id": "a" * 12, "result": created},
            "reject",
            {"reviewer": "ops-chen", "role": "operator", "note": "名单未完成抽样，退回补充。"},
        )
        self.assertEqual(closed["status"], "rejected")
        self.assertEqual(len(closed["receipt"]), 64)

    def test_manual_memo_is_labelled_and_never_claims_a_run(self):
        created = domain.create(payload())
        saved = domain.save_memo(
            {"id": "a" * 12, "result": created},
            {"memo": "审批摘要：核对名单与模板。", "manual": "1"},
        )
        self.assertIn("核对名单", saved["memo"])
        self.assertEqual(saved["memo_source"], "manual")
        self.assertEqual(saved["memo_source_label"], "手工摘要（非模型）")
        self.assertEqual(saved["memo_source_run"], "")
        self.assertIsNone(saved["analysis"])
        with self.assertRaises(ValueError):
            domain.save_manual_memo(
                {"id": "a" * 12, "result": created},
                {"memo": "手工摘要不能套模型 run。", "run_id": "b" * 12},
            )

    def test_observe_changes_next_action_with_state(self):
        pending = domain.create(payload())
        awaiting = domain.capability(pending, "observe")
        self.assertEqual(awaiting["next_action"], "await_approval")
        self.assertEqual(awaiting["steps"][0]["tool"], "read_request")
        first = domain.act(
            {"id": "a" * 12, "result": pending},
            "approve",
            {"reviewer": "security-li", "role": "security", "note": "已核对名单抽样、退订与频控配置。"},
        )
        second = domain.capability(first, "observe")
        self.assertEqual(second["next_action"], "await_second_approval")
        closed = domain.act(
            {"id": "a" * 12, "result": first},
            "approve",
            {"reviewer": "owner-wang", "role": "owner", "note": "同意在周二窗口执行并监控退订率。"},
        )
        ready = domain.capability(closed, "observe")
        self.assertEqual(ready["next_action"], "ready_to_execute")

    def test_analysis_package_requires_substance_and_matching_risk(self):
        created = domain.create(payload())
        base = {
            "title": "批量发送续费提醒 模型审批包",
            "risk_assessment": {
                "level": "high",
                "rationale": "请求声明为高风险，涉及 120 位客户外部触达并锁定模板，需按程序保留双人会签。",
            },
            "findings": [
                "触达规模为 120 位，名单来源与抽样方法需要复核。",
                "模板版本必须与实际发送文案完全一致。",
                "发送窗口、频控与投诉升级路径需要一致。",
            ],
            "verification_items": ["核对名单导出与退订名单。", "核对模板变量替换结果。", "复核发送窗口与频控。"],
            "memo": "本次审批摘要用于验证结构化审批包，必须覆盖名单、模板、退订、窗口与异常停止条件。" * 6,
            "checklist": ["名单抽样可追溯", "模板版本一致", "退订入口可用", "发送窗口已声明"],
            "suggested_note": "已核对名单、模板、退订与窗口。",
            "note": "模型不能批准。",
        }
        normalized = domain.validate_analysis_package(base, created)
        self.assertTrue(normalized["verification_items"])
        downgraded = {**base, "risk_assessment": {**base["risk_assessment"], "level": "low"}}
        with self.assertRaises(ValueError):
            domain.validate_analysis_package(downgraded, created)
        short = {**base, "memo": "太短"}
        with self.assertRaises(ValueError):
            domain.validate_analysis_package(short, created)
        missing = {**base, "verification_items": []}
        with self.assertRaises(ValueError):
            domain.validate_analysis_package(missing, created)

    def test_demo_closes_high_risk(self):
        demo = domain.demo()
        self.assertEqual(demo["closed"]["status"], "approved")
        self.assertEqual(len(demo["closed"]["approvals"]), 2)


if __name__ == "__main__":
    unittest.main()
