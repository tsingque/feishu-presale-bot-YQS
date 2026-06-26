import tempfile
import unittest
from pathlib import Path

from agent_orchestrator import AgentOrchestrator, AgentRunResult, resolve_workflow
from presales_bot import BotStore, PresalesBot


class FakeModel:
    def __init__(self):
        self.requests = []

    def complete(self, system_prompt, user_prompt):
        self.requests.append((system_prompt, user_prompt))
        return "### 发现结论\n客户的核心痛点是人工调度。\n\n### 下一步\n安排技术访谈。"


class AgentOrchestratorTest(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.project = self.root / "华东航运"
        (self.project / "00_sources" / "客户输入").mkdir(parents=True)
        (self.project / "00_sources" / "客户输入" / "note.json").write_text(
            '{"data":{"content":"客户依赖人工调度，希望两周内试点"}}', encoding="utf-8"
        )
        (self.project / "01_discovery").mkdir()
        self.agents_root = Path(__file__).resolve().parents[4] / "sales-proposal-main"
        self.model = FakeModel()
        self.orchestrator = AgentOrchestrator(self.root, self.agents_root, self.model)

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_resolve_workflow_maps_each_explicit_command_to_experts(self):
        workflow = resolve_workflow("分析需求 客户担心现有系统接入")
        self.assertEqual("需求分析", workflow.name)
        self.assertEqual(("Sales Engineer", "Account Strategist"), workflow.agent_names)

    def test_run_uses_agent_profile_and_project_sources_then_archives_output(self):
        result = self.orchestrator.run("华东航运", "分析需求", "请判断下一轮访谈重点")
        self.assertIsInstance(result, AgentRunResult)
        self.assertIn("Sales Engineer", result.summary)
        self.assertTrue(result.output_path.exists())
        self.assertIn("人工调度", result.output_path.read_text(encoding="utf-8"))
        self.assertEqual(2, len(self.model.requests))
        self.assertIn("客户依赖人工调度", self.model.requests[0][1])

    def test_bot_routes_explicit_agent_command_only_when_project_is_bound(self):
        class FakeRunner:
            def run(self, project_name, workflow_command, task):
                return AgentRunResult("专家结论：先确认决策链。", Path("/tmp/result.md"))

        bot = PresalesBot(self.root, BotStore(self.root / "state.json"), agent_runner=FakeRunner())
        bot.handle_text("oc_1", "ou_1", "绑定项目 华东航运", "group")
        response = bot.handle_text("oc_1", "ou_1", "分析需求 客户担心系统接入", "group")
        self.assertIn("专家结论", response)
        self.assertIn("已保存", response)

    def test_unknown_agent_command_does_not_call_the_model(self):
        self.assertIsNone(resolve_workflow("帮我写个诗"))

    def test_agent_command_is_rate_limited_per_chat(self):
        class FakeRunner:
            def run(self, project_name, workflow_command, task):
                return AgentRunResult("专家结论", Path("/tmp/result.md"))

        bot = PresalesBot(self.root, BotStore(self.root / "limit-state.json"), agent_runner=FakeRunner())
        bot.handle_text("oc_2", "ou_1", "绑定项目 华东航运", "p2p")
        bot.handle_text("oc_2", "ou_1", "分析需求 先看痛点", "p2p")
        response = bot.handle_text("oc_2", "ou_1", "分析需求 再看访谈", "p2p")
        self.assertIn("30 秒", response)


if __name__ == "__main__":
    unittest.main()
