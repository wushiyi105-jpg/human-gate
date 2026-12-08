from __future__ import annotations

import argparse
import json
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, quote, urlparse

from . import ai, domain, model, ui
from .adapters import SqliteApprovalStore
from .store import Store
from .use_cases import ApprovalUseCase

STORE: Store | None = None


def _store() -> Store:
    if STORE is None:
        raise RuntimeError("store is not configured")
    return STORE


def _approvals() -> ApprovalUseCase:
    return ApprovalUseCase(SqliteApprovalStore(_store()))


def _redirect(location: str) -> tuple[int, str, dict[str, str]]:
    return 303, "", {"Location": location}


class Handler(BaseHTTPRequestHandler):
    server_version = "HumanGate/0.4.1"

    def _send(self, code: int, body: str, content_type: str = "text/html; charset=utf-8") -> None:
        data = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _json(self, code: int, payload: object) -> None:
        self._send(code, json.dumps(payload, ensure_ascii=False), "application/json; charset=utf-8")

    def _read_form(self) -> dict[str, str]:
        length = min(int(self.headers.get("Content-Length", "0")), 1_000_000)
        raw = self.rfile.read(length).decode("utf-8")
        return {key: values[-1] for key, values in parse_qs(raw, keep_blank_values=True).items()}

    def _query(self) -> dict[str, str]:
        values = parse_qs(urlparse(self.path).query, keep_blank_values=True)
        return {key: value[-1] for key, value in values.items()}

    def do_GET(self) -> None:
        path = urlparse(self.path).path
        query = self._query()
        store = _store()
        try:
            if path == "/":
                return self._send(200, ui.landing())
            if path == "/health":
                return self._json(200, {"ok": True, "version": domain.VERSION})
            if path == "/app":
                return self._send(
                    200,
                    ui.workbench(
                        store.list(domain.KIND),
                        store.dashboard(),
                        message=query.get("ok", ""),
                        error=query.get("error", ""),
                    ),
                )
            if path == "/app/requests":
                status_filter = query.get("status", "")
                query_text = query.get("q", "").strip().casefold()
                items = store.list(domain.KIND, limit=500)
                if status_filter:
                    items = [item for item in items if item["result"].get("status") == status_filter]
                if query_text:
                    items = [
                        item
                        for item in items
                        if query_text
                        in " ".join(
                            str(item["result"].get(key, ""))
                            for key in ("action", "requester", "template", "context")
                        ).casefold()
                    ]
                return self._send(
                    200,
                    ui.requests_page(
                        items,
                        status_filter=status_filter,
                        query=query.get("q", ""),
                        message=query.get("ok", ""),
                        error=query.get("error", ""),
                    ),
                )
            if path == "/app/requests/new":
                return self._send(200, ui.new_page())
            if path == "/app/ai":
                return self._send(
                    200,
                    ui.audit_page(
                        store.list_runs(limit=100),
                        store.run_counts(),
                        message=query.get("ok", ""),
                        error=query.get("error", ""),
                    ),
                )
            if path == "/app/settings/ai":
                return self._send(
                    200,
                    ui.settings_page(
                        store.get_settings(),
                        message=query.get("ok", ""),
                        error=query.get("error", ""),
                    ),
                )
            if path == "/help":
                return self._send(200, ui.help_page())
            if path == "/api/requests":
                return self._json(200, store.list(domain.KIND, limit=500))

            match = re.fullmatch(r"/app/requests/([a-f0-9]{12})", path)
            if match:
                item = store.get(match.group(1))
                if not item or item["kind"] != domain.KIND:
                    return self._send(404, ui.error_page("审批请求不存在。"))
                return self._send(
                    200,
                    ui.detail_page(
                        item,
                        store.list_runs(item["id"], limit=8),
                        message=query.get("ok", ""),
                        error=query.get("error", ""),
                    ),
                )
            match = re.fullmatch(r"/app/requests/([a-f0-9]{12})/export", path)
            if match:
                item = store.get(match.group(1))
                if not item or item["kind"] != domain.KIND:
                    return self._send(404, ui.error_page("审批请求不存在。"))
                runs = store.list_runs(item["id"], limit=100)
                result = item["result"]
                analysis = result.get("analysis") if isinstance(result.get("analysis"), dict) else None
                source = result.get("memo_source", "")
                payload = {
                    "product": "Human Gate",
                    "version": domain.VERSION,
                    "exported_at": domain._now(),
                    "request": item,
                    "runs": runs,
                    "provenance": {
                        "memo_source": source,
                        "memo_source_label": result.get("memo_source_label", ""),
                        "model": result.get("memo_source_model", ""),
                        "run_id": result.get("memo_source_run", ""),
                        "analysis_digest": result.get("analysis_digest", ""),
                        "analysis_ref": domain.analysis_ref(result),
                        "model_sent": any(run["provider"] == "byok" for run in runs),
                        "manual_path": source == "manual",
                        "legacy_unlabelled_memo": bool(result.get("memo") and not source),
                        "formal_model_package": source == "model" and analysis is not None,
                        "analysis_package": analysis.get("package") if analysis else None,
                    },
                    "boundary": {
                        "model_sent": any(run["provider"] == "byok" for run in runs),
                        "model_can_approve": False,
                        "model_can_create_reviewer": False,
                        "manual_summary_is_model_product": False,
                        "real_email_sent": False,
                        "screen_reader_tested": False,
                        "wcag_full_audit": False,
                        "identity_authenticated": False,
                        "identity_source": "self_reported_form_input",
                        "separation_basis": "casefolded_requester_reviewer_string_only",
                        "receipt_kind": "sha256_content_digest_for_comparison",
                        "receipt_tamper_proof": False,
                        "receipt_verification": {
                            "method": "canonical JSON SHA-256 over request_digest, policy, status, approvals, analysis, issued_at and boundary",
                            "fields": "request.result.receipt_payload, request.result.receipt",
                        },
                    },
                }
                return self._send(
                    200,
                    json.dumps(payload, ensure_ascii=False, indent=2),
                    "application/json; charset=utf-8",
                )
            match = re.fullmatch(r"/api/requests/([a-f0-9]{12})", path)
            if match:
                item = store.get(match.group(1))
                if not item or item["kind"] != domain.KIND:
                    return self._json(404, {"error": "not_found"})
                return self._json(200, item)
            match = re.fullmatch(r"/api/runs/([a-f0-9]{12})", path)
            if match:
                run = store.get_run(match.group(1))
                if not run:
                    return self._json(404, {"error": "not_found"})
                return self._json(200, run)
            match = re.fullmatch(r"/app/ai/pending/([a-f0-9]{12})", path)
            if match:
                pending = store.get_pending(match.group(1))
                if not pending:
                    return self._send(404, ui.error_page("待确认请求不存在。"))
                item = store.get(pending["request_id"])
                if not item:
                    return self._send(404, ui.error_page("审批请求不存在。"))
                if pending["status"] == "completed":
                    recovered = store.recover_confirmation(pending["id"], pending["request_id"])
                    if recovered and recovered["kind"] == "pending":
                        return self._respond(*_redirect(f"/app/ai/pending/{recovered['pending']['id']}"))
                    if recovered and recovered["kind"] == "run":
                        return self._respond(*_redirect(f"/app/ai/runs/{recovered['run']['id']}"))
                return self._send(200, ui.pending_page(pending, item, error=query.get("error", "")))
            match = re.fullmatch(r"/app/ai/runs/([a-f0-9]{12})", path)
            if match:
                run = store.get_run(match.group(1))
                if not run:
                    return self._send(404, ui.error_page("AI 运行不存在。"))
                item = store.get(run["request_id"])
                if not item:
                    return self._send(404, ui.error_page("审批请求不存在。"))
                return self._send(
                    200,
                    ui.run_page(run, item, message=query.get("ok", ""), error=query.get("error", "")),
                )
            return self._send(404, ui.error_page("页面不存在。"))
        except Exception as exc:  # noqa: BLE001 - last-resort HTTP boundary
            return self._send(500, ui.error_page(str(exc)))

    def do_POST(self) -> None:
        path = urlparse(self.path).path
        store = _store()
        form = self._read_form()
        try:
            if path == "/requests/create":
                item = _approvals().create(form)
                context = store.config_context()
                if context["settings"]["mode"] == "byok" and context["api_key"]:
                    try:
                        outcome = ai.preview(store, item, "generate")
                    except (ValueError, ai.AIError) as exc:
                        return self._respond(
                            *_redirect(f"/app/requests/{item['id']}?error={quote(str(exc))}")
                        )
                    return self._respond(*_redirect(f"/app/ai/pending/{outcome['pending']['id']}"))
                return self._respond(
                    *_redirect(
                        f"/app/requests/{item['id']}?ok="
                        + quote("已创建；配置 BYOK 模型后生成核心审批分析包")
                    )
                )
            match = re.fullmatch(r"/app/requests/([a-f0-9]{12})/act", path)
            if match:
                updated = _approvals().decide(match.group(1), form.get("action", ""), form)
                return self._respond(*_redirect(f"/app/requests/{updated['id']}"))
            match = re.fullmatch(r"/app/requests/([a-f0-9]{12})/memo", path)
            if match:
                updated = _approvals().save_memo(match.group(1), form)
                label = "模型审批分析包已采用" if form.get("run_id") else "手工摘要已保存（非模型）"
                return self._respond(*_redirect(f"/app/requests/{updated['id']}?ok={quote(label)}"))
            match = re.fullmatch(r"/ai/([a-f0-9]{12})/(judge|explain|generate|observe)", path)
            if match:
                item = store.get(match.group(1))
                if not item or item["kind"] != domain.KIND:
                    raise ValueError("审批请求不存在")
                outcome = ai.preview(store, item, match.group(2), form)
                if outcome["kind"] == "run":
                    return self._respond(*_redirect(f"/app/ai/runs/{outcome['run']['id']}"))
                return self._respond(*_redirect(f"/app/ai/pending/{outcome['pending']['id']}"))
            match = re.fullmatch(r"/ai/pending/([a-f0-9]{12})/confirm", path)
            if match:
                pending = store.get_pending(match.group(1))
                if not pending:
                    raise ValueError("待确认请求不存在")
                item = store.get(pending["request_id"])
                if not item:
                    raise ValueError("审批请求不存在")
                outcome = ai.confirm(store, pending, item)
                if outcome["kind"] == "pending":
                    return self._respond(*_redirect(f"/app/ai/pending/{outcome['pending']['id']}"))
                return self._respond(*_redirect(f"/app/ai/runs/{outcome['run']['id']}"))
            match = re.fullmatch(r"/ai/pending/([a-f0-9]{12})/cancel", path)
            if match:
                pending = store.get_pending(match.group(1))
                if not pending:
                    raise ValueError("待确认请求不存在")
                store.cancel_pending(pending["id"], pending["request_id"])
                return self._respond(*_redirect(f"/app/requests/{pending['request_id']}?ok=已取消模型请求"))
            if path == "/settings/ai":
                store.save_settings(form, api_key=form.get("api_key", ""), clear_key=bool(form.get("clear_key")))
                return self._respond(*_redirect("/app/settings/ai?ok=设置已保存"))
            if path == "/settings/test":
                settings = store.get_settings()
                if not settings["api_key_saved"]:
                    raise ValueError("请先保存 API Key")
                model.probe(settings["base_url"], store.get_api_key(), float(settings["timeout_seconds"]))
                return self._respond(*_redirect("/app/settings/ai?ok=连接检查通过"))
        except (ValueError, ai.AIError, model.ModelError) as exc:
            if path.startswith("/ai/pending/"):
                return self._respond(*_redirect(f"{path}?error={quote(str(exc))}"))
            if path.startswith("/app/requests/"):
                ident = path.split("/")[3] if len(path.split("/")) > 3 else ""
                return self._respond(*_redirect(f"/app/requests/{ident}?error={quote(str(exc))}"))
            return self._send(400, ui.error_page(str(exc)))
        except Exception as exc:  # noqa: BLE001 - last-resort HTTP boundary
            return self._send(500, ui.error_page(str(exc)))
        return self._send(404, ui.error_page("路径不存在。"))

    def _respond(self, code: int, body: str, headers: dict[str, str]) -> None:
        data = body.encode("utf-8")
        self.send_response(code)
        for key, value in headers.items():
            self.send_header(key, value)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        if data:
            self.wfile.write(data)

    def log_message(self, fmt: str, *args: object) -> None:
        return


def main(argv: list[str] | None = None) -> None:
    global STORE
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--db", default=None)
    args = parser.parse_args(argv)
    STORE = Store(args.db)
    server = ThreadingHTTPServer(("0.0.0.0", args.port), Handler)
    print(f"{domain.TITLE} running at http://127.0.0.1:{args.port}")
    server.serve_forever()


if __name__ == "__main__":
    main()
