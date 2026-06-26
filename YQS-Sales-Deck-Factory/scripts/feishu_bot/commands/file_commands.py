"""File index and file sending commands for the Feishu bot."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Dict, List, Optional

from services.feishu_file_sender import FeishuFileSender, FileOperationLogger
from services.file_index_service import FileIndexService
from services.file_security import FileSecurity
from services.local_file_service import LocalFileService


class FileCommands:
    def __init__(
        self,
        projects_dir: Path,
        index_service: FileIndexService,
        local_files: LocalFileService,
        security: FileSecurity,
        sender: Optional[FeishuFileSender] = None,
        operation_logger: Optional[FileOperationLogger] = None,
    ):
        self.projects_dir = projects_dir
        self.index = index_service
        self.local_files = local_files
        self.security = security
        self.sender = sender
        self.operation_logger = operation_logger or FileOperationLogger(projects_dir)

    @staticmethod
    def matches(content: str) -> bool:
        return (
            content == "文件"
            or bool(re.match(r"^查文件\s*.+$", content))
            or bool(re.match(r"^文件路径\s*.+$", content))
            or bool(re.match(r"^发送文件\s*.+$", content))
            or content == "更新文件索引"
        )

    def handle(self, project_name: str, chat_id: str, sender_id: str, content: str) -> str:
        if content == "文件":
            return self.list_files(project_name)
        if content == "更新文件索引":
            return self.update_index(project_name)
        match = re.match(r"^查文件\s*(.+)$", content)
        if match:
            return self.search_files(project_name, match.group(1).strip())
        match = re.match(r"^文件路径\s*(.+)$", content)
        if match:
            return self.file_path(project_name, match.group(1).strip())
        match = re.match(r"^发送文件\s*(.+)$", content)
        if match:
            return self.send_file(project_name, chat_id, sender_id, match.group(1).strip())
        return ""

    def list_files(self, project_name: str) -> str:
        records = [record.get("fields", {}) for record in self.index.list_project_records(project_name)]
        existing = [fields for fields in records if fields.get("文件状态") != "缺失"]
        if not existing:
            return "当前还没有文件索引。请先发送：更新文件索引"
        groups: Dict[str, List[Dict[str, Any]]] = {}
        for fields in existing:
            key = str(fields.get("材料包") or fields.get("阶段") or "未分组")
            groups.setdefault(key, []).append(fields)
        lines = [f"项目：{project_name}", "", "当前文件清单："]
        for index, (group, items) in enumerate(sorted(groups.items()), start=1):
            lines.append(f"{index}. {group}")
            for item in sorted(items, key=lambda row: str(row.get("文件名", ""))):
                current = "（当前有效版）" if item.get("当前有效版本") == item.get("本地路径") else ""
                lines.append(f"- {item.get('文件名', '')}{current}")
            lines.append("")
        lines.append("如需获取本地路径，请发送：文件路径 文件名")
        lines.append("如需发送附件，请发送：发送文件 文件名")
        return "\n".join(lines).strip()

    def search_files(self, project_name: str, keyword: str) -> str:
        records = self.index.search(project_name, keyword)
        if not records:
            return f"未找到包含「{keyword}」的文件索引。你可以先发送：更新文件索引"
        lines = [f"匹配「{keyword}」的文件："]
        for fields in records[:20]:
            lines.append(f"- {fields.get('文件名')}｜{fields.get('材料包')}｜{fields.get('文件状态')}｜{fields.get('本地路径')}")
        if len(records) > 20:
            lines.append(f"... 还有 {len(records) - 20} 条，请换更具体的关键词。")
        return "\n".join(lines)

    def file_path(self, project_name: str, query: str) -> str:
        selected = self._select_one(project_name, query)
        if isinstance(selected, str):
            return selected
        path = selected.get("本地路径", "")
        return (
            f"文件：{selected.get('文件名')}\n"
            f"项目：{project_name}\n"
            f"材料包：{selected.get('材料包')}\n"
            "本地路径：\n"
            f"projects/{project_name}/{path}\n\n"
            "安全提示：当前仅返回本地路径，未上传文件到飞书。"
        )

    def update_index(self, project_name: str) -> str:
        entries = self.local_files.scan_project_index(project_name)
        result = self.index.sync_entries(project_name, entries)
        unregistered = sum(1 for entry in entries if entry.status == "未登记版本")
        return (
            "文件索引已更新。\n\n"
            f"新增索引：{result.added} 个\n"
            f"更新记录：{result.updated} 个\n"
            f"标记缺失：{result.missing} 个\n"
            f"未登记版本：{unregistered} 个\n\n"
            f"当前项目：{project_name}"
        )

    def send_file(self, project_name: str, chat_id: str, sender_id: str, query: str) -> str:
        if self.sender is None:
            return "文件发送器尚未配置。"
        selected = self._select_one(project_name, query)
        if isinstance(selected, str):
            return selected
        if selected.get("是否允许发送") != "是":
            return "该文件不允许通过飞书发送。\n原因：文件类型/权限/安全规则限制。"
        project_root = self.projects_dir / project_name
        local_path = str(selected.get("本地路径", ""))
        try:
            path = self.security.validate_sendable(project_root, local_path)
        except Exception as exc:
            return str(exc)
        file_key = self.sender.send_file(chat_id, path)
        self.operation_logger.log_send(project_name, chat_id, sender_id, local_path, file_key)
        return f"文件已发送：{selected.get('文件名')}"

    def _select_one(self, project_name: str, query: str):
        matches = self.index.search(project_name, query)
        if not matches:
            return f"未找到该文件索引。你可以先发送：更新文件索引"
        current = [item for item in matches if item.get("当前有效版本") and item.get("当前有效版本") == item.get("本地路径")]
        exact = [item for item in matches if str(item.get("文件名", "")).lower() == query.lower()]
        candidates = current or exact or matches
        if len(candidates) == 1:
            return candidates[0]
        lines = [f"找到多个匹配文件，请发送更精确的文件名或路径："]
        for item in candidates[:10]:
            lines.append(f"- {item.get('文件名')}｜{item.get('本地路径')}｜{item.get('文件状态')}")
        return "\n".join(lines)
