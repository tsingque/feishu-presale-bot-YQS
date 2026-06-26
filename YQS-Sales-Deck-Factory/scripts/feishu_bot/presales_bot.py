"""State and conversation logic for the Feishu presales bot.

This module deliberately has no Flask or Feishu SDK dependency, so the sales
workflow can be tested locally and the transport layer remains replaceable.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from agent_orchestrator import resolve_workflow
from phase_display import phase_badge, phase_label

try:
    from dashboard_engine import DashboardEngine
except ImportError:  # pragma: no cover - optional dependency
    DashboardEngine = None  # type: ignore[assignment]

try:
    from dashboard_bitable import DashboardBitable
except ImportError:  # pragma: no cover - optional dependency
    DashboardBitable = None  # type: ignore[assignment]

try:
    from file_tree_snapshot import FileTreeSnapshotManager
except ImportError:  # pragma: no cover - optional dependency
    FileTreeSnapshotManager = None  # type: ignore[assignment]

try:
    from phase_advance import PhaseAdvanceEngine
except ImportError:  # pragma: no cover - optional dependency
    PhaseAdvanceEngine = None  # type: ignore[assignment]


PHASE_NAMES = {
    0: "初始化",
    1: "发现与诊断",
    2: "方案构建",
    3: "信任与商务",
    4: "交付保障",
    5: "多版本 PPT",
    6: "回检归档",
}


class BotStore:
    """Small JSON store for chat-project bindings and event idempotency."""

    def __init__(self, path: Path):
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._data = self._load()

    def _load(self) -> Dict[str, Any]:
        if not self.path.exists():
            return {"bindings": {}, "processed_events": [], "agent_runs": {}, "pending_phase_advances": {}}
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                data.setdefault("bindings", {})
                data.setdefault("processed_events", [])
                data.setdefault("card_actions", {})
                data.setdefault("agent_runs", {})
                data.setdefault("pending_phase_advances", {})
                return data
        except (OSError, json.JSONDecodeError):
            pass
        return {"bindings": {}, "processed_events": [], "card_actions": {}, "agent_runs": {}, "pending_phase_advances": {}}

    def _save(self) -> None:
        content = json.dumps(self._data, ensure_ascii=False, indent=2)
        fd, temp_name = tempfile.mkstemp(prefix=".bot-state-", dir=str(self.path.parent))
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as file:
                file.write(content)
            os.replace(temp_name, self.path)
        finally:
            if os.path.exists(temp_name):
                os.unlink(temp_name)

    def bind_project(self, chat_id: str, project_name: str) -> None:
        self._data["bindings"][chat_id] = project_name
        self._save()

    def unbind_project(self, chat_id: str) -> None:
        self._data["bindings"].pop(chat_id, None)
        self._save()

    def list_bindings(self) -> Dict[str, str]:
        return dict(sorted(self._data.get("bindings", {}).items()))

    def project_for_chat(self, chat_id: str) -> Optional[str]:
        return self._data["bindings"].get(chat_id)

    def claim_event(self, event_id: str) -> bool:
        if not event_id:
            return True
        processed = self._data["processed_events"]
        if event_id in processed:
            return False
        processed.append(event_id)
        # Feishu may retry an event; retain a generous but bounded dedupe window.
        self._data["processed_events"] = processed[-2000:]
        self._save()
        return True

    def claim_card_action(self, action_key: str, cooldown_seconds: int = 3) -> bool:
        if not action_key:
            return True
        now = time.time()
        actions = self._data.setdefault("card_actions", {})
        last_seen = float(actions.get(action_key, 0))
        if now - last_seen < cooldown_seconds:
            return False
        actions[action_key] = now
        self._data["card_actions"] = {
            key: value for key, value in actions.items()
            if now - float(value) < 3600
        }
        self._save()
        return True

    def claim_agent_run(self, chat_id: str, cooldown_seconds: int = 30) -> bool:
        """Permit one expensive expert run per chat in the cooldown window."""
        now = time.time()
        last_run = float(self._data["agent_runs"].get(chat_id, 0))
        if now - last_run < cooldown_seconds:
            return False
        self._data["agent_runs"][chat_id] = now
        self._save()
        return True

    def set_pending_phase_advance(self, chat_id: str, sender_id: str, target: int) -> None:
        self._data["pending_phase_advances"][chat_id] = {
            "sender_id": sender_id,
            "target": target,
            "created_at": time.time(),
        }
        self._save()

    def take_pending_phase_advance(self, chat_id: str, sender_id: str, ttl_seconds: int = 600) -> Optional[int]:
        pending = self._data["pending_phase_advances"].get(chat_id)
        if not isinstance(pending, dict):
            return None
        self._data["pending_phase_advances"].pop(chat_id, None)
        self._save()
        if pending.get("sender_id") != sender_id or time.time() - float(pending.get("created_at", 0)) > ttl_seconds:
            return None
        try:
            return int(pending["target"])
        except (KeyError, TypeError, ValueError):
            return None

    def cancel_pending_phase_advance(self, chat_id: str, sender_id: str) -> bool:
        pending = self._data["pending_phase_advances"].get(chat_id)
        if not isinstance(pending, dict) or pending.get("sender_id") != sender_id:
            return False
        self._data["pending_phase_advances"].pop(chat_id, None)
        self._save()
        return True


def _split_identity_values(value: str) -> set[str]:
    return {item.strip() for item in str(value or "").split(",") if item.strip()}


class PresalesBot:
    """Commands that bridge chat conversations to the project repository."""

    def __init__(
        self,
        projects_dir: Path,
        store: BotStore,
        agent_runner: Any = None,
        conversation: Any = None,
        dashboard: Any = None,
        dashboard_bitable: Any = None,
        file_tree_snapshots: Any = None,
        file_commands: Any = None,
        bot_open_ids: str = "",
        bot_user_ids: str = "",
        bot_names: str = "",
    ):
        self.projects_dir = projects_dir
        self.store = store
        self.agent_runner = agent_runner
        self.conversation = conversation
        self.dashboard = dashboard
        self.dashboard_bitable = dashboard_bitable
        self.file_commands = file_commands
        self.bot_open_ids = _split_identity_values(bot_open_ids)
        self.bot_user_ids = _split_identity_values(bot_user_ids)
        self.bot_names = _split_identity_values(bot_names)
        if file_tree_snapshots is not None:
            self.file_tree_snapshots = file_tree_snapshots
        elif FileTreeSnapshotManager is not None:
            self.file_tree_snapshots = FileTreeSnapshotManager(projects_dir.parent / ".feishu-file-tree-snapshots")
        else:
            self.file_tree_snapshots = None
        if dashboard is not None:
            self.phase_advance = PhaseAdvanceEngine(dashboard) if PhaseAdvanceEngine is not None else None
        else:
            self.phase_advance = None

    def list_projects(self) -> List[str]:
        if not self.projects_dir.is_dir():
            return []
        return [
            path.name
            for path in sorted(self.projects_dir.iterdir())
            if path.is_dir() and not path.name.startswith(("_", "."))
        ]

    def handle_text(
        self,
        chat_id: str,
        sender_id: str,
        text: str,
        chat_type: str,
        mentioned: bool = True,
    ) -> str:
        """Return reply text. In group chats ordinary unmentioned text is ignored."""
        content = self._clean_text(text)
        if chat_type == "group" and not mentioned:
            return ""
        if len(content) > 4000:
            return "消息过长，请将内容拆分为不超过 4000 个字符后再发送。"
        if not content:
            return self._help()

        if content in {"帮助", "help", "/help", "菜单"}:
            return self._help()
        if self.file_commands is not None and self.file_commands.matches(content):
            project, error = self._require_project(chat_id)
            if error:
                return error
            return self.file_commands.handle(project, chat_id, sender_id, content)
        if self.file_commands is None and (
            content == "文件"
            or bool(re.match(r"^文件路径\s*.+$", content))
            or bool(re.match(r"^发送文件\s*.+$", content))
            or content == "更新文件索引"
        ):
            return "文件索引服务尚未配置。请联系管理员设置 FEISHU_PIPELINE_APP_TOKEN。"
        if content in {"项目", "项目列表", "列表", "list"}:
            names = self.list_projects()
            return "可绑定项目：\n" + "\n".join(f"- {name}" for name in names) if names else "当前没有可绑定项目。"
        if content in {"状态", "status"}:
            return self._status(chat_id)
        if content in {"下一步", "next"}:
            return self._next_step(chat_id)
        if content in {"解除项目", "解绑", "unbind"}:
            self.store.unbind_project(chat_id)
            return "已解除本会话的项目绑定。"
        if content == "取消":
            return "已取消阶段推进。" if self.store.cancel_pending_phase_advance(chat_id, sender_id) else "当前没有待确认的阶段推进。"
        if content == "确认推进":
            target = self.store.take_pending_phase_advance(chat_id, sender_id)
            if target is None:
                return "没有可确认的阶段推进，或确认已过期。请重新发送“推进到 第N阶段”。"
            return self._advance_phase(chat_id, sender_id, target, force=True)

        if content in {"仪表盘", "dashboard"}:
            return self._short_dashboard(chat_id)
        if content in {"详细仪表盘", "详细", "detailed"}:
            return self._detailed_dashboard(chat_id)
        if content in {"更新仪表盘", "sync dashboard"}:
            return self._sync_dashboard(chat_id)
        if content in {"文件结构", "文件树", "file tree"}:
            return self._file_tree(chat_id)
        if content in {"更新文件结构", "同步文件结构", "sync file tree"}:
            return self._sync_file_tree(chat_id)
        if content in {"仪表盘配置", "配置仪表盘", "dashboard setup"}:
            return self._dashboard_setup_guide()

        file_search_match = re.match(r"^(?:查文件|搜索文件|find file)\s+(.+)$", content, flags=re.IGNORECASE)
        if file_search_match:
            return self._search_file_tree(chat_id, file_search_match.group(1).strip())

        advance_match = re.match(r"^(?:推进到|强制推进到)\s*(?:Phase\s*)?(?:第\s*)?(?:阶段\s*)?(\d+)(?:\s*阶段)?$", content, flags=re.IGNORECASE)
        if advance_match:
            force = content.startswith("强制")
            return self._advance_phase(chat_id, sender_id, int(advance_match.group(1)), force)

        bind_match = re.match(r"^(?:绑定项目|绑定|bind)\s+(.+)$", content, flags=re.IGNORECASE)
        if bind_match:
            return self._bind(chat_id, bind_match.group(1).strip())

        note_match = re.match(r"^(?:记录|需求|note)\s+(.+)$", content, flags=re.IGNORECASE)
        if note_match:
            return self._save_note(chat_id, sender_id, note_match.group(1).strip(), chat_type)

        workflow = resolve_workflow(content)
        if workflow:
            return self._run_agents(chat_id, content)

        if self.conversation is not None:
            return self.conversation.reply(chat_id, content, chat_type)
        return "对话引擎尚未配置。请联系管理员配置模型服务。"

    def _run_agents(self, chat_id: str, content: str) -> str:
        project_name = self.store.project_for_chat(chat_id)
        if not project_name:
            return "本会话尚未绑定项目。请先发送“绑定项目 项目名”。"
        if self.agent_runner is None:
            return "售前专家引擎尚未配置。请联系管理员配置 PRESALES_LLM_BASE_URL、PRESALES_LLM_API_KEY 和 PRESALES_LLM_MODEL。"
        if not self.store.claim_agent_run(chat_id):
            return "售前专家正在冷却中，请 30 秒后再发起下一次分析。"
        command = content.split(" ", 1)[0]
        task = content[len(command):].strip()
        try:
            result = self.agent_runner.run(project_name, command, task)
        except (RuntimeError, ValueError):
            return "售前专家暂时未能完成任务；请补充客户背景后重试，或联系管理员检查模型配置。"
        try:
            saved_path = result.output_path.relative_to(self.projects_dir / project_name)
        except ValueError:
            saved_path = result.output_path.name
        notice = f"\n{result.automation_notice}" if getattr(result, "automation_notice", "") else ""
        return f"{result.summary}\n已保存：{saved_path}{notice}"

    @staticmethod
    def _clean_text(text: str) -> str:
        return re.sub(r"\s+", " ", text or "").strip()

    def _help(self) -> str:
        return (
            "我是售前工作流助手，可把沟通沉淀进项目仓库。\n"
            "短任务（立即回复）：\n"
            "- 项目：查看可绑定项目\n"
            "- 绑定项目 <项目名>：将当前单聊或群聊绑定到项目\n"
            "- 状态 / 下一步：查看阶段、资料与行动建议\n"
            "- 仪表盘 / 详细仪表盘：查看材料完成状态\n"
            "- 文件结构：查看本地项目目录树摘要\n"
            "- 文件：查看多维表格文件索引清单\n"
            "- 查文件 <关键词>：按文件索引搜索\n"
            "- 文件路径 <文件名>：只返回本地路径，不上传文件\n"
            "- 仪表盘配置：查看 Base 可视化仪表盘的一次性配置说明\n"
            "\n长任务（先提示已开始，完成后发卡片）：\n"
            "- 更新仪表盘：扫描项目并同步到飞书多维表格\n"
            "- 更新文件结构：同步本地目录树到飞书多维表格\n"
            "- 更新文件索引：扫描本地文件并更新文件索引表\n"
            "- 发送文件 <文件名>：明确上传并发送本地文件附件\n"
            "\n阶段与记录：\n"
            "- 推进到 第N阶段：检查缺口后推进到目标阶段（也兼容 Phase N）\n"
            "- 强制推进到 第N阶段：跳过缺口直接推进\n"
            "- 缺口提示后回复“确认推进”执行，回复“取消”放弃\n"
            "- 记录 <内容>：写入客户输入，供后续发现与诊断使用\n"
            "- 分析需求 <问题>：Sales Engineer + Account Strategist 分析痛点与访谈重点\n"
            "- 构建方案 <问题>：Proposal Strategist + PM + UX Architect 生成方案建议\n"
            "- 商务方案 <问题>：分析演示、信任与商务边界\n"
            "- 交付规划 <问题>：生成计划、风险与验收建议\n"
            "- 方案自检 <问题>：Sales Coach 审查方案逻辑与证据\n"
            "- 解除项目：取消当前会话绑定\n"
            "群聊中请 @机器人 后可直接与模型对话；只有“记录 <内容>”会写入项目。专家指令需先绑定项目，并由管理员配置专家模型。"
        )

    def _require_project(self, chat_id: str) -> Tuple[Optional[str], Optional[str]]:
        """Resolve a bound project without conflating it with an error message."""
        project_name = self.store.project_for_chat(chat_id)
        if not project_name:
            return None, '本会话尚未绑定项目。发送"项目"查看列表，再发送"绑定项目 项目名"。'
        if project_name not in self.list_projects():
            return None, f"项目「{project_name}」已不存在。请重新绑定。"
        return project_name, None

    def _short_dashboard(self, chat_id: str) -> str:
        project, error = self._require_project(chat_id)
        if error:
            return error
        if self.dashboard is None:
            return "仪表盘引擎尚未配置。请联系管理员检查 config/phase_material_map.yaml。"
        try:
            return self.dashboard.build_short_dashboard(project)
        except FileNotFoundError as exc:
            return str(exc)

    def _detailed_dashboard(self, chat_id: str) -> str:
        project, error = self._require_project(chat_id)
        if error:
            return error
        if self.dashboard is None:
            return "仪表盘引擎尚未配置。请联系管理员检查 config/phase_material_map.yaml。"
        try:
            return self.dashboard.build_detailed_dashboard(project)
        except FileNotFoundError as exc:
            return str(exc)

    def _sync_dashboard(self, chat_id: str) -> str:
        project, error = self._require_project(chat_id)
        if error:
            return error
        if self.dashboard is None:
            return "仪表盘引擎尚未配置。"
        if self.dashboard_bitable is None:
            return "飞书多维表格尚未配置。请联系管理员设置 FEISHU_PIPELINE_APP_TOKEN。"
        try:
            scan = self.dashboard.scan_project(project)
            overview_id, detail_id = self.dashboard_bitable.ensure_tables()
            self.dashboard_bitable.sync_overview(overview_id, scan, bound_chat_id=chat_id, project_path=str(self.projects_dir / project))
            self.dashboard_bitable.sync_material_detail(detail_id, scan)
            file_tree_id = self.dashboard_bitable.ensure_file_tree_table()
            file_entries = self.dashboard.scan_file_tree(project)
            file_tree_result = self._apply_file_tree_diff(file_tree_id, project, file_entries)
            return (
                "仪表盘已同步到飞书多维表格。\n"
                "- 项目总览表：已更新\n"
                "- 材料明细表：已刷新\n"
                f"- 项目文件结构表：{file_tree_result}"
            )
        except Exception as exc:
            return f"同步失败：{exc}"

    def _file_tree(self, chat_id: str) -> str:
        project, error = self._require_project(chat_id)
        if error:
            return error
        if self.dashboard is None:
            return "文件结构扫描引擎尚未配置。请联系管理员检查 config/phase_material_map.yaml。"
        try:
            return self.dashboard.build_file_tree_summary(project)
        except FileNotFoundError as exc:
            return str(exc)

    def _search_file_tree(self, chat_id: str, keyword: str) -> str:
        project, error = self._require_project(chat_id)
        if error:
            return error
        if self.dashboard is None:
            return "文件结构扫描引擎尚未配置。"
        if not keyword:
            return "请发送“查文件 关键词”。"
        try:
            matches = self.dashboard.search_file_tree(project, keyword)
        except FileNotFoundError as exc:
            return str(exc)
        if not matches:
            return f"未找到包含「{keyword}」的文件或目录。"
        lines = [f"项目「{project}」中包含「{keyword}」的路径："]
        for entry in matches:
            lines.append(f"- [{entry.entry_type}] {entry.relative_path}")
        return "\n".join(lines)

    def _sync_file_tree(self, chat_id: str) -> str:
        project, error = self._require_project(chat_id)
        if error:
            return error
        if self.dashboard is None:
            return "文件结构扫描引擎尚未配置。"
        if self.dashboard_bitable is None:
            return "飞书多维表格尚未配置。请联系管理员设置 FEISHU_PIPELINE_APP_TOKEN。"
        try:
            entries = self.dashboard.scan_file_tree(project)
            table_id = self.dashboard_bitable.ensure_file_tree_table()
            result = self._apply_file_tree_diff(table_id, project, entries)
            return f"项目文件结构同步完成：{result}"
        except Exception as exc:
            return f"同步文件结构失败：{exc}"

    def _apply_file_tree_diff(self, table_id: str, project: str, entries: List[Any]) -> str:
        if self.file_tree_snapshots is None:
            self.dashboard_bitable.sync_file_tree(table_id, project, entries)
            return f"兼容模式全量刷新 {len(entries)} 项"
        diff = self.file_tree_snapshots.compare_and_replace(project, entries)
        if not diff.has_changes:
            return f"已是最新，本地与多维表格无需更新（共 {len(entries)} 项；快照：{diff.snapshot_path.name}）"
        stats = self.dashboard_bitable.sync_file_tree_incremental(table_id, project, diff)
        return (
            f"新增 {stats['added']} 项，更新 {stats['updated']} 项，删除 {stats['deleted']} 项，"
            f"未变 {diff.unchanged} 项（快照：{diff.snapshot_path.name}）"
        )

    def _dashboard_setup_guide(self) -> str:
        if DashboardBitable is None:
            return "仪表盘配置说明不可用；请联系管理员安装飞书自动化依赖。"
        return DashboardBitable.dashboard_setup_guide()

    def _advance_phase(self, chat_id: str, sender_id: str, target: int, force: bool) -> str:
        project, error = self._require_project(chat_id)
        if error:
            return error
        if self.phase_advance is None:
            return "阶段推进引擎尚未配置。"
        if target < 1 or target > 4:
            return "目标阶段必须是 Phase 1 ~ Phase 4。"
        result = self.phase_advance.advance(project, target, sender_id, force=force)
        if getattr(result, "blocked", False) and getattr(result, "gaps", []) and not force:
            self.store.set_pending_phase_advance(chat_id, sender_id, target)
        return result.message

    def _bind(self, chat_id: str, project_name: str) -> str:
        if project_name not in self.list_projects():
            names = self.list_projects()
            suffix = "；可选：" + "、".join(names) if names else ""
            return f"未找到项目「{project_name}」{suffix}"
        self.store.bind_project(chat_id, project_name)
        return f"已绑定项目「{project_name}」。现在可发送“状态”“下一步”或“记录 …”。"

    def _status(self, chat_id: str) -> str:
        project_name = self.store.project_for_chat(chat_id)
        if not project_name:
            return "本会话尚未绑定项目。发送“项目”查看列表，再发送“绑定项目 项目名”。"
        state = self._project_state(project_name)
        phase, phase_status = self._current_phase(state)
        source_count = self._source_count(project_name)
        return (
            f"项目：{project_name}\n"
            f"客户：{state.get('client_name') or '待补充'}\n"
            f"当前阶段：{phase_badge(phase, PHASE_NAMES.get(phase, '未识别'))}（状态：{phase_status}）\n"
            f"已沉淀客户输入：{source_count} 条\n"
            f"下一步：{self._phase_prompt(phase, project_name)}"
        )

    def _next_step(self, chat_id: str) -> str:
        project_name = self.store.project_for_chat(chat_id)
        if not project_name:
            return "本会话尚未绑定项目。请先发送“绑定项目 项目名”。"
        phase, _ = self._current_phase(self._project_state(project_name))
        return f"项目「{project_name}」下一步：{self._phase_prompt(phase, project_name)}"

    def _save_note(self, chat_id: str, sender_id: str, content: str, chat_type: str, implicit: bool = False) -> str:
        project_name = self.store.project_for_chat(chat_id)
        if not project_name:
            return "本会话尚未绑定项目。请先发送“绑定项目 项目名”。"
        if not content:
            return "请在“记录”后补充客户信息。"
        inputs = self.projects_dir / project_name / "00_sources" / "客户输入"
        inputs.mkdir(parents=True, exist_ok=True)
        now = datetime.now(timezone.utc)
        filename = f"feishu_message_{now.strftime('%Y%m%d_%H%M%S_%f')}.json"
        record = {
            "type": "feishu_message",
            "saved_at": now.isoformat(),
            "source": {"chat_id": chat_id, "sender_id": sender_id, "chat_type": chat_type},
            "data": {"content": content, "implicit_capture": implicit},
        }
        (inputs / filename).write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
        return f"已沉淀到「{project_name} / 00_sources / 客户输入」。后续 Phase 1 会把这条信息纳入痛点与干系人分析。"

    def _project_state(self, project_name: str) -> Dict[str, Any]:
        state_file = self.projects_dir / project_name / "PROJECT_STATE.md"
        if not state_file.exists():
            return {}
        text = state_file.read_text(encoding="utf-8")
        client = re.search(r"\|\s*客户名称\s*\|\s*([^|]*)\|", text)
        phases = {}
        for number, status in re.findall(r"\|\s*(\d+)\s*\|[^|]*\|\s*([^|]+)\|", text):
            phases[int(number)] = status.strip()
        return {"client_name": client.group(1).strip() if client else "", "phases": phases}

    @staticmethod
    def _current_phase(state: Dict[str, Any]) -> tuple[int, str]:
        phases = state.get("phases", {})
        for number in range(7):
            status = phases.get(number, "⬜")
            if status not in {"✅", "已完成"}:
                return number, status
        return 6, "✅"

    def _source_count(self, project_name: str) -> int:
        path = self.projects_dir / project_name / "00_sources" / "客户输入"
        return len([item for item in path.glob("*") if item.is_file()]) if path.is_dir() else 0

    @staticmethod
    def _phase_prompt(phase: int, project_name: str) -> str:
        if phase == 0:
            return f"补齐客户名称、行业和原始资料后，启动 {phase_label(1, PHASE_NAMES[1])}：开始 Phase 1 发现与诊断，项目：{project_name}。"
        if phase == 1:
            return f"汇总客户原话、会议纪要与干系人；然后启动 {phase_label(1, PHASE_NAMES[1])}：开始 Phase 1 发现与诊断，项目：{project_name}。"
        if phase == 2:
            return f"基于已确认痛点与受众，启动 {phase_label(2, PHASE_NAMES[2])}：开始 Phase 2 方案构建，项目：{project_name}。"
        if phase == 3:
            return f"补齐案例、演示与商务边界，启动 {phase_label(3, PHASE_NAMES[3])}：开始 Phase 3 信任与商务，项目：{project_name}。"
        if phase == 4:
            return f"明确验收、客户配合与风险，启动 {phase_label(4, PHASE_NAMES[4])}：开始 Phase 4 交付保障，项目：{project_name}。"
        if phase == 5:
            return f"确认受众与PPT版本，启动 {phase_label(5, PHASE_NAMES[5])}：开始 Phase 5 多版本 PPT 生成，项目：{project_name}。"
        return "由 Sales Coach 回检所有产物、问题闭环后归档。"
