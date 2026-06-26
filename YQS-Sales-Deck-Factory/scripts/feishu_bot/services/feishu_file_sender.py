"""Feishu file upload/send wrapper with local operation logging."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


class FeishuFileSender:
    def __init__(self, client: Any):
        self.client = client

    def send_file(self, chat_id: str, file_path: Path) -> str:
        return self.client.send_file(chat_id, file_path)


class FileOperationLogger:
    def __init__(self, projects_dir: Path):
        self.projects_dir = projects_dir

    def log_send(self, project_name: str, chat_id: str, sender_id: str, local_path: str, file_key: str) -> Path:
        log_dir = self.projects_dir / project_name / "00_sources" / "文件操作记录"
        log_dir.mkdir(parents=True, exist_ok=True)
        now = datetime.now(timezone.utc)
        log_path = log_dir / f"send_file_{now.strftime('%Y%m%d_%H%M%S_%f')}.json"
        log_path.write_text(json.dumps({
            "type": "send_file",
            "time": now.isoformat(),
            "project": project_name,
            "chat_id": chat_id,
            "sender_id": sender_id,
            "local_path": local_path,
            "file_key": file_key,
        }, ensure_ascii=False, indent=2), encoding="utf-8")
        return log_path
