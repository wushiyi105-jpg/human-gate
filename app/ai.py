from __future__ import annotations

import json
import re
from typing import Any

from . import domain, model
from .adapters import HttpModelGateway
from .ports import ModelGatewayPort

SYSTEM = (
    "你是 Human Gate 的高风险客户沟通审批助手。你只分析已授权审批请求、政策与人工决定，"
    "不发送邮件，不改变审批状态，不创造审批人或回执。审批分析包必须包含实质风险分析、"
    "待核验事项和可采用摘要；必须只返回一个 JSON 对象，不要 Markdown。"
)
INSTRUCTIONS = {
    "judge": (
        '返回 {"verdict":"ready|review|blocked","reason":"一句话依据",'
        '"evidence":["最多 4 条"],"route":["角色"]}。ready 只能在会签人数与依据均满足政策时给出。'
    ),
    "explain": (
        '返回 {"narrative":"不超过 150 字","policy":"政策摘要",'
        '"findings":["最多 4 条"],"uncertainties":["待核实"]}。'
    ),
    "generate": (
        '返回 {"title":"审批包标题",'
        '"risk_assessment":{"level":"low|medium|high","rationale":"为什么是该级别，至少 40 字"},'
        '"findings":["至少 3 条实质风险发现"],"verification_items":["至少 3 条可执行的待核验事项"],'
        '"memo":"可采用审批摘要，至少 200 字，必须结合本请求的业务语义，不能复制固定模板",'
        '"checklist":["至少 3 条"],"suggested_note":"建议审批说明","note":"一句话边界说明"}。'
        "risk_assessment.level 必须与请求声明的风险一致，不得自行降级；不得生成批准、拒绝、"
        "审批人、会签或回执。"
    ),
    "observe": (
        '返回 {"notes":["对下一步的候选解释"]}。你只能解释已给出的只读工具结果；'
        "待办、缺项和下一步由本机按请求与审批记录重算，不得把候选说法当成已核验状态。"
    ),
}
TOOL_CATALOG = [
    {"name": "read_request", "description": "读取审批请求动作、规模、模板、风险与当前状态"},
    {"name": "read_policy", "description": "读取风险政策、会签人数与允许角色"},
    {"name": "read_approvals", "description": "读取已记录的批准、拒绝与说明"},
    {"name": "read_execution_receipt", "description": "读取本次观察授权粘贴的下游执行回执"},
]
STEP_SCHEMA = {
    "action": "只允许 read_request、read_policy、read_approvals、read_execution_receipt 或 finish",
    "tool_observations": "每一步只附带已由本机执行并登记的只读工具结果",
    "result": "finish 时放该能力的最终 JSON",
}
MAX_TOOL_STEPS = 4
TOOL_ACTIONS = ("read_request", "read_policy", "read_approvals", "read_execution_receipt")


class AIError(ValueError):
    pass


def snapshot(result: dict[str, Any]) -> dict[str, Any]:
    return domain.snapshot(result)


def _tool_observations(result: dict[str, Any], payload: dict[str, Any]) -> list[dict[str, Any]]:
    observations = [
        {
            "tool": "read_request",
            "result": {
                "action": result["action"],
                "requester": result["requester"],
                "recipients": result["recipients"],
                "template": result["template"],
                "risk": result["risk"],
                "context": result["context"],
                "evidence": result.get("evidence", ""),
                "status": result["status"],
            },
        },
        {"tool": "read_policy", "result": result["policy"]},
        {"tool": "read_approvals", "result": result.get("approvals", [])},
    ]
    output = str(payload.get("output", ""))
    if output:
        observations.append(
            {
                "tool": "read_execution_receipt",
                "chars": len(output),
                "digest": domain.digest(output),
                "result": output[:20000],
            }
        )
    return observations


def _tool_result(result: dict[str, Any], action: str, payload: dict[str, Any]) -> dict[str, Any]:
    if action == "read_request":
        return {
            "action": result["action"],
            "requester": result["requester"],
            "recipients": result["recipients"],
            "template": result["template"],
            "risk": result["risk"],
            "context": result["context"],
            "evidence": result.get("evidence", ""),
            "status": result["status"],
            "approval_version": int(result.get("approval_version", 0)),
        }
    if action == "read_policy":
        return result["policy"]
    if action == "read_approvals":
        return result.get("approvals", [])
    if action == "read_execution_receipt":
        output = str(payload.get("output", ""))
        return {"chars": len(output), "digest": domain.digest(output), "result": output[:20000]}
    raise AIError("未知只读工具")


def messages_for(
    result: dict[str, Any],
    capability: str,
    payload: dict[str, Any] | None = None,
    tool_history: list[dict[str, Any]] | None = None,
    step: int = 0,
) -> list[dict[str, str]]:
    if capability not in INSTRUCTIONS:
        raise AIError("未知能力")
    payload = payload or {}
    history = tool_history or []
    if capability == "observe":
        allowed = list(TOOL_ACTIONS)
        if not str(payload.get("output", "")):
            allowed.remove("read_execution_receipt")
        instruction = (
            '第一步选择一个只读工具，返回 {"action":"read_request|read_policy|read_approvals|'
            'read_execution_receipt|finish","reason":"一句话"}。完成所需观察后返回 '
            '{"action":"finish","notes":["最多 4 条候选解释"]}。不得请求未登记工具或副作用。'
        )
        user: dict[str, Any] = {
            "task": capability,
            "instruction": instruction,
            "request": snapshot(result),
            "tools": [item for item in TOOL_CATALOG if item["name"] in allowed],
            "allowed_tools": allowed,
            "tool_history": history,
            "step": step,
            "must_finish": step >= MAX_TOOL_STEPS - 1,
            "step_schema": STEP_SCHEMA,
            "rules": [
                "每一步只选择一个工具或 finish；工具由本机执行，模型不直接访问数据库或网络。",
                "下一步、缺项、审批状态和回执由本机按请求与审批记录重算，模型只给候选解释。",
                "不得生成 approval、receipt 或改变状态的指令；人工决定只能由页面表单写入。",
                "最终只返回一个 JSON 对象。",
            ],
        }
    else:
        user = {
            "task": capability,
            "instruction": INSTRUCTIONS[capability],
            "request": snapshot(result),
            "tools": TOOL_CATALOG,
            "tool_observations": _tool_observations(result, payload),
            "step_schema": STEP_SCHEMA,
            "rules": [
                "只读工具结果已经在请求中，不能再请求 shell、文件写入、网络或其他副作用工具。",
                "所有结论必须能追溯到 request 或 tool_observations。",
                "不得生成 approval、receipt 或改变状态的指令；人工决定只能由页面表单写入。",
                "最终只返回一个 JSON 对象。",
            ],
        }
    return [
        {"role": "system", "content": SYSTEM},
        {"role": "user", "content": json.dumps(user, ensure_ascii=False)},
    ]


def preview_text(result: dict[str, Any], capability: str, settings: dict[str, Any]) -> str:
    label = next(item["label"] for item in domain.CAPABILITIES if item["key"] == capability)
    return (
        f"将把《{result['action']}》的审批快照和只读工具结果发送给 "
        f"{settings.get('model_name') or '模型'}，执行「{label}」能力。确认前不会联网。"
        + ("观察能力每一步只执行一个登记的只读工具，必须逐次确认；模型不会直接批准或执行外部动作。" if capability == "observe" else "")
    )


def request_for(settings: dict[str, Any], messages: list[dict[str, str]]) -> dict[str, Any]:
    return {
        "endpoint": model.endpoint(settings["base_url"]),
        "model": settings["model_name"],
        "messages": messages,
        "max_tokens": int(settings["max_output_tokens"]),
        "timeout": int(settings["timeout_seconds"]),
    }


def send_digest(messages: list[dict[str, str]]) -> str:
    return domain.digest(messages)


def run_local(
    store: Any,
    request: dict[str, Any],
    capability: str,
    payload: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if capability == "generate":
        raise AIError("核心审批分析包必须由配置的模型生成；本地规则不生成正式审批包")
    output = domain.capability(request["result"], capability, payload or {})
    output["_meta"] = {"provider": "local", "model": "", "authoritative": False}
    return store.save_run(request["id"], capability, payload or {}, output, provider="local")


def preview(
    store: Any,
    request: dict[str, Any],
    capability: str,
    payload: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if capability not in INSTRUCTIONS:
        raise AIError("未知能力")
    payload = dict(payload or {})
    context = store.config_context()
    settings = context["settings"]
    if settings["mode"] != "byok":
        if capability == "generate":
            raise AIError("核心审批分析包必须使用 BYOK 模型；本地规则只保留判断/解释/观察辅助")
        return {"kind": "run", "run": run_local(store, request, capability, payload)}
    if not context["api_key"]:
        raise AIError("BYOK 模式尚未保存 API Key，不能发起核心审批分析")
    if capability == "generate":
        payload["_snapshot_digest"] = request["result"]["request_digest"]
        payload["_approval_version"] = int(request["result"].get("approval_version", 0))
    messages = messages_for(request["result"], capability, payload)
    request_payload = request_for(settings, messages)
    return {
        "kind": "pending",
        "pending": store.create_pending(
            request_id=request["id"],
            capability=capability,
            payload=payload,
            messages=messages,
            preview=preview_text(request["result"], capability, settings),
            request=request_payload,
            request_digest=domain.digest(snapshot(request["result"])),
            config_digest=context["config_digest"],
            send_digest=send_digest(messages),
            request_snapshot=snapshot(request["result"]),
            config_snapshot=context["config_snapshot"],
            approval_version=int(request["result"].get("approval_version", 0)),
            step=0,
            tool_history=[],
        ),
    }


def _extract_json(content: str) -> dict[str, Any]:
    text = content.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    match = re.search(r"\{.*\}", text, re.DOTALL)
    if not match:
        raise AIError("模型没有返回 JSON 对象")
    try:
        data = json.loads(match.group(0))
    except json.JSONDecodeError as exc:
        raise AIError("模型返回的 JSON 无法解析") from exc
    if not isinstance(data, dict):
        raise AIError("模型返回的 JSON 必须是对象")
    return data


def _parse_output(
    data: dict[str, Any],
    capability: str,
    request_result: dict[str, Any],
    payload: dict[str, Any],
    tool_history: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    if capability == "judge":
        verdict = str(data.get("verdict", "")).strip()
        if verdict not in {"ready", "review", "blocked"}:
            raise AIError("模型返回的 verdict 不合法")
        return {
            "verdict": verdict,
            "reason": str(data.get("reason", ""))[:500],
            "evidence": [str(item)[:300] for item in (data.get("evidence") or [])][:6],
            "route": [str(item)[:40] for item in (data.get("route") or [])][:4],
        }
    if capability == "explain":
        return {
            "narrative": str(data.get("narrative", ""))[:900],
            "policy": str(data.get("policy", ""))[:500],
            "findings": [str(item)[:300] for item in (data.get("findings") or [])][:6],
            "uncertainties": [str(item)[:300] for item in (data.get("uncertainties") or [])][:6],
        }
    if capability == "generate":
        try:
            return domain.validate_analysis_package(data, request_result)
        except ValueError as exc:
            raise AIError(str(exc)) from exc
    if capability == "observe":
        base = domain.capability(request_result, "observe", payload)
        history = tool_history or []
        base["steps"] = history
        base["model_notes"] = [str(item)[:300] for item in (data.get("notes") or [])][:10]
        base["notes"] = ["模型只提供候选解释，下一步以本机工具结果为准。"] + base["model_notes"]
        base["authoritative"] = True
        return base
    raise AIError("未知能力")


def parse_remote(
    content: str,
    capability: str,
    request_result: dict[str, Any],
    payload: dict[str, Any] | None = None,
    tool_history: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    return _parse_output(_extract_json(content), capability, request_result, payload or {}, tool_history)


def _parse_tool_choice(
    content: str,
    *,
    allowed: list[str],
    must_finish: bool,
) -> dict[str, Any]:
    data = _extract_json(content)
    action = str(data.get("action", "")).strip()
    if action not in allowed and action != "finish":
        raise AIError("模型请求了未登记的只读工具")
    if must_finish and action != "finish":
        raise AIError("已达到工具步数上限，模型必须返回 finish")
    if action == "finish":
        return {"action": "finish", "notes": [str(item)[:300] for item in (data.get("notes") or [])][:10]}
    return {"action": action, "reason": str(data.get("reason", ""))[:300]}


def confirm(
    store: Any,
    pending: dict[str, Any],
    request: dict[str, Any],
    gateway: ModelGatewayPort | None = None,
) -> dict[str, Any]:
    """Claim one confirmed send, execute one bounded step, and conditionally commit its result."""
    if pending.get("status") == "completed":
        recovered = store.recover_confirmation(pending["id"], request["id"])
        if recovered:
            return recovered
        raise ValueError("该确认已完成，但没有可恢复的下一步或结果")
    claimed = store.claim_pending(
        pending["id"],
        request["id"],
        request_digest=domain.digest(snapshot(request["result"])),
        send_digest=send_digest(pending["messages"]),
        approval_version=int(pending.get("approval_version", 0)),
    )
    settings = claimed["settings"]
    messages = claimed["messages"]
    active_gateway = gateway or HttpModelGateway()
    try:
        result = active_gateway.complete(
            base_url=settings["base_url"],
            api_key=claimed["api_key"],
            model=settings["model_name"],
            messages=messages,
            max_tokens=int(settings["max_output_tokens"]),
            timeout=float(settings["timeout_seconds"]),
        )
        if claimed["capability"] == "observe":
            allowed = list(TOOL_ACTIONS)
            if not str(claimed["payload"].get("output", "")):
                allowed.remove("read_execution_receipt")
            decision = _parse_tool_choice(
                result.content,
                allowed=allowed,
                must_finish=claimed["step"] >= MAX_TOOL_STEPS - 1,
            )
            history = claimed["tool_history"]
            if decision["action"] != "finish":
                observation = _tool_result(request["result"], decision["action"], claimed["payload"])
                step_output = {
                    "action": decision["action"],
                    "reason": decision["reason"],
                    "observation": observation,
                    "step": claimed["step"],
                    "authoritative": False,
                    "_meta": {
                        "provider": "byok",
                        "model": settings["model_name"],
                        "step": claimed["step"],
                        "tool": decision["action"],
                    },
                }
                next_history = history + [{"tool": decision["action"], "result": observation}]
                next_messages = messages_for(
                    request["result"],
                    "observe",
                    claimed["payload"],
                    next_history,
                    claimed["step"] + 1,
                )
                next_pending = {
                    "request_id": request["id"],
                    "capability": "observe",
                    "payload": claimed["payload"],
                    "messages": next_messages,
                    "preview": preview_text(request["result"], "observe", settings),
                    "request": request_for(settings, next_messages),
                    "request_digest": domain.digest(snapshot(request["result"])),
                    "config_digest": claimed["config_digest"],
                    "send_digest": send_digest(next_messages),
                    "request_snapshot": snapshot(request["result"]),
                    "config_snapshot": claimed["config_snapshot"],
                    "approval_version": claimed["approval_version"],
                    "step": claimed["step"] + 1,
                    "tool_history": next_history,
                }
                saved = store.finish_pending_and_create_next(
                    claimed,
                    step_output,
                    model=settings["model_name"],
                    latency_ms=result.latency_ms,
                    input_tokens=result.input_tokens,
                    output_tokens=result.output_tokens,
                    next_pending=next_pending,
                )
                return {"kind": "pending", "pending": saved["pending"]}
            output = _parse_output(
                {"notes": decision["notes"]},
                "observe",
                request["result"],
                claimed["payload"],
                history,
            )
            output["_meta"] = {
                "provider": "byok",
                "model": settings["model_name"],
                "tools": [item["tool"] for item in history],
                "steps": claimed["step"],
            }
            run = store.finish_pending(
                claimed,
                output,
                model=settings["model_name"],
                latency_ms=result.latency_ms,
                input_tokens=result.input_tokens,
                output_tokens=result.output_tokens,
            )
            return {"kind": "run", "run": run}

        output = parse_remote(result.content, claimed["capability"], request["result"], claimed["payload"])
        output["_meta"] = {
            "provider": "byok",
            "model": settings["model_name"],
            "input_tokens": result.input_tokens,
            "output_tokens": result.output_tokens,
            "latency_ms": result.latency_ms,
            "request_digest": request["result"]["request_digest"],
            "approval_version": int(claimed.get("approval_version", 0)),
            "send_digest": claimed.get("send_digest", ""),
            "tools": ["read_request", "read_policy", "read_approvals"]
            + (["read_execution_receipt"] if claimed["payload"].get("output") else []),
        }
        if claimed["capability"] == "generate":
            output["_meta"]["package_digest"] = domain.digest(
                {key: value for key, value in output.items() if key != "_meta"}
            )
        run = store.finish_pending(
            claimed,
            output,
            model=settings["model_name"],
            latency_ms=result.latency_ms,
            input_tokens=result.input_tokens,
            output_tokens=result.output_tokens,
        )
        return {"kind": "run", "run": run}
    except (model.ModelError, AIError, ValueError) as exc:
        store.fail_pending(claimed["id"], str(exc), claimed.get("claim_token", ""))
        raise
