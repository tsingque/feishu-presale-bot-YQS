# 自动化层

自动化层使用官方 `lark-oapi`。它只做确定性动作：读取本地项目状态、幂等 upsert 销售管道 Bitable、在阶段变化或专家任务完成时发送卡片。

## 手工验收

```bash
set -a; source feishu/.env; set +a
python3 feishu/03-automation/sync_pipeline.py 测试_华东内河航运 --reason phase_changed
```

首次执行会创建或更新一条“项目键”相同的 Bitable 记录并发送卡片；状态未变化时再次执行仍更新看板，但不重复发卡片。

机器人专家命令成功后也会走同一同步逻辑。若自动化失败，项目 Markdown 仍会保留，机器人会提示管理员检查自动化配置。
