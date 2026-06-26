import tempfile
import unittest
from pathlib import Path

from sync_map import SyncMap, validate_sync_map


class SyncMapTest(unittest.TestCase):
    def test_validation_accepts_existing_markdown_and_document_id(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "curriculum.md").write_text("# 课程", encoding="utf-8")
            mapping = SyncMap(entries=[{"source": "curriculum.md", "doc_id": "doccn_test", "title": "课程"}])
            self.assertEqual([], validate_sync_map(mapping, root, require_doc_id=True))

    def test_validation_rejects_missing_source_or_document_id(self):
        with tempfile.TemporaryDirectory() as directory:
            mapping = SyncMap(entries=[{"source": "missing.md", "title": "缺失"}, {"source": "also.md", "doc_id": ""}])
            self.assertEqual(4, len(validate_sync_map(mapping, Path(directory), require_doc_id=True)))


if __name__ == "__main__":
    unittest.main()
