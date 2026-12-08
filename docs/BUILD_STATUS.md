# 构建状态

版本：0.4.1
状态：HG-MC1 双请求双模型包证据补强送审，等待 Codex 复审与整仓审核。

## 已完成

- 领域：风险策略、双人会签、职责分离、拒绝理由、检查项、请求回执。
- 存储：schema 1→4 迁移、记录、设置、AI run、pending、每日预算、审批版本与 claim token。
- AI：核心审批分析包（风险、待核验、可采用摘要、检查清单）加判断、解释、观察；模型采用校验 run/请求/版本/包摘要；观察逐步确认；BYOK 加密与配置/Key/审批版本绑定；手工摘要独立来源。
- UI：10 个页面/路由；1280、768、390、360 响应式；键盘焦点、移动导出、空态、错误、部分结果与关闭状态；第二请求核心运行与导出证据。
- 工程：`pyproject.toml`、`uv.lock`、ruff、两版单元测试、wheel、五 job CI、UI 证据脚本。

## 远端验证

- 历史 0.4.0 CI `48037766344` 五 job 全绿：`lint`、`test (3.10)`、`test (3.12)`、`wheel`、`ui-evidence`；两版 JUnit 各 75 例零失败。
- 0.4.1 新增 `test_two_independent_requests_adopt_distinct_model_packages`；预期两版各 76 例，实际以本轮同 SHA CI 为准。
- `scripts/ui_evidence.py` 扩展为 21 张 PNG + 2 份导出 JSON + manifest，覆盖 1280/768/390/360、键盘焦点、逐步确认、移动导出与两个独立请求的双模型包对照。
- 0.4.1 wheel 构建、源码树外安装与上传以本轮 CI 为准。

## 明确边界

- 未发送真实邮件。
- 未使用真实 Key 或真实模型；UI 证据使用本机合成 HTTP，并在 manifest 标记 `synthetic_model_sent=true`。
- 未做企业 SSO、多租户、后台调度。
- 未做读屏和完整 WCAG 审计。

只有 Codex 完成整体复审后才算整仓通过；本文件不自行写“已通过”。
