"""Project dashboard engine: scans project directories against phase material map.

This module is free of Flask, Feishu SDK, and LLM dependencies so it can be
tested in isolation with temporary directories.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

import yaml

from phase_display import phase_label


# ---------------------------------------------------------------------------
# Dataclasses
# ---------------------------------------------------------------------------

@dataclass
class FileStatus:
    expected_name: str
    found_path: Optional[str] = None
    is_present: bool = False
    current_version: Optional[str] = None
    version_count: int = 0


@dataclass
class PackageStatus:
    package_id: str
    package_name: str
    package_number: Optional[int] = None
    total: int = 0
    completed: int = 0
    files: List[FileStatus] = field(default_factory=list)


@dataclass
class TransitionRecord:
    from_phase: str = ""
    to_phase: str = ""
    mode: str = "normal"
    missing_items: List[str] = field(default_factory=list)
    operator: str = ""
    time: str = ""


@dataclass
class BusinessPhaseState:
    current_phase: str = "phase_1"
    current_phase_name: str = "调研阶段"
    bound_chat_id: str = ""
    last_dashboard_updated_at: str = ""
    last_transition: Optional[TransitionRecord] = None


@dataclass
class ScanResult:
    project_name: str
    current_phase: str
    current_phase_name: str
    packages: List[PackageStatus] = field(default_factory=list)
    cross_cutting_packages: List[PackageStatus] = field(default_factory=list)
    extra_files: List[str] = field(default_factory=list)
    folder_stats: Dict[str, int] = field(default_factory=dict)
    material_index: Dict[str, Any] = field(default_factory=dict)
    previous_phase_summary: str = ""
    transition_mode: str = ""


@dataclass
class FileTreeEntry:
    project_name: str
    relative_path: str
    name: str
    parent: str
    entry_type: str
    extension: str = ""
    size_bytes: int = 0
    depth: int = 0
    modified_at: str = ""


# ---------------------------------------------------------------------------
# Dashboard Engine
# ---------------------------------------------------------------------------

class DashboardEngine:
    """Scans project directories against phase material map and produces dashboards."""

    def __init__(self, projects_dir: Path, config_path: Path):
        self.projects_dir = projects_dir
        self.config = self._load_config(config_path)
        self._phase_by_id: Dict[str, dict] = {p["id"]: p for p in self.config["phases"]}
        self._phase_names: Dict[str, str] = {p["id"]: p["name"] for p in self.config["phases"]}

    @staticmethod
    def _load_config(config_path: Path) -> dict:
        if not config_path.exists():
            raise FileNotFoundError(f"阶段映射配置未找到：{config_path}")
        with open(config_path, "r", encoding="utf-8") as fh:
            return yaml.safe_load(fh)

    # ------------------------------------------------------------------
    # State reading / writing
    # ------------------------------------------------------------------

    def _read_project_state(self, project_path: Path) -> BusinessPhaseState:
        """Read state from the project's Markdown table (the source of truth).

        Older pilot projects may contain dashboard YAML front-matter.  It is
        read only as a fallback so they remain visible, but new writes never
        create or update that second state store.
        """
        state_file = project_path / "PROJECT_STATE.md"
        if not state_file.exists():
            return BusinessPhaseState()

        text = state_file.read_text(encoding="utf-8")
        markdown_state = self._parse_markdown_phase_state(text)
        if markdown_state is not None:
            return markdown_state
        front_matter = self._parse_front_matter(text)
        if not front_matter:
            return BusinessPhaseState()

        transition = None
        lt = front_matter.get("last_transition")
        if isinstance(lt, dict):
            transition = TransitionRecord(
                from_phase=lt.get("from", ""),
                to_phase=lt.get("to", ""),
                mode=lt.get("mode", "normal"),
                missing_items=lt.get("missing_items", []),
                operator=lt.get("operator", ""),
                time=lt.get("time", ""),
            )

        return BusinessPhaseState(
            current_phase=front_matter.get("current_phase", "phase_1"),
            current_phase_name=front_matter.get("current_phase_name", "调研阶段"),
            bound_chat_id=front_matter.get("bound_chat_id", ""),
            last_dashboard_updated_at=front_matter.get("last_dashboard_updated_at", ""),
            last_transition=transition,
        )

    def _parse_markdown_phase_state(self, text: str) -> Optional[BusinessPhaseState]:
        current_match = re.search(r"^\|\s*当前阶段\s*\|\s*Phase\s*(\d+)\s*\|", text, re.MULTILINE)
        if not current_match:
            return None
        phase_number = int(current_match.group(1))
        phase_name = self._phase_names.get(f"phase_{phase_number}", f"Phase {phase_number}")
        row_match = re.search(
            rf"^\|\s*{phase_number}\s*\|\s*([^|]+?)\s*\|\s*([^|]+?)\s*\|",
            text,
            re.MULTILINE,
        )
        if row_match:
            phase_name = row_match.group(1).strip() or phase_name
        return BusinessPhaseState(
            current_phase=f"phase_{phase_number}",
            current_phase_name=phase_name,
        )

    @staticmethod
    def _parse_front_matter(text: str) -> Optional[dict]:
        """Extract YAML front-matter between --- fences at the top of a markdown file."""
        match = re.match(r"^---\s*\n(.*?)\n---", text, re.DOTALL)
        if not match:
            return None
        try:
            return yaml.safe_load(match.group(1)) or {}
        except yaml.YAMLError:
            return None

    def update_dashboard_state(self, project_path: Path, state: BusinessPhaseState) -> None:
        """Update the existing PROJECT_STATE.md table without creating YAML state."""
        state_file = project_path / "PROJECT_STATE.md"
        existing = state_file.read_text(encoding="utf-8") if state_file.exists() else ""
        body = re.sub(r"^---\s*\n.*?\n---\s*\n?", "", existing, count=1, flags=re.DOTALL)
        target_number = self._phase_number(state.current_phase)
        if target_number is None:
            raise ValueError(f"无效阶段标识：{state.current_phase}")

        body, metadata_count = re.subn(
            r"^(\|\s*当前阶段\s*\|\s*)Phase\s*\d+(\s*\|)",
            rf"\g<1>Phase {target_number}\g<2>",
            body,
            count=1,
            flags=re.MULTILINE,
        )
        if metadata_count:
            def update_row(match: re.Match) -> str:
                number = int(match.group(1))
                name = match.group(2).strip()
                status = "✅" if number < target_number else "🔄" if number == target_number else match.group(3).strip()
                return f"| {number} | {name} | {status} |{match.group(4)}"

            body = re.sub(
                r"^\|\s*(\d+)\s*\|\s*([^|]+?)\s*\|\s*([^|]+?)\s*\|(.*)$",
                update_row,
                body,
                flags=re.MULTILINE,
            )
        else:
            body = (
                f"# PROJECT_STATE — {project_path.name}\n\n"
                "| 字段 | 内容 |\n|---|---|\n"
                f"| 当前阶段 | Phase {target_number} |\n\n"
                "| Phase | 名称 | 状态 | 完成日期 | 备注 |\n|---|---|---|---|---|\n"
                f"| {target_number} | {state.current_phase_name} | 🔄 | | |\n\n{body}"
            )
        state_file.write_text(body, encoding="utf-8")

    @staticmethod
    def _phase_number(phase_id: str) -> Optional[int]:
        match = re.fullmatch(r"phase_(\d+)", phase_id)
        return int(match.group(1)) if match else None

    # ------------------------------------------------------------------
    # MATERIAL_INDEX.yaml
    # ------------------------------------------------------------------

    def _read_material_index(self, project_path: Path) -> dict:
        index_path = project_path / "MATERIAL_INDEX.yaml"
        if not index_path.exists():
            alternate = project_path / "_material_index.yaml"
            if alternate.exists():
                index_path = alternate
            else:
                return {}
        try:
            return yaml.safe_load(index_path.read_text(encoding="utf-8")) or {}
        except yaml.YAMLError:
            return {}

    # ------------------------------------------------------------------
    # Core scanning
    # ------------------------------------------------------------------

    def scan_project(self, project_name: str) -> ScanResult:
        """Full scan: reads state, index, walks phase dirs, produces ScanResult."""
        project_path = self.projects_dir / project_name
        if not project_path.is_dir():
            raise FileNotFoundError(f"项目目录不存在：{project_path}")

        state = self._read_project_state(project_path)
        material_index = self._read_material_index(project_path)
        phase_def = self._phase_by_id.get(state.current_phase)

        packages: List[PackageStatus] = []
        if phase_def:
            packages = [self._scan_package(project_path, pkg, material_index) for pkg in phase_def.get("material_packages", [])]

        cross_cutting = [
            self._scan_package(project_path, pkg, material_index)
            for pkg in self.config.get("cross_cutting", {}).get("material_packages", [])
        ]

        # Collect known file paths for supplementary detection
        known_paths: set[str] = set()
        for pkg in packages + cross_cutting:
            for f in pkg.files:
                if f.found_path:
                    known_paths.add(f.found_path)

        extra_files = self._scan_extra_files(project_path, phase_def, known_paths) if phase_def else []

        folder_stats = self._folder_stats(project_path, phase_def) if phase_def else {}

        prev_summary = self._compute_previous_phase_summary(state, project_path)

        return ScanResult(
            project_name=project_name,
            current_phase=state.current_phase,
            current_phase_name=state.current_phase_name,
            packages=packages,
            cross_cutting_packages=cross_cutting,
            extra_files=extra_files,
            folder_stats=folder_stats,
            material_index=material_index,
            previous_phase_summary=prev_summary,
            transition_mode=state.last_transition.mode if state.last_transition else "",
        )

    def _scan_package(self, project_path: Path, package_def: dict, material_index: dict) -> PackageStatus:
        """Scan one material package for expected files."""
        files: List[FileStatus] = []
        dirs = package_def.get("dirs", [])
        subcategory = package_def.get("subcategory")
        cross_phase_config = self.config.get("cross_phase_dirs", {})

        for expected in package_def.get("expected_files", []):
            found_path: Optional[str] = None
            version_count = 0
            current_version: Optional[str] = None

            # Check material index first
            index_entry = material_index.get("materials", {}).get(expected, {})
            if isinstance(index_entry, dict):
                idx_current = index_entry.get("current")
                versions = index_entry.get("versions", [])
                version_count = len(versions)
                if idx_current and (project_path / idx_current).exists():
                    current_version = idx_current

            # Scan directories for matching files
            matches: List[str] = []
            for dir_name in dirs:
                scan_dir = project_path / dir_name
                if not scan_dir.is_dir():
                    continue
                for entry in scan_dir.rglob("*"):
                    if not entry.is_file():
                        continue
                    if self._file_matches(entry, expected, dir_name, subcategory, cross_phase_config):
                        rel = str(entry.relative_to(project_path))
                        matches.append(rel)

            if matches:
                # Prefer the index-declared current version, otherwise first match
                if current_version and current_version in matches:
                    found_path = current_version
                else:
                    found_path = matches[0]
                # Count non-index-tracked versions
                if not version_count:
                    version_count = len(matches)

            files.append(FileStatus(
                expected_name=expected,
                found_path=found_path,
                is_present=found_path is not None,
                current_version=current_version or found_path,
                version_count=version_count,
            ))

        completed = sum(1 for f in files if f.is_present)
        return PackageStatus(
            package_id=package_def.get("id", ""),
            package_name=package_def.get("name", ""),
            package_number=package_def.get("number"),
            total=len(files),
            completed=completed,
            files=files,
        )

    @staticmethod
    def _file_matches(entry: Path, expected: str, dir_name: str, subcategory: Optional[str], cross_phase_config: dict) -> bool:
        """Check if a file matches an expected material name by keyword."""
        stem = entry.stem.lower().replace("_", "").replace("-", "").replace(" ", "")
        expected_key = expected.lower().replace("_", "").replace("-", "").replace(" ", "")

        if expected_key not in stem:
            return False

        # Cross-phase directory filtering
        if subcategory and dir_name in cross_phase_config:
            rules = cross_phase_config[dir_name]
            if subcategory == "demo":
                kw = [k.lower() for k in rules.get("demo_keywords", [])]
            elif subcategory == "business":
                kw = [k.lower() for k in rules.get("business_keywords", [])]
            else:
                return True
            if kw and not any(k in stem for k in kw):
                return False

        return True

    def _scan_extra_files(self, project_path: Path, phase_def: dict, known_paths: set) -> List[str]:
        """Find files in phase scan dirs not matched to any standard material."""
        extras: List[str] = []
        scan_dirs = phase_def.get("scan_dirs", []) + self.config.get("cross_cutting", {}).get("scan_dirs", [])

        for dir_name in set(scan_dirs):
            scan_dir = project_path / dir_name
            if not scan_dir.is_dir():
                continue
            for entry in scan_dir.rglob("*"):
                if not entry.is_file():
                    continue
                rel = str(entry.relative_to(project_path))
                if rel not in known_paths and not entry.name.startswith((".", "_")):
                    extras.append(rel)

        return sorted(extras)

    # ------------------------------------------------------------------
    # Folder statistics
    # ------------------------------------------------------------------

    @staticmethod
    def _folder_stats(project_path: Path, phase_def: dict) -> Dict[str, int]:
        stats: Dict[str, int] = {}
        for dir_name in phase_def.get("scan_dirs", []):
            scan_dir = project_path / dir_name
            if scan_dir.is_dir():
                count = sum(1 for e in scan_dir.rglob("*") if e.is_file())
                stats[dir_name] = count
            else:
                stats[dir_name] = 0
        return stats

    # ------------------------------------------------------------------
    # File tree scanning
    # ------------------------------------------------------------------

    def scan_file_tree(self, project_name: str) -> List[FileTreeEntry]:
        """Return a recursive, human-readable file tree for one project."""
        project_path = self.projects_dir / project_name
        if not project_path.is_dir():
            raise FileNotFoundError(f"项目目录不存在：{project_path}")

        entries: List[FileTreeEntry] = []
        for entry in sorted(project_path.rglob("*"), key=lambda p: str(p.relative_to(project_path)).lower()):
            rel = entry.relative_to(project_path)
            if self._is_hidden_or_internal(rel):
                continue
            rel_text = rel.as_posix()
            stat = entry.stat()
            is_dir = entry.is_dir()
            entries.append(FileTreeEntry(
                project_name=project_name,
                relative_path=rel_text + ("/" if is_dir else ""),
                name=entry.name,
                parent=rel.parent.as_posix() if rel.parent.as_posix() != "." else "",
                entry_type="目录" if is_dir else "文件",
                extension="" if is_dir else entry.suffix.lstrip(".").lower(),
                size_bytes=0 if is_dir else stat.st_size,
                depth=len(rel.parts),
                modified_at=datetime.fromtimestamp(stat.st_mtime, timezone.utc).isoformat(),
            ))
        return entries

    @staticmethod
    def _is_hidden_or_internal(rel_path: Path) -> bool:
        ignored_names = {"__pycache__", ".DS_Store"}
        return any(part.startswith(".") or part in ignored_names for part in rel_path.parts)

    def build_file_tree_summary(self, project_name: str, limit: int = 30) -> str:
        entries = self.scan_file_tree(project_name)
        dir_count = sum(1 for entry in entries if entry.entry_type == "目录")
        file_count = sum(1 for entry in entries if entry.entry_type == "文件")
        lines = [
            f"项目：{project_name}",
            f"本地文件结构：{dir_count} 个目录，{file_count} 个文件",
            "",
        ]
        for entry in entries[:limit]:
            indent = "  " * max(entry.depth - 1, 0)
            suffix = "/" if entry.entry_type == "目录" and not entry.name.endswith("/") else ""
            lines.append(f"{indent}- {entry.name}{suffix}")
        if len(entries) > limit:
            lines.append(f"... 还有 {len(entries) - limit} 项。发送“查文件 关键词”可按路径搜索。")
        lines.append("")
        lines.append("发送“更新文件结构”可同步到飞书多维表格。")
        return "\n".join(lines)

    def search_file_tree(self, project_name: str, keyword: str, limit: int = 20) -> List[FileTreeEntry]:
        needle = keyword.strip().lower()
        if not needle:
            return []
        return [
            entry for entry in self.scan_file_tree(project_name)
            if needle in entry.relative_path.lower() or needle in entry.name.lower()
        ][:limit]

    # ------------------------------------------------------------------
    # Completion helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _compute_completion(packages: List[PackageStatus]) -> tuple:
        total = sum(p.total for p in packages)
        completed = sum(p.completed for p in packages)
        return completed, total

    def _compute_previous_phase_summary(self, state: BusinessPhaseState, project_path: Path) -> str:
        current_num = int(state.current_phase.split("_")[-1]) if state.current_phase.startswith("phase_") else 1
        if current_num <= 1:
            return ""

        prev_phase_id = f"phase_{current_num - 1}"
        prev_def = self._phase_by_id.get(prev_phase_id)
        if not prev_def:
            return ""

        packages = [self._scan_package(project_path, pkg, {}) for pkg in prev_def.get("material_packages", [])]
        completed, total = self._compute_completion(packages)
        missing = [f.expected_name for p in packages for f in p.files if not f.is_present]
        summary = f"{prev_def['name']}：完成 {completed}/{total}"
        if missing:
            summary += f"，缺 {len(missing)} 项"
        return summary

    # ------------------------------------------------------------------
    # Dashboard formatters
    # ------------------------------------------------------------------

    def build_short_dashboard(self, project_name: str) -> str:
        scan = self.scan_project(project_name)

        phase_completed, phase_total = self._compute_completion(scan.packages)
        cc_completed, cc_total = self._compute_completion(scan.cross_cutting_packages)

        gaps: List[str] = []
        for pkg in scan.packages:
            for f in pkg.files:
                if not f.is_present:
                    gaps.append(f.expected_name)
        for pkg in scan.cross_cutting_packages:
            for f in pkg.files:
                if not f.is_present:
                    gaps.append(f.expected_name)

        next_step = self._compute_next_step(scan.current_phase, gaps)
        transition_note = ""
        if scan.transition_mode == "force":
            transition_note = f"\n推进状态：强制推进"

        lines = [
            f"项目：{project_name}",
            f"当前阶段：{phase_label(scan.current_phase, scan.current_phase_name)}",
            "",
            "本阶段材料完成度：",
        ]
        for pkg in scan.packages:
            lines.append(f"- {pkg.package_name}：{pkg.completed}/{pkg.total}")
        lines.append("")
        lines.append("贯穿材料：")
        for pkg in scan.cross_cutting_packages:
            lines.append(f"- {pkg.package_name}：{pkg.completed}/{pkg.total}")

        if gaps:
            lines.append("")
            lines.append(f"主要缺口：")
            for g in gaps[:8]:
                lines.append(f"- 缺少 {g}")

        if scan.previous_phase_summary:
            lines.append("")
            lines.append(f"上一阶段摘要：")
            lines.append(scan.previous_phase_summary)

        lines.append("")
        lines.append(f"下一步：")
        lines.append(next_step)

        if transition_note:
            lines.append(transition_note)

        return "\n".join(lines)

    def build_detailed_dashboard(self, project_name: str) -> str:
        scan = self.scan_project(project_name)

        lines = [
            f"项目：{project_name}",
            f"当前阶段：{phase_label(scan.current_phase, scan.current_phase_name)}",
        ]

        transition_note = ""
        if scan.transition_mode == "force":
            prev = scan.previous_phase_summary
            transition_note = f"\n推进状态：强制推进\n上一阶段摘要：{prev}" if prev else "\n推进状态：强制推进"
            if transition_note:
                lines.append(transition_note)

        lines.append("")

        # Phase packages
        lines.append("一、本阶段材料完成度")
        lines.append("")
        for pkg in scan.packages:
            lines.append(f"{pkg.package_name}：{pkg.completed}/{pkg.total}")
            for f in pkg.files:
                icon = "✅" if f.is_present else "❌"
                detail = f"{icon} {f.expected_name}"
                if f.current_version and f.is_present:
                    detail += f"（当前：{f.current_version}）"
                if f.version_count > 1:
                    detail += f" [{f.version_count} 个版本]"
                lines.append(detail)
            lines.append("")

        # Cross-cutting
        lines.append("二、贯穿材料")
        lines.append("")
        for pkg in scan.cross_cutting_packages:
            lines.append(f"{pkg.package_name}：{pkg.completed}/{pkg.total}")
            for f in pkg.files:
                icon = "✅" if f.is_present else "❌"
                detail = f"{icon} {f.expected_name}"
                if f.current_version and f.is_present:
                    detail += f"（当前：{f.current_version}）"
                lines.append(detail)
            lines.append("")

        # Folder stats
        if scan.folder_stats:
            lines.append("三、文件夹统计")
            lines.append("")
            for dir_name, count in scan.folder_stats.items():
                lines.append(f"{dir_name}：{count} 个文件")
            lines.append("")

        # Extra files
        if scan.extra_files:
            lines.append("四、补充材料")
            lines.append("")
            for extra in scan.extra_files:
                lines.append(f"- {extra}")
            lines.append("")

        # Previous phase
        if scan.previous_phase_summary:
            lines.append("五、上一阶段摘要")
            lines.append("")
            lines.append(scan.previous_phase_summary)

        return "\n".join(lines)

    @staticmethod
    def _compute_next_step(phase_id: str, gaps: List[str]) -> str:
        phase_num = int(phase_id.split("_")[-1]) if phase_id.startswith("phase_") else 1
        if gaps:
            return f"补齐 {len(gaps)} 项缺口后，可推进到 {phase_label(phase_num + 1)}。"
        if phase_num >= 4:
            return "所有阶段材料已完备，可归档。"
        return f"当前阶段材料已齐全，可推进到 {phase_label(phase_num + 1)}。"
