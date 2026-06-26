import json
import tempfile
import unittest
from pathlib import Path

from presales_bot import BotStore, PresalesBot
from dashboard_engine import FileTreeEntry


class _AdvanceResult:
    message = "已推进到 信任与商务。"


class _AdvanceEngine:
    def __init__(self):
        self.calls = []

    def advance(self, project_name, target, sender_id, force=False):
        self.calls.append((project_name, target, sender_id, force))
        return _AdvanceResult()


class _BlockedAdvanceResult:
    blocked = True
    gaps = ["客户信息卡"]
    message = "当前阶段仍有缺口；请回复：确认推进 / 取消"


class _BlockedAdvanceEngine(_AdvanceEngine):
    def advance(self, project_name, target, sender_id, force=False):
        self.calls.append((project_name, target, sender_id, force))
        return _AdvanceResult() if force else _BlockedAdvanceResult()


class _Dashboard:
    def __init__(self):
        self.entries = [
            FileTreeEntry(
                project_name="华东航运",
                relative_path="00_sources/",
                name="00_sources",
                parent="",
                entry_type="目录",
                depth=1,
                modified_at="2026-06-25T00:00:00+00:00",
            ),
            FileTreeEntry(
                project_name="华东航运",
                relative_path="00_sources/客户信息卡.md",
                name="客户信息卡.md",
                parent="00_sources",
                entry_type="文件",
                extension="md",
                size_bytes=7,
                depth=2,
                modified_at="2026-06-25T00:00:00+00:00",
            ),
        ]

    def build_file_tree_summary(self, project_name):
        return f"项目：{project_name}\n本地文件结构：1 个目录，1 个文件"

    def search_file_tree(self, project_name, keyword):
        return [entry for entry in self.entries if keyword in entry.relative_path]

    def scan_file_tree(self, project_name):
        return self.entries

    def scan_project(self, project_name):
        from dashboard_engine import ScanResult
        return ScanResult(project_name=project_name, current_phase="phase_1", current_phase_name="调研阶段")


class _Bitable:
    def __init__(self):
        self.synced_tree = []
        self.incremental_tree = []

    def ensure_tables(self):
        return "tbl_overview", "tbl_detail"

    def sync_overview(self, *args, **kwargs):
        return "rec_1"

    def sync_material_detail(self, *args, **kwargs):
        return None

    def ensure_file_tree_table(self):
        return "tbl_tree"

    def sync_file_tree(self, table_id, project_name, entries):
        self.synced_tree.append((table_id, project_name, entries))

    def sync_file_tree_incremental(self, table_id, project_name, diff):
        self.incremental_tree.append((table_id, project_name, diff))
        return {"added": len(diff.added), "updated": len(diff.updated), "deleted": len(diff.deleted)}


def make_project(root: Path, name: str, phase: int = 1) -> None:
    project = root / name
    (project / "00_sources" / "客户输入").mkdir(parents=True)
    (project / "01_discovery").mkdir()
    states = ["✅" if number < phase else "⬜" for number in range(7)]
    phase_rows = "\n".join(
        f"| {number} | 阶段{number} | {state} | | |"
        for number, state in enumerate(states)
    )
    (project / "PROJECT_STATE.md").write_text(
        "| 字段 | 内容 |\n|---|---|\n| 客户名称 | 测试客户 |\n"
        "\n| Phase | 名称 | 状态 | 完成日期 | 备注 |\n|---|---|---|---|---|\n"
        f"{phase_rows}\n",
        encoding="utf-8",
    )


class PresalesBotTest(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.projects = Path(self.temp_dir.name) / "projects"
        self.projects.mkdir()
        make_project(self.projects, "华东航运", phase=1)
        make_project(self.projects, "太空舱", phase=0)
        self.store = BotStore(Path(self.temp_dir.name) / "bot-state.json")
        self.bot = PresalesBot(self.projects, self.store)

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_help_lists_single_and_group_commands(self):
        response = self.bot.handle_text("oc_sales", "open_user_1", "help", "group")
        self.assertIn("绑定项目", response)
        self.assertIn("群聊", response)
        self.assertIn("仪表盘配置", response)

    def test_dashboard_setup_command_returns_base_page_instructions(self):
        response = self.bot.handle_text("oc_sales", "u1", "仪表盘配置", "group")
        self.assertIn("飞书多维表格页面手动创建", response)
        self.assertIn("指标卡：当前阶段", response)

    def test_help_lists_all_available_expert_commands(self):
        response = self.bot.handle_text("oc_sales", "open_user_1", "帮助", "p2p")
        for command in ("分析需求", "构建方案", "商务方案", "交付规划", "方案自检"):
            self.assertIn(command, response)

    def test_bind_and_status_use_chat_scoped_context(self):
        self.assertIn("已绑定项目「华东航运」", self.bot.handle_text("oc_sales", "u1", "绑定项目 华东航运", "group"))
        response = self.bot.handle_text("oc_sales", "u2", "状态", "group")
        self.assertIn("华东航运", response)
        self.assertIn("【第 1 阶段｜发现与诊断】", response)
        self.assertIn("下一步", response)

    def test_group_requires_at_mention_for_non_commands(self):
        response = self.bot.handle_text("oc_sales", "u1", "客户说预算有限", "group", mentioned=False)
        self.assertEqual("", response)

    def test_save_note_creates_a_traceable_source_record(self):
        self.bot.handle_text("oc_sales", "u1", "绑定项目 华东航运", "group")
        response = self.bot.handle_text("oc_sales", "u1", "记录 客户希望两周内完成POC", "group")
        self.assertIn("已沉淀", response)
        inputs = list((self.projects / "华东航运" / "00_sources" / "客户输入").glob("feishu_message_*.json"))
        self.assertEqual(1, len(inputs))
        record = json.loads(inputs[0].read_text(encoding="utf-8"))
        self.assertEqual("客户希望两周内完成POC", record["data"]["content"])
        self.assertEqual("oc_sales", record["source"]["chat_id"])

    def test_unbound_chat_explains_how_to_continue(self):
        response = self.bot.handle_text("oc_new", "u1", "状态", "p2p")
        self.assertIn("尚未绑定项目", response)
        self.assertIn("绑定项目", response)

    def test_duplicate_event_is_only_processed_once(self):
        self.assertTrue(self.store.claim_event("event_1"))
        self.assertFalse(self.store.claim_event("event_1"))

    def test_advance_uses_bound_project_instead_of_returning_its_name(self):
        self.bot.handle_text("oc_sales", "u1", "绑定项目 华东航运", "group")
        advance = _AdvanceEngine()
        self.bot.phase_advance = advance

        response = self.bot.handle_text("oc_sales", "u1", "推进到 Phase 3", "group")

        self.assertEqual("已推进到 信任与商务。", response)
        self.assertEqual([("华东航运", 3, "u1", False)], advance.calls)

    def test_advance_accepts_clear_chinese_phase_command(self):
        self.bot.handle_text("oc_sales", "u1", "绑定项目 华东航运", "group")
        advance = _AdvanceEngine()
        self.bot.phase_advance = advance

        response = self.bot.handle_text("oc_sales", "u1", "推进到 第3阶段", "group")

        self.assertEqual("已推进到 信任与商务。", response)
        self.assertEqual([("华东航运", 3, "u1", False)], advance.calls)

    def test_advance_without_a_project_returns_binding_guidance(self):
        response = self.bot.handle_text("oc_new", "u1", "推进到 Phase 3", "group")
        self.assertIn("尚未绑定项目", response)

    def test_confirm_advance_replays_the_pending_command_as_force_advance(self):
        self.bot.handle_text("oc_sales", "u1", "绑定项目 华东航运", "group")
        advance = _BlockedAdvanceEngine()
        self.bot.phase_advance = advance

        self.assertIn("确认推进", self.bot.handle_text("oc_sales", "u1", "推进到 Phase 3", "group"))
        response = self.bot.handle_text("oc_sales", "u1", "确认推进", "group")

        self.assertEqual("已推进到 信任与商务。", response)
        self.assertEqual([("华东航运", 3, "u1", False), ("华东航运", 3, "u1", True)], advance.calls)

    def test_file_tree_commands_use_bound_project(self):
        self.bot.dashboard = _Dashboard()
        self.bot.handle_text("oc_sales", "u1", "绑定项目 华东航运", "group")

        summary = self.bot.handle_text("oc_sales", "u1", "文件结构", "group")
        search = self.bot.handle_text("oc_sales", "u1", "查文件 客户", "group")

        self.assertIn("本地文件结构", summary)
        self.assertIn("00_sources/客户信息卡.md", search)

    def test_sync_file_tree_updates_bitable(self):
        dashboard = _Dashboard()
        bitable = _Bitable()
        self.bot.dashboard = dashboard
        self.bot.dashboard_bitable = bitable
        self.bot.handle_text("oc_sales", "u1", "绑定项目 华东航运", "group")

        response = self.bot.handle_text("oc_sales", "u1", "更新文件结构", "group")

        self.assertIn("新增 2 项", response)
        self.assertEqual("tbl_tree", bitable.incremental_tree[0][0])
        self.assertEqual("华东航运", bitable.incremental_tree[0][1])

        second = self.bot.handle_text("oc_sales", "u1", "更新文件结构", "group")
        self.assertIn("已是最新", second)
        self.assertEqual(1, len(bitable.incremental_tree))

    def test_sync_dashboard_also_refreshes_file_tree(self):
        dashboard = _Dashboard()
        bitable = _Bitable()
        self.bot.dashboard = dashboard
        self.bot.dashboard_bitable = bitable
        self.bot.handle_text("oc_sales", "u1", "绑定项目 华东航运", "group")

        response = self.bot.handle_text("oc_sales", "u1", "更新仪表盘", "group")

        self.assertIn("项目文件结构表：新增 2 项", response)
        self.assertEqual(1, len(bitable.incremental_tree))


if __name__ == "__main__":
    unittest.main()
