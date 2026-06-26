"""Tests for dashboard_engine.py — isolated with temp directories."""

import tempfile
import unittest
from pathlib import Path

import yaml

from dashboard_engine import (
    BusinessPhaseState,
    DashboardEngine,
    FileTreeEntry,
    FileStatus,
    PackageStatus,
    ScanResult,
)


def _write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def _make_config(phases: list = None, cross_cutting: dict = None, cross_phase: dict = None) -> dict:
    return {
        "phases": phases or [
            {
                "id": "phase_1",
                "name": "调研阶段",
                "number": 1,
                "scan_dirs": ["00_sources/", "01_discovery/"],
                "material_packages": [
                    {
                        "id": "customer_background",
                        "name": "客户背景材料",
                        "number": 1,
                        "dirs": ["00_sources/"],
                        "expected_files": ["客户信息卡", "业务现状描述", "痛点假设清单", "决策链图谱", "竞争情报摘要"],
                    },
                    {
                        "id": "internal_prep",
                        "name": "内部准备材料",
                        "number": 8,
                        "dirs": ["00_sources/"],
                        "expected_files": ["会议纪要模板", "痛点-能力-价值表"],
                    },
                ],
            },
            {
                "id": "phase_2",
                "name": "方案构建阶段",
                "number": 2,
                "scan_dirs": ["02_solution/", "03_trust/"],
                "material_packages": [
                    {
                        "id": "solution_presentation",
                        "name": "方案展示",
                        "number": 3,
                        "dirs": ["02_solution/"],
                        "expected_files": ["方案PPT", "一页纸方案", "功能清单", "技术架构图"],
                    },
                ],
            },
        ],
        "cross_cutting": cross_cutting or {
            "scan_dirs": ["00_sources/"],
            "material_packages": [
                {
                    "id": "customer_background",
                    "name": "客户背景材料",
                    "number": 1,
                    "dirs": ["00_sources/"],
                    "expected_files": ["客户信息卡", "业务现状描述", "痛点假设清单"],
                },
            ],
        },
        "cross_phase_dirs": cross_phase or {},
    }


class TestDashboardEngine(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.projects_dir = self.tmp / "projects"
        self.config_path = self.tmp / "phase_material_map.yaml"
        config = _make_config()
        self.config_path.write_text(yaml.dump(config, allow_unicode=True), encoding="utf-8")
        self.engine = DashboardEngine(self.projects_dir, self.config_path)

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _create_project(self, name: str, phase: str = "phase_1", files: dict = None) -> Path:
        project_dir = self.projects_dir / name
        phase_number = int(phase.split("_")[-1])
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

| 项目代号 | {name} |
| 客户名称 | 测试客户 |
| 当前阶段 | Phase {phase_number} |
""")
        if files:
            for rel_path in files:
                _write(project_dir / rel_path, "content")
        return project_dir

    # --- Config loading ---

    def test_load_config(self):
        self.assertEqual(len(self.engine.config["phases"]), 2)

    def test_missing_config(self):
        with self.assertRaises(FileNotFoundError):
            DashboardEngine(self.projects_dir, self.tmp / "nonexistent.yaml")

    # --- State reading ---

    def test_read_project_state_with_front_matter(self):
        self._create_project("test_proj", phase="phase_2")
        state = self.engine._read_project_state(self.projects_dir / "test_proj")
        self.assertEqual(state.current_phase, "phase_2")
        self.assertEqual(state.current_phase_name, "方案构建阶段")
        self.assertEqual(state.bound_chat_id, "")

    def test_read_project_state_no_file(self):
        state = self.engine._read_project_state(self.projects_dir / "no_project")
        self.assertEqual(state.current_phase, "phase_1")  # default

    def test_read_project_state_no_front_matter(self):
        project_dir = self.projects_dir / "no_fm"
        _write(project_dir / "PROJECT_STATE.md", "# Just a title\n\nNo front matter here.")
        state = self.engine._read_project_state(project_dir)
        self.assertEqual(state.current_phase, "phase_1")  # default

    def test_project_state_markdown_table_is_authoritative(self):
        project_dir = self.projects_dir / "table_state"
        _write(project_dir / "PROJECT_STATE.md", """# PROJECT_STATE

| 字段 | 内容 |
|---|---|
| 当前阶段 | Phase 3 |

| Phase | 名称 | 状态 | 完成日期 | 备注 |
|---|---|---|---|---|
| 1 | 发现与诊断 | ✅ | | |
| 2 | 方案构建 | ✅ | | |
| 3 | 信任与商务 | 🔄 | | |
""")

        state = self.engine._read_project_state(project_dir)

        self.assertEqual("phase_3", state.current_phase)
        self.assertEqual("信任与商务", state.current_phase_name)

    def test_update_dashboard_state_updates_markdown_table_without_front_matter(self):
        project_dir = self.projects_dir / "table_state"
        _write(project_dir / "PROJECT_STATE.md", """# PROJECT_STATE

| 字段 | 内容 |
|---|---|
| 当前阶段 | Phase 1 |

| Phase | 名称 | 状态 | 完成日期 | 备注 |
|---|---|---|---|---|
| 1 | 发现与诊断 | 🔄 | | |
| 2 | 方案构建 | ⬜ | | |
| 3 | 信任与商务 | ⬜ | | |
""")
        self.engine.update_dashboard_state(project_dir, BusinessPhaseState(
            current_phase="phase_3", current_phase_name="信任与商务"
        ))

        text = (project_dir / "PROJECT_STATE.md").read_text(encoding="utf-8")
        self.assertNotIn("current_phase:", text)
        self.assertIn("| 当前阶段 | Phase 3 |", text)
        self.assertIn("| 1 | 发现与诊断 | ✅ |", text)
        self.assertIn("| 3 | 信任与商务 | 🔄 |", text)

    def test_update_dashboard_state(self):
        project_dir = self._create_project("test_proj")
        state = BusinessPhaseState(
            current_phase="phase_2",
            current_phase_name="方案构建阶段",
            bound_chat_id="oc_new",
            last_dashboard_updated_at="2026-06-24T15:00:00+08:00",
        )
        self.engine.update_dashboard_state(project_dir, state)
        new_state = self.engine._read_project_state(project_dir)
        self.assertEqual(new_state.current_phase, "phase_2")
        self.assertEqual(new_state.current_phase_name, "方案构建阶段")

    # --- MATERIAL_INDEX ---

    def test_read_material_index(self):
        project_dir = self.projects_dir / "test_proj"
        _write(project_dir / "PROJECT_STATE.md", "")
        _write(project_dir / "MATERIAL_INDEX.yaml", yaml.dump({
            "project": "test_proj",
            "materials": {
                "方案PPT": {"current": "02_solution/方案PPT_v2.md", "versions": ["02_solution/方案PPT_v1.md", "02_solution/方案PPT_v2.md"]},
            },
        }, allow_unicode=True))

        idx = self.engine._read_material_index(project_dir)
        mat = idx["materials"]["方案PPT"]
        self.assertEqual(mat["current"], "02_solution/方案PPT_v2.md")
        self.assertEqual(len(mat["versions"]), 2)

    def test_read_material_index_nonexistent(self):
        project_dir = self.projects_dir / "test_proj"
        _write(project_dir / "PROJECT_STATE.md", "")
        idx = self.engine._read_material_index(project_dir)
        self.assertEqual(idx, {})

    # --- File scanning ---

    def test_scan_package_all_present(self):
        project_dir = self.projects_dir / "test_proj"
        _write(project_dir / "PROJECT_STATE.md", "")
        _write(project_dir / "00_sources" / "客户信息卡.md", "content")
        _write(project_dir / "00_sources" / "业务现状描述.txt", "content")
        _write(project_dir / "00_sources" / "痛点假设清单.md", "content")
        _write(project_dir / "00_sources" / "决策链图谱.svg", "content")
        _write(project_dir / "00_sources" / "竞争情报摘要.md", "content")

        pkg = self.engine.config["phases"][0]["material_packages"][0]
        status = self.engine._scan_package(project_dir, pkg, {})
        self.assertEqual(status.completed, 5)
        self.assertEqual(status.total, 5)
        self.assertEqual(status.package_name, "客户背景材料")

    def test_scan_package_partial(self):
        project_dir = self.projects_dir / "test_proj"
        _write(project_dir / "PROJECT_STATE.md", "")
        _write(project_dir / "00_sources" / "客户信息卡.md", "content")
        # Only 1 of 5 present

        pkg = self.engine.config["phases"][0]["material_packages"][0]
        status = self.engine._scan_package(project_dir, pkg, {})
        self.assertEqual(status.completed, 1)
        self.assertEqual(status.total, 5)

    def test_scan_package_with_material_index(self):
        project_dir = self.projects_dir / "test_proj"
        _write(project_dir / "PROJECT_STATE.md", "")
        _write(project_dir / "00_sources" / "客户信息卡_v1.md", "content")
        _write(project_dir / "00_sources" / "客户信息卡_v2.md", "content")
        _write(project_dir / "MATERIAL_INDEX.yaml", yaml.dump({
            "materials": {
                "客户信息卡": {
                    "current": "00_sources/客户信息卡_v2.md",
                    "versions": ["00_sources/客户信息卡_v1.md", "00_sources/客户信息卡_v2.md"],
                },
            },
        }, allow_unicode=True))

        idx = self.engine._read_material_index(project_dir)
        pkg = self.engine.config["phases"][0]["material_packages"][0]
        status = self.engine._scan_package(project_dir, pkg, idx)

        customer_file = next(f for f in status.files if f.expected_name == "客户信息卡")
        self.assertTrue(customer_file.is_present)
        self.assertEqual(customer_file.current_version, "00_sources/客户信息卡_v2.md")
        self.assertEqual(customer_file.version_count, 2)

    # --- Cross-phase directory classification ---

    def test_cross_phase_classification(self):
        config = _make_config(
            cross_phase={
                "04_demo_business/": {
                    "demo_keywords": ["演示", "脚本", "问答"],
                    "business_keywords": ["报价", "商务", "边界"],
                },
            },
        )
        self.config_path.write_text(yaml.dump(config, allow_unicode=True), encoding="utf-8")
        engine = DashboardEngine(self.projects_dir, self.config_path)

        project_dir = self.projects_dir / "test_proj"
        _write(project_dir / "PROJECT_STATE.md", "")
        _write(project_dir / "04_demo_business" / "演示脚本.md", "content")
        _write(project_dir / "04_demo_business" / "报价清单.md", "content")

        demo_pkg = {"id": "demo", "name": "演示", "dirs": ["04_demo_business/"], "subcategory": "demo", "expected_files": ["演示脚本", "常见问答手册"]}
        biz_pkg = {"id": "biz", "name": "商务", "dirs": ["04_demo_business/"], "subcategory": "business", "expected_files": ["报价清单"]}

        demo_status = engine._scan_package(project_dir, demo_pkg, {})
        biz_status = engine._scan_package(project_dir, biz_pkg, {})

        # 演示脚本 matches demo keywords
        demo_script = next(f for f in demo_status.files if f.expected_name == "演示脚本")
        self.assertTrue(demo_script.is_present)
        # 报价清单 matches business keywords
        biz_file = next(f for f in biz_status.files if f.expected_name == "报价清单")
        self.assertTrue(biz_file.is_present)

    # --- Extra files detection ---

    def test_extra_files(self):
        project_dir = self._create_project("test_proj")
        _write(project_dir / "00_sources" / "客户信息卡.md", "content")
        _write(project_dir / "00_sources" / "临时笔记.txt", "content")  # extra

        phase_def = self.engine._phase_by_id["phase_1"]
        known = {"00_sources/客户信息卡.md"}
        extras = self.engine._scan_extra_files(project_dir, phase_def, known)
        self.assertIn("00_sources/临时笔记.txt", extras)

    # --- Full scan ---

    def test_scan_project(self):
        self._create_project("test_proj", files={
            "00_sources/客户信息卡.md": "content",
            "00_sources/业务现状描述.md": "content",
            "00_sources/痛点假设清单.md": "content",
            "00_sources/决策链图谱.md": "content",
            "00_sources/竞争情报摘要.md": "content",
        })

        result = self.engine.scan_project("test_proj")
        self.assertEqual(result.project_name, "test_proj")
        self.assertEqual(result.current_phase, "phase_1")
        self.assertGreater(len(result.packages), 0)
        self.assertGreater(len(result.cross_cutting_packages), 0)

    def test_scan_project_not_found(self):
        with self.assertRaises(FileNotFoundError):
            self.engine.scan_project("nonexistent")

    # --- Dashboard formatting ---

    def test_build_short_dashboard(self):
        self._create_project("test_proj", files={
            "00_sources/客户信息卡.md": "content",
            "00_sources/业务现状描述.md": "content",
            "00_sources/痛点假设清单.md": "content",
        })

        result = self.engine.build_short_dashboard("test_proj")
        self.assertIn("test_proj", result)
        self.assertIn("调研阶段", result)
        self.assertIn("客户背景材料", result)

    def test_build_detailed_dashboard(self):
        self._create_project("test_proj", files={
            "00_sources/客户信息卡.md": "content",
        })

        result = self.engine.build_detailed_dashboard("test_proj")
        self.assertIn("test_proj", result)
        self.assertIn("本阶段材料完成度", result)
        self.assertIn("贯穿材料", result)
        self.assertIn("✅", result)
        self.assertIn("❌", result)

    # --- Completion helpers ---

    def test_compute_completion(self):
        packages = [
            PackageStatus(package_id="a", package_name="A", total=4, completed=3, files=[]),
            PackageStatus(package_id="b", package_name="B", total=2, completed=2, files=[]),
        ]
        completed, total = self.engine._compute_completion(packages)
        self.assertEqual(completed, 5)
        self.assertEqual(total, 6)

    def test_previous_phase_summary(self):
        project_dir = self._create_project("test_proj", phase="phase_2", files={
            "00_sources/客户信息卡.md": "content",
            "00_sources/业务现状描述.md": "content",
        })
        state = self.engine._read_project_state(project_dir)
        summary = self.engine._compute_previous_phase_summary(state, project_dir)
        self.assertIn("调研阶段", summary)

    def test_previous_phase_summary_phase_1(self):
        """Phase 1 has no previous phase."""
        project_dir = self._create_project("test_proj", phase="phase_1")
        state = self.engine._read_project_state(project_dir)
        summary = self.engine._compute_previous_phase_summary(state, project_dir)
        self.assertEqual(summary, "")

    # --- Folder stats ---

    def test_folder_stats(self):
        project_dir = self._create_project("test_proj", files={
            "00_sources/a.md": "content",
            "00_sources/b.md": "content",
            "00_sources/sub/c.md": "content",
        })
        phase_def = self.engine._phase_by_id["phase_1"]
        stats = self.engine._folder_stats(project_dir, phase_def)
        self.assertEqual(stats["00_sources/"], 3)

    def test_scan_file_tree_skips_hidden_internal_files(self):
        self._create_project("test_proj", files={
            "00_sources/a.md": "content",
            "00_sources/sub/b.txt": "content",
            ".hidden/secret.txt": "content",
            "00_sources/__pycache__/cache.pyc": "content",
        })
        entries = self.engine.scan_file_tree("test_proj")
        paths = [entry.relative_path for entry in entries]

        self.assertIn("00_sources/", paths)
        self.assertIn("00_sources/a.md", paths)
        self.assertIn("00_sources/sub/b.txt", paths)
        self.assertNotIn(".hidden/secret.txt", paths)
        self.assertNotIn("00_sources/__pycache__/cache.pyc", paths)
        file_entry = next(entry for entry in entries if entry.relative_path == "00_sources/a.md")
        self.assertEqual("文件", file_entry.entry_type)
        self.assertEqual("md", file_entry.extension)

    def test_build_and_search_file_tree(self):
        self._create_project("test_proj", files={
            "00_sources/客户信息卡.md": "content",
            "01_discovery/访谈纪要.md": "content",
        })

        summary = self.engine.build_file_tree_summary("test_proj")
        matches = self.engine.search_file_tree("test_proj", "访谈")

        self.assertIn("本地文件结构", summary)
        self.assertEqual(["01_discovery/访谈纪要.md"], [entry.relative_path for entry in matches])

    # --- Front-matter parsing edge cases ---

    def test_parse_front_matter_corrupt_yaml(self):
        text = "---\n: broken: [\n---\nbody"
        result = self.engine._parse_front_matter(text)
        self.assertIsNone(result)

    def test_parse_front_matter_empty(self):
        text = "# No front matter at all"
        result = self.engine._parse_front_matter(text)
        self.assertIsNone(result)


if __name__ == "__main__":
    unittest.main()
