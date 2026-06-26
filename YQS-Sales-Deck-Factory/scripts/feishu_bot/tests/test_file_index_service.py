import unittest
from unittest.mock import MagicMock

from services.file_index_service import FILE_INDEX_TABLE_NAME, FileIndexService
from services.local_file_service import FileIndexEntry


class FileIndexServiceTest(unittest.TestCase):
    def setUp(self):
        self.client = MagicMock()
        self.service = FileIndexService(self.client, "app_token")

    def _entry(self, path="a.md"):
        return FileIndexEntry(
            project_name="测试项目",
            package="方案展示",
            phase="Phase 2",
            file_name=path,
            file_type="md",
            local_path=path,
            is_standard=True,
            is_cross_cutting=False,
            current_version=path,
            version_count=1,
            status="已存在",
            allow_send=True,
            source="本地扫描",
        )

    def test_ensure_table_creates_file_index_table(self):
        self.client.list_tables.return_value = []
        self.client.create_table.return_value = "tbl_file"
        self.client.list_fields.return_value = []

        table_id = self.service.ensure_table()

        self.assertEqual("tbl_file", table_id)
        self.client.create_table.assert_called_once_with("app_token", FILE_INDEX_TABLE_NAME)
        self.assertGreater(self.client.create_field.call_count, 5)

    def test_sync_entries_adds_updates_and_marks_missing(self):
        self.client.list_tables.return_value = [{"name": FILE_INDEX_TABLE_NAME, "table_id": "tbl_file"}]
        self.client.list_fields.return_value = [{"name": name} for name in ("项目名称", "本地路径")]
        self.client.list_records_by_project.return_value = [
            {"record_id": "rec_old", "fields": {"项目名称": "测试项目", "本地路径": "old.md", "文件状态": "已存在"}},
            {"record_id": "rec_update", "fields": {"项目名称": "测试项目", "本地路径": "changed.md", "文件名": "old-name.md"}},
        ]

        result = self.service.sync_entries("测试项目", [self._entry("new.md"), self._entry("changed.md")])

        self.assertEqual(1, result.added)
        self.assertEqual(1, result.updated)
        self.assertEqual(1, result.missing)
        self.client.create_record.assert_called_once()
        self.assertEqual(2, self.client.update_record.call_count)


if __name__ == "__main__":
    unittest.main()
