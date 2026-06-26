"""Validation shared by the Feishu CLI synchronization commands and CI."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List


@dataclass(frozen=True)
class SyncMap:
    entries: List[Dict[str, Any]]


def validate_sync_map(mapping: SyncMap, workspace_root: Path, require_doc_id: bool) -> List[str]:
    errors = []
    for index, entry in enumerate(mapping.entries, start=1):
        source = str(entry.get("source", "")).strip()
        if not source:
            errors.append(f"第 {index} 条缺少 source")
            continue
        full_path = (workspace_root / source).resolve()
        try:
            full_path.relative_to(workspace_root.resolve())
        except ValueError:
            errors.append(f"第 {index} 条 source 超出工作区：{source}")
            continue
        if not full_path.is_file() or full_path.suffix.lower() != ".md":
            errors.append(f"第 {index} 条 Markdown 不存在：{source}")
        if require_doc_id and not str(entry.get("doc_id", "")).strip():
            errors.append(f"第 {index} 条缺少 doc_id：{source}")
    return errors
