import tempfile
import unittest
from pathlib import Path

from dashboard_engine import FileTreeEntry
from file_tree_snapshot import FileTreeSnapshotManager


def entry(path: str, size: int = 1) -> FileTreeEntry:
    return FileTreeEntry(
        project_name="测试项目",
        relative_path=path,
        name=path.rstrip("/").rsplit("/", 1)[-1],
        parent=path.rstrip("/").rsplit("/", 1)[0] if "/" in path.rstrip("/") else "",
        entry_type="目录" if path.endswith("/") else "文件",
        extension="" if path.endswith("/") else path.rsplit(".", 1)[-1],
        size_bytes=0 if path.endswith("/") else size,
        depth=len(path.rstrip("/").split("/")),
        modified_at="2026-06-25T00:00:00+00:00",
    )


class FileTreeSnapshotTest(unittest.TestCase):
    def test_first_snapshot_marks_all_entries_added(self):
        with tempfile.TemporaryDirectory() as tmp:
            manager = FileTreeSnapshotManager(Path(tmp))

            diff = manager.compare_and_replace("测试项目", [entry("00_sources/"), entry("00_sources/a.md")])

            self.assertTrue(diff.snapshot_path.exists())
            self.assertEqual(["00_sources/", "00_sources/a.md"], [item.relative_path for item in diff.added])
            self.assertEqual([], diff.updated)
            self.assertEqual([], diff.deleted)

    def test_second_snapshot_detects_no_changes_and_replaces_old_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            manager = FileTreeSnapshotManager(Path(tmp))
            manager.compare_and_replace("测试项目", [entry("00_sources/a.md")])

            diff = manager.compare_and_replace("测试项目", [entry("00_sources/a.md")])

            self.assertFalse(diff.has_changes)
            self.assertEqual(1, diff.unchanged)
            self.assertEqual(1, len(list(Path(tmp).glob("*.xlsx"))))

    def test_snapshot_detects_added_updated_deleted(self):
        with tempfile.TemporaryDirectory() as tmp:
            manager = FileTreeSnapshotManager(Path(tmp))
            manager.compare_and_replace("测试项目", [entry("old.md"), entry("same.md"), entry("changed.md", size=1)])

            diff = manager.compare_and_replace("测试项目", [entry("same.md"), entry("changed.md", size=2), entry("new.md")])

            self.assertEqual(["new.md"], [item.relative_path for item in diff.added])
            self.assertEqual(["changed.md"], [item.relative_path for item in diff.updated])
            self.assertEqual(["old.md"], diff.deleted)
            self.assertEqual(1, diff.unchanged)


if __name__ == "__main__":
    unittest.main()
