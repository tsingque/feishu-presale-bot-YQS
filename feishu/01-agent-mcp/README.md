# Agent MCP 操作规范

根目录 `.mcp.json` 使用官方 `@larksuiteoapi/lark-mcp`。启动 Codex 前，在 shell 中导出 `APP_ID`、`APP_SECRET`、`LARK_DOMAIN` 与 `LARK_TOOLS`；凭证不写入 MCP 配置。

```bash
set -a; source feishu/.env; set +a
export APP_ID="$FEISHU_APP_ID"
export APP_SECRET="$FEISHU_APP_SECRET"
export LARK_DOMAIN="$FEISHU_DOMAIN"
export LARK_TOOLS='im.v1.message.create,im.v1.message.list,bitable.v1.app_table_record.create,bitable.v1.app_table_record.update,bitable.v1.app_table_record.list,docx.v1.document.get,docx.v1.document.rawContent'
```

## 7 个角色的飞书边界

| 角色 | 可写内容 | 必须先确认 |
|---|---|---|
| Sales Engineer | 技术发现记录、POC 状态、技术评估消息 | 客户技术约束来源 |
| Account Strategist | 干系人与决策链字段、项目群更新 | 联系人身份与影响力 |
| Proposal Strategist | 方案索引、赢主题摘要 | 方案结论已由负责人确认 |
| Product Manager | 功能边界、路线图字段 | 非目标和取舍 |
| UX Architect | 架构图链接、体验约束 | 方案版本号 |
| Project Shepherd | 计划、风险、验收状态 | 负责人和日期 |
| Sales Coach | 回检结论、改进任务 | 不对客户作商务承诺 |

## 操作规则

- 文档正文的创建/更新优先走同步层；当前官方 MCP 适合文档读取/导入和消息、Bitable 操作，不把它当作 Markdown 正文编辑器。
- 任何 Bitable 写入以“项目键”为幂等键；任何通知只发送到配置的项目通知群。
- Agent 必须先在项目仓库生成或读取产物，再同步飞书；飞书不作为唯一事实源。
- 机器人模型没有 MCP 写权限。机器人只调用第三层的确定性自动化代码。
