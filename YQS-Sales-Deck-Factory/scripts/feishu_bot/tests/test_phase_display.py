import unittest

from phase_display import phase_badge, phase_label, phase_number


class PhaseDisplayTest(unittest.TestCase):
    def test_phase_label_formats_user_facing_stage(self):
        self.assertEqual("第 2 阶段｜方案构建", phase_label("phase_2", "方案构建"))
        self.assertEqual("【第 1 阶段｜发现与诊断】", phase_badge(1, "发现与诊断"))

    def test_phase_number_accepts_old_and_new_forms(self):
        self.assertEqual(3, phase_number("Phase 3"))
        self.assertEqual(4, phase_number("第4阶段"))
        self.assertEqual(2, phase_number("阶段2"))


if __name__ == "__main__":
    unittest.main()
