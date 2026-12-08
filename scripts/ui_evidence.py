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


class SyntheticModel(BaseHTTPRequestHandler):
    calls = 0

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
            )
            content = json.dumps(
                {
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
                },
                ensure_ascii=False,
            )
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
        status, location, _ = post(
            port,
            "/requests/create",
            {
                "action": "批量发送续费提醒",
                "requester": "agent-sales",
                "recipients": "120",
                "template": "renewal-reminder-v3",
                "risk": "high",
                "context": "面向 30 天内到期客户，周二 10:00 发送，已配置退订链接和频控。",
                "evidence": "名单抽样 20 条通过；模板由品牌组复核；退订率基线 0.4%。",
            },
        )
        if status != 303 or "/app/ai/pending/" not in location:
            raise AssertionError(f"core package preview failed: {status} {location}")
        core_pending = location.rsplit("/", 1)[-1]
        runs = {"core_pending": core_pending}
        status, location, _ = post(port, f"/ai/pending/{core_pending}/confirm", {})
        if status != 303:
            raise AssertionError("core package confirmation failed")
        runs["generate"] = location.rsplit("/", 1)[-1]
        status, raw = get(port, f"/api/runs/{runs['generate']}")
        if status != 200:
            raise AssertionError("core run API failed")
        core_run = json.loads(raw)
        request_id = core_run["request_id"]
        generated = core_run["output"]
        status, _, _ = post(
            port,
            f"/app/requests/{request_id}/memo",
            {"run_id": runs["generate"], "memo": generated["memo"]},
        )
        if status != 303:
            raise AssertionError("core package adoption failed")

        for reviewer, role, note in (
            ("security-li", "security", "已核对名单抽样、退订与频控配置。"),
            ("owner-wang", "owner", "同意在周二 10:00 窗口执行并监控退订率。"),
        ):
            status, _, _ = post(
                port,
                f"/app/requests/{request_id}/act",
                {"action": "approve", "reviewer": reviewer, "role": role, "note": note},
            )
            if status != 303:
                raise AssertionError("approval failed")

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
        status, location, _ = post(
            port,
            "/requests/create",
            {
                "action": "向沉默客户发送问卷",
                "requester": "agent-growth",
                "recipients": "48",
                "template": "silent-customer-survey-v1",
                "risk": "medium",
                "context": "面向 90 天未下单客户，周五 14:00 发送，包含退订链接和抽奖说明。",
                "evidence": "名单由 CRM 分层导出，抽样 12 条。",
            },
        )
        if status != 303:
            raise AssertionError(f"second create failed: {status}")
        second_request = location.rsplit("/", 1)[-1].split("?", 1)[0]
        runs["second_request"] = second_request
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
            "verification_items": len(generated["verification_items"]),
            "memo_chars": len(generated["memo"]),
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
            capture(page, base, f"/app/ai/pending/{core_pending}", "18-core-pending-390.png", out, 390, manifest)
            capture(page, base, f"/app/requests/{second_request}", "19-second-request-1280.png", out, 1280, manifest)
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

        status, data = get(port, f"/app/requests/{request_id}/export")
        if status != 200:
            raise AssertionError("export failed")
        export = out / "human-gate-export.json"
        export.write_bytes(data)
        exported = json.loads(data)
        if "sk-" in data.decode("utf-8", errors="ignore"):
            raise AssertionError("export leaked a key-like string")
        provenance = exported["provenance"]
        if provenance["memo_source"] != "model" or not provenance["formal_model_package"]:
            raise AssertionError("export lost the adopted model package provenance")
        if provenance["analysis_digest"] != core_package["package_digest"]:
            raise AssertionError("export package digest does not match the adopted run")
        if exported["request"]["result"]["memo_source_run"] != runs["generate"]:
            raise AssertionError("export run id does not match the adopted run")
        if not exported["provenance"]["analysis_package"]["verification_items"]:
            raise AssertionError("export omitted structured verification items")
        manifest.append(
            {
                "file": export.name,
                "path": f"/app/requests/{request_id}/export",
                "bytes": len(data),
                "sha256": hashlib.sha256(data).hexdigest(),
                "request_status": exported["request"]["result"]["status"],
                "receipt": exported["request"]["result"]["receipt"],
                "core_package": core_package,
                "memo_source": provenance["memo_source"],
            }
        )
        report = {
            "product": "Human Gate",
            "version": __version__,
            "request_id": request_id,
            "second_request_id": second_request,
            "keyboard_request_id": keyboard_request,
            "runs": runs,
            "core_package": core_package,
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
