# 飞书售前工作流机器人

## CAPABILITY

售前、销售和交付团队可以在飞书单聊或项目群里与机器人协作；机器人将每个会话绑定到一个 `projects/<项目名>/`，按项目当前阶段提示下一步，并把已确认的客户信息以带来源的结构化记录写回项目仓库。仓库仍是唯一事实源，机器人不直接替代七阶段 Agent 的专业产出。

## CONSTRAINTS

- 一个飞书会话只能绑定一个项目；绑定是会话级别的，群 A 不会污染群 B 或任何单聊。
- 群聊仅处理 `@机器人` 的文本消息，避免记录无关闲聊。单聊可直接发送命令。
- 每一条记录写入 `00_sources/客户输入/feishu_message_*.json`，包含时间、会话 ID、发送者 Open ID 和原文；不覆盖已有客户资料。
- 同一 `event_id` 只处理一次，避免飞书重试造成重复入库和重复回复。
- 机器人使用项目 `PROJECT_STATE.md` 的阶段表做只读判断；它不擅自推进阶段，也不生成报价、承诺或 PPT。
- **Webhook 模式**：回调端点必须是公网 HTTPS，需要 cloudflared 或反向代理；回调校验令牌由服务端验证，Encrypt Key 留空。
- **WebSocket 长连接模式**：无需公网域名、cloudflared 或 Request URL 配置，机器人直接从本地连飞书服务器。推荐日常开发/测试使用。

## IMPLEMENTATION CONTRACT

### 参与者与界面

| 参与者 | 表面 | 能力 |
|---|---|---|
| 售前/销售 | 单聊 | 绑定个人正在跟进的项目、查看状态、记录客户信息 |
| 项目团队 | 项目群 | 以群为项目工作台，@机器人后沉淀客户原话、需求和待确认项 |
| 售前负责人 | 本地项目仓库/工作台 | 继续用现有 Phase 1–6 Agent 处理已沉淀资料 |
| 飞书自建应用 | 事件订阅 + 回复 API | 接收 `im.message.receive_v1`、回复触发消息 |

### 命令

| 指令 | 结果 |
|---|---|
| `项目` | 列出可绑定的 `projects/` 项目 |
| `绑定项目 华东内河航运` | 将当前单聊或群聊绑定到项目 |
| `状态` | 显示客户、当前 Phase、已沉淀输入数、下一步 |
| `下一步` | 返回当前 Phase 的可执行指令 |
| `记录 客户希望两周内完成 POC` | 写入项目客户输入目录 |
| `仪表盘` / `详细仪表盘` | 查看项目材料完成度 |
| `更新仪表盘` | 同步总览、材料明细和文件结构到飞书多维表格 |
| `文件结构` | 查看本地项目目录树摘要 |
| `查文件 客户信息卡` | 按路径搜索本地项目文件 |
| `更新文件结构` | 只同步本地目录树到飞书多维表格 |
| `文件` | 查看多维表格文件索引清单 |
| `文件路径 客户信息卡` | 只返回本地路径，不上传文件 |
| `发送文件 客户信息卡` | 明确上传并发送本地文件附件 |
| `更新文件索引` | 扫描本地文件并更新 `文件索引表` |
| `解除项目` | 取消当前会话绑定 |
| `帮助` | 返回命令表 |

在已绑定项目的群聊里，`@机器人 客户预算上限为 50 万` 会自动按“记录”处理；未 @ 的群消息会被忽略。

### 生命周期

```mermaid
flowchart LR
  A["飞书单聊或 @机器人"] --> B["校验回调令牌"]
  B --> C["按 chat_id 读取项目绑定"]
  C --> D{"命令类型"}
  D -->|"绑定/状态/下一步"| E["读取 PROJECT_STATE.md"]
  D -->|"记录/已绑定的自然语言"| F["写入 00_sources/客户输入"]
  E --> G["回复原消息"]
  F --> G
  F --> H["Phase 1–6 Agent 读取项目仓库"]
```

### 数据与运行文件

- `scripts/feishu_bot/presales_bot.py`：可单测的会话、状态和入库逻辑。
- `scripts/feishu_bot/server.py`：飞书事件回调与回复 API 适配层。
- `.feishu-bot-state.json`：运行期绑定与事件去重状态；已被建议忽略，不能提交密钥或真实会话数据。
- `00_sources/客户输入/feishu_message_*.json`：可追溯的项目输入。

## 部署到飞书（两种模式）

机器人支持两种事件接入方式。推荐新部署使用 WebSocket 长连接模式（更简单），生产环境有公网域名时可使用 Webhook 模式。

### 模式对比

| | WebSocket 长连接（推荐） | Webhook 回调 |
|---|---|---|
| 需要公网域名 | 不需要 | 需要 |
| 需要 cloudflared | 不需要 | 需要（无公网 IP 时） |
| 需要配置 Request URL | 不需要 | 需要 |
| 飞书订阅方式 | 使用长连接接收事件 | 使用 HTTP 接收事件 |
| 网络要求 | 本地出站 WebSocket（443） | 公网入站 HTTPS（通过隧道） |
| 启动命令 | `python3 ws_client.py` | `python3 server.py` |
| 适用场景 | 开发/测试/日常使用 | 生产环境 / 已有公网域名 |

两种模式共用同一份 `.env` 配置、同一个消息处理逻辑（`message_handler.py`）、同一个 Bot 实例，可以随时切换。

### 前置准备（两种模式通用）

1. 在[飞书开放平台](https://open.feishu.cn)创建”企业自建应用”，开启机器人能力。
2. 申请并发布以下权限：`im:message`（或 `im:message:send_as_bot`）和接收单聊、群聊消息所需权限。
3. 在应用凭证页面获取 `App ID` 和 `App Secret`。

### 方式一：WebSocket 长连接（推荐）

无需公网域名、cloudflared 或 Request URL，适合日常开发和内部使用。

**飞书后台配置：**

1. 进入应用 → **事件订阅**。
2. 订阅方式选择 **使用长连接接收事件**（不是”使用 HTTP 接收事件”）。
3. 添加事件订阅：`im.message.receive_v1`。
4. **不需要**填写 Request URL、Verification Token 或 Encrypt Key。
5. 保存并发布应用。

**启动服务：**

```bash
cd YQS-Sales-Deck-Factory/scripts/feishu_bot

# 安装依赖
python3 -m pip install -r requirements.txt

# 启动 WebSocket 长连接
python3 ws_client.py
```

或使用启动脚本：

```bash
bash scripts/feishu_bot/start_ws.sh
```

启动成功后会看到：

```
[2026-06-25 10:00:00] INFO Starting Feishu WebSocket long connection...
[2026-06-25 10:00:00] INFO Bot ready — 3 projects, 2 chat bindings
[2026-06-25 10:00:01] INFO WS event: type=... event_type=im.message.receive_v1
```

按 `Ctrl+C` 停止。

**如何测试：**

1. 将机器人加入测试群或单聊。
2. 发送 `项目` —— 机器人返回可绑定项目列表。
3. 发送 `绑定项目 <项目名>` —— 机器人确认绑定。
4. 发送 `状态` —— 机器人返回当前阶段和下一步。
5. 发送 `记录 客户预算 50 万` —— 机器人确认沉淀到 `00_sources/客户输入/`。
6. 在项目群中 `@机器人 分析需求 <问题>` —— 触发专家分析。

**如何回退到 Webhook 模式：**

1. 按 `Ctrl+C` 停止 WebSocket 客户端。
2. 在飞书后台 → 事件订阅 → 将订阅方式从”使用长连接接收事件”改回”使用 HTTP 接收事件”。
3. 填写 Request URL 和 Verification Token（见方式二）。
4. 按 Webhook 模式启动。

### 方式二：Webhook 回调（传统）

需要公网 HTTPS 地址，使用 cloudflared 隧道或反向代理。

**飞书后台配置：**

1. 进入应用 → **事件订阅**。
2. 订阅方式选择 **使用 HTTP 接收事件**。
3. 填写 Request URL：`https://<你的域名>/feishu/events`。
4. 将页面显示的 Verification Token 填入 `.env` 的 `FEISHU_VERIFICATION_TOKEN`。
5. Encrypt Key **留空**（当前实现不使用加密）。
6. 添加事件订阅：`im.message.receive_v1`。
7. 保存（飞书会向 Request URL 发送验证请求，服务必须运行中才能保存成功）。
8. 发布应用。

**启动服务：**

```bash
cd YQS-Sales-Deck-Factory

# 安装依赖
python3 -m pip install -r scripts/feishu_bot/requirements.txt

# 方式 A：使用 cloudflared 隧道（无需公网 IP）
bash scripts/feishu_bot/start_with_cloudflare.sh

# 方式 B：直接启动（需要反向代理处理 HTTPS）
python3 scripts/feishu_bot/server.py --port 5053
```

服务启动后，先请求 `GET /healthz` 确认服务正常，再将 Request URL 填入飞书后台保存。

**启动命令速查：**

```bash
# WebSocket 长连接模式（日常推荐）
python3 scripts/feishu_bot/ws_client.py

# Webhook + cloudflared（需要公网 URL 时）
bash scripts/feishu_bot/start_with_cloudflare.sh

# Webhook 裸启动（已有反向代理时）
python3 scripts/feishu_bot/server.py --port 5053
```

**如何测试：** 同方式一的测试步骤。

### 飞书后台切换订阅方式步骤

```
飞书开放平台 → 你的应用 → 事件订阅 → 订阅方式

WebSocket → Webhook:
  1. 停止 ws_client.py
  2. 在飞书后台将”使用长连接接收事件”改为”使用 HTTP 接收事件”
  3. 填写 Request URL 和 Verification Token
  4. 保存 → 发布
  5. 启动 server.py + cloudflared

Webhook → WebSocket:
  1. 停止 server.py 和 cloudflared
  2. 在飞书后台将”使用 HTTP 接收事件”改为”使用长连接接收事件”
  3. Request URL / Token 自动失效，无需清理
  4. 保存 → 发布
  5. 启动 ws_client.py
```

**注意：** 切换订阅方式后，飞书最多需要 1-2 分钟使新订阅方式生效。这期间消息可能丢失，建议在低流量时段切换。

## 多群路由管理

机器人按飞书事件里的 `chat_id` 路由，不按机器人实例路由。因此一个机器人可以同时服务多个项目群：每个群第一次使用时发送 `@机器人 绑定项目 <项目名>`，绑定关系会保存到 `.feishu-bot-state.json` 的 `bindings` 表，群 A、群 B、单聊之间互不影响。

如果需要管理员统一查看或预置绑定，先在 `.env` 设置：

```bash
FEISHU_ADMIN_TOKEN=一段足够长的随机字符串
```

然后使用后台接口：

```bash
# 查看所有群/单聊路由
curl -H "X-Admin-Token: $FEISHU_ADMIN_TOKEN" \
  http://127.0.0.1:5053/admin/routes

# 绑定某个飞书 chat_id 到项目
curl -X PUT -H "Content-Type: application/json" \
  -H "X-Admin-Token: $FEISHU_ADMIN_TOKEN" \
  -d '{"chat_id":"oc_xxx","project":"华东内河航运"}' \
  http://127.0.0.1:5053/admin/routes

# 删除某个绑定
curl -X DELETE -H "X-Admin-Token: $FEISHU_ADMIN_TOKEN" \
  http://127.0.0.1:5053/admin/routes/oc_xxx
```

建议反向代理只把 `/feishu/events` 暴露给飞书公网回调，`/admin/routes` 保持内网访问；如果必须公网访问，至少加 IP allowlist 和 HTTPS。

## 机器人菜单

用户发送 `菜单` 时，机器人会返回一张交互卡片，可直接点击：

短任务会立即返回：

- 项目列表
- 状态
- 下一步
- 仪表盘 / 详细仪表盘
- 文件结构 / 文件清单
- 仪表盘配置
- 帮助
- 解除项目

长任务会先提示已开始，完成后用结果卡片通知：

- 更新仪表盘
- 更新文件结构
- 更新文件索引
- 发送文件 文件名（需要手动输入文件名）

交互卡片回调地址同样使用：

```text
https://<你的域名>/feishu/events
```

如果在飞书开放平台里配置机器人原生菜单，建议先配置为“发送消息/文本命令”型菜单，菜单文本直接使用现有命令：

| 菜单名 | 发送文本 |
|---|---|
| 项目列表 | `项目` |
| 状态 | `状态` |
| 下一步 | `下一步` |
| 仪表盘 | `仪表盘` |
| 详细仪表盘 | `详细仪表盘` |
| 更新仪表盘 | `更新仪表盘` |
| 文件结构 | `文件结构` |
| 更新文件结构 | `更新文件结构` |
| 文件清单 | `文件` |
| 更新文件索引 | `更新文件索引` |
| 帮助 | `帮助` |

若飞书后台使用“回调事件/自定义值”型菜单，可使用这些 action 值：`projects`、`status`、`next`、`dashboard`、`detailed_dashboard`、`sync_dashboard`、`file_tree`、`sync_file_tree`、`files`、`sync_file_index`、`dashboard_setup`、`help`、`unbind`。

## 多维表格同步

设置 `FEISHU_PIPELINE_APP_TOKEN` 后，机器人会自动维护四张源表：

- `项目仪表盘总览`：每个项目一行，记录当前阶段、完成率、缺口数和绑定群。
- `材料明细`：按标准材料和补充材料展开，适合做缺口筛选和材料包完成率图表。
- `项目文件结构`：递归同步本地项目目录树，字段包括相对路径、父目录、类型、扩展名、文件大小、层级和本地修改时间。
- `文件索引表`：文件存取闭环的索引数据库，只保存路径、材料包、阶段、状态和发送权限，不保存文件正文。

常用命令：

```text
更新仪表盘
更新文件结构
文件结构
查文件 客户信息卡
```

`更新仪表盘` 会同时刷新三张表；`更新文件结构` 只刷新 `项目文件结构`。文件结构同步采用本地 Excel 快照差异比较：

1. 扫描本地项目目录树。
2. 生成当次 `.xlsx` 快照到 `.feishu-file-tree-snapshots/`。
3. 与上一份快照按 `相对路径` 比较。
4. 无差异时不调用 Base 写入，直接返回“已是最新”。
5. 有差异时只对 `项目文件结构` 做新增、更新、删除。
6. 比较完成后删除上一份快照，只保留当次快照作为下一次基准。

同步类命令属于长任务。机器人会先立即回复“已开始同步”，后台完成后再发送一张结果卡片；成功卡片为绿色，失败卡片为红色并显示错误原因。

## NON-GOALS

- 不把飞书群历史或非 @ 聊天批量抓进项目仓库。
- 不在回调服务中运行 LLM、PPT 生成或长耗时 Phase；这会违反飞书回调的时延要求，仍由现有 Agent 工作流执行。
- 不自动发送报价、对客户做商业承诺，或自动变更 `PROJECT_STATE.md` 的阶段。
- 不处理图片、文件、音视频；客户附件应由负责人放入 `00_sources/` 后再触发后续 Phase。

## OPEN QUESTIONS

- 哪些飞书群是正式项目群、由谁有“绑定/解除项目”权限？当前版本默认群成员均可绑定。
- 是否需要把飞书多维表格里的字段反向写回本地项目文件？当前版本以本地项目仓库为主，只从本地同步到 Base。
- 是否需要让机器人调用模型分析客户原话？如果需要，应加独立异步队列、脱敏规则和人工审核，而不是放进回调线程。

## HANDOFF

当前版本可以直接部署为“会话入口 + 可追溯资料沉淀 + 阶段导航 + 多维表格源表同步”。在提供飞书自建应用凭证、完成权限发布并选择 WebSocket 长连接或 HTTPS 回调后即可进行真实收发测试。下一步建议先在一个内部项目群试运行一周，确认绑定权限、文件同步范围与信息脱敏规则，再决定是否增加从 Base 反向更新本地文件的能力。
