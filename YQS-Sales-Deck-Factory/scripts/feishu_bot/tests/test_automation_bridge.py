import tempfile
import unittest
from pathlib import Path

from automation_bridge import AutomationFacade, STANDARD_PIPELINE_FIELDS, collect_project_status, ensure_pipeline_table


class FakeLarkClient:
    def __init__(self):
        self.records = {}
        self.cards = []

    def upsert_pipeline_record(self, app_token, table_id, project_key, fields):
        self.records[project_key] = fields
        return "rec_1"

    def send_card(self, chat_id, card):
        self.cards.append((chat_id, card))


class AutomationBridgeTest(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.projects = Path(self.temp_dir.name) / "projects"
        self.project = self.projects / "华东航运"
        (self.project / "00_sources" / "客户输入").mkdir(parents=True)
        (self.project / "00_sources" / "客户输入" / "note.json").write_text("{}", encoding="utf-8")
        (self.project / "02_solution").mkdir()
        (self.project / "02_solution" / "feishu_方案构建_20260624_100000.md").write_text("方案", encoding="utf-8")
        (self.project / "PROJECT_STATE.md").write_text(
            "| 字段 | 内容 |\n|---|---|\n| 项目代号 | |\n| 客户名称 | 华东航运集团 |\n| 所属行业 | 航运 |\n| 项目类型 | POC 验证 |\n"
            "\n| Phase | 名称 | 状态 | 完成日期 | 备注 |\n|---|---|---|---|---|\n"
            "| 0 | 初始化 | ✅ | | |\n| 1 | 发现与诊断 | ✅ | | |\n| 2 | 方案构建 | 🔄 | | |\n",
            encoding="utf-8",
        )
        self.client = FakeLarkClient()
        self.facade = AutomationFacade(self.client, "app_test", "tbl_test", "oc_test", Path(self.temp_dir.name) / "automation-state.json")

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_collect_status_uses_directory_when_project_code_is_blank(self):
        status = collect_project_status(self.project)
        self.assertEqual("华东航运", status.project_key)
        self.assertEqual("Phase 2", status.current_phase)
        self.assertEqual(1, status.client_input_count)
        self.assertIn("feishu_方案构建", status.latest_artifact)

    def test_sync_upserts_and_notifies_only_when_state_changes(self):
        status = collect_project_status(self.project)
        first = self.facade.sync_project(status, reason="phase_changed")
        second = self.facade.sync_project(status, reason="phase_changed")
        self.assertTrue(first.pipeline_updated)
        self.assertTrue(first.notified)
        self.assertFalse(second.notified)
        self.assertEqual(1, len(self.client.cards))
        self.assertEqual("华东航运", self.client.records["华东航运"]["项目键"])

    def test_agent_completion_notifies_once_per_artifact(self):
        status = collect_project_status(self.project)
        first = self.facade.sync_project(status, reason="agent_completed")
        second = self.facade.sync_project(status, reason="agent_completed")
        self.assertTrue(first.notified)
        self.assertFalse(second.notified)

    def test_missing_pipeline_table_is_created_and_completed_with_standard_fields(self):
        class TableClient:
            def __init__(self): self.tables, self.fields = [], {}
            def list_tables(self, app_token): return self.tables
            def create_table(self, app_token, name):
                table = {"table_id": "tbl_new", "name": name}; self.tables.append(table); return table["table_id"]
            def list_fields(self, app_token, table_id): return self.fields.get(table_id, [])
            def create_field(self, app_token, table_id, name, field_type): self.fields.setdefault(table_id, []).append({"name": name})
        client = TableClient()
        table_id = ensure_pipeline_table(client, "app_1", "")
        self.assertEqual("tbl_new", table_id)
        self.assertEqual(len(STANDARD_PIPELINE_FIELDS), len(client.fields[table_id]))


if __name__ == "__main__":
    unittest.main()
