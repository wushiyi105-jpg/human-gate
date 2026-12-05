import unittest
from app import domain


class HumanGateTest(unittest.TestCase):
    def test_high_risk_needs_note(self):
        result = domain.create({"action": "send", "context": "a" * 20, "risk": "high", "requester": "a"})
        with self.assertRaises(ValueError):
            domain.act({"id": "1", "result": result}, "approve", {"note": "ok"})

    def test_approval_receipt_is_stable(self):
        result = domain.create({"action": "send", "context": "a" * 20, "risk": "high", "requester": "a"})
        approved = domain.act({"id": "1", "result": result}, "approve", {"note": "已核对全部收件人范围"})
        self.assertEqual(approved["status"], "approved")
        self.assertEqual(len(approved["receipt"]), 64)
