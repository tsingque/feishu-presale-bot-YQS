"""Security rules for local file access and Feishu file sending."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Set, Tuple

import yaml


@dataclass
class FileSecurityRules:
    max_file_size_mb: int = 20
    allowed_extensions: Set[str] = None  # type: ignore[assignment]
    blocked_names: Set[str] = None  # type: ignore[assignment]
    blocked_dirs: Set[str] = None  # type: ignore[assignment]
    blocked_extensions: Set[str] = None  # type: ignore[assignment]

    def __post_init__(self) -> None:
        self.allowed_extensions = self.allowed_extensions or {".md", ".docx", ".pptx", ".pdf", ".png", ".jpg", ".jpeg", ".xlsx", ".svg"}
        self.blocked_names = self.blocked_names or {".env", ".DS_Store"}
        self.blocked_dirs = self.blocked_dirs or {".git", "node_modules", "__pycache__"}
        self.blocked_extensions = self.blocked_extensions or {".pem", ".key", ".crt", ".p12", ".pfx"}

    @classmethod
    def from_yaml(cls, path: Path) -> "FileSecurityRules":
        if not path.exists():
            return cls()
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        return cls(
            max_file_size_mb=int(data.get("max_file_size_mb", 20)),
            allowed_extensions=_normalise_exts(data.get("allowed_extensions", [])) or None,
            blocked_names=set(data.get("blocked_names", [])) or None,
            blocked_dirs=set(data.get("blocked_dirs", [])) or None,
            blocked_extensions=_normalise_exts(data.get("blocked_extensions", [])) or None,
        )


class FileSecurity:
    def __init__(self, rules: FileSecurityRules):
        self.rules = rules

    def resolve_within_project(self, project_root: Path, local_path: str) -> Path:
        root = project_root.resolve()
        candidate = (root / local_path).resolve() if not Path(local_path).is_absolute() else Path(local_path).resolve()
        if candidate != root and root not in candidate.parents:
            raise ValueError("路径不在当前项目目录内。")
        return candidate

    def validate_index_path(self, project_root: Path, local_path: str) -> Tuple[bool, str, Path]:
        try:
            path = self.resolve_within_project(project_root, local_path)
        except ValueError as exc:
            return False, str(exc), project_root
        if self._has_blocked_part(path.relative_to(project_root.resolve()).parts):
            return False, "路径包含隐藏文件、系统目录或被禁止目录。", path
        return True, "", path

    def validate_sendable(self, project_root: Path, local_path: str) -> Path:
        path = self.resolve_within_project(project_root, local_path)
        rel_parts = path.relative_to(project_root.resolve()).parts
        if self._has_blocked_part(rel_parts):
            raise ValueError("该文件不允许通过飞书发送。原因：路径包含隐藏文件、系统目录或被禁止目录。")
        if not path.exists() or not path.is_file():
            raise FileNotFoundError(f"索引存在，但本地文件缺失：{local_path}")
        suffix = path.suffix.lower()
        if suffix in self.rules.blocked_extensions or path.name in self.rules.blocked_names:
            raise ValueError("该文件不允许通过飞书发送。原因：文件类型/权限/安全规则限制。")
        if suffix not in self.rules.allowed_extensions:
            raise ValueError("该文件不允许通过飞书发送。原因：文件类型不在白名单内。")
        max_bytes = self.rules.max_file_size_mb * 1024 * 1024
        if path.stat().st_size > max_bytes:
            raise ValueError(f"该文件不允许通过飞书发送。原因：文件超过 {self.rules.max_file_size_mb}MB。")
        return path

    def _has_blocked_part(self, parts: Iterable[str]) -> bool:
        for part in parts:
            if not part or part.startswith("."):
                return True
            if part in self.rules.blocked_dirs or part in self.rules.blocked_names:
                return True
            if Path(part).suffix.lower() in self.rules.blocked_extensions:
                return True
        return False


def _normalise_exts(values) -> Set[str]:
    return {str(value).lower() if str(value).startswith(".") else f".{str(value).lower()}" for value in values or []}
