import time
import unittest

from message_handler import build_bot_menu_card, build_long_task_result_card, handle_message
from message_handler import _is_long_running_command


class _Store:
    def claim_event(self, event_id):
        return True


class _Bot:
    store = _Store()
    bot_open_ids = set()
    bot_user_ids = set()
    bot_names = set()

    @staticmethod
    def _clean_text(text):
        return " ".join((text or "").split())

    def handle_text(self, **kwargs):
        if kwargs.get("chat_type") == "group" and not kwargs.get("mentioned", True):
            return ""
        return "项目文件结构已同步到飞书多维表格，共 2 项。"


class _Client:
    def __init__(self):
        self.replies = []
        self.cards = []

    def reply_text(self, message_id, text):
        self.replies.append((message_id, text))

    def send_card(self, chat_id, card):
        self.cards.append((chat_id, card))

    def reply_card(self, message_id, card):
        self.cards.append((message_id, card))


class MessageHandlerTest(unittest.TestCase):
    def test_long_running_message_replies_first_then_sends_result_card(self):
        client = _Client()
        payload = {
            "header": {"event_type": "im.message.receive_v1", "event_id": "event_long"},
            "event": {
                "sender": {"sender_id": {"open_id": "ou_1"}},
                "message": {
                    "message_id": "om_1",
                    "chat_id": "oc_1",
                    "chat_type": "group",
                    "message_type": "text",
                    "mentions": [{"key": "@_bot"}],
                    "content": '{"text":"@_bot 更新文件结构"}',
                },
            },
        }

        handle_message(_Bot(), client, payload)

        self.assertEqual([("om_1", "已开始同步，我会在完成后把结果发到本群。")], client.replies)
        for _ in range(20):
            if client.cards:
                break
            time.sleep(0.02)
        self.assertEqual("oc_1", client.cards[0][0])
        self.assertEqual("任务已完成", client.cards[0][1]["header"]["title"]["content"])
        self.assertIn("项目文件结构已同步", client.cards[0][1]["elements"][2]["text"]["content"])

    def test_long_task_result_card_marks_failure(self):
        card = build_long_task_result_card("更新仪表盘", "执行失败：无权限", success=False)

        self.assertEqual("任务失败", card["header"]["title"]["content"])
        self.assertEqual("red", card["header"]["template"])
        self.assertIn("无权限", card["elements"][2]["text"]["content"])

    def test_send_file_is_long_running_with_flexible_spacing(self):
        self.assertTrue(_is_long_running_command("发送文件 客户信息卡"))
        self.assertTrue(_is_long_running_command("发送文件客户信息卡"))

    def test_menu_card_groups_short_and_long_tasks(self):
        card = build_bot_menu_card()
        text_blocks = [
            element["text"]["content"]
            for element in card["elements"]
            if element.get("tag") == "div" and element.get("text", {}).get("tag") == "lark_md"
        ]
        labels = [
            action["text"]["content"]
            for element in card["elements"]
            if element.get("tag") == "action"
            for action in element.get("actions", [])
        ]

        self.assertTrue(any("短任务" in text for text in text_blocks))
        self.assertTrue(any("长任务" in text for text in text_blocks))
        self.assertIn("更新文件索引", labels)
        self.assertIn("文件清单", labels)

    def test_group_message_mentioning_other_bot_is_ignored_when_identity_is_configured(self):
        class NamedBot(_Bot):
            bot_names = {"企业群聊机器人测试项"}

        client = _Client()
        payload = {
            "header": {"event_type": "im.message.receive_v1", "event_id": "event_other_bot"},
            "event": {
                "sender": {"sender_id": {"open_id": "ou_1"}},
                "message": {
                    "message_id": "om_other",
                    "chat_id": "oc_1",
                    "chat_type": "group",
                    "message_type": "text",
                    "mentions": [{"key": "@别的机器人", "name": "别的机器人"}],
                    "content": '{"text":"@别的机器人 菜单"}',
                },
            },
        }

        handle_message(NamedBot(), client, payload)

        self.assertEqual([], client.replies)
        self.assertEqual([], client.cards)

    def test_group_message_mentioning_this_bot_by_name_replies(self):
        class NamedBot(_Bot):
            bot_names = {"企业群聊机器人测试项"}

        client = _Client()
        payload = {
            "header": {"event_type": "im.message.receive_v1", "event_id": "event_this_bot"},
            "event": {
                "sender": {"sender_id": {"open_id": "ou_1"}},
                "message": {
                    "message_id": "om_this",
                    "chat_id": "oc_1",
                    "chat_type": "group",
                    "message_type": "text",
                    "mentions": [{"key": "@企业群聊机器人测试项", "name": "企业群聊机器人测试项"}],
                    "content": '{"text":"@企业群聊机器人测试项 菜单"}',
                },
            },
        }

        handle_message(NamedBot(), client, payload)

        self.assertEqual("om_this", client.cards[0][0])
        self.assertEqual("售前工作流菜单", client.cards[0][1]["header"]["title"]["content"])

    def test_group_message_without_mentions_metadata_can_match_visible_bot_name(self):
        class NamedBot(_Bot):
            bot_names = {"企业群聊机器人测试项"}

        client = _Client()
        payload = {
            "header": {"event_type": "im.message.receive_v1", "event_id": "event_visible_bot"},
            "event": {
                "sender": {"sender_id": {"open_id": "ou_1"}},
                "message": {
                    "message_id": "om_visible",
                    "chat_id": "oc_1",
                    "chat_type": "group",
                    "message_type": "text",
                    "content": '{"text":"@企业群聊机器人测试项 菜单"}',
                },
            },
        }

        handle_message(NamedBot(), client, payload)

        self.assertEqual("om_visible", client.cards[0][0])


if __name__ == "__main__":
    unittest.main()
