# Human Gate

高风险客户邮件批量发送审批

## 当前切片

- 业务对象：高风险客户邮件批量发送审批
- 主流程：智能体提交动作与上下文 → 人工批准/拒绝并写说明 → 生成不可篡改回执
- 运行入口：`python -m app.cli demo` 与 `python -m app.cli serve --port 8080`
- 存储：SQLite，默认 `data/app.db`，可用 `--db` 或 `APP_DB` 指定

## 本地运行

```bash
python -m app.cli demo
python -m app.cli serve --port 8080
```

## 测试

```bash
python -m unittest discover -s tests -v
```

## 边界

当前是快速可运行雏形，只覆盖上述主流程与真实持久化；完整多页工作台、四项模型能力、权限/恢复/并发等按后续规划补齐。不得把当前切片当作正式验收通过。

作者：小米 · GitHub @wushiyi105-jpg · 17612850106
