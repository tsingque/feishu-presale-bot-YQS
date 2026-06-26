"""Deterministic Feishu pipeline sync and project-status notification helpers."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Protocol


STANDARD_PIPELINE_FIELDS = (
    ("项目键", "text"), ("项目名称", "text"), ("客户名称", "text"), ("所属行业", "text"),
    ("项目类型", "text"), ("当前Phase", "text"), ("阶段状态", "text"), ("客户输入数", "number"),
    ("最近更新时间", "text"), ("项目路径", "text"), ("最近专家产物", "text"),
)

DASHBOARD_OVERVIEW_FIELDS = (
    ("项目名称", "text"), ("当前阶段", "text"), ("阶段名称", "text"),
    ("阶段完成度", "text"), ("缺失材料数", "number"), ("贯穿材料完成度", "text"),
    ("上一阶段摘要", "text"), ("下一步动作", "text"), ("推进状态", "text"),
    ("最近更新时间", "text"), ("绑定群ID", "text"), ("项目目录路径", "text"),
)

DASHBOARD_MATERIAL_FIELDS = (
    ("项目名称", "text"), ("当前阶段", "text"), ("材料包", "text"),
    ("文件名", "text"), ("所在目录", "text"), ("是否标准材料", "text"),
    ("是否存在", "text"), ("是否贯穿材料", "text"), ("当前有效版本", "text"),
    ("版本数量", "number"), ("状态", "text"), ("最近更新时间", "text"),
)


def ensure_pipeline_table(client: Any, app_token: str, table_id: str) -> str:
    """Reuse the configured table, or create/find the standard sales pipeline table."""
    tables = client.list_tables(app_token)
    if table_id:
        if any(item.get("table_id") == table_id for item in tables):
            selected = table_id
        else:
            raise RuntimeError("配置的销售管道 Table ID 不存在或无访问权限")
    else:
        matched = next((item for item in tables if item.get("name") == "销售管道"), None)
        selected = matched["table_id"] if matched else client.create_table(app_token, "销售管道")
    existing = {item.get("name") for item in client.list_fields(app_token, selected)}
    for name, field_type in STANDARD_PIPELINE_FIELDS:
        if name not in existing:
            client.create_field(app_token, selected, name, field_type)
    return selected


@dataclass(frozen=True)
class ProjectStatus:
    project_key: str
    project_name: str
    client_name: str
    industry: str
    project_type: str
    current_phase: str
    phase_status: str
    client_input_count: int
    latest_artifact: str
    project_path: str
    updated_at: str

    def fields(self) -> Dict[str, Any]:
        return {
            "项目键": self.project_key,
            "项目名称": self.project_name,
            "客户名称": self.client_name,
            "所属行业": self.industry,
            "项目类型": self.project_type,
            "当前Phase": self.current_phase,
            "阶段状态": self.phase_status,
            "客户输入数": self.client_input_count,
            "最近更新时间": self.updated_at,
            "项目路径": self.project_path,
            "最近专家产物": self.latest_artifact,
        }


@dataclass(frozen=True)
class SyncResult:
    pipeline_updated: bool
    notified: bool


class AutomationClient(Protocol):
    def upsert_pipeline_record(self, app_token: str, table_id: str, project_key: str, fields: Dict[str, Any]) -> str:
        ...

    def send_card(self, chat_id: str, card: Dict[str, Any]) -> None:
        ...


def _field(text: str, label: str) -> str:
    match = re.search(rf"\|\s*{re.escape(label)}\s*\|\s*([^|]*)\|", text)
    return match.group(1).strip() if match else ""


def _phase(text: str) -> tuple[str, str]:
    rows = re.findall(r"\|\s*(\d+)\s*\|[^|]*\|\s*([^|]+)\|", text)
    for number, status in rows:
        if status.strip() not in {"✅", "已完成"}:
            return f"Phase {number}", status.strip()
    return (f"Phase {rows[-1][0]}", "✅") if rows else ("Phase 0", "⬜")


def collect_project_status(project_path: Path) -> ProjectStatus:
    state_path = project_path / "PROJECT_STATE.md"
    text = state_path.read_text(encoding="utf-8") if state_path.exists() else ""
    phase, phase_status = _phase(text)
    client_inputs = project_path / "00_sources" / "客户输入"
    count = len([path for path in client_inputs.glob("*") if path.is_file()]) if client_inputs.is_dir() else 0
    artifacts = [path for path in project_path.rglob("feishu_*.md") if path.is_file()]
    latest = max(artifacts, key=lambda item: item.stat().st_mtime).relative_to(project_path).as_posix() if artifacts else ""
    project_code = _field(text, "项目代号")
    return ProjectStatus(
        project_key=project_code or project_path.name,
        project_name=project_path.name,
        client_name=_field(text, "客户名称"),
        industry=_field(text, "所属行业"),
        project_type=_field(text, "项目类型"),
        current_phase=phase,
        phase_status=phase_status,
        client_input_count=count,
        latest_artifact=latest,
        project_path=str(project_path),
        updated_at=datetime.now(timezone.utc).isoformat(),
    )


def build_status_card(status: ProjectStatus, reason: str) -> Dict[str, Any]:
    title = "售前专家任务完成" if reason == "agent_completed" else "售前项目状态更新"
    return {
        "config": {"wide_screen_mode": True},
        "header": {"title": {"tag": "plain_text", "content": title}, "template": "blue"},
        "elements": [
            {"tag": "div", "fields": [
                {"is_short": True, "text": {"tag": "lark_md", "content": f"**项目**\n{status.project_name}"}},
                {"is_short": True, "text": {"tag": "lark_md", "content": f"**阶段**\n{status.current_phase} {status.phase_status}"}},
                {"is_short": True, "text": {"tag": "lark_md", "content": f"**客户输入**\n{status.client_input_count} 条"}},
                {"is_short": True, "text": {"tag": "lark_md", "content": f"**最新产物**\n{status.latest_artifact or '暂无'}"}},
            ]},
        ],
    }


class AutomationFacade:
    def __init__(self, client: AutomationClient, app_token: str, table_id: str, notify_chat_id: str, snapshot_path: Path):
        self.client = client
        self.app_token = app_token
        self.table_id = table_id
        self.notify_chat_id = notify_chat_id
        self.snapshot_path = snapshot_path

    def _load_snapshot(self) -> Dict[str, str]:
        try:
            value = json.loads(self.snapshot_path.read_text(encoding="utf-8"))
            return value if isinstance(value, dict) else {}
        except (OSError, json.JSONDecodeError):
            return {}

    def _save_snapshot(self, snapshot: Dict[str, str]) -> None:
        self.snapshot_path.parent.mkdir(parents=True, exist_ok=True)
        self.snapshot_path.write_text(json.dumps(snapshot, ensure_ascii=False, indent=2), encoding="utf-8")

    @staticmethod
    def _fingerprint(status: ProjectStatus, reason: str) -> str:
        value = json.dumps({"reason": reason, **asdict(status)}, ensure_ascii=False, sort_keys=True)
        return hashlib.sha256(value.encode("utf-8")).hexdigest()

    def sync_project(self, status: ProjectStatus, reason: str) -> SyncResult:
        self.client.upsert_pipeline_record(self.app_token, self.table_id, status.project_key, status.fields())
        snapshot = self._load_snapshot()
        fingerprint = self._fingerprint(status, reason)
        key = f"{status.project_key}:{reason}"
        if snapshot.get(key) == fingerprint:
            return SyncResult(pipeline_updated=True, notified=False)
        self.client.send_card(self.notify_chat_id, build_status_card(status, reason))
        snapshot[key] = fingerprint
        self._save_snapshot(snapshot)
        return SyncResult(pipeline_updated=True, notified=True)
