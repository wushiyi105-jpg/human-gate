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
import struct
import tempfile
import threading
import urllib.parse
from http.server import ThreadingHTTPServer
from pathlib import Path

from playwright.sync_api import sync_playwright

from app import server
from app.store import Store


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


def capture(page, base: str, path: str, filename: str, out: Path, width: int, manifest: list[dict]) -> None:
    page.set_viewport_size({"width": width, "height": 900})
    page.goto(base + path, wait_until="networkidle")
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
        for capability in ("judge", "explain", "generate"):
            status, location, _ = post(port, f"/ai/{request_id}/{capability}", {})
            if status != 303:
                raise AssertionError(f"{capability} failed")
            runs[capability] = location.rsplit("/", 1)[-1]
        status, location, _ = post(
            port,
            f"/ai/{request_id}/observe",
            {"output": "下游执行回执：已发送 120 封，退订 0，投诉 0。"},
        )
        if status != 303:
            raise AssertionError("observe failed")
        runs["observe"] = location.rsplit("/", 1)[-1]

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
            "version": "0.2.0",
            "request_id": request_id,
            "runs": runs,
            "files": manifest,
            "model_sent": False,
            "email_sent": False,
            "screen_reader_tested": False,
            "wcag_full_audit": False,
            "horizontal_overflow": False,
        }
        (out / "manifest.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps({"files": len(manifest), "request_id": request_id}, ensure_ascii=False))
    finally:
        httpd.shutdown()
        httpd.server_close()
        server.STORE = None
        tmp.cleanup()


if __name__ == "__main__":
    main()
