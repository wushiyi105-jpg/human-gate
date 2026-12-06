# UI 证据

CI 的 `ui-evidence` job 运行 `scripts/ui_evidence.py`，在临时 SQLite 上通过真实 HTTP handler：

1. 新建一笔高风险续费提醒审批；
2. 新建一笔中风险沉默客户问卷；
3. 由 `security-li` 与 `owner-wang` 完成双人会签；
4. 运行判断、解释、生成本地能力；
5. 用合成执行回执运行观察能力；
6. 保存生成摘要；
7. 截取 10 张 Chromium 图片并导出 JSON。

| 文件 | 页面 | 宽度 |
| --- | --- | --- |
| `01-workbench-1280.png` | 决策台 | 1280 |
| `02-new-request-1280.png` | 新建审批 | 1280 |
| `03-request-detail-1280.png` | 审批详情 | 1280 |
| `04-request-detail-390.png` | 审批详情 | 390 |
| `05-request-detail-360.png` | 审批详情 | 360 |
| `06-ai-settings-1280.png` | 模型设置 | 1280 |
| `07-ai-audit-1280.png` | AI 记录 | 1280 |
| `08-observe-run-1280.png` | 观察运行详情 | 1280 |
| `09-workbench-390.png` | 决策台 | 390 |
| `10-new-request-390.png` | 新建审批 | 390 |

`manifest.json` 记录每张图的 bytes、像素尺寸和 SHA-256；`human-gate-export.json` 记录已放行请求、回执和四次 AI 运行。

## 明确未做

- 读屏测试：`screen_reader_tested=false`
- 完整 WCAG 审计：`wcag_full_audit=false`
- 真实模型请求：`model_sent=false`
- 真实邮件发送：`email_sent=false`
- 横向溢出：脚本逐页检查 `horizontal_overflow=false`

这些字段不得在后续报告里改写成已测。
