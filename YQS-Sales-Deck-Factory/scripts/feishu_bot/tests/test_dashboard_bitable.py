"""Tests for dashboard_bitable.py — Bitable sync logic."""

import unittest
from unittest.mock import MagicMock, patch

from dashboard_bitable import (
    DASHBOARD_MATERIAL_FIELDS,
    DASHBOARD_OVERVIEW_FIELDS,
    DETAIL_TABLE_NAME,
    FILE_TREE_FIELDS,
    FILE_TREE_TABLE_NAME,
    OVERVIEW_TABLE_NAME,
    DashboardBitable,
)
from dashboard_engine import FileTreeEntry, ScanResult


class TestDashboardBitable(unittest.TestCase):
    def setUp(self):
        self.mock_client = MagicMock()
        self.app_token = "test_app_token"
        self.bitable = DashboardBitable(self.mock_client, self.app_token)

    def _make_scan(self, **kwargs) -> ScanResult:
        defaults = {
            "project_name": "test_proj",
            "current_phase": "phase_1",
            "current_phase_name": "调研阶段",
            "packages": [],
            "cross_cutting_packages": [],
            "extra_files": [],
            "folder_stats": {"00_sources/": 1},
            "material_index": {},
            "previous_phase_summary": "",
            "transition_mode": "",
        }
        defaults.update(kwargs)
        return ScanResult(**defaults)

    def test_ensure_tables_creates_both_when_none_exist(self):
        self.mock_client.list_tables.return_value = []
        self.mock_client.create_table.side_effect = ["tbl_overview", "tbl_detail"]
        self.mock_client.list_fields.return_value = []

        overview_id, detail_id = self.bitable.ensure_tables()
        self.assertEqual(overview_id, "tbl_overview")
        self.assertEqual(detail_id, "tbl_detail")
        self.assertEqual(self.mock_client.create_table.call_count, 2)

    def test_ensure_tables_reuses_existing(self):
        self.mock_client.list_tables.return_value = [
            {"name": OVERVIEW_TABLE_NAME, "table_id": "tbl_ov"},
            {"name": DETAIL_TABLE_NAME, "table_id": "tbl_dt"},
        ]
        self.mock_client.list_fields.return_value = []

        overview_id, detail_id = self.bitable.ensure_tables()
        self.assertEqual(overview_id, "tbl_ov")
        self.assertEqual(detail_id, "tbl_dt")
        self.mock_client.create_table.assert_not_called()

    def test_ensure_file_tree_table_creates_or_reuses_table(self):
        self.mock_client.list_tables.return_value = []
        self.mock_client.create_table.return_value = "tbl_tree"
        self.mock_client.list_fields.return_value = []

        table_id = self.bitable.ensure_file_tree_table()

        self.assertEqual("tbl_tree", table_id)
        self.mock_client.create_table.assert_called_once_with(self.app_token, FILE_TREE_TABLE_NAME)

    def test_ensure_fields_creates_missing(self):
        self.mock_client.list_tables.return_value = [{"name": OVERVIEW_TABLE_NAME, "table_id": "tbl_ov"}]
        self.mock_client.list_fields.return_value = [{"name": "项目名称", "field_id": "fld_1"}]
        self.bitable.ensure_tables()
        # Should have called create_field for the remaining fields
        self.assertGreater(self.mock_client.create_field.call_count, 0)

    def test_sync_overview(self):
        self.mock_client.upsert_pipeline_record.return_value = "rec_123"
        scan = self._make_scan()

        record_id = self.bitable.sync_overview("tbl_ov", scan, bound_chat_id="oc_test", project_path="/tmp/test")
        self.assertEqual(record_id, "rec_123")
        self.mock_client.upsert_pipeline_record.assert_called_once()
        fields = self.mock_client.upsert_pipeline_record.call_args.args[3]
        self.assertEqual("test_proj", fields["项目键"])
        self.assertEqual("第 1 阶段｜调研阶段", fields["当前阶段"])
        self.assertEqual(0, fields["阶段完成率"])
        self.assertEqual(0, fields["阶段已完成数"])
        self.assertEqual(0, fields["阶段应有数"])
        self.assertIn("材料包完成度", fields)

    def test_sync_material_detail(self):
        from dashboard_engine import FileStatus, PackageStatus

        scan = self._make_scan(packages=[
            PackageStatus(
                package_id="bg", package_name="客户背景材料", package_number=1,
                total=2, completed=2,
                files=[
                    FileStatus(expected_name="客户信息卡", found_path="00_sources/客户信息卡.md", is_present=True, current_version="00_sources/客户信息卡.md", version_count=1),
                    FileStatus(expected_name="业务现状描述", found_path="00_sources/业务现状描述.md", is_present=True, current_version="00_sources/业务现状描述.md", version_count=1),
                ],
            ),
        ])

        self.bitable.sync_material_detail("tbl_dt", scan)
        self.mock_client.delete_all_records_by_filter.assert_called_once_with(self.app_token, "tbl_dt", "test_proj")
        # Should have called create_record twice (once per file)
        self.assertEqual(self.mock_client.create_record.call_count, 2)
        first_fields = self.mock_client.create_record.call_args_list[0].args[2]
        self.assertEqual("第 1 阶段｜调研阶段", first_fields["当前阶段"])
        self.assertEqual(100, first_fields["材料包完成率"])
        self.assertEqual("否", first_fields["是否补充材料"])

    def test_sync_material_detail_with_extras(self):
        scan = self._make_scan(extra_files=["00_sources/临时笔记.txt"])

        self.bitable.sync_material_detail("tbl_dt", scan)
        # Should have created one record for the extra file
        self.assertEqual(self.mock_client.create_record.call_count, 1)
        fields = self.mock_client.create_record.call_args.args[2]
        self.assertEqual("是", fields["是否补充材料"])
        self.assertEqual("补充材料", fields["状态"])

    def test_field_constants(self):
        self.assertGreater(len(DASHBOARD_OVERVIEW_FIELDS), 8)
        self.assertGreater(len(DASHBOARD_MATERIAL_FIELDS), 8)
        self.assertGreater(len(FILE_TREE_FIELDS), 8)
        self.assertIn(("项目键", "text"), DASHBOARD_OVERVIEW_FIELDS)
        self.assertIn(("阶段完成率", "number"), DASHBOARD_OVERVIEW_FIELDS)
        self.assertIn(("材料包完成率", "number"), DASHBOARD_MATERIAL_FIELDS)
        self.assertIn(("是否补充材料", "text"), DASHBOARD_MATERIAL_FIELDS)
        self.assertIn(("相对路径", "text"), FILE_TREE_FIELDS)

    def test_sync_file_tree_full_refreshes_project_rows(self):
        entries = [
            FileTreeEntry(
                project_name="test_proj",
                relative_path="00_sources/",
                name="00_sources",
                parent="",
                entry_type="目录",
                depth=1,
                modified_at="2026-06-25T00:00:00+00:00",
            ),
            FileTreeEntry(
                project_name="test_proj",
                relative_path="00_sources/客户信息卡.md",
                name="客户信息卡.md",
                parent="00_sources",
                entry_type="文件",
                extension="md",
                size_bytes=12,
                depth=2,
                modified_at="2026-06-25T00:00:00+00:00",
            ),
        ]

        self.bitable.sync_file_tree("tbl_tree", "test_proj", entries)

        self.mock_client.delete_all_records_by_filter.assert_called_once_with(self.app_token, "tbl_tree", "test_proj")
        self.assertEqual(2, self.mock_client.create_record.call_count)
        fields = self.mock_client.create_record.call_args_list[1].args[2]
        self.assertEqual("00_sources/客户信息卡.md", fields["相对路径"])
        self.assertEqual("文件", fields["类型"])
        self.assertEqual(12, fields["文件大小"])

    def test_sync_file_tree_incremental_applies_only_changes(self):
        from file_tree_snapshot import FileTreeDiff

        self.mock_client.list_records_by_project.return_value = [
            {"record_id": "rec_old", "fields": {"项目名称": "test_proj", "相对路径": "old.md"}},
            {"record_id": "rec_changed", "fields": {"项目名称": "test_proj", "相对路径": "changed.md"}},
        ]
        diff = FileTreeDiff(
            added=[
                FileTreeEntry(
                    project_name="test_proj",
                    relative_path="new.md",
                    name="new.md",
                    parent="",
                    entry_type="文件",
                    extension="md",
                    size_bytes=1,
                    depth=1,
                    modified_at="2026-06-25T00:00:00+00:00",
                )
            ],
            updated=[
                FileTreeEntry(
                    project_name="test_proj",
                    relative_path="changed.md",
                    name="changed.md",
                    parent="",
                    entry_type="文件",
                    extension="md",
                    size_bytes=2,
                    depth=1,
                    modified_at="2026-06-25T00:00:01+00:00",
                )
            ],
            deleted=["old.md"],
            unchanged=3,
        )

        stats = self.bitable.sync_file_tree_incremental("tbl_tree", "test_proj", diff)

        self.assertEqual({"added": 1, "updated": 1, "deleted": 1}, stats)
        self.mock_client.delete_record.assert_called_once_with(self.app_token, "tbl_tree", "rec_old")
        self.mock_client.update_record.assert_called_once()
        self.mock_client.create_record.assert_called_once()

    def test_dashboard_setup_guide_distinguishes_manual_page_from_robot_sync(self):
        guide = self.bitable.dashboard_setup_guide()
        self.assertIn("飞书多维表格页面手动创建", guide)
        self.assertIn("指标卡：当前阶段", guide)
        self.assertIn("材料明细", guide)


if __name__ == "__main__":
    unittest.main()
