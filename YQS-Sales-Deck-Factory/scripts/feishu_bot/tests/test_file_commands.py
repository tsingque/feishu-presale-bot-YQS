import tempfile
import unittest
from pathlib import Path

from commands.file_commands import FileCommands
from services.feishu_file_sender import FileOperationLogger
from services.file_security import FileSecurity, FileSecurityRules


class _Index:
    def __init__(self):
        self.records = [
            {
                "项目名称": "测试项目",
                "材料包": "方案展示",
                "阶段": "Phase 2",
                "文件名": "一页纸方案.md",
                "文件类型": "md",
                "本地路径": "02_solution/一页纸方案.md",
                "文件状态": "已存在",
                "是否允许发送": "是",
                "当前有效版本": "02_solution/一页纸方案.md",
                "备注": "材料：一页纸方案",
            }
        ]

    def list_project_records(self, project):
        return [{"fields": row} for row in self.records]

    def search(self, project, keyword):
        needle = keyword.lower()
        return [row for row in self.records if needle in row["文件名"].lower() or needle in row["备注"].lower()]

    def sync_entries(self, project, entries):
        class Result:
            added = len(entries)
            updated = 0
            missing = 0
        return Result()


class _Local:
    def scan_project_index(self, project):
        return []


class _Sender:
    def __init__(self):
        self.sent = []

    def send_file(self, chat_id, path):
        self.sent.append((chat_id, path))
        return "file_key_1"


class FileCommandsTest(unittest.TestCase):
    def test_file_commands_list_path_and_send(self):
        with tempfile.TemporaryDirectory() as tmp:
            projects = Path(tmp) / "projects"
            file_path = projects / "测试项目" / "02_solution" / "一页纸方案.md"
            file_path.parent.mkdir(parents=True)
            file_path.write_text("content", encoding="utf-8")
            sender = _Sender()
            commands = FileCommands(
                projects,
                _Index(),
                _Local(),
                FileSecurity(FileSecurityRules(max_file_size_mb=1)),
                sender=sender,
                operation_logger=FileOperationLogger(projects),
            )

            listing = commands.handle("测试项目", "oc_1", "ou_1", "文件")
            path_reply = commands.handle("测试项目", "oc_1", "ou_1", "文件路径 一页纸方案")
            send_reply = commands.handle("测试项目", "oc_1", "ou_1", "发送文件 一页纸方案")

            self.assertIn("当前文件清单", listing)
            self.assertIn("projects/测试项目/02_solution/一页纸方案.md", path_reply)
            self.assertIn("文件已发送", send_reply)
            self.assertEqual("oc_1", sender.sent[0][0])
            logs = list((projects / "测试项目" / "00_sources" / "文件操作记录").glob("send_file_*.json"))
            self.assertEqual(1, len(logs))

    def test_file_commands_match_flexible_spacing(self):
        self.assertTrue(FileCommands.matches("发送文件 客户信息卡"))
        self.assertTrue(FileCommands.matches("发送文件客户信息卡"))
        self.assertTrue(FileCommands.matches("文件路径客户信息卡"))
        self.assertTrue(FileCommands.matches("查文件客户"))

    def test_security_blocks_path_traversal_and_sensitive_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "project"
            root.mkdir()
            outside = Path(tmp) / ".env"
            outside.write_text("SECRET=x", encoding="utf-8")
            security = FileSecurity(FileSecurityRules(max_file_size_mb=1))

            with self.assertRaises(ValueError):
                security.validate_sendable(root, "../.env")
            (root / ".env").write_text("SECRET=x", encoding="utf-8")
            with self.assertRaises(ValueError):
                security.validate_sendable(root, ".env")


if __name__ == "__main__":
    unittest.main()
