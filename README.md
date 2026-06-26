# YQS 售前材料生产体系

本仓库包含 **元启晟 (YQS) 售前项目仓库生产体系** 的完整工具链。四套子系统协同工作——从规范定义、Agent 策略、项目仓库生产到 PPT 多版本输出——并通过飞书三层集成接入日常协作。

最终交付物不是单一 PPTX，而是包含全部阶段产物的 **完整项目仓库**。

---

## 快速导航

| 我想做什么 | 去哪里 |
|-----------|--------|
| 了解售前要产出哪些材料、每份材料长什么样 | [YQS-TEXTLIST-PRE/](YQS-TEXTLIST-PRE/) |
| 端到端生产售前项目仓库（含多版本 PPT） | [YQS-Sales-Deck-Factory/](YQS-Sales-Deck-Factory/) |
| 调用 AI Agent 做售前方案（挖需求、定赢主题、搭方案） | [sales-proposal-main/](sales-proposal-main/) |
| 把方案内容转成高质量 PPTX | [YQS-PPT-Master/](YQS-PPT-Master/) |
| 在飞书群里用机器人查阶段、推进项目、看仪表盘 | [feishu/](feishu/) |
| 学习售前方法论或培训新人 | [sales-proposal-main/curriculum/](sales-proposal-main/curriculum/) |

---

## 文件夹地图

```
new/
├── README.md                              ← 你在这里
├── 系统架构与流程.svg / .png               ← 可视化架构图
├── 项目仓库与协作体系.svg / .png           ← 仓库与协作流程图
├── 飞书深度打通-技术选型与实施材料.md       ← 飞书集成技术文档
│
├── YQS-TEXTLIST-PRE/                      ← 【规范层】35 份材料格式规范 + 8 份 Agent 质量指南
├── YQS-Sales-Deck-Factory/                ← 【集成层】售前项目仓库生产工厂（核心）
│   ├── bridge/                            ←   编排层（仓库 → 多版本 PPT 任务书）
│   ├── config/                            ←   阶段材料映射配置
│   ├── docs/                              ←   飞书机器人文档、使用说明
│   ├── scripts/                           ←   脚手架脚本 + 工作台服务
│   ├── sales-proposal-agents/ →           ←   symlink → ../sales-proposal-main
│   └── yqs-ppt-master/ →                  ←   symlink → ../YQS-PPT-Master
│
├── sales-proposal-main/                   ← 【策略层】7 个售前 Agent + 培训教材
├── YQS-PPT-Master/                        ← 【生成层】AI 驱动 PPT 生成引擎（7 步管线 + SVG 执行器）
│
└── feishu/                                ← 【协作层】飞书三层集成
    ├── 01-agent-mcp/                      ←   Codex Agent 读写飞书文档/Bitable/消息
    ├── 02-doc-sync/                       ←   Markdown ↔ 飞书知识库双向同步
    └── 03-automation/                     ←   项目状态自动同步到 Bitable + 卡片通知
```

---

## 四套核心系统

### 1. YQS-TEXTLIST-PRE — 规范体系

定义售前全流程 35 份材料的格式标准。每份材料有四段式模板（作用 → 格式 → 字段 → 示例）。

- `文件_格式_要求/` — 35 份格式规范（8 大类）
- `AI工作要点/` — 8 份 Agent 质量检查表
- `材料示例/` — 真实项目材料供参考
- `PROJECT_CONTEXT.md` — 项目全局上下文

### 2. sales-proposal-main — Agent 团队

7 个 AI Agent 角色，按阶段产出售前材料。每个 Agent 输出到项目仓库对应目录。

| Agent | 负责产出 |
|-------|----------|
| Account Strategist | 客户信息卡、决策链、竞争情报 |
| Sales Engineer | 痛点分析、案例、报价、演示材料 |
| Proposal Strategist | 赢主题、方案蓝图、一页纸方案 |
| Product Manager | 功能清单、功能边界、产品路线 |
| UX Architect | 技术架构图、可视化方案 |
| Project Shepherd | 实施计划、风险预案、验收标准 |
| Sales Coach | 回检报告、反驳话术、质量检查 |

培训教材在 `curriculum/`：认知篇 + 16 招式 + Agent 使用手册 + 完整流程 + 案例标杆 + 练习。

### 3. YQS-PPT-Master — PPT 引擎

将 PPT 任务书（Markdown）转换为品牌化、原生可编辑的 `.pptx` 文件。

7 步管线：源处理 → 项目初始化 → 模板选择 → 策略师确认（八大确认） → 图片获取 → SVG 执行 → 导出 PPTX。

### 4. YQS-Sales-Deck-Factory — 集成工厂（核心）

**这不再是"售前 → PPT 转换器"，而是"售前项目仓库生产工厂"。**

7 Phase 流程：
```
Phase 0: 初始化仓库 → Phase 1: 发现诊断 → Phase 2: 方案构建
→ Phase 3: 信任商务 → Phase 4: 交付保障
→ Phase 5: 多版本 PPT（4 版本任务书 → 生成）
→ Phase 6: 回检归档 → 完整项目仓库交付
```

内置 **Presales Workbench**（`localhost:5051`）：项目仪表盘、文件树浏览、Markdown 预览、客户资料表单、Claude 指令生成。

---

## 飞书协作体系

飞书是日常协作入口，项目仓库是唯一事实源。飞书不替代阶段主线，而是把沟通、查询和状态同步接入仓库主线。

### 三层集成架构

| 层 | 入口 | 职责 |
|---|------|------|
| Agent MCP | `.mcp.json`、`feishu/01-agent-mcp/` | Claude Code 中的 Agent 读写飞书文档、Bitable、消息 |
| 文档同步 | `feishu/02-doc-sync/` | Markdown ↔ 飞书知识库双向同步（check → push / pull） |
| 自动化 | `feishu/03-automation/` | 项目状态 → Bitable 总览表 + 材料明细表 + 卡片通知 |

### 飞书机器人命令

在项目群中 `@机器人` 支持以下操作：

| 命令 | 作用 |
|------|------|
| `绑定项目 <项目名>` | 将群绑定到售前项目 |
| `仪表盘` | 返回短版仪表盘（阶段、完成度、缺口、下一步） |
| `详细仪表盘` | 返回完整仪表盘（逐材料包、文件、版本、文件夹统计） |
| `推进到 Phase N` | 检查缺口后推进阶段 |
| `强制推进到 Phase N` | 跳过缺口直接推进（记录强制推进状态） |
| `记录 <内容>` | 沉淀客户原话到 `00_sources/客户输入/` |
| `分析需求 <问题>` | 触发 Agent 分析并写入仓库 |

### 四个业务阶段（飞书视角）

飞书仪表盘按四个业务阶段展示，区别于工厂的 7 Phase 生产流程：

| 阶段 | 名称 | 扫描目录 |
|------|------|----------|
| Phase 1 | 发现与诊断 | `00_sources/` + `01_discovery/` |
| Phase 2 | 方案构建 | `01_discovery/` + `02_solution/` + `03_trust/` |
| Phase 3 | 信任与商务 | `02_solution/` + `03_trust/` + `04_demo_business/` + PPT 相关 |
| Phase 4 | 交付保障 | `03_trust/` + `04_demo_business/` + `05_delivery/` + `08_review_archive/` |

贯穿材料（`00_sources/`、`PROJECT_STATE.md`）在任何阶段都显示。

### 机器人传输模式

机器人支持两种连接方式：

| 模式 | 传输 | 适用场景 | 启动命令 |
|------|------|----------|----------|
| **WebSocket 长连接**（推荐） | 客户端直连飞书服务器 | 日常开发/测试，无需公网域名 | `bash scripts/feishu_bot/start_ws.sh` |
| Webhook HTTP 回调 | 飞书回调公网 HTTPS | 生产部署，需 cloudflared 或反向代理 | `bash scripts/feishu_bot/start_with_cloudflare.sh` |

两种模式共享同一套消息处理逻辑（`message_handler.py`），切换只需改启动方式。

---

## 多版本 PPT

| 版本 | 受众 | 页数 | 强调 |
|------|------|------|------|
| 决策者版 | 总经理/决策层 | 8-15 | 战略价值、ROI、风险降低 |
| 技术评审版 | 信息化负责人 | 20-35 | 架构、功能边界、数据接入、验收 |
| 管理层版 | 运营负责人 | 12-20 | 经营指标、业务闭环、推进计划 |
| 标准完整版 | 混合/存档 | 15-25 | 全貌覆盖，适合归档和转发 |

---

## 四套系统的协作关系

```
            YQS-TEXTLIST-PRE
            （规范层：定义材料格式标准）
                  ↓ 格式参照
客户材料 ──→ 7 Agent 按阶段产出 ──→ 项目仓库各目录
                                        │
                                01_discovery/  02_solution/
                                03_trust/      04_demo_business/
                                05_delivery/
                                        │
                                Bridge 编排层（读仓库 → 生成 4 版本任务书）
                                        │
                                PPT Master（4 版本 PPTX）
                                        │
                                Coach 回检（对照仓库全量检查）
                                        │
                                最终交付：完整项目仓库
                                        │
                                飞书协作层（仪表盘、Bitable 同步、文档同步）
```

**一句话总结**：TEXTLIST 管规范，Agents 管策略产出，Bridge 管翻译，PPT Master 管视觉交付，Coach 管质量把关，Factory 管仓库全流程，飞书管日常协作。

---

## 常见任务入口

### 从零开始做售前项目

```bash
cd YQS-Sales-Deck-Factory
./scripts/init_engagement.sh <项目名>
# 放入客户材料到 projects/<项目名>/00_sources/
```
然后在 Claude Code 中按 Phase 0 → 6 执行，或一次性说"端到端售前项目仓库生产，项目: <项目名>"。

### 在飞书群中跟踪项目

```text
@机器人 绑定项目 <项目名>
@机器人 仪表盘
@机器人 记录 <客户原话>
```

### 只查某个材料的格式模板

去 `YQS-TEXTLIST-PRE/文件_格式_要求/` 找对应类别。

### 只把已有内容做成 PPT

直接用 `YQS-PPT-Master/`，按 7 步管线执行。

### 学习售前方法论

从 `sales-proposal-main/curriculum/00-README-学习路径.md` 开始。

### 启用飞书集成

1. 复制 `feishu/.env.example` 为 `feishu/.env`，填入 App Secret、群 ID、Bitable ID 等
2. `set -a; source feishu/.env; set +a` 后启动机器人
3. 按 `feishu/02-doc-sync/sync-map.example.yaml` 建立文档映射

---

## 环境依赖

| 系统 | 依赖 |
|------|------|
| YQS-TEXTLIST-PRE | 无，纯 Markdown |
| sales-proposal-main | Claude Code |
| YQS-PPT-Master | Python 3.11+, `pip install -r requirements.txt` |
| YQS-Sales-Deck-Factory | Claude Code + 上述所有 |
| feishu | Python 3.11+, 飞书应用凭证, `lark-mcp` |

---

## 当前状态

| 系统 | 状态 |
|------|------|
| YQS-TEXTLIST-PRE | 规范层 100%（35/35 格式文件 + 8/8 AI 要点） |
| sales-proposal-main | Agent + 培训教材 100% |
| YQS-PPT-Master | 引擎 100%，含已完成示例 |
| YQS-Sales-Deck-Factory | v2.0 重构完成，7 Phase 仓库生产流程就位，飞书机器人已接入 |
| feishu | 三层集成就位，阶段仪表盘 v1 可用，多维表格同步可用 |
