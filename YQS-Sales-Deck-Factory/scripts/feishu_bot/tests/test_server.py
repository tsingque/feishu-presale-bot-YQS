import tempfile
import time
import unittest
from pathlib import Path

from server import _load_env_file, create_app


class FeishuCallbackTest(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        (self.root / "测试项目" / "00_sources" / "客户输入").mkdir(parents=True)
        (self.root / "测试项目" / "PROJECT_STATE.md").write_text(
            "| 字段 | 内容 |\n|---|---|\n| 客户名称 | 测试客户 |\n", encoding="utf-8"
        )
        self.app = create_app({
            "FEISHU_APP_ID": "test-id",
            "FEISHU_APP_SECRET": "test-secret",
            "FEISHU_VERIFICATION_TOKEN": "test-token",
            "FEISHU_ADMIN_TOKEN": "admin-token",
            "FEISHU_BOT_NAME": "测试机器人",
            "PROJECTS_DIR": str(self.root),
            "BOT_STATE_PATH": str(self.root / "state.json"),
        })
        self.client = self.app.test_client()

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_url_verification_returns_challenge(self):
        accepted = self.client.post(
            "/feishu/events",
            json={"type": "url_verification", "token": "test-token", "challenge": "verify-me"},
        )
        self.assertEqual(200, accepted.status_code)
        self.assertEqual({"challenge": "verify-me"}, accepted.get_json())

        accepted_with_other_callback_token = self.client.post(
            "/feishu/events",
            json={"type": "url_verification", "token": "wrong", "challenge": "verify-me"},
        )
        self.assertEqual(200, accepted_with_other_callback_token.status_code)

    def test_url_verification_accepts_schema_2_header_event_type(self):
        accepted = self.client.post(
            "/feishu/events",
            json={
                "schema": "2.0",
                "header": {"event_type": "url_verification", "token": "test-token"},
                "challenge": "verify-v2",
            },
        )
        self.assertEqual(200, accepted.status_code)
        self.assertEqual({"challenge": "verify-v2"}, accepted.get_json())

    def test_url_verification_returns_challenge_before_token_check(self):
        accepted = self.client.post(
            "/feishu/events",
            json={"type": "url_verification", "token": "card-callback-token", "challenge": "verify-card"},
        )
        self.assertEqual(200, accepted.status_code)
        self.assertEqual({"challenge": "verify-card"}, accepted.get_json())

    def test_text_message_is_accepted_then_replied_to_asynchronously(self):
        replies = []

        class FakeClient:
            def reply_text(self, message_id, text):
                replies.append((message_id, text))

        self.app.config["CLIENT"] = FakeClient()
        response = self.client.post(
            "/feishu/events",
            json={
                "header": {
                    "token": "test-token",
                    "event_type": "im.message.receive_v1",
                    "event_id": "event_1",
                },
                "event": {
                    "sender": {"sender_id": {"open_id": "ou_1"}},
                    "message": {
                        "message_id": "om_1",
                        "chat_id": "oc_1",
                        "chat_type": "p2p",
                        "message_type": "text",
                        "content": '{"text":"项目"}',
                    },
                },
            },
        )
        self.assertEqual(200, response.status_code)
        for _ in range(20):
            if replies:
                break
            time.sleep(0.02)
        self.assertEqual("om_1", replies[0][0])
        self.assertIn("测试项目", replies[0][1])

    def test_menu_message_replies_with_interactive_card(self):
        cards = []

        class FakeClient:
            def reply_card(self, message_id, card):
                cards.append((message_id, card))

        self.app.config["CLIENT"] = FakeClient()
        response = self.client.post(
            "/feishu/events",
            json={
                "header": {
                    "token": "test-token",
                    "event_type": "im.message.receive_v1",
                    "event_id": "event_menu",
                },
                "event": {
                    "sender": {"sender_id": {"open_id": "ou_1"}},
                    "message": {
                        "message_id": "om_menu",
                        "chat_id": "oc_1",
                        "chat_type": "group",
                        "message_type": "text",
                        "mentions": [{"key": "@测试机器人", "name": "测试机器人"}],
                        "content": '{"text":"@测试机器人 菜单"}',
                    },
                },
            },
        )
        self.assertEqual(200, response.status_code)
        for _ in range(20):
            if cards:
                break
            time.sleep(0.02)
        self.assertEqual("om_menu", cards[0][0])
        self.assertEqual("售前工作流菜单", cards[0][1]["header"]["title"]["content"])

    def test_card_menu_action_sends_command_result(self):
        sent = []

        class FakeClient:
            def send_text(self, chat_id, text):
                sent.append((chat_id, text))

        self.app.config["CLIENT"] = FakeClient()
        self.app.config["BOT"].store.bind_project("oc_1", "测试项目")
        response = self.client.post(
            "/feishu/events",
            json={
                "type": "card.action.trigger",
                "event": {
                    "operator": {"open_id": "ou_1"},
                    "context": {"open_chat_id": "oc_1"},
                    "action": {"value": {"menu_action": "status"}},
                },
            },
        )
        self.assertEqual(200, response.status_code)
        self.assertEqual("oc_1", sent[0][0])
        self.assertIn("项目：测试项目", sent[0][1])

    def test_card_menu_action_deduplicates_legacy_and_schema_2_callbacks(self):
        sent = []

        class FakeClient:
            def send_text(self, chat_id, text):
                sent.append((chat_id, text))

        self.app.config["CLIENT"] = FakeClient()
        self.app.config["BOT"].store.bind_project("oc_1", "测试项目")
        legacy = {
            "action": {"value": {"menu_action": "next"}},
            "operator": {"open_id": "ou_1"},
            "open_chat_id": "oc_1",
        }
        schema_2 = {
            "schema": "2.0",
            "header": {"event_type": "card.action.trigger"},
            "event": {
                "operator": {"open_id": "ou_1"},
                "context": {"open_chat_id": "oc_1"},
                "action": {"value": {"menu_action": "next"}},
            },
        }
        first = self.client.post("/feishu/events", json=legacy)
        second = self.client.post("/feishu/events", json=schema_2)

        self.assertEqual(200, first.status_code)
        self.assertEqual(200, second.status_code)
        self.assertEqual(1, len(sent))
        self.assertEqual("oc_1", sent[0][0])

    def test_admin_routes_manage_chat_project_bindings(self):
        unauthorized = self.client.get("/admin/routes", headers={"X-Admin-Token": "wrong"})
        self.assertEqual(403, unauthorized.status_code)

        created = self.client.put(
            "/admin/routes",
            json={"chat_id": "oc_sales_a", "project": "测试项目"},
            headers={"X-Admin-Token": "admin-token"},
        )
        self.assertEqual(200, created.status_code)
        self.assertEqual({"chat_id": "oc_sales_a", "project": "测试项目"}, created.get_json())

        listed = self.client.get("/admin/routes", headers={"X-Admin-Token": "admin-token"})
        self.assertEqual(200, listed.status_code)
        self.assertEqual({"count": 1, "routes": [{"chat_id": "oc_sales_a", "project": "测试项目"}]}, listed.get_json())

        deleted = self.client.delete("/admin/routes/oc_sales_a", headers={"X-Admin-Token": "admin-token"})
        self.assertEqual(200, deleted.status_code)
        self.assertEqual({"chat_id": "oc_sales_a", "deleted": True}, deleted.get_json())

    def test_admin_routes_can_be_disabled(self):
        app = create_app({
            "FEISHU_APP_ID": "test-id",
            "FEISHU_APP_SECRET": "test-secret",
            "FEISHU_VERIFICATION_TOKEN": "test-token",
            "FEISHU_ADMIN_TOKEN": "",
            "PROJECTS_DIR": str(self.root),
            "BOT_STATE_PATH": str(self.root / "disabled-state.json"),
        })
        response = app.test_client().get("/admin/routes")
        self.assertEqual(404, response.status_code)


class EnvFileTest(unittest.TestCase):
    def test_load_env_file_ignores_comments_and_strips_quotes(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / ".env"
            path.write_text(
                "# comment\nFEISHU_APP_ID='cli_test'\nFEISHU_APP_SECRET=\"secret\"\nEMPTY=\n",
                encoding="utf-8",
            )
            self.assertEqual(
                {"FEISHU_APP_ID": "cli_test", "FEISHU_APP_SECRET": "secret", "EMPTY": ""},
                _load_env_file(path),
            )


if __name__ == "__main__":
    unittest.main()
