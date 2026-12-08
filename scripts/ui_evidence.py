"""CI-only browser evidence for Human Gate.

Starts the real handler on an ephemeral port with a temporary SQLite database,
configures a synthetic BYOK endpoint, creates a high-risk approval, confirms and
adopts a model approval package, completes two-person sign-off, runs local
judge/explain and a bounded observe, exports provenance and captures pages.
Only 127.0.0.1 synthetic HTTP is used; no real model or email request is made.
"""
from __future__ import annotations

import argparse
import hashlib
import http.client
import json
import re
import struct
import tempfile
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from playwright.sync_api import sync_playwright

from app import __version__, server
from app.store import Store


def approval_package(request_data: dict, variant: str) -> dict:
    """Build one of two materially different packages for the same request."""
    if variant == "A":
        findings = [
            "名单来源与抽样过程未在材料中给出导出时间和筛选条件，需补充可复核记录。",
            "120 位客户的退订名单交集尚未核对，存在向已退订客户再次发送的风险。",
            "模板 renewal-reminder-v3 的变量替换与退订链接需要逐项预览确认。",
        ]
        verification = [
            "导出 30 天内到期客户名单，记录导出时间、筛选条件和抽样 20 条明细。",
            "将收件人与退订名单求交集，确认交集数量为零并保存比对结果。",
            "预览 renewal-reminder-v3 的全部变量和退订链接，保存模板版本截图。",
        ]
        memo = (
            "审批摘要（模型输出 A）：本次拟执行批量续费提醒，触达 120 位客户，模板锁定为 renewal-reminder-v3，"
            "风险级别为 high。本包把名单来源与退订交集列为首要核验项：审批人应要求申请人提供名单导出时间、"
            "筛选条件、抽样 20 条明细和退订名单的交集结果，确认交集为零且抽样样本可回溯到原始客户记录。"
            "随后核对模板变量替换、退订链接和发送窗口，确保预览文案与实际发送一致；最后确认投诉升级路径和"
            "停止条件已写入执行单。任何一项无法追溯时应退回补充材料，而不是直接放行。"
            "本摘要只提供采用建议，不代替人工批准、会签或回执。"
        )
        checklist = ["名单来源可追溯", "退订交集为零", "模板变量已预览", "投诉升级路径已确认"]
        suggested = "已核对名单来源、退订交集、模板预览和投诉升级路径，同意按声明范围进入会签复核。"
    else:
        findings = [
            "发送窗口与频控阈值只在上下文中声明，缺少执行单中的具体数值和停止条件。",
            "投诉升级路径未指定责任人和响应时限，出现批量投诉时缺少处置依据。",
            "高风险会签要求 security 与 owner 双角色，当前审批记录尚未体现两名不同审批人。",
        ]
        verification = [
            "在执行单中补充周二 10:00 窗口、每小时发送上限和连续失败停止阈值。",
            "指定投诉升级责任人和 30 分钟响应时限，并附客服排班表。",
            "核对 security 与 owner 会签人均为不同自然人，保存审批记录导出。",
        ]
        memo = (
            "审批摘要（模型输出 B）：本次拟执行批量续费提醒，触达 120 位客户，模板锁定为 renewal-reminder-v3，"
            "风险级别为 high。本包把频控阈值与投诉升级列为首要核验项：审批人应要求申请人在执行单中写明"
            "周二 10:00 的发送窗口、每小时发送上限、连续失败停止阈值和人工暂停方式，避免批量外发失控。"
            "同时指定投诉升级责任人和 30 分钟响应时限，附客服排班表与异常工单入口；最后核对 security 与 owner "
            "会签人确为两名不同自然人。上述数值或责任人缺失时应退回补充材料，不能以口头说明替代执行单。"
            "本摘要只提供采用建议，不代替人工批准、会签或回执。"
        )
        checklist = ["频控数值已写入", "停止条件已明确", "投诉责任人已指定", "双角色会签人已核对"]
        suggested = "已核对频控数值、停止条件、投诉责任人和双角色会签人，同意按声明范围进入会签复核。"
    return {
        "title": f"{request_data['action']} 模型审批包 {variant}",
        "risk_assessment": {
            "level": request_data["risk"],
            "rationale": (
                f"请求声明为 {request_data['risk']}，涉及 {request_data['recipients']} 位客户的外部触达，"
                "并锁定模板版本，需按程序风险策略保留对应角色会签；模型只解释风险构成，不改变政策。"
            ),
        },
        "findings": findings,
        "verification_items": verification,
        "memo": memo,
        "checklist": checklist,
        "suggested_note": suggested,
        "note": "模型只形成审批分析包，不能批准、会签或签发回执。",
    }


class SyntheticModel(BaseHTTPRequestHandler):
    calls = 0
    generate_calls = 0

    def _json(self, payload):
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        body = json.loads(self.rfile.read(length) or b"{}")
        type(self).calls += 1
        user = json.loads(body["messages"][1]["content"])
        task = user.get("task")
        if task == "generate":
            type(self).generate_calls += 1
            variant = "A" if type(self).generate_calls % 2 else "B"
            content = json.dumps(approval_package(user["request"], variant), ensure_ascii=False)
            self._json(
                {
                    "choices": [{"message": {"content": content}}],
                    "usage": {"prompt_tokens": 42, "completion_tokens": 28},
                }
            )
            return
        step = int(user.get("step", 0))
        if step == 0:
            content = json.dumps({"action": "read_approvals", "reason": "先核对现有会签记录"}, ensure_ascii=False)
        else:
            content = json.dumps({"action": "finish", "notes": ["已读取审批记录，等待人工继续核对。"]}, ensure_ascii=False)
        self._json(
            {
                "choices": [{"message": {"content": content}}],
                "usage": {"prompt_tokens": 8, "completion_tokens": 4},
            }
        )

    def log_message(self, *args):
        return


def png_size(data: bytes) -> tuple[int, int]:
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise AssertionError("not a PNG")
    return struct.unpack(">II", data[16:24])


def post(port: int, path: str, data: dict[str, str]) -> tuple[int, str, str]:
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=15)
    body = urllib.parse.urlencode(data)
    conn.request("POST", path, body=body, headers={"Content-Type": "application/x-www-form-urlencoded"})
    response = conn.getresponse()
    text = response.read().decode("utf-8")
    result = (response.status, response.getheader("Location") or "", text)
    conn.close()
    return result


def get(port: int, path: str) -> tuple[int, bytes]:
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=15)
    conn.request("GET", path)
    response = conn.getresponse()
    data = response.read()
    status = response.status
    conn.close()
    return status, data


def capture(page, base: str, path: str, filename: str, out: Path, width: int, manifest: list[dict], *, check_overflow: bool = True) -> None:
    page.set_viewport_size({"width": width, "height": 900})
    page.goto(base + path, wait_until="networkidle")
    if check_overflow:
        overflow = page.evaluate("document.documentElement.scrollWidth > window.innerWidth + 2")
        if overflow:
            raise AssertionError(f"horizontal overflow at {width}px: {path}")
    target = out / filename
    page.screenshot(path=str(target), full_page=True)
    data = target.read_bytes()
    pixel_width, pixel_height = png_size(data)
    manifest.append(
        {
            "file": filename,
            "path": path,
            "viewport": f"{width}x900",
            "pixels": f"{pixel_width}x{pixel_height}",
            "bytes": len(data),
            "sha256": hashlib.sha256(data).hexdigest(),
        }
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    tmp = tempfile.TemporaryDirectory()
    synthetic = ThreadingHTTPServer(("127.0.0.1", 0), SyntheticModel)
    synthetic_thread = threading.Thread(target=synthetic.serve_forever, daemon=True)
    synthetic_thread.start()
    SyntheticModel.calls = 0
    server.STORE = Store(Path(tmp.name) / "app.db")
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    port = httpd.server_port
    base = f"http://127.0.0.1:{port}"
    manifest: list[dict] = []
    try:
        server.STORE.save_settings(
            {
                "mode": "byok",
                "base_url": f"http://127.0.0.1:{synthetic.server_port}/v1",
                "model_name": "synthetic-ui-model",
                "timeout_seconds": "5",
                "max_output_tokens": "512",
                "daily_limit": "20",
            },
            api_key="sk-synthetic-ui",
        )
        same_form = {
            "action": "批量发送续费提醒",
            "requester": "agent-sales",
            "recipients": "120",
            "template": "renewal-reminder-v3",
            "risk": "high",
            "context": "面向 30 天内到期客户，周二 10:00 发送，已配置退订链接和频控。",
            "evidence": "名单抽样 20 条通过；模板由品牌组复核；退订率基线 0.4%。",
        }

        def create_adopt_and_approve() -> dict:
            status, location, _ = post(port, "/requests/create", same_form)
            if status != 303 or "/app/ai/pending/" not in location:
                raise AssertionError(f"core package preview failed: {status} {location}")
            pending_id = location.rsplit("/", 1)[-1].split("?", 1)[0]
            status, location, _ = post(port, f"/ai/pending/{pending_id}/confirm", {})
            if status != 303:
                raise AssertionError("core package confirmation failed")
            run_id = location.rsplit("/", 1)[-1].split("?", 1)[0]
            status, raw = get(port, f"/api/runs/{run_id}")
            if status != 200:
                raise AssertionError("core run API failed")
            core_run = json.loads(raw)
            request_id = core_run["request_id"]
            package = core_run["output"]
            status, _, _ = post(
                port,
                f"/app/requests/{request_id}/memo",
                {"run_id": run_id, "memo": package["memo"]},
            )
            if status != 303:
                raise AssertionError("core package adoption failed")
            for reviewer, role, note in (
                ("security-li", "security", "已核对名单来源、退订与频控配置。"),
                ("owner-wang", "owner", "同意按声明窗口执行并监控投诉与退订。"),
            ):
                status, _, _ = post(
                    port,
                    f"/app/requests/{request_id}/act",
                    {"action": "approve", "reviewer": reviewer, "role": role, "note": note},
                )
                if status != 303:
                    raise AssertionError("approval failed")
            status, body = get(port, f"/app/requests/{request_id}/export")
            if status != 200:
                raise AssertionError("export failed")
            exported = json.loads(body)
            result = exported["request"]["result"]
            provenance = exported["provenance"]
            if result["status"] != "approved":
                raise AssertionError("approved request was not exported as approved")
            if provenance["memo_source"] != "model" or not provenance["formal_model_package"]:
                raise AssertionError("export lost the adopted model package provenance")
            if provenance["analysis_digest"] != package["_meta"]["package_digest"]:
                raise AssertionError("export package digest does not match the adopted run")
            if result["memo_source_run"] != run_id:
                raise AssertionError("export run id does not match the adopted run")
            if not provenance["analysis_package"]["verification_items"]:
                raise AssertionError("export omitted structured verification items")
            return {
                "request_id": request_id,
                "pending_id": pending_id,
                "run_id": run_id,
                "package": package,
                "export": exported,
                "export_bytes": body,
            }

        first_core = create_adopt_and_approve()
        second_core = create_adopt_and_approve()
        if first_core["package"]["_meta"]["package_digest"] == second_core["package"]["_meta"]["package_digest"]:
            raise AssertionError("two model outputs produced the same package digest")
        if first_core["package"]["findings"] == second_core["package"]["findings"]:
            raise AssertionError("two model outputs produced identical findings")
        if first_core["export"]["request"]["result"]["request_digest"] != second_core["export"]["request"]["result"]["request_digest"]:
            raise AssertionError("two requests did not share the same business request digest")
        if first_core["export"]["request"]["result"]["memo_source_run"] != first_core["run_id"]:
            raise AssertionError("first adopted record points at the wrong run")
        if second_core["export"]["request"]["result"]["memo_source_run"] != second_core["run_id"]:
            raise AssertionError("second adopted record points at the wrong run")
        request_id = first_core["request_id"]
        second_request = second_core["request_id"]
        generated = first_core["package"]
        runs = {
            "core_pending": first_core["pending_id"],
            "generate": first_core["run_id"],
            "second_pending": second_core["pending_id"],
            "second_generate": second_core["run_id"],
            "second_request": second_request,
        }

        server.STORE.save_settings(
            {
                "mode": "local",
                "base_url": "https://api.openai.com/v1",
                "model_name": "local-rules",
                "timeout_seconds": "5",
                "max_output_tokens": "256",
                "daily_limit": "20",
            }
        )
        for capability in ("judge", "explain"):
            status, location, _ = post(port, f"/ai/{request_id}/{capability}", {})
            if status != 303:
                raise AssertionError(f"{capability} failed")
            runs[capability] = location.rsplit("/", 1)[-1]
        server.STORE.save_settings(
            {
                "mode": "byok",
                "base_url": f"http://127.0.0.1:{synthetic.server_port}/v1",
                "model_name": "synthetic-ui-model",
                "timeout_seconds": "5",
                "max_output_tokens": "512",
                "daily_limit": "20",
            },
            api_key="sk-synthetic-ui",
        )
        status, location, _ = post(
            port,
            f"/ai/{request_id}/observe",
            {"output": "下游执行回执：已发送 120 封，退订 0，投诉 0。"},
        )
        if status != 303:
            raise AssertionError("observe preview failed")
        pending_one = location.rsplit("/", 1)[-1]
        status, location, _ = post(port, f"/ai/pending/{pending_one}/confirm", {})
        if status != 303:
            raise AssertionError("observe first step failed")
        pending_two = location.rsplit("/", 1)[-1]
        status, location, _ = post(port, f"/ai/pending/{pending_two}/confirm", {})
        if status != 303:
            raise AssertionError("observe finish failed")
        runs["observe"] = location.rsplit("/", 1)[-1]
        runs["observe_first_pending"] = pending_one
        runs["observe_second_pending"] = pending_two

        core_package = {
            "memo_source": "model",
            "run_id": runs["generate"],
            "package_digest": generated["_meta"]["package_digest"],
            "findings": len(generated["findings"]),
            "first_finding": generated["findings"][0],
            "verification_items": len(generated["verification_items"]),
            "memo_chars": len(generated["memo"]),
        }
        second_core_package = {
            "memo_source": "model",
            "run_id": second_core["run_id"],
            "package_digest": second_core["package"]["_meta"]["package_digest"],
            "findings": len(second_core["package"]["findings"]),
            "first_finding": second_core["package"]["findings"][0],
            "verification_items": len(second_core["package"]["verification_items"]),
            "memo_chars": len(second_core["package"]["memo"]),
        }

        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            page = browser.new_page(device_scale_factor=1, locale="zh-CN")
            capture(page, base, "/app", "01-workbench-1280.png", out, 1280, manifest)
            capture(page, base, "/app/requests/new", "02-new-request-1280.png", out, 1280, manifest)
            capture(page, base, f"/app/requests/{request_id}", "03-request-detail-1280.png", out, 1280, manifest)
            capture(page, base, f"/app/requests/{request_id}", "04-request-detail-390.png", out, 390, manifest)
            capture(page, base, f"/app/requests/{request_id}", "05-request-detail-360.png", out, 360, manifest)
            capture(page, base, "/app/settings/ai", "06-ai-settings-1280.png", out, 1280, manifest)
            capture(page, base, "/app/ai", "07-ai-audit-1280.png", out, 1280, manifest)
            capture(page, base, f"/app/ai/runs/{runs['observe']}", "08-observe-run-1280.png", out, 1280, manifest)
            capture(page, base, "/app", "09-workbench-390.png", out, 390, manifest)
            capture(page, base, "/app/requests/new", "10-new-request-390.png", out, 390, manifest)
            capture(page, base, f"/app/requests/{request_id}", "11-request-detail-768.png", out, 768, manifest)
            capture(page, base, f"/app/ai/runs/{runs['generate']}", "17-core-run-1280.png", out, 1280, manifest)
            capture(page, base, f"/app/ai/pending/{runs['core_pending']}", "18-core-pending-390.png", out, 390, manifest)
            capture(page, base, f"/app/requests/{second_request}", "19-second-request-1280.png", out, 1280, manifest)
            capture(page, base, f"/app/ai/runs/{second_core['run_id']}", "20-second-core-run-1280.png", out, 1280, manifest)
            capture(
                page,
                base,
                f"/app/requests/{second_request}/export",
                "21-second-export-390.png",
                out,
                390,
                manifest,
                check_overflow=False,
            )
            server.STORE.save_settings(
                {
                    "mode": "local",
                    "base_url": "https://api.openai.com/v1",
                    "model_name": "local-rules",
                    "timeout_seconds": "5",
                    "max_output_tokens": "256",
                    "daily_limit": "20",
                }
            )
            page.set_viewport_size({"width": 1280, "height": 900})
            page.goto(base + "/app/requests/new", wait_until="networkidle")
            page.locator('input[name="action"]').focus()
            page.keyboard.type("键盘创建的续费提醒")
            page.locator('input[name="requester"]').focus()
            page.keyboard.type("agent-keyboard")
            page.locator('input[name="recipients"]').focus()
            page.keyboard.type("88")
            page.locator('input[name="template"]').focus()
            page.keyboard.type("renewal-keyboard-v1")
            page.locator('select[name="risk"]').focus()
            page.keyboard.press("ArrowDown")
            page.keyboard.press("ArrowDown")
            page.locator('textarea[name="context"]').focus()
            page.keyboard.type("面向 30 天内到期客户，周三 10:00 发送，已配置退订链接和频控。")
            page.locator('textarea[name="evidence"]').focus()
            page.keyboard.type("名单抽样 12 条通过；模板已复核；退订率基线 0.4%。")
            page.locator('input[name="action"]').focus()
            keyboard_target = out / "12-keyboard-form-1280.png"
            page.screenshot(path=str(keyboard_target), full_page=True)
            keyboard_data = keyboard_target.read_bytes()
            keyboard_width, keyboard_height = png_size(keyboard_data)
            manifest.append(
                {
                    "file": keyboard_target.name,
                    "path": "/app/requests/new",
                    "viewport": "1280x900",
                    "pixels": f"{keyboard_width}x{keyboard_height}",
                    "bytes": len(keyboard_data),
                    "sha256": hashlib.sha256(keyboard_data).hexdigest(),
                    "keyboard_focus": True,
                }
            )
            page.locator('button[type="submit"]').focus()
            page.keyboard.press("Enter")
            page.wait_for_url(re.compile(r"/app/requests/[a-f0-9]{12}(?:\?.*)?$"), timeout=15000)
            keyboard_request = page.url.rsplit("/", 1)[-1].split("?", 1)[0]
            capture(page, base, f"/app/requests/{keyboard_request}", "13-keyboard-created-1280.png", out, 1280, manifest)
            capture(page, base, f"/app/ai/pending/{pending_one}", "14-pending-step-1280.png", out, 1280, manifest)
            capture(page, base, f"/app/ai/pending/{pending_two}", "15-pending-finish-390.png", out, 390, manifest)
            capture(page, base, f"/app/requests/{request_id}/export", "16-export-390.png", out, 390, manifest, check_overflow=False)
            browser.close()

        status, data_first = get(port, f"/app/requests/{request_id}/export")
        if status != 200:
            raise AssertionError("first export failed")
        status, data_second = get(port, f"/app/requests/{second_request}/export")
        if status != 200:
            raise AssertionError("second export failed")
        first_export_path = out / "human-gate-export.json"
        second_export_path = out / "human-gate-export-second.json"
        first_export_path.write_bytes(data_first)
        second_export_path.write_bytes(data_second)

        def validate_export(data: bytes, run_id: str, package: dict, label: str) -> dict:
            if "sk-" in data.decode("utf-8", errors="ignore"):
                raise AssertionError(f"{label} export leaked a key-like string")
            exported = json.loads(data)
            result = exported["request"]["result"]
            provenance = exported["provenance"]
            if result["status"] != "approved":
                raise AssertionError(f"{label} request was not approved")
            if provenance["memo_source"] != "model" or not provenance["formal_model_package"]:
                raise AssertionError(f"{label} lost adopted model provenance")
            if provenance["analysis_digest"] != package["_meta"]["package_digest"]:
                raise AssertionError(f"{label} export digest does not match its adopter run")
            if provenance["run_id"] != run_id or result["memo_source_run"] != run_id:
                raise AssertionError(f"{label} export points at the wrong run")
            if result["analysis"]["request_digest"] != result["request_digest"]:
                raise AssertionError(f"{label} analysis is bound to a different request")
            if result["analysis"]["approval_version"] != 0 or result["approval_version"] != 3:
                raise AssertionError(f"{label} adoption version chain is inconsistent")
            if result["receipt_payload"]["analysis"]["package_digest"] != package["_meta"]["package_digest"]:
                raise AssertionError(f"{label} receipt does not bind the adopted package")
            if not provenance["analysis_package"]["verification_items"]:
                raise AssertionError(f"{label} export omitted structured verification items")
            return exported

        first_exported = validate_export(data_first, first_core["run_id"], first_core["package"], "first")
        second_exported = validate_export(data_second, second_core["run_id"], second_core["package"], "second")
        first_result = first_exported["request"]["result"]
        second_result = second_exported["request"]["result"]
        first_package = first_exported["provenance"]["analysis_package"]
        second_package = second_exported["provenance"]["analysis_package"]
        if first_result["request_digest"] != second_result["request_digest"]:
            raise AssertionError("two requests no longer share the same business request digest")
        if first_result["memo_source_run"] == second_result["memo_source_run"]:
            raise AssertionError("two requests point at the same model run")
        if first_exported["provenance"]["analysis_digest"] == second_exported["provenance"]["analysis_digest"]:
            raise AssertionError("two adopted records have the same package digest")
        if first_package["findings"] == second_package["findings"]:
            raise AssertionError("two adopted records have identical findings")
        if first_package["verification_items"] == second_package["verification_items"]:
            raise AssertionError("two adopted records have identical verification items")

        for file_path, data, exported, label, package in (
            (first_export_path, data_first, first_exported, "A", first_core["package"]),
            (second_export_path, data_second, second_exported, "B", second_core["package"]),
        ):
            manifest.append(
                {
                    "file": file_path.name,
                    "path": f"/app/requests/{exported['request']['id']}/export",
                    "bytes": len(data),
                    "sha256": hashlib.sha256(data).hexdigest(),
                    "request_status": exported["request"]["result"]["status"],
                    "receipt": exported["request"]["result"]["receipt"],
                    "package_digest": package["_meta"]["package_digest"],
                    "first_finding": package["findings"][0],
                    "memo_source": exported["provenance"]["memo_source"],
                    "variant": label,
                }
            )
        dual_model_packages = {
            "same_business_request_digest": first_result["request_digest"],
            "request_ids": [request_id, second_request],
            "run_ids": [first_core["run_id"], second_core["run_id"]],
            "package_digests": [
                first_core["package"]["_meta"]["package_digest"],
                second_core["package"]["_meta"]["package_digest"],
            ],
            "findings_distinct": first_package["findings"] != second_package["findings"],
            "verification_distinct": first_package["verification_items"] != second_package["verification_items"],
            "memo_sources": [
                first_exported["provenance"]["memo_source"],
                second_exported["provenance"]["memo_source"],
            ],
            "exports": [first_export_path.name, second_export_path.name],
        }
        report = {
            "product": "Human Gate",
            "version": __version__,
            "request_id": request_id,
            "second_request_id": second_request,
            "keyboard_request_id": keyboard_request,
            "runs": runs,
            "core_package": core_package,
            "second_core_package": second_core_package,
            "dual_model_packages": dual_model_packages,
            "files": manifest,
            "model_sent": True,
            "synthetic_model_sent": True,
            "synthetic_model_calls": SyntheticModel.calls,
            "real_model_sent": False,
            "email_sent": False,
            "identity_authenticated": False,
            "receipt_tamper_proof": False,
            "screen_reader_tested": False,
            "wcag_full_audit": False,
            "horizontal_overflow": False,
        }
        (out / "manifest.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps({"files": len(manifest), "request_id": request_id}, ensure_ascii=False))
    finally:
        httpd.shutdown()
        httpd.server_close()
        synthetic.shutdown()
        synthetic.server_close()
        server.STORE = None
        tmp.cleanup()


if __name__ == "__main__":
    main()
