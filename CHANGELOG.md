# Changelog

## 0.4.1 — 2026-12-08

- 补 HG-MC1 证据：同一业务输入创建两个互相独立的审批请求，合成 BYOK HTTP 模型对两次 `generate` 返回实质不同的风险发现、待核验事项和摘要；两个请求分别经新建预览、确认、`/memo` 采用和双人会签，导出两条正式记录。
- 测试断言两条审批记录的 `request_digest` 相同但 `run_id`、`package_digest`、风险发现、待核验事项和采用摘要不同；每条记录的 `memo_source=model`、`formal_model_package=true`，导出/回执的包摘要与各自 run 的 `_meta.package_digest` 一致，分析绑定各自请求摘要与采用前审批版本。
- UI 证据扩展到 21 张 PNG + 2 份导出 JSON + manifest；新增第二请求核心运行、第二导出截图，并在 manifest 写入 `dual_model_packages` 对照。
- 版本升为 0.4.1；0.4.0 的模型主路径、75×2 JUnit、wheel 与 19 PNG 证据保留，不移动旧 tag。

## 0.4.0 — 2026-12-08

- 核心模型主路径：审批分析包由 BYOK 模型生成，结构化包含风险级别与理由、至少 3 条风险发现、至少 3 条待核验事项、至少 200 字可采用摘要、检查清单与建议说明。
- 新建入口：已保存 BYOK Key 时，新建审批后自动进入分析包外发预览；没有 Key 时核心任务明确不可用，不用 local 规则静默生成正式包。
- 采用原子性：`adopt_analysis_request` 在 `BEGIN IMMEDIATE` 内核验 run 所属请求、`generate` 能力、`byok` provider、输入快照、请求摘要、审批版本、发送摘要与输出包摘要，再以 `approval_version` 条件更新；失败整笔回滚。
- 来源可追溯：请求结果保存 `analysis`、`analysis_digest`、`memo_source=model`、模型名与 run；用户编辑摘要标记 `edited=true`，但保留原包与包摘要；导出增加 `provenance` 与 `analysis_ref`。
- 手工路径：手工摘要使用独立入口与 `memo_source=manual`，不会获得模型来源；旧手工记录不批量改写。
- 默认模式改为 BYOK；判断、解释、观察仍可在 local 下作为辅助使用。
- 版本统一为 0.4.0，同步 `app/__init__.py`、`domain.VERSION`、`pyproject.toml`、页面、README 与能力文档。
- 保留 HG-R1/R3/R2a/R5a、HG-R4a 与 HG-R4b 已核结果，不移动旧 tag。

## 0.3.2 — 2026-12-07

- HG-R4b 恢复：观察能力的“完成当前步骤 + 写入 run + 创建下一步 pending”改为同一 `BEGIN IMMEDIATE` 事务，杜绝上一步已提交而下一步缺失的窗口。
- schema 升至 4：`ai_pending` 增加 `run_id`、`previous_pending_id`、`next_pending_id`；完成行持久指向本次 run 和下一步确认。
- 幂等恢复：重复点击、浏览器重试、进程重启或并发恢复沿 `next_pending_id` 返回同一 pending/同一终态 run，不再次调用模型；旧 GET 待确认链接自动续接到下一步。
- 故障注入：确定性测试覆盖下一步插入失败时 run/下一步/完成态全部回滚、进程重启恢复、并发恢复，以及配置或审批版本变化时下一步作废且零外发。
- 版本升为 0.3.2；保留 HG-R1/R3/R2a/R5a 与 HG-R4a 已核结果，不移动旧 tag。

## 0.3.1 — 2026-12-07

- 审批并发补证：摘要与关闭同时发起、批准与拒绝同时发起、同角色竞争均断言每个成功操作、决定列表、终态和回执一致；关闭后迟到摘要不改版本或回执。
- 授权快照：预览只读取一次配置上下文，展示、请求体、配置摘要与持久化快照同源；确认时逐字段校验审批快照、消息、端点、模型、参数、Key 指纹和单调代际。
- 迟到终态：`finish_pending` 只在仍属本次 running token 时条件转为 `superseded`；重复完成、旧 token 和已终态记录不会被覆盖。
- 观察分支：合成模型按收到的工具结果选择不同下一步，两步均需逐次确认；未登记工具被拒绝。
- 工程边界：新增 `ports.py`、`adapters.py`、`use_cases.py`，以存储/模型端口和 SQLite/HTTP 适配器驱动审批与确认用例，假端口测试在远端 CI 运行。
- 版本升为 0.3.1；旧 0.3.0 证据和报告保留，不移动旧 tag。

## 0.3.0 — 2026-12-07

- 高风险会签改为必需角色集合校验：security 与 owner 必须分别由不同审批人批准，两名同角色不再能关闭。
- 审批读取、政策校验、追加决定、关闭与回执改为同一 `BEGIN IMMEDIATE` 事务，并以 `approval_version` 条件更新；摘要保存不能覆盖已关闭回执。
- 待确认模型请求绑定配置代际、Key 指纹、审批版本与发送摘要；模型返回后用 claim token 条件化写入 run 和终态。
- 观察能力改为有界逐次确认：模型每一步选择一个登记只读工具或 finish，页面单独确认，最多 4 步。
- 身份与回执边界写清：表单自填身份不构成认证，SHA-256 回执是内容摘要而非防篡改签名；导出附复核字段。
- UI 证据扩展到 16 项：768 宽、键盘焦点与主流程、逐步确认、移动导出；使用本机合成 HTTP 模型并标记 `synthetic_model_sent=true`。


## 0.2.0 — 2026-12-07

- 升级为完整人工审批工作台：落地页、决策台、请求列表、新建、详情、AI 记录、模型设置、待确认与帮助页。
- 领域加入低/中/高风险策略、双人会签、申请审批分离、重复会签拦截、拒绝理由与 SHA-256 请求回执。
- SQLite schema 升至 2：保留 `records` 并新增 `updated_at`、`ai_runs`、`ai_pending`、`settings` 和版本迁移表。
- 加入 BYOK AES-GCM Key 存储、OpenAI 兼容模型适配、重定向拒绝、响应上限与每日预算。
- 加入判断、解释、生成、观察四项能力；观察使用只读业务工具结果并由本机重算下一步。
- 加入请求 JSON 导出、审批摘要保存、10 张浏览器证据与五 job CI。

## 0.1.0 — 2026-12-05

- 最小审批切片：创建请求、批准/拒绝、SQLite 持久化、最小 HTTP 页面与双版本 CI。
