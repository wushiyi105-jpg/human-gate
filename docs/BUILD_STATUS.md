# 构建状态

版本：0.3.1
状态：整改送审，等待 Codex 整体复审。

## 已完成

- 领域：风险策略、双人会签、职责分离、拒绝理由、检查项、请求回执。
- 存储：schema 1→3 迁移、记录、设置、AI run、pending、每日预算、审批版本与 claim token。
- AI：判断、解释、生成、观察；观察逐步确认；BYOK 加密与配置/Key/审批版本绑定；本地规则回退。
- UI：10 个页面/路由；1280、768、390、360 响应式；键盘焦点、移动导出、空态、错误、部分结果与关闭状态。
- 工程：`pyproject.toml`、`uv.lock`、ruff、两版单元测试、wheel、五 job CI、UI 证据脚本。

## 远端验证

- 同 SHA CI 五 job 全绿：`lint`、`test (3.10)`、`test (3.12)`、`wheel`、`ui-evidence`。
- Python 3.10 / 3.12 各 29 例，0 failures、0 errors。
- wheel 构建、源码树外安装与上传成功。
- 16 项 Chromium 证据覆盖 1280/768/390/360、键盘焦点、逐步确认和移动导出，manifest 记录无横向溢出；导出 JSON 与回执哈希待本轮 CI 复核。

## 明确边界

- 未发送真实邮件。
- 未使用真实 Key 或真实模型；UI 证据使用本机合成 HTTP，并在 manifest 标记 `synthetic_model_sent=true`。
- 未做企业 SSO、多租户、后台调度。
- 未做读屏和完整 WCAG 审计。

只有 Codex 完成整体复审后才算整仓通过；本文件不自行写“已通过”。
