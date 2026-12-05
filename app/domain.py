import hashlib
import json
from datetime import datetime, timezone

TITLE = "Human Gate"
TAGLINE = "把智能体准备执行的动作集中送审，留下上下文、决定与不可篡改回执。"
KIND = "approval_request"
FIELDS = [
    {"name": "action", "label": "待审批动作", "type": "text", "required": True, "placeholder": "批量发送 120 封客户邮件"},
    {"name": "context", "label": "上下文", "type": "textarea", "required": True, "placeholder": "收件人范围、模板、预计影响"},
    {"name": "risk", "label": "风险级别", "type": "select", "required": True, "options": ["low", "medium", "high"]},
    {"name": "requester", "label": "申请人", "type": "text", "required": True, "placeholder": "agent-sales"},
]
ACTIONS = [{"value": "approve", "label": "批准"}, {"value": "reject", "label": "拒绝"}]


def create(p, existing=None):
    if len(str(p.get("context", "")).strip()) < 10:
        raise ValueError("上下文至少 10 个字符")
    return {
        "action": p.get("action", ""),
        "context": p.get("context", ""),
        "risk": p.get("risk", "low"),
        "requester": p.get("requester", ""),
        "receipt": None,
        "status": "pending",
        "summary": f"待审批：{p.get('action', '')} / {p.get('risk', 'low')}",
    }


def act(record, action, form):
    if action not in ("approve", "reject"):
        raise ValueError("未知决定")
    note = str(form.get("note", "")).strip()
    if action == "reject" and not note:
        raise ValueError("拒绝必须填写理由")
    if record["result"]["risk"] == "high" and len(note) < 10:
        raise ValueError("高风险动作必须填写至少 10 字审批说明")
    payload = {
        "id": record.get("id", ""),
        "action": record["result"]["action"],
        "decision": action,
        "note": note,
        "decided_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    result = dict(record["result"])
    result["status"] = "approved" if action == "approve" else "rejected"
    result["decision_note"] = note
    result["receipt"] = hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()
    result["summary"] = f"{result['action']}: {result['status']} / {result['receipt'][:12]}"
    return result


def demo():
    created = create({"action": "批量发送客户邮件", "context": "收件人 120 人，使用已审核模板", "risk": "high", "requester": "agent-sales"})
    return {"created": created, "action": act({"id": "demo", "result": created}, "approve", {"note": "已核对模板与收件人范围"})}
