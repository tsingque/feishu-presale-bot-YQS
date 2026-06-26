"""Feishu Bitable file index table service."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Dict, List, Tuple

from services.local_file_service import FileIndexEntry


FILE_INDEX_TABLE_NAME = "文件索引表"
FILE_INDEX_FIELDS: Tuple[Tuple[str, str], ...] = (
    ("项目名称", "text"),
    ("材料包", "text"),
    ("阶段", "text"),
    ("文件名", "text"),
    ("文件类型", "text"),
    ("本地路径", "text"),
    ("是否标准材料", "text"),
    ("是否贯穿材料", "text"),
    ("当前有效版本", "text"),
    ("版本数量", "number"),
    ("文件状态", "text"),
    ("是否允许发送", "text"),
    ("最近更新时间", "text"),
    ("来源", "text"),
    ("备注", "text"),
)


@dataclass
class FileIndexSyncResult:
    added: int = 0
    updated: int = 0
    missing: int = 0
    unchanged: int = 0


class FileIndexService:
    def __init__(self, client: Any, app_token: str):
        self.client = client
        self.app_token = app_token

    def ensure_table(self) -> str:
        tables = {table["name"]: table["table_id"] for table in self.client.list_tables(self.app_token)}
        table_id = tables.get(FILE_INDEX_TABLE_NAME)
        if not table_id:
            table_id = self.client.create_table(self.app_token, FILE_INDEX_TABLE_NAME)
        existing = {field["name"] for field in self.client.list_fields(self.app_token, table_id)}
        for name, field_type in FILE_INDEX_FIELDS:
            if name not in existing:
                self.client.create_field(self.app_token, table_id, name, field_type)
        return table_id

    def list_project_records(self, project_name: str) -> List[Dict[str, Any]]:
        table_id = self.ensure_table()
        return self.client.list_records_by_project(self.app_token, table_id, project_name)

    def search(self, project_name: str, keyword: str) -> List[Dict[str, Any]]:
        needle = keyword.strip().lower()
        if not needle:
            return []
        results = []
        for record in self.list_project_records(project_name):
            fields = record.get("fields", {})
            haystack = "\n".join(str(fields.get(name, "")) for name in ("文件名", "材料包", "阶段", "备注", "本地路径")).lower()
            if needle in haystack:
                results.append(fields)
        return results

    def sync_entries(self, project_name: str, entries: List[FileIndexEntry]) -> FileIndexSyncResult:
        table_id = self.ensure_table()
        existing_records = self.client.list_records_by_project(self.app_token, table_id, project_name)
        existing_by_path = {
            str(record.get("fields", {}).get("本地路径", "")): record
            for record in existing_records
            if record.get("fields", {}).get("本地路径")
        }
        current_by_path = {entry.local_path: entry for entry in entries}
        result = FileIndexSyncResult()

        for local_path, entry in current_by_path.items():
            fields = self._fields(entry)
            existing = existing_by_path.get(local_path)
            if not existing:
                self.client.create_record(self.app_token, table_id, fields)
                result.added += 1
                continue
            old_fields = dict(existing.get("fields", {}))
            comparable_old = {key: old_fields.get(key, "") for key in fields if key != "最近更新时间"}
            comparable_new = {key: value for key, value in fields.items() if key != "最近更新时间"}
            if comparable_old == comparable_new:
                result.unchanged += 1
            else:
                self.client.update_record(self.app_token, table_id, str(existing["record_id"]), fields)
                result.updated += 1

        now = datetime.now(timezone.utc).isoformat()
        for local_path, record in existing_by_path.items():
            if local_path in current_by_path:
                continue
            fields = dict(record.get("fields", {}))
            if fields.get("文件状态") == "缺失":
                result.unchanged += 1
                continue
            fields["文件状态"] = "缺失"
            fields["是否允许发送"] = "否"
            fields["最近更新时间"] = now
            self.client.update_record(self.app_token, table_id, str(record["record_id"]), fields)
            result.missing += 1
        return result

    @staticmethod
    def _fields(entry: FileIndexEntry) -> Dict[str, Any]:
        return {
            "项目名称": entry.project_name,
            "材料包": entry.package,
            "阶段": entry.phase,
            "文件名": entry.file_name,
            "文件类型": entry.file_type,
            "本地路径": entry.local_path,
            "是否标准材料": "是" if entry.is_standard else "否",
            "是否贯穿材料": "是" if entry.is_cross_cutting else "否",
            "当前有效版本": entry.current_version,
            "版本数量": entry.version_count,
            "文件状态": entry.status,
            "是否允许发送": "是" if entry.allow_send else "否",
            "最近更新时间": datetime.now(timezone.utc).isoformat(),
            "来源": entry.source,
            "备注": entry.remark,
        }
