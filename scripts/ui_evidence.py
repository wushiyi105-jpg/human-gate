"""CI-only browser evidence for Human Gate.

Starts the real handler on an ephemeral port with a temporary SQLite database,
creates a high-risk approval, completes two-person sign-off, runs all four
capabilities locally, exports the receipt and captures desktop/mobile pages.
No model or email request is made.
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
        if status != 303:
            raise AssertionError(f"create failed: {status}")
        request_id = location.rsplit("/", 1)[-1]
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

        runs = {}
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
        for capability in ("judge", "explain", "generate"):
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
                "max_output_tokens": "256",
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

        status, raw = get(port, f"/api/runs/{runs['generate']}")
        if status != 200:
            raise AssertionError("run API failed")
        generated = json.loads(raw)["output"]
        status, _, _ = post(
            port,
            f"/app/requests/{request_id}/memo",
            {"run_id": runs["generate"], "memo": generated["memo"]},
        )
        if status != 303:
            raise AssertionError("memo save failed")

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
            page.wait_for_url(re.compile(r"/app/requests/[a-f0-9]{12}$"), timeout=15000)
            keyboard_request = page.url.rsplit("/", 1)[-1]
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
        manifest.append(
            {
                "file": export.name,
                "path": f"/app/requests/{request_id}/export",
                "bytes": len(data),
                "sha256": hashlib.sha256(data).hexdigest(),
                "request_status": exported["request"]["result"]["status"],
                "receipt": exported["request"]["result"]["receipt"],
            }
        )
        report = {
            "product": "Human Gate",
            "version": __version__,
            "request_id": request_id,
            "keyboard_request_id": keyboard_request,
            "runs": runs,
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
