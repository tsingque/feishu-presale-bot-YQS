"""Tests for phase_advance.py — stage advancement logic."""

import tempfile
import unittest
from pathlib import Path

import yaml

from dashboard_engine import DashboardEngine
from phase_advance import AdvanceResult, PhaseAdvanceEngine


def _write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def _make_config() -> dict:
    return {
        "phases": [
            {
                "id": "phase_1",
                "name": "调研阶段",
                "number": 1,
                "scan_dirs": ["00_sources/"],
                "material_packages": [
                    {
                        "id": "bg",
                        "name": "客户背景材料",
                        "number": 1,
                        "dirs": ["00_sources/"],
                        "expected_files": ["客户信息卡", "业务现状描述"],
                    },
                ],
            },
            {
                "id": "phase_2",
                "name": "方案构建阶段",
                "number": 2,
                "scan_dirs": ["02_solution/"],
                "material_packages": [
                    {
                        "id": "sol",
                        "name": "方案展示",
                        "number": 3,
                        "dirs": ["02_solution/"],
                        "expected_files": ["方案PPT", "一页纸方案"],
                    },
                ],
            },
            {
                "id": "phase_3",
                "name": "现场呈现阶段",
                "number": 3,
                "scan_dirs": ["06_ppt_briefs/"],
                "material_packages": [
                    {
                        "id": "ppt",
                        "name": "PPT任务书",
                        "dirs": ["06_ppt_briefs/"],
                        "expected_files": ["决策者版"],
                    },
                ],
            },
            {
                "id": "phase_4",
                "name": "商务推进阶段",
                "number": 4,
                "scan_dirs": ["05_delivery/"],
                "material_packages": [
                    {
                        "id": "del",
                        "name": "实施与交付",
                        "number": 7,
                        "dirs": ["05_delivery/"],
                        "expected_files": ["实施计划"],
                    },
                ],
            },
        ],
        "cross_cutting": {
            "scan_dirs": ["00_sources/"],
            "material_packages": [],
        },
        "cross_phase_dirs": {},
    }


class TestPhaseAdvance(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.projects_dir = self.tmp / "projects"
        self.config_path = self.tmp / "phase_material_map.yaml"
        config = _make_config()
        self.config_path.write_text(yaml.dump(config, allow_unicode=True), encoding="utf-8")
        self.engine = DashboardEngine(self.projects_dir, self.config_path)
        self.advance = PhaseAdvanceEngine(self.engine)

        # Create project with all phase 1 files present (no gaps)
        self._create_project("test_proj", files={
            "00_sources/客户信息卡.md": "content",
            "00_sources/业务现状描述.md": "content",
        })

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _create_project(self, name: str, phase: str = "phase_1", files: dict = None) -> Path:
        project_dir = self.projects_dir / name
        _write(project_dir / "PROJECT_STATE.md", f"""---
current_phase: {phase}
current_phase_name: 调研阶段
bound_chat_id: oc_test
last_dashboard_updated_at: "2026-06-24T12:00:00+08:00"
last_transition:
  from: ""
  to: phase_1
  mode: normal
  missing_items: []
  operator: ou_test
  time: "2026-06-24T12:00:00+08:00"
---

# PROJECT_STATE — {name}
""")
        if files:
            for rel_path in files:
                _write(project_dir / rel_path, "content")
        return project_dir

    # --- Normal advance ---

    def test_advance_success_no_gaps(self):
        result = self.advance.advance("test_proj", 2, "ou_test")
        self.assertTrue(result.success)
        self.assertFalse(result.blocked)
        self.assertEqual(result.new_phase, "phase_2")
        self.assertEqual(result.new_phase_name, "方案构建阶段")
        self.assertEqual(result.mode, "normal")
        self.assertEqual(len(result.gaps), 0)

    # --- Advance blocked by gaps ---

    def test_advance_blocked_by_gaps(self):
        # Create phase 2 project with missing files
        self._create_project("test_proj2", phase="phase_2", files={})
        result = self.advance.advance("test_proj2", 3, "ou_test")
        self.assertFalse(result.success)
        self.assertTrue(result.blocked)
        self.assertGreater(len(result.gaps), 0)
        self.assertIn("是否仍然推进", result.message)

    # --- Force advance ---

    def test_force_advance(self):
        # Create project with gaps
        self._create_project("test_proj3", phase="phase_2", files={
            "02_solution/方案PPT.md": "content",
            # Missing 一页纸方案
        })
        result = self.advance.advance("test_proj3", 3, "ou_test", force=True)
        self.assertTrue(result.success)
        self.assertFalse(result.blocked)
        self.assertEqual(result.new_phase, "phase_3")
        self.assertEqual(result.mode, "force")

        # Verify state file was updated
        state = self.engine._read_project_state(self.projects_dir / "test_proj3")
        self.assertEqual(state.current_phase, "phase_3")

    # --- Target not higher than current ---

    def test_advance_to_same_or_lower(self):
        result = self.advance.advance("test_proj", 1, "ou_test")
        self.assertFalse(result.success)
        self.assertIn("不高于当前阶段", result.message)

    # --- Invalid target ---

    def test_advance_invalid_target(self):
        result = self.advance.advance("test_proj", 99, "ou_test")
        self.assertFalse(result.success)
        self.assertIn("无效", result.message)

    # --- Nonexistent project ---

    def test_advance_nonexistent_project(self):
        result = self.advance.advance("nope", 2, "ou_test")
        self.assertFalse(result.success)
        self.assertIn("不存在", result.message)


if __name__ == "__main__":
    unittest.main()
