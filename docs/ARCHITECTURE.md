# 架构

## 运行路径

浏览器 → `app/server.py`（路由与表单）→ `app/domain.py`（风险、会签、回执纯规则）→ `app/store.py`（SQLite 事务）→ HTML/JSON。

AI 路径：页面 → `app/ai.py`（快照、摘要绑定、确认）→ `app/model.py`（OpenAI 兼容适配器）→ 结构化 JSON → 本机解析与落档。

## 模块

| 模块 | 责任 |
| --- | --- |
| `app/domain.py` | 审批请求校验、风险政策、会签、职责分离、检查项、回执、本地四能力 |
| `app/store.py` | 记录、设置、pending、AI run、预算计数、Key 密文 |
| `app/migrations.py` | schema 1→2 原地迁移，不删旧 `records` |
| `app/security.py` | AES-GCM BYOK 加密；密钥文件数据库同目录，可由环境变量覆盖 |
| `app/model.py` | Chat Completions 请求、连接检查、拒绝重定向、1 MiB 上限 |
| `app/ai.py` | 四能力消息、预览、摘要校验、确认、结果 schema 解析 |
| `app/ui.py` | 本地设计系统与页面组件 |
| `app/server.py` | HTTP 路由、表单、导出、错误边界 |
| `scripts/ui_evidence.py` | CI 合成 HTTP + Chromium 证据 |

## 数据

- `records(id, kind, payload, result, created_at, updated_at)`
- `ai_runs(id, request_id, capability, input, output, provider, model, latency_ms, tokens, created_at)`
- `ai_pending(id, request_id, capability, payload, messages, preview, request_json, status, expires_at, request_digest, config_digest, send_digest, snapshots, attempted_at)`
- `settings(key, value, updated_at)`
- `schema_migrations(version, applied_at)`

请求结果中的 `approvals` 是人工决定的追加记录；一旦 `approved/rejected` 不再允许新决定。回执对请求摘要、政策、全部决定与关闭时间做 canonical JSON 哈希。

## 关键边界

- 模型不直接访问数据库，不拥有状态迁移函数，不返回审批回执。
- 待确认请求在 `BEGIN IMMEDIATE` 中校验状态、过期、请求摘要、配置摘要、发送摘要和 UTC 日预算。
- 观察能力把 `read_request`、`read_policy`、`read_approvals`、可选 `read_execution_receipt` 作为只读工具结果随请求发送；下一步与缺项由本机重算。
- 没有真实邮件发送、SSO、多租户或后台驻留调度。
