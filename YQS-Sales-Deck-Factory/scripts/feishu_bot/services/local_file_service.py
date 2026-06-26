"""Local project file repository scanning for the Feishu file index."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

import yaml

from dashboard_engine import DashboardEngine, FileTreeEntry
from phase_display import phase_label
from services.file_security import FileSecurity


@dataclass
class FileIndexEntry:
    project_name: str
    package: str
    phase: str
    file_name: str
    file_type: str
    local_path: str
    is_standard: bool
    is_cross_cutting: bool
    current_version: str
    version_count: int
    status: str
    allow_send: bool
    source: str
    remark: str = ""


class LocalFileService:
    def __init__(self, projects_dir: Path, dashboard: DashboardEngine, security: FileSecurity):
        self.projects_dir = projects_dir
        self.dashboard = dashboard
        self.security = security

    def scan_project_index(self, project_name: str) -> List[FileIndexEntry]:
        project_root = self.projects_dir / project_name
        if not project_root.is_dir():
            raise FileNotFoundError(f"项目目录不存在：{project_root}")
        material_index = self.dashboard._read_material_index(project_root)
        current_by_path, version_count_by_path, material_name_by_path = self._material_index_maps(material_index)
        package_lookup = self._package_lookup(project_root)
        rows: List[FileIndexEntry] = []
        for entry in self.dashboard.scan_file_tree(project_name):
            if entry.entry_type != "文件":
                continue
            safe, reason, path = self.security.validate_index_path(project_root, entry.relative_path)
            if not safe:
                continue
            package = package_lookup.get(entry.relative_path, {})
            material_name = material_name_by_path.get(entry.relative_path, "")
            current_version = current_by_path.get(entry.relative_path, "")
            version_count = version_count_by_path.get(entry.relative_path, 1 if material_name else 0)
            is_current = bool(current_version and current_version == entry.relative_path)
            status = "已存在" if path.exists() else "缺失"
            if material_name and not is_current and version_count > 1:
                status = "已归档"
            if not package:
                status = "未登记版本" if not material_name else status
            rows.append(FileIndexEntry(
                project_name=project_name,
                package=package.get("package", "未登记"),
                phase=package.get("phase", ""),
                file_name=entry.name,
                file_type=entry.extension or path.suffix.lstrip(".").lower(),
                local_path=entry.relative_path,
                is_standard=bool(package),
                is_cross_cutting=package.get("phase", "") == "贯穿",
                current_version=current_version or entry.relative_path if is_current else current_version,
                version_count=version_count,
                status=status,
                allow_send=self._is_send_allowed(project_root, entry.relative_path),
                source="本地扫描",
                remark=f"材料：{material_name}" if material_name else "",
            ))
        return sorted(rows, key=lambda item: (item.phase, item.package, item.file_name, item.local_path))

    def _is_send_allowed(self, project_root: Path, local_path: str) -> bool:
        try:
            self.security.validate_sendable(project_root, local_path)
            return True
        except Exception:
            return False

    def _material_index_maps(self, material_index: Dict[str, Any]):
        current_by_path: Dict[str, str] = {}
        version_count_by_path: Dict[str, int] = {}
        material_name_by_path: Dict[str, str] = {}
        materials = material_index.get("materials", {}) if isinstance(material_index, dict) else {}
        for material_name, value in materials.items():
            if not isinstance(value, dict):
                continue
            current = str(value.get("current") or "")
            versions = [str(item) for item in value.get("versions", []) if item]
            paths = set(versions + ([current] if current else []))
            for path in paths:
                material_name_by_path[path] = str(material_name)
                version_count_by_path[path] = max(len(versions), 1)
                if current:
                    current_by_path[path] = current
        return current_by_path, version_count_by_path, material_name_by_path

    def _package_lookup(self, project_root: Path) -> Dict[str, Dict[str, str]]:
        lookup: Dict[str, Dict[str, str]] = {}
        packages = []
        for phase in self.dashboard.config.get("phases", []):
            for package in phase.get("material_packages", []):
                packages.append((phase_label(phase.get("number"), phase.get("name", "")), package))
        for package in self.dashboard.config.get("cross_cutting", {}).get("material_packages", []):
            packages.append(("贯穿", package))
        for phase_name, package in packages:
            for dir_name in package.get("dirs", []):
                scan_dir = project_root / dir_name
                if not scan_dir.is_dir():
                    continue
                for path in scan_dir.rglob("*"):
                    if not path.is_file():
                        continue
                    rel = path.relative_to(project_root).as_posix()
                    if any(_normalise(expected) in _normalise(path.stem) for expected in package.get("expected_files", [])):
                        lookup.setdefault(rel, {"phase": phase_name, "package": package.get("name", "")})
        return lookup


def _normalise(value: str) -> str:
    return str(value).lower().replace("_", "").replace("-", "").replace(" ", "")
