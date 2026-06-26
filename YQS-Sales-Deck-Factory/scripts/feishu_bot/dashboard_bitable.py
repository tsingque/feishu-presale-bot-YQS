"""Bitable dual-table sync for the dashboard system.

Manages two tables in Feishu Bitable:
- 项目仪表盘总览 (project overview)
- 材料明细 (material detail)
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any, Dict, List, Optional, Tuple

from dashboard_engine import FileTreeEntry, ScanResult
from file_tree_snapshot import FileTreeDiff
from phase_display import phase_label

if TYPE_CHECKING:
    from lark_sdk_client import LarkSdkClient


DASHBOARD_OVERVIEW_FIELDS: Tuple[Tuple[str, str], ...] = (
    ("项目键", "text"),
    ("项目名称", "text"),
    ("当前阶段", "text"),
    ("阶段名称", "text"),
    ("阶段完成度", "text"),
    ("阶段完成率", "number"),
    ("阶段已完成数", "number"),
    ("阶段应有数", "number"),
    ("缺失材料数", "number"),
    ("贯穿材料完成度", "text"),
    ("贯穿材料完成率", "number"),
    ("材料包完成度", "text"),
    ("上一阶段摘要", "text"),
    ("下一步动作", "text"),
    ("推进状态", "text"),
    ("最近更新时间", "text"),
    ("绑定群ID", "text"),
    ("项目目录路径", "text"),
)

DASHBOARD_MATERIAL_FIELDS: Tuple[Tuple[str, str], ...] = (
    ("项目名称", "text"),
    ("当前阶段", "text"),
    ("材料包", "text"),
    ("文件名", "text"),
    ("所在目录", "text"),
    ("是否标准材料", "text"),
    ("是否存在", "text"),
    ("是否贯穿材料", "text"),
    ("是否补充材料", "text"),
    ("当前有效版本", "text"),
    ("版本数量", "number"),
    ("材料包完成数", "number"),
    ("材料包应有数", "number"),
    ("材料包完成率", "number"),
    ("状态", "text"),
    ("最近更新时间", "text"),
)

FILE_TREE_FIELDS: Tuple[Tuple[str, str], ...] = (
    ("项目名称", "text"),
    ("相对路径", "text"),
    ("名称", "text"),
    ("父目录", "text"),
    ("类型", "text"),
    ("扩展名", "text"),
    ("文件大小", "number"),
    ("层级", "number"),
    ("本地修改时间", "text"),
    ("最近同步时间", "text"),
)

OVERVIEW_TABLE_NAME = "项目仪表盘总览"
DETAIL_TABLE_NAME = "材料明细"
FILE_TREE_TABLE_NAME = "项目文件结构"


class DashboardBitable:
    """Manages the dual-table dashboard structure in Feishu Bitable."""

    def __init__(self, client: "LarkSdkClient", app_token: str):
        self.client = client
        self.app_token = app_token

    def ensure_tables(self) -> Tuple[str, str]:
        """Ensure both overview and detail tables exist. Returns (overview_id, detail_id)."""
        tables = {t["name"]: t["table_id"] for t in self.client.list_tables(self.app_token)}

        overview_id = tables.get(OVERVIEW_TABLE_NAME)
        if not overview_id:
            overview_id = self.client.create_table(self.app_token, OVERVIEW_TABLE_NAME)

        detail_id = tables.get(DETAIL_TABLE_NAME)
        if not detail_id:
            detail_id = self.client.create_table(self.app_token, DETAIL_TABLE_NAME)

        self._ensure_fields(overview_id, DASHBOARD_OVERVIEW_FIELDS)
        self._ensure_fields(detail_id, DASHBOARD_MATERIAL_FIELDS)

        return overview_id, detail_id

    def ensure_file_tree_table(self) -> str:
        """Ensure the local project file tree table exists. Returns table_id."""
        tables = {t["name"]: t["table_id"] for t in self.client.list_tables(self.app_token)}
        table_id = tables.get(FILE_TREE_TABLE_NAME)
        if not table_id:
            table_id = self.client.create_table(self.app_token, FILE_TREE_TABLE_NAME)
        self._ensure_fields(table_id, FILE_TREE_FIELDS)
        return table_id

    def _ensure_fields(self, table_id: str, fields_def: Tuple[Tuple[str, str], ...]) -> None:
        existing = {f["name"] for f in self.client.list_fields(self.app_token, table_id)}
        for name, field_type in fields_def:
            if name not in existing:
                self.client.create_field(self.app_token, table_id, name, field_type)

    @staticmethod
    def dashboard_setup_guide() -> str:
        """Instructions for the real Base dashboard page, not a chat summary.

        Feishu's public server API currently lists/copies dashboards but does
        not create arbitrary dashboard pages or visual widgets.  The robot
        creates the two source tables and keeps them current; an administrator
        performs this one-time UI setup in the Base.
        """
        return (
            "这是飞书 Base 的可视化仪表盘配置，不是群消息摘要。\n"
            "请在飞书多维表格页面手动创建一个“仪表盘”页面，然后添加：\n"
            "1. 指标卡：当前阶段（项目仪表盘总览 / 当前阶段）\n"
            "2. 指标卡：本阶段完成度（项目仪表盘总览 / 阶段完成率）\n"
            "3. 指标卡：缺失材料数（项目仪表盘总览 / 缺失材料数）\n"
            "4. 进度图：阶段已完成数 ÷ 阶段应有数（项目仪表盘总览）\n"
            "5. 柱状图：按材料包统计材料包完成率（材料明细）\n"
            "6. 饼图：按状态统计已完成、缺失、补充材料（材料明细）\n"
            "7. 表格：筛选状态=缺失（材料明细）\n"
            "8. 表格：按最近更新时间倒序，或筛选是否补充材料=是（材料明细）\n"
            "9. 筛选器：当前阶段、材料包、状态。\n"
            "机器人“更新仪表盘”只负责创建/更新两张源表及其数据。"
        )

    # ------------------------------------------------------------------
    # Overview table
    # ------------------------------------------------------------------

    def sync_overview(self, table_id: str, scan: ScanResult, bound_chat_id: str = "", project_path: str = "") -> str:
        """Upsert a row into the project overview table. Returns record_id."""
        phase_completed = sum(p.completed for p in scan.packages)
        phase_total = sum(p.total for p in scan.packages)
        cc_completed = sum(p.completed for p in scan.cross_cutting_packages)
        cc_total = sum(p.total for p in scan.cross_cutting_packages)

        missing_names = {
            f.expected_name
            for pkg in scan.packages + scan.cross_cutting_packages
            for f in pkg.files
            if not f.is_present
        }
        gaps_count = len(missing_names)
        package_summary = "；".join(f"{pkg.package_name} {pkg.completed}/{pkg.total}" for pkg in scan.packages)

        fields: Dict[str, Any] = {
            "项目键": scan.project_name,
            "项目名称": scan.project_name,
            "当前阶段": phase_label(scan.current_phase, scan.current_phase_name),
            "阶段名称": scan.current_phase_name,
            "阶段完成度": f"{phase_completed}/{phase_total}",
            "阶段完成率": self._percentage(phase_completed, phase_total),
            "阶段已完成数": phase_completed,
            "阶段应有数": phase_total,
            "缺失材料数": gaps_count,
            "贯穿材料完成度": f"{cc_completed}/{cc_total}",
            "贯穿材料完成率": self._percentage(cc_completed, cc_total),
            "材料包完成度": package_summary,
            "上一阶段摘要": scan.previous_phase_summary,
            "下一步动作": self._next_action(scan.current_phase, gaps_count),
            "推进状态": "强制推进" if scan.transition_mode == "force" else "正常",
            "最近更新时间": datetime.now(timezone.utc).isoformat(),
            "绑定群ID": bound_chat_id,
            "项目目录路径": project_path,
        }

        return self.client.upsert_pipeline_record(
            self.app_token, table_id, scan.project_name, fields
        )

    @staticmethod
    def _percentage(completed: int, total: int) -> int:
        return round(completed * 100 / total) if total else 0

    @staticmethod
    def _next_action(phase_id: str, gaps_count: int) -> str:
        phase_num = int(phase_id.split("_")[-1]) if phase_id.startswith("phase_") else 1
        if gaps_count:
            return f"补齐 {gaps_count} 项缺口"
        if phase_num >= 4:
            return "可归档"
        return f"可推进到 {phase_label(phase_num + 1)}"

    # ------------------------------------------------------------------
    # Material detail table
    # ------------------------------------------------------------------

    def sync_material_detail(self, table_id: str, scan: ScanResult) -> None:
        """Full refresh: delete old rows for this project, create new ones."""
        # Delete existing rows for this project
        self.client.delete_all_records_by_filter(self.app_token, table_id, scan.project_name)

        now = datetime.now(timezone.utc).isoformat()

        # Phase packages
        for pkg in scan.packages:
            for f in pkg.files:
                self._create_detail_row(
                    table_id, scan, pkg.package_name, f.expected_name,
                    f.found_path or "", True, False, f.current_version or "",
                    f.version_count, pkg.completed, pkg.total, now,
                )

        # Cross-cutting packages
        for pkg in scan.cross_cutting_packages:
            for f in pkg.files:
                self._create_detail_row(
                    table_id, scan, pkg.package_name, f.expected_name,
                    f.found_path or "", True, True, f.current_version or "",
                    f.version_count, pkg.completed, pkg.total, now,
                )

        # Extra files
        for extra in scan.extra_files:
            dir_name = extra.split("/")[0] + "/" if "/" in extra else ""
            file_name = extra.rsplit("/", 1)[-1] if "/" in extra else extra
            self._create_detail_row(
                table_id, scan, "补充材料", file_name,
                dir_name, False, False, extra, 1, 1, 1, now,
            )

    def _create_detail_row(
        self, table_id: str, scan: ScanResult,
        package_name: str, file_name: str, directory: str,
        is_standard: bool, is_cross_cutting: bool,
        current_version: str, version_count: int,
        package_completed: int, package_total: int, updated_at: str,
    ) -> None:
        fields: Dict[str, Any] = {
            "项目名称": scan.project_name,
            "当前阶段": phase_label(scan.current_phase, scan.current_phase_name),
            "材料包": package_name,
            "文件名": file_name,
            "所在目录": directory,
            "是否标准材料": "是" if is_standard else "否",
            "是否存在": "是" if current_version else "否",
            "是否贯穿材料": "是" if is_cross_cutting else "否",
            "是否补充材料": "否" if is_standard else "是",
            "当前有效版本": current_version,
            "版本数量": version_count,
            "材料包完成数": package_completed,
            "材料包应有数": package_total,
            "材料包完成率": self._percentage(package_completed, package_total),
            "状态": "补充材料" if not is_standard else "已完成" if current_version else "缺失",
            "最近更新时间": updated_at,
        }
        self.client.create_record(self.app_token, table_id, fields)

    # ------------------------------------------------------------------
    # File tree table
    # ------------------------------------------------------------------

    def sync_file_tree(self, table_id: str, project_name: str, entries: List[FileTreeEntry]) -> None:
        """Full refresh local file tree rows for a project."""
        self.client.delete_all_records_by_filter(self.app_token, table_id, project_name)
        now = datetime.now(timezone.utc).isoformat()
        for entry in entries:
            self.client.create_record(self.app_token, table_id, self._file_tree_fields(project_name, entry, now))

    def sync_file_tree_incremental(self, table_id: str, project_name: str, diff: FileTreeDiff) -> Dict[str, int]:
        """Apply only changed file-tree rows to Bitable."""
        if not diff.has_changes:
            return {"added": 0, "updated": 0, "deleted": 0}

        existing = {
            str(record.get("fields", {}).get("相对路径", "")): str(record.get("record_id", ""))
            for record in self.client.list_records_by_project(self.app_token, table_id, project_name)
            if record.get("fields", {}).get("相对路径")
        }
        now = datetime.now(timezone.utc).isoformat()

        added = 0
        updated = 0
        deleted = 0
        for path in diff.deleted:
            record_id = existing.get(path)
            if record_id:
                self.client.delete_record(self.app_token, table_id, record_id)
                deleted += 1
        for entry in diff.added:
            record_id = existing.get(entry.relative_path)
            fields = self._file_tree_fields(project_name, entry, now)
            if record_id:
                self.client.update_record(self.app_token, table_id, record_id, fields)
                updated += 1
            else:
                self.client.create_record(self.app_token, table_id, fields)
                added += 1
        for entry in diff.updated:
            record_id = existing.get(entry.relative_path)
            fields = self._file_tree_fields(project_name, entry, now)
            if record_id:
                self.client.update_record(self.app_token, table_id, record_id, fields)
                updated += 1
            else:
                self.client.create_record(self.app_token, table_id, fields)
                added += 1
        return {"added": added, "updated": updated, "deleted": deleted}

    @staticmethod
    def _file_tree_fields(project_name: str, entry: FileTreeEntry, synced_at: str) -> Dict[str, Any]:
        return {
            "项目名称": project_name,
            "相对路径": entry.relative_path,
            "名称": entry.name,
            "父目录": entry.parent,
            "类型": entry.entry_type,
            "扩展名": entry.extension,
            "文件大小": entry.size_bytes,
            "层级": entry.depth,
            "本地修改时间": entry.modified_at,
            "最近同步时间": synced_at,
        }
