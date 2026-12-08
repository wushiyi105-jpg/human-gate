from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from . import migrations, security

DEFAULT_SETTINGS = {
    "mode": "byok",
    "base_url": "https://api.openai.com/v1",
    "model_name": "gpt-4o-mini",
    "timeout_seconds": 20,
    "max_output_tokens": 900,
    "daily_limit": 20,
}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _digest(value: Any) -> str:
    canonical = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _as_int(value: Any, label: str, low: int, high: int) -> int:
    try:
        parsed = int(str(value).strip())
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{label}必须是整数") from exc
    if not low <= parsed <= high:
        raise ValueError(f"{label}必须在 {low} 到 {high} 之间")
    return parsed


def _public(row: sqlite3.Row) -> dict[str, Any]:
    data = dict(row)
    data["payload"] = json.loads(data["payload"])
    data["result"] = json.loads(data["result"])
    data["approval_version"] = int(data.get("approval_version") or data["result"].get("approval_version", 0))
    return data


class Store:
    def __init__(self, path: str | Path | None = None):
        configured = path or os.environ.get("APP_DB", "data/app.db")
        self.path = Path(configured)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.key_path = self.path.parent / ".human-gate.key"
        self._init()

    def _conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA busy_timeout=5000")
        return conn

    @contextmanager
    def _db(self) -> Iterator[sqlite3.Connection]:
        conn = self._conn()
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def _init(self) -> None:
        with self._db() as conn:
            migrations.migrate(conn)
            conn.commit()

    # ---- records ---------------------------------------------------------
    def save(self, kind: str, payload: dict[str, Any], result: dict[str, Any]) -> dict[str, Any]:
        rid = uuid.uuid4().hex[:12]
        now = _now()
        with self._db() as conn:
            conn.execute(
                "INSERT INTO records (id, kind, payload, result, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (rid, kind, json.dumps(payload, ensure_ascii=False), json.dumps(result, ensure_ascii=False), now, now),
            )
            conn.commit()
        return self.get(rid)

    def update_result(
        self,
        rid: str,
        result: dict[str, Any],
        *,
        expected_version: int,
    ) -> dict[str, Any] | None:
        with self._db() as conn:
            cursor = conn.execute(
                "UPDATE records SET result = ?, updated_at = ?, approval_version = approval_version + 1 "
                "WHERE id = ? AND approval_version = ?",
                (json.dumps(result, ensure_ascii=False), _now(), rid, expected_version),
            )
            conn.commit()
            if cursor.rowcount != 1:
                raise ValueError("审批记录在提交前发生变化，请刷新后重试")
        return self.get(rid)

    def act_request(self, rid: str, action: str, form: dict[str, Any]) -> dict[str, Any]:
        """Read, validate, append the decision, close and write receipt in one write transaction."""
        from . import domain

        conn = self._conn()
        try:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT * FROM records WHERE id = ? AND kind = ?", (rid, domain.KIND)).fetchone()
            if not row:
                raise ValueError("审批请求不存在")
            item = _public(row)
            version = int(item["approval_version"])
            result = domain.act(item, action, form)
            cursor = conn.execute(
                "UPDATE records SET result = ?, updated_at = ?, approval_version = approval_version + 1 "
                "WHERE id = ? AND approval_version = ?",
                (json.dumps(result, ensure_ascii=False), _now(), rid, version),
            )
            if cursor.rowcount != 1:
                raise ValueError("审批记录在提交前发生变化，请刷新后重试")
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
        updated = self.get(rid)
        if not updated:
            raise ValueError("审批请求不存在")
        return updated

    def save_memo_request(self, rid: str, form: dict[str, Any]) -> dict[str, Any]:
        """Explicit manual memo path; never accepts a run id as provenance."""
        from . import domain

        conn = self._conn()
        try:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT * FROM records WHERE id = ? AND kind = ?", (rid, domain.KIND)).fetchone()
            if not row:
                raise ValueError("审批请求不存在")
            item = _public(row)
            version = int(item["approval_version"])
            result = domain.save_manual_memo(item, form)
            cursor = conn.execute(
                "UPDATE records SET result = ?, updated_at = ?, approval_version = approval_version + 1 "
                "WHERE id = ? AND approval_version = ?",
                (json.dumps(result, ensure_ascii=False), _now(), rid, version),
            )
            if cursor.rowcount != 1:
                raise ValueError("审批记录在提交前发生变化，请刷新后重试")
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
        updated = self.get(rid)
        if not updated:
            raise ValueError("审批请求不存在")
        return updated

    def adopt_analysis_request(self, rid: str, form: dict[str, Any]) -> dict[str, Any]:
        """Adopt one validated model run and write its source in one transaction."""
        from . import domain

        conn = self._conn()
        try:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT * FROM records WHERE id = ? AND kind = ?", (rid, domain.KIND)).fetchone()
            if not row:
                raise ValueError("审批请求不存在")
            item = _public(row)
            run_id = str(form.get("run_id", "")).strip()
            run_row = conn.execute(
                "SELECT * FROM ai_runs WHERE id = ? AND request_id = ?", (run_id, rid)
            ).fetchone()
            if not run_row:
                raise ValueError("模型运行不存在或不属于当前审批请求")
            run = dict(run_row)
            try:
                run["input"] = json.loads(run["input"])
                run["output"] = json.loads(run["output"])
            except (TypeError, json.JSONDecodeError) as exc:
                raise ValueError("模型运行输入或输出损坏") from exc
            version = int(item["approval_version"])
            result = domain.adopt_model_memo(item, run, form)
            cursor = conn.execute(
                "UPDATE records SET result = ?, updated_at = ?, approval_version = approval_version + 1 "
                "WHERE id = ? AND approval_version = ?",
                (json.dumps(result, ensure_ascii=False), _now(), rid, version),
            )
            if cursor.rowcount != 1:
                raise ValueError("审批记录在提交前发生变化，请刷新后重试")
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
        updated = self.get(rid)
        if not updated:
            raise ValueError("审批请求不存在")
        return updated

    def get(self, rid: str) -> dict[str, Any] | None:
        with self._db() as conn:
            row = conn.execute("SELECT * FROM records WHERE id = ?", (rid,)).fetchone()
        return _public(row) if row else None

    def list(self, kind: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
        with self._db() as conn:
            if kind:
                rows = conn.execute(
                    "SELECT * FROM records WHERE kind = ? ORDER BY COALESCE(updated_at, created_at) DESC LIMIT ?",
                    (kind, max(1, min(limit, 500))),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM records ORDER BY COALESCE(updated_at, created_at) DESC LIMIT ?",
                    (max(1, min(limit, 500)),),
                ).fetchall()
        return [_public(row) for row in rows]

    def dashboard(self) -> dict[str, int]:
        items = self.list(limit=500)
        return {
            "requests": len(items),
            "pending": sum(1 for item in items if item["result"].get("status") == "pending"),
            "review": sum(1 for item in items if item["result"].get("status") == "review"),
            "approved": sum(1 for item in items if item["result"].get("status") == "approved"),
            "rejected": sum(1 for item in items if item["result"].get("status") == "rejected"),
        }

    # ---- settings --------------------------------------------------------
    def _settings_from_raw(self, raw: dict[str, str]) -> tuple[dict[str, Any], str]:
        values: dict[str, Any] = dict(DEFAULT_SETTINGS)
        for key in DEFAULT_SETTINGS:
            if key in raw:
                values[key] = raw[key]
        for key in ("timeout_seconds", "max_output_tokens", "daily_limit"):
            values[key] = int(values[key])
        values["settings_generation"] = int(raw.get("settings_generation", "0") or 0)
        ciphertext = raw.get("api_key_ciphertext", "")
        api_key = security.decrypt_secret(ciphertext, self.key_path) if ciphertext else ""
        values["api_key_saved"] = bool(ciphertext)
        values["api_key_fingerprint"] = hashlib.sha256(api_key.encode("utf-8")).hexdigest()[:12] if ciphertext else ""
        return values, api_key

    def _settings_raw(self, conn: sqlite3.Connection | None = None) -> dict[str, str]:
        if conn is not None:
            rows = conn.execute("SELECT key, value FROM settings").fetchall()
        else:
            with self._db() as own:
                rows = own.execute("SELECT key, value FROM settings").fetchall()
        return {row["key"]: row["value"] for row in rows}

    def get_settings(self) -> dict[str, Any]:
        values, _ = self._settings_from_raw(self._settings_raw())
        return values

    def config_context(self) -> dict[str, Any]:
        """Read settings once and derive one consistent display/send context.

        The same object is used for the confirmation preview, the request body
        persisted with the pending row and the configuration digest. A later
        settings write therefore cannot make the page describe one endpoint
        while the stored request targets another.
        """
        raw = self._settings_raw()
        settings, api_key = self._settings_from_raw(raw)
        snapshot = self._config_snapshot_from_settings(settings)
        return {
            "settings": settings,
            "api_key": api_key,
            "config_snapshot": snapshot,
            "config_digest": _digest(snapshot),
        }

    def save_settings(
        self,
        values: dict[str, Any],
        *,
        api_key: str = "",
        clear_key: bool = False,
    ) -> dict[str, Any]:
        mode = str(values.get("mode", "local")).strip()
        if mode not in {"local", "byok"}:
            raise ValueError("模式只能是 local 或 byok")
        base_url = str(values.get("base_url", DEFAULT_SETTINGS["base_url"])).strip()
        if not base_url.startswith(("http://", "https://")):
            raise ValueError("模型端点必须以 http:// 或 https:// 开头")
        model_name = str(values.get("model_name", DEFAULT_SETTINGS["model_name"])).strip()
        if len(model_name) > 120:
            raise ValueError("模型名不能超过 120 个字符")
        timeout_seconds = _as_int(values.get("timeout_seconds", 20), "超时", 1, 60)
        max_output_tokens = _as_int(values.get("max_output_tokens", 900), "输出 tokens", 64, 4000)
        daily_limit = _as_int(values.get("daily_limit", 20), "每日请求上限", 1, 200)
        if mode == "byok" and not model_name:
            raise ValueError("BYOK 模式必须填写模型名")
        with self._db() as conn:
            raw = self._settings_raw(conn)
            existing_key = bool(raw.get("api_key_ciphertext", ""))
            if mode == "byok" and (clear_key or not (existing_key or api_key.strip())):
                raise ValueError("BYOK 模式需要保存 API Key")
            generation = int(raw.get("settings_generation", "0") or 0) + 1
            updates: dict[str, str] = {
                "mode": mode,
                "base_url": base_url.rstrip("/"),
                "model_name": model_name,
                "timeout_seconds": str(timeout_seconds),
                "max_output_tokens": str(max_output_tokens),
                "daily_limit": str(daily_limit),
                "settings_generation": str(generation),
            }
            if clear_key:
                updates["api_key_ciphertext"] = ""
            elif api_key.strip():
                updates["api_key_ciphertext"] = security.encrypt_secret(api_key.strip(), self.key_path)
            for key, value in updates.items():
                conn.execute(
                    "INSERT INTO settings (key, value, updated_at) VALUES (?, ?, ?) "
                    "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
                    (key, value, _now()),
                )
            conn.commit()
        return self.get_settings()

    def get_api_key(self) -> str:
        values, api_key = self._settings_from_raw(self._settings_raw())
        if values["api_key_saved"]:
            return api_key
        return ""

    def config_snapshot(self) -> dict[str, Any]:
        settings = self.get_settings()
        return {
            "mode": settings["mode"],
            "base_url": settings["base_url"],
            "model_name": settings["model_name"],
            "timeout_seconds": settings["timeout_seconds"],
            "max_output_tokens": settings["max_output_tokens"],
            "daily_limit": settings["daily_limit"],
            "key_fingerprint": settings["api_key_fingerprint"],
            "settings_generation": settings["settings_generation"],
        }

    def _config_snapshot_from_settings(self, settings: dict[str, Any]) -> dict[str, Any]:
        return {
            "mode": settings["mode"],
            "base_url": settings["base_url"],
            "model_name": settings["model_name"],
            "timeout_seconds": settings["timeout_seconds"],
            "max_output_tokens": settings["max_output_tokens"],
            "daily_limit": settings["daily_limit"],
            "key_fingerprint": settings["api_key_fingerprint"],
            "settings_generation": settings["settings_generation"],
        }

    def config_digest(self) -> str:
        return _digest(self.config_snapshot())

    def key_fingerprint(self) -> str:
        return self.get_settings()["api_key_fingerprint"]

    # ---- pending confirmations ------------------------------------------
    def _insert_pending(
        self,
        conn: sqlite3.Connection,
        rid: str,
        *,
        request_id: str,
        capability: str,
        payload: dict[str, Any],
        messages: list[dict[str, str]],
        preview: str,
        request: dict[str, Any],
        request_digest: str,
        config_digest: str,
        send_digest: str,
        request_snapshot: dict[str, Any],
        config_snapshot: dict[str, Any],
        approval_version: int = 0,
        step: int = 0,
        tool_history: list[dict[str, Any]] | None = None,
        previous_pending_id: str = "",
        ttl_seconds: int = 600,
    ) -> None:
        now = datetime.now(timezone.utc)
        expires = now + timedelta(seconds=ttl_seconds)
        conn.execute(
            "INSERT INTO ai_pending ("
            "id, request_id, capability, payload, messages, preview, request_json, provider, model, "
            "status, error, created_at, expires_at, request_digest, config_digest, send_digest, "
            "request_snapshot, config_snapshot, attempted_at, step, tool_history, approval_version, "
            "claim_token, run_id, previous_pending_id, next_pending_id"
            ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', '', ?, ?, ?, ?, ?, ?, ?, NULL, ?, ?, ?, '', '', ?, '')",
            (
                rid,
                request_id,
                capability,
                json.dumps(payload, ensure_ascii=False),
                json.dumps(messages, ensure_ascii=False),
                preview,
                json.dumps(request, ensure_ascii=False),
                "byok",
                request["model"],
                now.isoformat(timespec="seconds"),
                expires.isoformat(timespec="seconds"),
                request_digest,
                config_digest,
                send_digest,
                json.dumps(request_snapshot, ensure_ascii=False),
                json.dumps(config_snapshot, ensure_ascii=False),
                int(step),
                json.dumps(tool_history or [], ensure_ascii=False),
                int(approval_version),
                previous_pending_id,
            ),
        )

    def create_pending(
        self,
        *,
        request_id: str,
        capability: str,
        payload: dict[str, Any],
        messages: list[dict[str, str]],
        preview: str,
        request: dict[str, Any],
        request_digest: str,
        config_digest: str,
        send_digest: str,
        request_snapshot: dict[str, Any],
        config_snapshot: dict[str, Any],
        approval_version: int = 0,
        step: int = 0,
        tool_history: list[dict[str, Any]] | None = None,
        ttl_seconds: int = 600,
    ) -> dict[str, Any]:
        rid = uuid.uuid4().hex[:12]
        with self._db() as conn:
            self._insert_pending(
                conn,
                rid,
                request_id=request_id,
                capability=capability,
                payload=payload,
                messages=messages,
                preview=preview,
                request=request,
                request_digest=request_digest,
                config_digest=config_digest,
                send_digest=send_digest,
                request_snapshot=request_snapshot,
                config_snapshot=config_snapshot,
                approval_version=approval_version,
                step=step,
                tool_history=tool_history,
                ttl_seconds=ttl_seconds,
            )
            conn.commit()
        return self.get_pending(rid, request_id)

    def get_pending(self, rid: str, request_id: str | None = None) -> dict[str, Any] | None:
        with self._db() as conn:
            if request_id:
                row = conn.execute(
                    "SELECT * FROM ai_pending WHERE id = ? AND request_id = ?", (rid, request_id)
                ).fetchone()
            else:
                row = conn.execute("SELECT * FROM ai_pending WHERE id = ?", (rid,)).fetchone()
        if not row:
            return None
        data = dict(row)
        for field in ("payload", "messages", "request_json", "request_snapshot", "config_snapshot", "tool_history"):
            data[field] = json.loads(data[field])
        data["step"] = int(data.get("step") or 0)
        data["approval_version"] = int(data.get("approval_version") or 0)
        return data

    def _mark_pending(self, conn: sqlite3.Connection, rid: str, status: str, error: str) -> None:
        conn.execute(
            "UPDATE ai_pending SET status=?, error=?, finished_at=?, claim_token='' WHERE id=?",
            (status, error[:1000], _now(), rid),
        )

    def remote_attempts_today(self) -> int:
        today = datetime.now(timezone.utc).date().isoformat()
        with self._db() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS count FROM ai_pending "
                "WHERE provider = 'byok' AND attempted_at IS NOT NULL AND substr(attempted_at, 1, 10) = ?",
                (today,),
            ).fetchone()
        return int(row["count"] if row else 0)

    def claim_pending(
        self,
        rid: str,
        request_id: str,
        daily_limit: int | None = None,
        *,
        request_digest: str,
        config_digest: str | None = None,
        send_digest: str,
        approval_version: int | None = None,
    ) -> dict[str, Any]:
        """Atomically bind the pending request to the current config, Key, approval version and budget."""
        from . import domain

        conn = self._conn()
        try:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT * FROM ai_pending WHERE id = ? AND request_id = ?", (rid, request_id)
            ).fetchone()
            if not row:
                raise ValueError("待确认请求不存在")
            if row["status"] != "pending":
                raise ValueError(f"待确认请求状态为 {row['status']}，不能重复确认")
            if row["expires_at"] < _now():
                self._mark_pending(conn, rid, "expired", "待确认请求已过期")
                conn.commit()
                raise ValueError("待确认请求已过期，请重新生成")
            record = conn.execute(
                "SELECT * FROM records WHERE id = ? AND kind = ?", (request_id, domain.KIND)
            ).fetchone()
            if not record:
                raise ValueError("审批请求不存在")
            raw_settings = self._settings_raw(conn)
            settings, api_key = self._settings_from_raw(raw_settings)
            current_config = self._config_snapshot_from_settings(settings)
            current_config_digest = _digest(current_config)
            current_version = int(record["approval_version"] or 0)
            pending_version = int(row["approval_version"] or 0)
            try:
                pending_request = json.loads(row["request_json"])
                pending_messages = json.loads(row["messages"])
                pending_snapshot = json.loads(row["request_snapshot"])
                pending_config = json.loads(row["config_snapshot"])
            except (TypeError, json.JSONDecodeError) as exc:
                self._mark_pending(conn, rid, "stale", "待确认请求内容损坏")
                conn.commit()
                raise ValueError("待确认请求内容损坏，请重新生成") from exc
            if not isinstance(pending_request, dict) or not isinstance(pending_config, dict):
                self._mark_pending(conn, rid, "stale", "待确认请求结构损坏")
                conn.commit()
                raise ValueError("待确认请求结构损坏，请重新生成")  # noqa: TRY004
            from . import model as model_module

            reasons = []
            if row["request_digest"] != request_digest:
                reasons.append("审批请求内容")
            if pending_snapshot != domain.snapshot(json.loads(record["result"])):
                reasons.append("审批快照")
            if row["config_digest"] != current_config_digest:
                reasons.append("模型配置或 Key")
            if config_digest is not None and config_digest != current_config_digest:
                reasons.append("确认时配置")
            if pending_config != current_config:
                reasons.append("持久化配置快照")
            if pending_config.get("settings_generation") != settings["settings_generation"]:
                reasons.append("配置代际")
            if pending_config.get("key_fingerprint") != settings["api_key_fingerprint"]:
                reasons.append("Key 指纹")
            if row["send_digest"] != send_digest:
                reasons.append("发送内容")
            if row["send_digest"] != domain.digest(pending_messages):
                reasons.append("持久化发送内容")
            if pending_request.get("messages") != pending_messages:
                reasons.append("发送消息")
            if pending_request.get("endpoint") != model_module.endpoint(settings["base_url"]):
                reasons.append("目标端点")
            if pending_request.get("model") != settings["model_name"]:
                reasons.append("目标模型")
            try:
                request_max_tokens = int(pending_request.get("max_tokens"))
            except (TypeError, ValueError):
                reasons.append("输出上限")
            else:
                if request_max_tokens != int(settings["max_output_tokens"]):
                    reasons.append("输出上限")
            try:
                request_timeout = int(pending_request.get("timeout"))
            except (TypeError, ValueError):
                reasons.append("超时参数")
            else:
                if request_timeout != int(settings["timeout_seconds"]):
                    reasons.append("超时参数")
            if pending_version != current_version or record["approval_version"] != current_version:
                reasons.append("审批版本")
            if approval_version is not None and approval_version != current_version:
                reasons.append("审批版本")
            if reasons:
                self._mark_pending(conn, rid, "stale", "确认前发生变化：" + "、".join(dict.fromkeys(reasons)))
                conn.commit()
                raise ValueError("审批请求、配置或发送内容已变化，原确认作废")
            today = datetime.now(timezone.utc).date().isoformat()
            count = conn.execute(
                "SELECT COUNT(*) AS count FROM ai_pending "
                "WHERE provider='byok' AND attempted_at IS NOT NULL AND substr(attempted_at,1,10)=?",
                (today,),
            ).fetchone()["count"]
            limit = int(settings["daily_limit"] if daily_limit is None else daily_limit)
            if int(count) >= limit:
                raise ValueError("今日 BYOK 请求次数已达上限")
            now = _now()
            token = uuid.uuid4().hex
            cursor = conn.execute(
                "UPDATE ai_pending SET status='running', started_at=?, attempted_at=?, claim_token=? "
                "WHERE id=? AND status='pending'",
                (now, now, token, rid),
            )
            if cursor.rowcount != 1:
                raise ValueError("待确认请求已被其他确认领取")
            conn.commit()
            claimed = dict(row)
            claimed["status"] = "running"
            claimed["started_at"] = now
            claimed["attempted_at"] = now
            claimed["claim_token"] = token
            claimed["api_key"] = api_key
            claimed["settings"] = settings
            claimed["config_snapshot"] = current_config
            claimed["config_digest"] = current_config_digest
            claimed["approval_version"] = pending_version
            for field in ("payload", "messages", "request_json", "request_snapshot", "tool_history"):
                claimed[field] = json.loads(claimed[field])
            claimed["step"] = int(claimed.get("step") or 0)
            return claimed
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _assert_claim_current(
        self,
        conn: sqlite3.Connection,
        claimed: dict[str, Any],
    ) -> None:
        from . import domain

        row = conn.execute("SELECT * FROM ai_pending WHERE id=?", (claimed["id"],)).fetchone()
        if not row or row["status"] != "running" or row["claim_token"] != claimed["claim_token"]:
            raise ValueError("模型请求已被取消、重复确认或状态已变化")
        record = conn.execute(
            "SELECT * FROM records WHERE id=? AND kind=?", (claimed["request_id"], domain.KIND)
        ).fetchone()
        if not record:
            raise ValueError("审批请求已不存在")
        raw_settings = self._settings_raw(conn)
        settings, _ = self._settings_from_raw(raw_settings)
        current_config_digest = _digest(self._config_snapshot_from_settings(settings))
        if current_config_digest != claimed["config_digest"]:
            raise ValueError("模型配置或 Key 在模型返回前发生变化，结果未写入")
        if int(record["approval_version"] or 0) != int(claimed["approval_version"]):
            raise ValueError("审批状态在模型返回前发生变化，结果未写入")

    def finish_pending(
        self,
        claimed: dict[str, Any],
        output: dict[str, Any],
        *,
        model: str,
        latency_ms: int,
        input_tokens: int,
        output_tokens: int,
    ) -> dict[str, Any]:
        conn = self._conn()
        try:
            conn.execute("BEGIN IMMEDIATE")
            try:
                self._assert_claim_current(conn, claimed)
            except ValueError as exc:
                # Only the exact running claim may transition to superseded.
                # A late or duplicate completion must not overwrite a completed
                # row, nor a different valid claim that now owns the token.
                conn.execute(
                    "UPDATE ai_pending SET status='superseded', error=?, finished_at=?, claim_token='' "
                    "WHERE id=? AND status='running' AND claim_token=?",
                    (str(exc)[:1000], _now(), claimed["id"], claimed["claim_token"]),
                )
                conn.commit()
                raise
            run_id = uuid.uuid4().hex[:12]
            conn.execute(
                "INSERT INTO ai_runs (id, request_id, capability, input, output, provider, model, "
                "latency_ms, input_tokens, output_tokens, created_at) "
                "VALUES (?, ?, ?, ?, ?, 'byok', ?, ?, ?, ?, ?)",
                (
                    run_id,
                    claimed["request_id"],
                    claimed["capability"],
                    json.dumps(claimed["payload"], ensure_ascii=False),
                    json.dumps(output, ensure_ascii=False),
                    model,
                    max(0, latency_ms),
                    max(0, input_tokens),
                    max(0, output_tokens),
                    _now(),
                ),
            )
            cursor = conn.execute(
                "UPDATE ai_pending SET status='completed', finished_at=?, claim_token='', run_id=?, "
                "next_pending_id='' WHERE id=? AND status='running' AND claim_token=?",
                (_now(), run_id, claimed["id"], claimed["claim_token"]),
            )
            if cursor.rowcount != 1:
                raise ValueError("模型请求已被取消或重复确认，结果未写入")
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
        run = self.get_run(run_id)
        if not run:
            raise ValueError("AI 运行写入失败")
        return run

    def finish_pending_and_create_next(
        self,
        claimed: dict[str, Any],
        output: dict[str, Any],
        *,
        model: str,
        latency_ms: int,
        input_tokens: int,
        output_tokens: int,
        next_pending: dict[str, Any],
    ) -> dict[str, Any]:
        """Commit the completed step, its run and the next confirmation in one transaction.

        A crash before the commit leaves the claim running with no run and no next
        pending; a crash after the commit leaves a completed row which points at
        both its run and the durable next pending.  The latter is recovered through
        ``recover_confirmation`` without sending the model again.
        """
        next_id = uuid.uuid4().hex[:12]
        conn = self._conn()
        try:
            conn.execute("BEGIN IMMEDIATE")
            try:
                self._assert_claim_current(conn, claimed)
            except ValueError as exc:
                conn.execute(
                    "UPDATE ai_pending SET status='superseded', error=?, finished_at=?, claim_token='' "
                    "WHERE id=? AND status='running' AND claim_token=?",
                    (str(exc)[:1000], _now(), claimed["id"], claimed["claim_token"]),
                )
                conn.commit()
                raise
            run_id = uuid.uuid4().hex[:12]
            conn.execute(
                "INSERT INTO ai_runs (id, request_id, capability, input, output, provider, model, "
                "latency_ms, input_tokens, output_tokens, created_at) "
                "VALUES (?, ?, ?, ?, ?, 'byok', ?, ?, ?, ?, ?)",
                (
                    run_id,
                    claimed["request_id"],
                    claimed["capability"],
                    json.dumps(claimed["payload"], ensure_ascii=False),
                    json.dumps(output, ensure_ascii=False),
                    model,
                    max(0, latency_ms),
                    max(0, input_tokens),
                    max(0, output_tokens),
                    _now(),
                ),
            )
            cursor = conn.execute(
                "UPDATE ai_pending SET status='completed', finished_at=?, claim_token='', run_id=?, "
                "next_pending_id=? WHERE id=? AND status='running' AND claim_token=?",
                (_now(), run_id, next_id, claimed["id"], claimed["claim_token"]),
            )
            if cursor.rowcount != 1:
                raise ValueError("模型请求已被取消或重复确认，结果未写入")
            self._insert_pending(
                conn,
                next_id,
                previous_pending_id=claimed["id"],
                **next_pending,
            )
            conn.commit()
        except Exception as exc:
            conn.rollback()
            # Release the claim so a failed step cannot leave a permanently
            # running row.  The external response was not durable, so the user
            # must start a fresh preview; this path never creates a second next
            # pending or overwrites a completed run.
            try:
                conn.execute("BEGIN IMMEDIATE")
                conn.execute(
                    "UPDATE ai_pending SET status='failed', error=?, finished_at=?, claim_token='' "
                    "WHERE id=? AND status='running' AND claim_token=?",
                    (f"步骤提交失败：{str(exc)[:900]}", _now(), claimed["id"], claimed["claim_token"]),
                )
                conn.commit()
            except sqlite3.Error:
                conn.rollback()
            raise
        finally:
            conn.close()
        run = self.get_run(run_id)
        pending = self.get_pending(next_id, claimed["request_id"])
        if not run or not pending:
            raise ValueError("AI 步骤写入失败")
        return {"run": run, "pending": pending}

    def recover_confirmation(self, rid: str, request_id: str) -> dict[str, Any] | None:
        """Resolve a completed step to its durable next confirmation or terminal run.

        Following ``next_pending_id`` is idempotent: a browser retry, a process
        restart, or a second tab lands on the same next pending (or the same
        terminal run) without calling the model again.
        """
        current = rid
        seen: set[str] = set()
        while current and current not in seen:
            seen.add(current)
            with self._db() as conn:
                row = conn.execute(
                    "SELECT id, status, run_id, next_pending_id FROM ai_pending "
                    "WHERE id=? AND request_id=?",
                    (current, request_id),
                ).fetchone()
            if not row:
                return None
            if row["status"] == "completed":
                if row["next_pending_id"]:
                    current = row["next_pending_id"]
                    continue
                if row["run_id"]:
                    run = self.get_run(row["run_id"])
                    if run:
                        return {"kind": "run", "run": run}
                return None
            if row["status"] == "pending":
                pending = self.get_pending(current, request_id)
                return {"kind": "pending", "pending": pending} if pending else None
            if row["status"] == "running":
                raise ValueError("下一步正在执行，请稍后刷新")
            return None
        return None

    def fail_pending(self, rid: str, error: str, token: str = "") -> None:
        with self._db() as conn:
            if token:
                conn.execute(
                    "UPDATE ai_pending SET status='failed', error=?, finished_at=?, claim_token='' "
                    "WHERE id=? AND status='running' AND claim_token=?",
                    (error[:1000], _now(), rid, token),
                )
            else:
                conn.execute(
                    "UPDATE ai_pending SET status='failed', error=?, finished_at=? WHERE id=?",
                    (error[:1000], _now(), rid),
                )
            conn.commit()

    def cancel_pending(self, rid: str, request_id: str) -> bool:
        with self._db() as conn:
            cursor = conn.execute(
                "UPDATE ai_pending SET status='cancelled', finished_at=? "
                "WHERE id=? AND request_id=? AND status='pending'",
                (_now(), rid, request_id),
            )
            conn.commit()
            return cursor.rowcount == 1

    def list_pending(self, request_id: str, limit: int = 10) -> list[dict[str, Any]]:
        with self._db() as conn:
            rows = conn.execute(
                "SELECT id FROM ai_pending WHERE request_id = ? AND status='pending' "
                "ORDER BY created_at DESC LIMIT ?",
                (request_id, max(1, min(limit, 50))),
            ).fetchall()
        return [item for row in rows if (item := self.get_pending(row["id"], request_id))]

    # ---- AI runs ---------------------------------------------------------
    def save_run(
        self,
        request_id: str,
        capability: str,
        payload: dict[str, Any],
        output: dict[str, Any],
        *,
        provider: str = "local",
        model: str = "",
        latency_ms: int = 0,
        input_tokens: int = 0,
        output_tokens: int = 0,
    ) -> dict[str, Any]:
        rid = uuid.uuid4().hex[:12]
        with self._db() as conn:
            conn.execute(
                "INSERT INTO ai_runs (id, request_id, capability, input, output, provider, model, "
                "latency_ms, input_tokens, output_tokens, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    rid,
                    request_id,
                    capability,
                    json.dumps(payload, ensure_ascii=False),
                    json.dumps(output, ensure_ascii=False),
                    provider,
                    model,
                    max(0, latency_ms),
                    max(0, input_tokens),
                    max(0, output_tokens),
                    _now(),
                ),
            )
            conn.commit()
        return self.get_run(rid)

    def get_run(self, rid: str) -> dict[str, Any] | None:
        with self._db() as conn:
            row = conn.execute("SELECT * FROM ai_runs WHERE id = ?", (rid,)).fetchone()
        if not row:
            return None
        data = dict(row)
        data["input"] = json.loads(data["input"])
        data["output"] = json.loads(data["output"])
        return data

    def list_runs(self, request_id: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        with self._db() as conn:
            if request_id:
                rows = conn.execute(
                    "SELECT * FROM ai_runs WHERE request_id = ? ORDER BY created_at DESC LIMIT ?",
                    (request_id, max(1, min(limit, 200))),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM ai_runs ORDER BY created_at DESC LIMIT ?",
                    (max(1, min(limit, 200)),),
                ).fetchall()
        result = []
        for row in rows:
            data = dict(row)
            data["input"] = json.loads(data["input"])
            data["output"] = json.loads(data["output"])
            result.append(data)
        return result

    def run_counts(self) -> dict[str, int]:
        with self._db() as conn:
            rows = conn.execute("SELECT provider, COUNT(*) AS count FROM ai_runs GROUP BY provider").fetchall()
        data = {row["provider"]: int(row["count"]) for row in rows}
        data["total"] = sum(data.values())
        return data
