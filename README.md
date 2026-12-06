# Human Gate

高风险客户沟通的人工审批闸门。

把智能体准备执行的外部动作集中到一张决策台：按风险生成会签路线，记录每个批准或拒绝，关闭时封存可复核的请求回执。

## 0.2.0 已实现

- 真实业务对象：客户邮件批量发送审批，含动作、申请人、触达人数、模板版本、风险、上下文与核验依据。
- 风险策略：低风险 1 位运营、中风险 1 位复核人、高风险安全与业务负责人双人会签。
- 职责分离：申请人不能批准自己，同一审批人不能重复会签，拒绝必须填写理由。
- 不可篡改回执：请求摘要、政策、全部决定与关闭时间组成 SHA-256 回执。
- 完整工作台：公开落地页、决策台、请求列表与筛选、新建、详情、AI 记录、模型设置、待确认、帮助。
- 四项模型能力：判断、解释、生成审批摘要、观察下一步；默认本地规则，可选 BYOK。
- BYOK 安全：AES-GCM 服务端加密，页面只显示保存状态与指纹，确认后才会发送；拒绝重定向，响应上限 1 MiB。
- 证据化工程：SQLite schema 1→2 迁移、固定版本依赖、五 job CI、两版 JUnit、wheel 与 10 张浏览器截图。

## 本地运行

```bash
uv sync --locked
uv run python -m app.cli demo
uv run python -m app.cli serve --port 8080
```

打开 `http://127.0.0.1:8080`。默认数据库 `data/app.db`，可用 `--db` 或 `APP_DB` 指定。

## 页面

| 页面 | 路径 |
| --- | --- |
| 公开落地页 | `/` |
| 决策台 | `/app` |
| 审批请求列表 | `/app/requests` |
| 新建审批 | `/app/requests/new` |
| 审批详情与结果 | `/app/requests/{id}` |
| AI 记录 | `/app/ai` |
| 模型设置 | `/app/settings/ai` |
| 待确认模型请求 | `/app/ai/pending/{id}` |
| AI 运行详情 | `/app/ai/runs/{id}` |
| 帮助与边界 | `/help` |

## 四项模型能力

同一个审批请求串起四项能力：

1. **判断**：结合风险政策、会签进度和依据，判断 `ready/review/blocked`。
2. **解释**：说明为什么需要这些审批人、当前缺什么。
3. **生成**：生成可编辑、可保存、可导出的审批摘要与检查清单。
4. **观察**：读取请求、政策、审批记录与可选执行回执，由本机重算下一步，模型只补充候选解释。

模型不可用时，所有手工创建、审批、导出与本地规则仍可用。模型永远不能直接写批准、拒绝、回执或改变状态。详见 [docs/AI_CAPABILITIES.md](docs/AI_CAPABILITIES.md)。

## 数据与迁移

- `records`：审批请求与结果。
- `ai_runs`：四项能力的结构化运行记录。
- `ai_pending`：BYOK 发送前确认、摘要绑定与每日预算。
- `settings`：模型配置与加密 Key 密文。
- `schema_migrations`：从 0.1.0 的 `records` 表原地升级到 schema 2，保留旧记录。

## 测试与证据

远端 CI 使用锁定依赖执行 `ruff`、Python 3.10/3.12 单元测试、wheel 外安装和 Chromium 证据。开发交付不在本机跑项目测试或 E2E，不使用真实 Key 或真实邮件渠道。

## 对标与许可

- [HumanLayer](https://github.com/humanlayer/humanlayer)：Apache-2.0，参考其“把高风险工具调用挡在人工批准之后”的边界；本项目自行实现审批请求、风险会签、SQLite 回执和页面。
- [Temporal Human-in-the-loop 审批模式](https://docs.temporal.io/design-patterns/approval)：参考多级批准、逐级决定与拒绝即停止的工作流结构；本项目用同步 SQLite 事务实现本地单人工作台，不引入工作流引擎。

没有 fork、导入上游历史或复制整仓。产品标准见 [docs/PRODUCT_STANDARD.md](docs/PRODUCT_STANDARD.md)。

## 边界

当前是本地单人审批工作台，不是邮件发送器，也不提供多租户权限、生产通知、读屏测试或完整 WCAG 审计。高风险动作需要双人会签，但审批人身份由本地输入，未接入企业 SSO。真实模型连接待用户配置自己的 Key 后验证。

作者：小米 · GitHub @wushiyi105-jpg · 17612850106
