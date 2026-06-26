import tempfile
import unittest
from pathlib import Path

from conversation import ConversationEngine
from presales_bot import BotStore, PresalesBot


class FakeModel:
    def __init__(self): self.prompts = []
    def complete(self, system_prompt, user_prompt):
        self.prompts.append(user_prompt)
        return "这是模型回复"


class ConversationTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        (self.root / "项目" / "00_sources" / "客户输入").mkdir(parents=True)
        self.store = BotStore(self.root / "state.json")
        self.model = FakeModel()
        self.bot = PresalesBot(self.root, self.store, conversation=ConversationEngine(self.store, self.model))

    def tearDown(self): self.temp.cleanup()

    def test_group_normal_message_is_model_chat_and_never_saved_as_project_input(self):
        self.store.bind_project("oc_1", "项目")
        reply = self.bot.handle_text("oc_1", "u1", "客户为什么要采购？", "group")
        self.assertEqual("这是模型回复", reply)
        self.assertEqual([], list((self.root / "项目" / "00_sources" / "客户输入").glob("*.json")))
        self.assertIn("客户为什么要采购", self.model.prompts[-1])

    def test_only_explicit_record_writes_project_input(self):
        self.store.bind_project("oc_1", "项目")
        self.bot.handle_text("oc_1", "u1", "记录 客户预算待确认", "group")
        self.assertEqual(1, len(list((self.root / "项目" / "00_sources" / "客户输入").glob("*.json"))))

    def test_direct_message_persists_history_and_reuses_it_on_next_turn(self):
        self.bot.handle_text("ou_1", "u1", "我在准备客户会议", "p2p")
        self.bot.handle_text("ou_1", "u1", "继续说", "p2p")
        self.assertIn("我在准备客户会议", self.model.prompts[-1])
        self.assertNotIn("我在准备客户会议", self.store._data.get("conversation_summaries", {}).get("oc_1", ""))


if __name__ == "__main__": unittest.main()
