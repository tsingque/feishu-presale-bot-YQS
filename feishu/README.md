# 飞书三层集成

本目录是售前产线的飞书公共入口。项目 Markdown 是唯一事实源；飞书文档、看板和消息均是协作投影。

| 层 | 入口 | 职责 |
|---|---|---|
| Agent MCP | `../.mcp.json`、`01-agent-mcp/` | Codex 中的 7 个 Agent 读取文档、更新 Bitable、发送消息 |
| 文档同步 | `02-doc-sync/` | Markdown 与飞书文档/知识库映射、push/pull、CI |
| 自动化 | `03-automation/` | 项目状态转 Bitable，阶段/专家完成转卡片 |

## 启用顺序

1. 复制 `.env.example` 为 `.env`，填入测试应用、测试群、测试知识库和测试 Bitable 的值。
2. 在终端执行 `set -a; source feishu/.env; set +a` 后启动机器人。
3. 按 `02-doc-sync/sync-map.example.yaml` 建立测试文档映射，先运行 `check`，再运行 `push`。
4. 在测试群执行一次专家指令，确认 Bitable upsert 与状态卡片。

真实 App Secret、群 ID、文档 ID、Bitable ID 不得写入本目录的示例文件或项目 Markdown。
