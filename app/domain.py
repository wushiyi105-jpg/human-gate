from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from typing import Any

TITLE = "Human Gate"
TAGLINE = "把高风险客户沟通送上人工闸门，按风险会签，留下可复核的决定与回执。"
VERSION = "0.4.1"
ANALYSIS_MIN_MEMO = 200
ANALYSIS_MIN_FINDINGS = 3
ANALYSIS_MIN_CHECKS = 3
ANALYSIS_MIN_VERIFY = 3
KIND = "approval_request"

CAPABILITIES = [
    {"key": "judge", "label": "判断", "hint": "核对资料与风险，判断能否进入会签或执行"},
    {"key": "explain", "label": "解释", "hint": "说明为什么这道闸门需要这些审批人"},
    {"key": "generate", "label": "审批分析包", "hint": "模型形成风险分析、待核验事项与可采用摘要；程序校验后由用户显式采用"},
    {"key": "observe", "label": "观察", "hint": "读取请求、政策与审批记录，规划下一步"},
]

FIELDS = [
    {
        "name": "action",
        "label": "待审批动作",
        "type": "text",
        "required": True,
        "placeholder": "向 120 位客户批量发送续费提醒",
        "maxlength": 160,
    },
    {
        "name": "requester",
        "label": "申请智能体 / 申请人",
        "type": "text",
        "required": True,
        "placeholder": "agent-sales",
        "maxlength": 80,
    },
    {
        "name": "recipients",
        "label": "触达人数",
        "type": "number",
        "required": True,
        "placeholder": "120",
        "min": 1,
        "max": 50000,
    },
    {
        "name": "template",
        "label": "模板版本",
        "type": "text",
        "required": True,
        "placeholder": "renewal-reminder-v3",
        "maxlength": 80,
    },
    {
        "name": "risk",
        "label": "风险级别",
        "type": "select",
        "required": True,
        "options": ["low", "medium", "high"],
    },
    {
        "name": "context",
        "label": "业务上下文",
        "type": "textarea",
        "required": True,
        "placeholder": "收件人范围、发送窗口、退订处理、预计影响",
        "maxlength": 4000,
    },
    {
        "name": "evidence",
        "label": "依据与核验材料",
        "type": "textarea",
        "required": False,
        "placeholder": "模板审批单、名单抽样结果、退订率基线、法务意见",
        "maxlength": 4000,
    },
]

ACTIONS = [
    {"value": "approve", "label": "批准"},
    {"value": "reject", "label": "拒绝"},
]

RISK_POLICY: dict[str, dict[str, Any]] = {
    "low": {
        "label": "低风险",
        "required_approvals": 1,
        "roles": ["operator"],
        "min_note": 0,
        "min_evidence": 0,
        "description": "常规通知，一名运营审批人即可放行。",
    },
    "medium": {
        "label": "中风险",
        "required_approvals": 1,
        "roles": ["reviewer"],
        "min_note": 6,
        "min_evidence": 0,
        "description": "涉及客户分层或模板变更，需要一名复核人说明判断。",
    },
    "high": {
        "label": "高风险",
        "required_approvals": 2,
        "roles": ["security", "owner"],
        "min_note": 12,
        "min_evidence": 10,
        "description": "批量外部触达，需要安全与业务负责人双人会签。",
    },
}

STATUS_LABEL = {
    "pending": "待审批",
    "review": "会签中",
    "approved": "已放行",
    "rejected": "已拒绝",
}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def digest(value: Any) -> str:
    canonical = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def analysis_ref(result: dict[str, Any]) -> dict[str, Any] | None:
    analysis = result.get("analysis")
    if not isinstance(analysis, dict):
        return None
    return {
        "source": analysis.get("source", ""),
        "provider": analysis.get("provider", ""),
        "model": analysis.get("model", ""),
        "run_id": analysis.get("run_id", ""),
        "package_digest": analysis.get("package_digest", ""),
        "run_input_digest": analysis.get("run_input_digest", ""),
        "run_output_digest": analysis.get("run_output_digest", ""),
        "adopted_at": analysis.get("adopted_at", ""),
        "edited": bool(analysis.get("edited", False)),
    }


def snapshot(result: dict[str, Any]) -> dict[str, Any]:
    """Canonical approval content used by preview, persistence and confirmation."""
    return {
        "action": result["action"],
        "requester": result["requester"],
        "recipients": result["recipients"],
        "template": result["template"],
        "risk": result["risk"],
        "context": result["context"],
        "evidence": result.get("evidence", ""),
        "policy": result["policy"],
        "status": result["status"],
        "approvals": result.get("approvals", []),
        "checks": result.get("checks", []),
        "receipt": result.get("receipt"),
        "memo": result.get("memo", ""),
        "memo_source": result.get("memo_source", ""),
        "analysis_ref": result.get("analysis_ref")
        if "analysis_ref" in result
        else (analysis_ref(result) if result.get("analysis") else None),
        "request_digest": result.get("request_digest", ""),
    }


def _text(value: Any, label: str, limit: int, *, minimum: int = 1) -> str:
    text = str(value or "").strip()
    if len(text) < minimum:
        if minimum == 1:
            raise ValueError(f"{label}不能为空")
        raise ValueError(f"{label}至少需要 {minimum} 个字符")
    if len(text) > limit:
        raise ValueError(f"{label}不能超过 {limit} 个字符")
    return text


def _number(value: Any, label: str, low: int, high: int) -> int:
    try:
        parsed = int(str(value).strip())
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{label}必须是整数") from exc
    if not low <= parsed <= high:
        raise ValueError(f"{label}必须在 {low} 到 {high} 之间")
    return parsed


def _check(key: str, label: str, passed: bool, detail: str, *, blocking: bool = False) -> dict[str, Any]:
    return {
        "key": key,
        "label": label,
        "status": "pass" if passed else ("block" if blocking else "warn"),
        "detail": detail,
    }


def _analysis_text(value: Any, label: str, low: int, high: int) -> str:
    text = str(value or "").strip()
    if len(text) < low:
        raise ValueError(f"{label}至少需要 {low} 个字符")
    if len(text) > high:
        raise ValueError(f"{label}不能超过 {high} 个字符")
    return text


def _analysis_list(
    value: Any,
    label: str,
    *,
    minimum: int,
    maximum: int,
    item_min: int,
    item_max: int,
) -> list[str]:
    if not isinstance(value, list):
        raise ValueError(f"{label}必须是数组")  # noqa: TRY004 - public validation error
    items = [str(item).strip() for item in value if str(item).strip()]
    if len(items) < minimum:
        raise ValueError(f"{label}至少需要 {minimum} 条")
    if len(items) > maximum:
        raise ValueError(f"{label}不能超过 {maximum} 条")
    for item in items:
        if len(item) < item_min or len(item) > item_max:
            raise ValueError(f"{label}每条必须在 {item_min} 到 {item_max} 个字符之间")
    return items


def validate_analysis_package(payload: dict[str, Any], result: dict[str, Any]) -> dict[str, Any]:
    """Re-check the model package against typed fields and the declared policy.

    The model may describe risk, but it cannot change the request's declared
    level or replace the program's role/countersign policy.
    """
    if not isinstance(payload, dict):
        raise ValueError("审批分析包必须是 JSON 对象")  # noqa: TRY004 - public validation error
    title = _analysis_text(payload.get("title"), "审批包标题", 4, 160)
    risk = payload.get("risk_assessment")
    if not isinstance(risk, dict):
        raise ValueError("缺少结构化风险分析")  # noqa: TRY004 - public validation error
    level = str(risk.get("level", "")).strip()
    if level not in RISK_POLICY:
        raise ValueError("风险分析级别只能是 low、medium 或 high")
    if level != result["risk"]:
        raise ValueError("模型风险分析不得改变请求已声明的风险级别，只能解释和补充核验")
    rationale = _analysis_text(risk.get("rationale"), "风险分析理由", 40, 1200)
    findings = _analysis_list(
        payload.get("findings"),
        "风险发现",
        minimum=ANALYSIS_MIN_FINDINGS,
        maximum=8,
        item_min=12,
        item_max=400,
    )
    verification = _analysis_list(
        payload.get("verification_items"),
        "待核验事项",
        minimum=ANALYSIS_MIN_VERIFY,
        maximum=12,
        item_min=8,
        item_max=400,
    )
    memo = _analysis_text(payload.get("memo"), "审批摘要", ANALYSIS_MIN_MEMO, 6000)
    checklist = _analysis_list(
        payload.get("checklist"),
        "检查清单",
        minimum=ANALYSIS_MIN_CHECKS,
        maximum=10,
        item_min=6,
        item_max=400,
    )
    suggested_note = _analysis_text(payload.get("suggested_note"), "建议审批说明", 8, 600)
    note = str(payload.get("note", "")).strip()
    if len(note) > 500:
        raise ValueError("审批包附注不能超过 500 个字符")
    return {
        "title": title,
        "risk_assessment": {"level": level, "rationale": rationale},
        "findings": findings,
        "verification_items": verification,
        "memo": memo,
        "checklist": checklist,
        "suggested_note": suggested_note,
        "note": note,
    }


def _checks(result: dict[str, Any]) -> list[dict[str, Any]]:
    policy = result["policy"]
    approvals = [item for item in result["approvals"] if item["decision"] == "approve"]
    distinct = {item["reviewer"].casefold() for item in approvals}
    evidence = str(result.get("evidence", "")).strip()
    checks = [
        _check("context", "业务上下文可复核", len(result["context"]) >= 20, f"{len(result['context'])} 字上下文"),
        _check(
            "recipients",
            "触达规模已声明",
            1 <= int(result["recipients"]) <= 50000,
            f"{result['recipients']} 位收件人",
        ),
        _check(
            "template",
            "模板版本已锁定",
            bool(result.get("template")),
            result.get("template") or "缺少模板版本",
            blocking=True,
        ),
        _check(
            "evidence",
            "高风险依据",
            result["risk"] != "high" or len(evidence) >= 10,
            f"依据 {len(evidence)} 字" if evidence else "未提供依据",
            blocking=result["risk"] == "high",
        ),
        _check(
            "approvals",
            "会签人数",
            len(distinct) >= int(policy["required_approvals"]),
            f"{len(distinct)}/{policy['required_approvals']} 位审批人",
            blocking=result["status"] == "pending",
        ),
        _check(
            "roles",
            "必需角色覆盖",
            set(policy["roles"]) <= {item["role"] for item in approvals},
            "缺角色：" + "、".join(sorted(set(policy["roles"]) - {item["role"] for item in approvals}))
            if set(policy["roles"]) - {item["role"] for item in approvals}
            else "安全与业务角色均已覆盖",
            blocking=result["status"] == "pending",
        ),
        _check(
            "separation",
            "申请与审批分离",
            all(item["reviewer"].casefold() != result["requester"].casefold() for item in approvals),
            "审批人不得是申请人本人",
            blocking=True,
        ),
        _check(
            "analysis",
            "核心审批分析包来源",
            result.get("memo_source") == "model",
            _analysis_detail(result),
        ),
    ]
    return checks


def _analysis_detail(result: dict[str, Any]) -> str:
    source = result.get("memo_source", "")
    if source == "model":
        ref = analysis_ref(result) or {}
        return f"模型审批包 {ref.get('model', '')} / run {ref.get('run_id', '')} / 摘要 {ref.get('package_digest', '')[:12]}"
    if source == "manual":
        return "手工摘要（非模型），导出会如实标注来源"
    if result.get("memo"):
        return "历史摘要来源未标注，保持原样；导出不会宣称为模型产物"
    return "尚未采用模型审批分析包；手工路径需明确标注"


def _summary(result: dict[str, Any]) -> str:
    approved = len([item for item in result["approvals"] if item["decision"] == "approve"])
    required = int(result["policy"]["required_approvals"])
    if result["status"] == "approved":
        return f"{result['action']}：已放行 / {result['receipt'][:12]}"
    if result["status"] == "rejected":
        return f"{result['action']}：已拒绝 / {result['receipt'][:12]}"
    return f"{result['action']}：{approved}/{required} 会签 / {STATUS_LABEL[result['status']]}"


def receipt_payload(result: dict[str, Any], issued_at: str) -> dict[str, Any]:
    return {
        "version": VERSION,
        "request_digest": result["request_digest"],
        "policy": result["policy"],
        "status": result["status"],
        "approvals": [
            {
                "reviewer": item["reviewer"],
                "role": item["role"],
                "decision": item["decision"],
                "note": item["note"],
                "at": item["at"],
            }
            for item in result["approvals"]
        ],
        "issued_at": issued_at,
        "analysis": analysis_ref(result),
        "boundary": {
            "identity_authenticated": False,
            "separation_basis": "self_reported_string_only",
            "digest_kind": "sha256_content_digest_for_comparison",
            "tamper_proof": False,
        },
    }


def _receipt(result: dict[str, Any], issued_at: str) -> tuple[str, dict[str, Any]]:
    payload = receipt_payload(result, issued_at)
    return digest(payload), payload


def create(payload: dict[str, Any], existing: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    action = _text(payload.get("action"), "待审批动作", 160)
    requester = _text(payload.get("requester"), "申请人", 80)
    recipients = _number(payload.get("recipients", "0"), "触达人数", 1, 50000)
    template = _text(payload.get("template"), "模板版本", 80)
    risk = str(payload.get("risk", "low")).strip()
    if risk not in RISK_POLICY:
        raise ValueError("风险级别只能是 low、medium 或 high")
    context = _text(payload.get("context"), "业务上下文", 4000, minimum=20)
    evidence = str(payload.get("evidence", "")).strip()
    if len(evidence) > 4000:
        raise ValueError("依据与核验材料不能超过 4000 个字符")
    if risk == "high" and len(evidence) < 10:
        raise ValueError("高风险动作至少需要 10 个字符的依据与核验材料")

    policy = dict(RISK_POLICY[risk])
    core = {
        "version": VERSION,
        "action": action,
        "requester": requester,
        "recipients": recipients,
        "template": template,
        "risk": risk,
        "context": context,
        "evidence": evidence,
        "policy": policy,
    }
    now = _now()
    result: dict[str, Any] = {
        **core,
        "status": "pending",
        "approvals": [],
        "approval_version": 0,
        "receipt": None,
        "receipt_payload": None,
        "memo": "",
        "memo_source": "",
        "memo_source_label": "尚未采用",
        "analysis": None,
        "analysis_digest": "",
        "timeline": [{"kind": "created", "at": now, "actor": requester, "text": "提交人工审批"}],
        "summary": "",
        "request_digest": digest(core),
        "checks": [],
        "created_at": now,
        "updated_at": now,
    }
    result["checks"] = _checks(result)
    result["summary"] = _summary(result)
    return result


def act(record: dict[str, Any], action: str, form: dict[str, Any]) -> dict[str, Any]:
    if action not in ("approve", "reject"):
        raise ValueError("未知决定")
    result = dict(record["result"])
    if result["status"] in ("approved", "rejected"):
        raise ValueError("该审批已关闭，不能再次决定")
    reviewer = _text(form.get("reviewer"), "审批人", 80)
    role = _text(form.get("role"), "审批角色", 40)
    if reviewer.casefold() == result["requester"].casefold():
        raise ValueError("审批人不能与申请人相同")
    if role not in result["policy"]["roles"]:
        allowed = "、".join(result["policy"]["roles"])
        raise ValueError(f"当前风险级别只接受角色：{allowed}")
    if any(item["reviewer"].casefold() == reviewer.casefold() for item in result["approvals"]):
        raise ValueError("同一审批人不能重复会签")
    if action == "approve" and any(item["role"] == role for item in result["approvals"]):
        raise ValueError("该角色已经会签，高风险必须由安全与业务负责人分别批准")
    note = str(form.get("note", "")).strip()
    if action == "reject" and len(note) < 8:
        raise ValueError("拒绝必须填写至少 8 个字符的理由")
    if action == "approve" and len(note) < int(result["policy"]["min_note"]):
        raise ValueError(f"当前风险级别批准说明至少需要 {result['policy']['min_note']} 个字符")

    now = _now()
    decision = {
        "reviewer": reviewer,
        "role": role,
        "decision": action,
        "note": note,
        "at": now,
        "approval_digest": digest(
            {
                "request_digest": result["request_digest"],
                "reviewer": reviewer,
                "role": role,
                "decision": action,
                "note": note,
                "at": now,
            }
        ),
    }
    result["approvals"] = result["approvals"] + [decision]
    approvals = [item for item in result["approvals"] if item["decision"] == "approve"]
    covered_roles = {item["role"] for item in approvals}
    roles_complete = set(result["policy"]["roles"]) <= covered_roles
    people_complete = len({item["reviewer"].casefold() for item in approvals}) >= int(
        result["policy"]["required_approvals"]
    )
    if action == "reject":
        result["status"] = "rejected"
    elif roles_complete and people_complete:
        result["status"] = "approved"
    else:
        result["status"] = "review"
    result["timeline"] = result["timeline"] + [
        {
            "kind": "decision",
            "at": now,
            "actor": reviewer,
            "text": ("批准" if action == "approve" else "拒绝") + (f"：{note}" if note else ""),
        }
    ]
    if result["status"] in ("approved", "rejected"):
        result["receipt"], result["receipt_payload"] = _receipt(result, now)
        result["timeline"].append(
            {
                "kind": "closed",
                "at": now,
                "actor": "Human Gate",
                "text": f"闸门关闭，回执 {result['receipt'][:12]}",
            }
        )
    result["approval_version"] = int(result.get("approval_version", 0)) + 1
    result["updated_at"] = now
    result["checks"] = _checks(result)
    result["summary"] = _summary(result)
    return result


def save_manual_memo(record: dict[str, Any], form: dict[str, Any]) -> dict[str, Any]:
    """Explicit manual summary path. It is never labelled as a model product."""
    result = dict(record["result"])
    if result["status"] in ("approved", "rejected"):
        raise ValueError("审批已关闭，不能再修改摘要")
    if result.get("memo_source") == "model":
        raise ValueError("已采用模型审批分析包，不能用手工摘要覆盖正式模型产物")
    if str(form.get("run_id", "")).strip():
        raise ValueError("手工摘要不接受模型 run；请先执行采用模型审批包")
    memo = _text(form.get("memo"), "手工审批摘要", 6000)
    now = _now()
    result["memo"] = memo
    result["memo_source"] = "manual"
    result["memo_source_label"] = "手工摘要（非模型）"
    result["memo_source_run"] = ""
    result["analysis"] = None
    result["analysis_digest"] = ""
    result["memo_updated_at"] = now
    result["updated_at"] = now
    result["approval_version"] = int(result.get("approval_version", 0)) + 1
    result["timeline"] = result["timeline"] + [
        {"kind": "memo", "at": now, "actor": "审批人", "text": "保存手工审批摘要（明确非模型来源）"}
    ]
    result["checks"] = _checks(result)
    result["summary"] = _summary(result)
    return result


def save_memo(record: dict[str, Any], form: dict[str, Any]) -> dict[str, Any]:
    """Compatibility alias for the explicit manual summary path."""
    return save_manual_memo(record, form)


def adopt_model_memo(
    record: dict[str, Any],
    run: dict[str, Any],
    form: dict[str, Any],
) -> dict[str, Any]:
    """Validate a successful BYOK run and atomically adopt its package as source.

    A run id alone is never enough: the request, capability, provider, request
    digest, approval version, send digest, run input snapshot and output package
    digest all have to agree before any text is written back.
    """
    result = dict(record["result"])
    if result["status"] in ("approved", "rejected"):
        raise ValueError("审批已关闭，不能采用新的分析包")
    if result.get("memo_source") == "model" and result.get("analysis"):
        raise ValueError("已采用模型审批分析包，不覆盖已有正式模型产物")
    if not run or run.get("request_id") != record.get("id"):
        raise ValueError("模型运行不属于当前审批请求")
    if run.get("capability") != "generate":
        raise ValueError("只有审批分析包能力可以写回正式摘要")
    if run.get("provider") != "byok":
        raise ValueError("只有 BYOK 模型运行可以写回正式摘要")
    if str(form.get("run_id", "")).strip() and str(form["run_id"]).strip() != run.get("id"):
        raise ValueError("运行 ID 与待采用的模型运行不一致")
    output = run.get("output")
    if not isinstance(output, dict):
        raise ValueError("模型运行输出损坏")  # noqa: TRY004 - validation boundary
    meta = output.get("_meta")
    if not isinstance(meta, dict) or meta.get("provider") != "byok":
        raise ValueError("模型运行缺少 BYOK 来源元数据")
    raw_package = {key: value for key, value in output.items() if key != "_meta"}
    package = validate_analysis_package(raw_package, result)
    package_digest = digest(raw_package)
    if meta.get("package_digest") != package_digest:
        raise ValueError("模型审批包摘要与运行输出不一致")
    if meta.get("request_digest") != result["request_digest"]:
        raise ValueError("审批请求内容已变化，模型审批包失效")
    if int(meta.get("approval_version", -1)) != int(result.get("approval_version", 0)):
        raise ValueError("审批版本已变化，模型审批包失效")
    input_record = run.get("input")
    if not isinstance(input_record, dict):
        raise ValueError("模型运行输入损坏")  # noqa: TRY004 - validation boundary
    if input_record.get("_snapshot_digest") != result["request_digest"]:
        raise ValueError("模型运行输入与当前审批请求不一致")
    if int(input_record.get("_approval_version", -1)) != int(result.get("approval_version", 0)):
        raise ValueError("模型运行输入版本与当前审批版本不一致")
    send_digest = str(meta.get("send_digest", ""))
    if len(send_digest) != 64 or any(char not in "0123456789abcdef" for char in send_digest):
        raise ValueError("模型运行缺少有效的外发内容摘要")
    memo_text = str(form.get("memo", "") or package["memo"]).strip()
    if len(memo_text) < ANALYSIS_MIN_MEMO:
        raise ValueError(f"采用的审批摘要至少需要 {ANALYSIS_MIN_MEMO} 个字符")
    if len(memo_text) > 6000:
        raise ValueError("采用的审批摘要不能超过 6000 个字符")
    edited = memo_text != package["memo"]
    now = _now()
    result["memo"] = memo_text
    result["memo_source"] = "model"
    result["memo_source_label"] = "模型审批分析包"
    result["memo_source_run"] = run["id"]
    result["memo_source_model"] = meta.get("model", "")
    result["analysis"] = {
        "source": "model",
        "provider": "byok",
        "model": meta.get("model", ""),
        "run_id": run["id"],
        "capability": "generate",
        "request_digest": result["request_digest"],
        "approval_version": int(result.get("approval_version", 0)),
        "package_digest": package_digest,
        "run_input_digest": digest(input_record),
        "run_output_digest": digest(output),
        "send_digest": send_digest,
        "accounted_tokens": {
            "input": int(meta.get("input_tokens", 0)),
            "output": int(meta.get("output_tokens", 0)),
        },
        "adopted_at": now,
        "edited": edited,
        "package": package,
        "boundary": {
            "model_can_approve": False,
            "model_can_create_reviewer": False,
            "identity_authenticated": False,
            "tamper_proof": False,
        },
    }
    result["analysis_digest"] = package_digest
    result["analysis_ref"] = analysis_ref(result)
    result["memo_updated_at"] = now
    result["updated_at"] = now
    result["approval_version"] = int(result.get("approval_version", 0)) + 1
    result["timeline"] = result["timeline"] + [
        {
            "kind": "analysis",
            "at": now,
            "actor": "模型审批包采用",
            "text": (
                f"采用模型审批分析包 run {run['id']} / {meta.get('model', '')}"
                + ("（摘要经用户编辑）" if edited else "")
            ),
        }
    ]
    result["checks"] = _checks(result)
    result["summary"] = _summary(result)
    return result


def _missing(result: dict[str, Any]) -> list[str]:
    missing: list[str] = []
    approvals = [item for item in result["approvals"] if item["decision"] == "approve"]
    need = int(result["policy"]["required_approvals"]) - len(approvals)
    roles_missing = set(result["policy"]["roles"]) - {item["role"] for item in approvals}
    if result["status"] in ("pending", "review") and (need > 0 or roles_missing):
        missing.append(f"还差 {need} 位会签")
        if roles_missing:
            missing.append("缺角色：" + "、".join(sorted(roles_missing)))
    if result["risk"] == "high" and len(str(result.get("evidence", "")).strip()) < 10:
        missing.append("缺少高风险依据")
    if not result.get("template"):
        missing.append("缺少模板版本")
    return missing


def _next_action(result: dict[str, Any]) -> str:
    if result["status"] == "rejected":
        return "closed_rejected"
    if result["status"] == "approved":
        return "ready_to_execute" if not _missing(result) else "request_more_evidence"
    if result["risk"] == "high" and len(str(result.get("evidence", "")).strip()) < 10:
        return "request_more_evidence"
    return "await_approval" if result["status"] == "pending" else "await_second_approval"


def capability(result: dict[str, Any], key: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    payload = payload or {}
    if key == "judge":
        missing = _missing(result)
        verdict = "blocked" if result["status"] == "rejected" else ("review" if missing else "ready")
        evidence = [
            f"动作：{result['action']}",
            f"风险：{RISK_POLICY[result['risk']]['label']} / 需 {result['policy']['required_approvals']} 人会签",
            f"规模：{result['recipients']} 位收件人 / 模板 {result['template']}",
            f"当前：{STATUS_LABEL[result['status']]}",
        ]
        if missing:
            evidence.extend(missing)
        return {
            "verdict": verdict,
            "reason": "；".join(missing) if missing else "会签与依据满足当前政策，可进入执行前复核",
            "evidence": evidence[:6],
            "route": result["policy"]["roles"],
        }
    if key == "explain":
        approvals = [item for item in result["approvals"] if item["decision"] == "approve"]
        findings = [
            f"政策：{result['policy']['description']}",
            f"会签：{len(approvals)}/{result['policy']['required_approvals']} 位批准",
            f"模板：{result['template']}；触达 {result['recipients']} 人",
        ]
        if result.get("evidence"):
            findings.append(f"依据：{result['evidence'][:120]}")
        return {
            "narrative": (
                f"「{result['action']}」被归为{RISK_POLICY[result['risk']]['label']}，"
                f"因为会触达 {result['recipients']} 位客户并锁定模板 {result['template']}。"
                f"当前{STATUS_LABEL[result['status']]}，系统按政策保留 {result['policy']['required_approvals']} 人会签。"
            ),
            "policy": result["policy"]["description"],
            "findings": findings[:6],
            "uncertainties": _missing(result),
        }
    if key == "generate":
        checklist = [
            "收件人名单来自已授权客户分层，抽样可复核",
            f"模板 {result['template']} 与本次文案一致，退订入口可用",
            "发送窗口、频率上限和退订处理已写明",
            "高风险依据已附在审批包中",
            f"会签角色覆盖：{'、'.join(result['policy']['roles'])}",
        ]
        memo = (
            f"审批摘要\n"
            f"动作：{result['action']}\n"
            f"申请：{result['requester']}；规模：{result['recipients']} 位；模板：{result['template']}\n"
            f"风险：{RISK_POLICY[result['risk']]['label']}；会签要求：{result['policy']['required_approvals']} 人\n"
            f"依据：{result.get('evidence') or '未提供额外依据'}\n"
            f"建议：批准前逐项核对名单、模板、退订与发送窗口；本摘要不代替人工决定。"
        )
        return {
            "title": f"{result['action']} 审批包",
            "memo": memo,
            "checklist": checklist,
            "suggested_note": "已核对名单、模板与退订处理，同意在声明窗口内执行。",
            "note": "生成内容为审批草稿，保存后仍需审批人确认。",
        }
    if key == "observe":
        steps = [
            {
                "tool": "read_request",
                "result": {"id": result.get("id", ""), "status": result["status"], "risk": result["risk"]},
            },
            {"tool": "read_policy", "result": result["policy"]},
            {"tool": "read_approvals", "result": result["approvals"]},
            {"tool": "read_execution_receipt", "result": {"output": str(payload.get("output", ""))[:2000]}},
        ]
        action = _next_action(result)
        return {
            "state": result["status"],
            "next_action": action,
            "missing": _missing(result),
            "approvals": len([item for item in result["approvals"] if item["decision"] == "approve"]),
            "required": result["policy"]["required_approvals"],
            "steps": steps,
            "authoritative": True,
        }
    raise ValueError("未知能力")


def demo() -> dict[str, Any]:
    created = create(
        {
            "action": "批量发送续费提醒",
            "requester": "agent-sales",
            "recipients": 120,
            "template": "renewal-reminder-v3",
            "risk": "high",
            "context": "面向 30 天内到期客户，计划周二 10:00 发送，已配置退订链接和频控。",
            "evidence": "名单抽样 20 条通过；模板已由品牌组复核；退订率基线 0.4%。",
        }
    )
    first = act(
        {"id": "demo", "result": created},
        "approve",
        {"reviewer": "security-li", "role": "security", "note": "已核对名单抽样、退订与频控配置。"},
    )
    closed = act(
        {"id": "demo", "result": first},
        "approve",
        {"reviewer": "owner-wang", "role": "owner", "note": "同意在周二 10:00 窗口执行并监控退订率。"},
    )
    return {"created": created, "reviewing": first, "closed": closed}
