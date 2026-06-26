"""Shared Feishu message processing for both Webhook and WebSocket transports.

This module is transport-agnostic. Both ``server.py`` (Webhook) and
``ws_client.py`` (WebSocket long connection) delegate to the same functions
so that command routing, deduplication, and reply logic stay in one place.
"""

from __future__ import annotations

import json
import logging
import re
import threading
from dataclasses import dataclass
from typing import Any, Dict, Optional

from presales_bot import PresalesBot

logger = logging.getLogger("feishu_presales_bot")

@dataclass(frozen=True)
class BotCommand:
    action: str
    label: str
    command: str
    task_type: str = "short"
    button_type: str = "default"
    help_text: str = ""


COMMANDS = (
    BotCommand("projects", "项目列表", "项目", help_text="列出可绑定项目"),
    BotCommand("status", "状态", "状态", help_text="查看当前绑定项目状态"),
    BotCommand("next", "下一步", "下一步", help_text="查看下一步建议"),
    BotCommand("dashboard", "仪表盘", "仪表盘", help_text="查看材料完成度短版"),
    BotCommand("detailed_dashboard", "详细仪表盘", "详细仪表盘", help_text="查看逐材料状态"),
    BotCommand("file_tree", "文件结构", "文件结构", help_text="查看本地目录树摘要"),
    BotCommand("files", "文件清单", "文件", help_text="查看 Base 文件索引清单"),
    BotCommand("dashboard_setup", "仪表盘配置", "仪表盘配置", help_text="查看 Base 配置说明"),
    BotCommand("help", "帮助", "帮助", help_text="查看命令说明"),
    BotCommand("unbind", "解除项目", "解除项目", button_type="danger", help_text="取消当前会话绑定"),
    BotCommand("sync_dashboard", "更新仪表盘", "更新仪表盘", task_type="long", button_type="primary", help_text="同步总览、材料和文件结构"),
    BotCommand("sync_file_tree", "更新文件结构", "更新文件结构", task_type="long", button_type="primary", help_text="同步项目文件结构表"),
    BotCommand("sync_file_index", "更新文件索引", "更新文件索引", task_type="long", button_type="primary", help_text="扫描本地文件并更新索引表"),
)

COMMAND_BY_ACTION = {command.action: command for command in COMMANDS}
MENU_ACTION_COMMANDS = {command.action: command.command for command in COMMANDS}

LONG_RUNNING_COMMANDS = {command.command for command in COMMANDS if command.task_type == "long"} | {
    "sync dashboard",
    "同步文件结构",
    "sync file tree",
}


def build_bot_menu_card() -> Dict[str, Any]:
    def button(text: str, action: str, button_type: str = "default") -> Dict[str, Any]:
        return {
            "tag": "button",
            "text": {"tag": "plain_text", "content": text},
            "type": button_type,
            "value": {"menu_action": action},
        }

    def action_row(actions) -> Dict[str, Any]:
        return {"tag": "action", "actions": [button(command.label, command.action, command.button_type) for command in actions]}

    short_commands = [command for command in COMMANDS if command.task_type == "short"]
    long_commands = [command for command in COMMANDS if command.task_type == "long"]

    return {
        "config": {"wide_screen_mode": True},
        "header": {"title": {"tag": "plain_text", "content": "售前工作流菜单"}, "template": "blue"},
        "elements": [
            {"tag": "div", "text": {"tag": "lark_md", "content": "**短任务**：点击后立即返回结果。需要绑定项目时，请发送：`绑定项目 项目名`。"}},
            action_row(short_commands[0:3]),
            action_row(short_commands[3:6]),
            action_row(short_commands[6:9]),
            action_row(short_commands[9:10]),
            {"tag": "hr"},
            {"tag": "div", "text": {"tag": "lark_md", "content": "**长任务**：机器人会先提示已开始，完成后用卡片通知结果。"}},
            action_row(long_commands),
            {"tag": "note", "elements": [{"tag": "plain_text", "content": "发送附件属于长任务，请手动输入：发送文件 文件名。"}]},
        ],
    }


def build_long_task_result_card(command: str, result: str, success: bool = True) -> Dict[str, Any]:
    title = "任务已完成" if success else "任务失败"
    template = "green" if success else "red"
    content = (result or "任务已结束。").strip()
    if len(content) > 2500:
        content = content[:2500] + "\n\n...结果较长，已截断。"
    return {
        "config": {"wide_screen_mode": True},
        "header": {"title": {"tag": "plain_text", "content": title}, "template": template},
        "elements": [
            {"tag": "div", "text": {"tag": "lark_md", "content": f"**任务**：{command}"}},
            {"tag": "hr"},
            {"tag": "div", "text": {"tag": "lark_md", "content": content}},
        ],
    }


def _extract_text(event: Dict[str, Any]) -> str:
    content = event.get("message", {}).get("content", "")
    try:
        text = json.loads(content).get("text", "")
    except (TypeError, json.JSONDecodeError):
        return ""
    for mention in event.get("message", {}).get("mentions", []) or []:
        key = mention.get("key")
        if key:
            text = text.replace(key, "")
    return text.strip()


def _normalise_name(value: str) -> str:
    return re.sub(r"\s+", "", str(value or "").strip().lstrip("@")).lower()


def _configured_identity(bot: PresalesBot) -> Dict[str, set[str]]:
    return {
        "open_ids": {str(value) for value in getattr(bot, "bot_open_ids", set()) if value},
        "user_ids": {str(value) for value in getattr(bot, "bot_user_ids", set()) if value},
        "names": {_normalise_name(value) for value in getattr(bot, "bot_names", set()) if value},
    }


def _mention_matches_bot(mention: Dict[str, Any], identity: Dict[str, set[str]]) -> bool:
    mention_id = mention.get("id", {})
    if not isinstance(mention_id, dict):
        mention_id = {}
    open_id = str(mention_id.get("open_id") or mention.get("open_id") or "")
    user_id = str(mention_id.get("user_id") or mention.get("user_id") or "")
    name = _normalise_name(str(mention.get("name") or mention.get("key") or ""))

    if open_id and open_id in identity["open_ids"]:
        return True
    if user_id and user_id in identity["user_ids"]:
        return True
    if name and name in identity["names"]:
        return True
    return False


def _visible_mention_matches_bot(text: str, identity: Dict[str, set[str]]) -> bool:
    if not identity["names"]:
        return False
    compact = re.sub(r"\s+", "", str(text or "").strip()).lower()
    return any(compact.startswith("@" + name) or compact.startswith(name) for name in identity["names"])


def _is_message_for_this_bot(bot: PresalesBot, message: Dict[str, Any], text: str, chat_type: str) -> bool:
    if chat_type != "group":
        return True
    mentions = message.get("mentions", []) or []
    if not mentions:
        return _visible_mention_matches_bot(text, _configured_identity(bot))

    identity = _configured_identity(bot)
    if not any(identity.values()):
        return True
    return any(_mention_matches_bot(mention, identity) for mention in mentions if isinstance(mention, dict))


def _strip_leading_mentions(text: str) -> str:
    """Remove visible leading @mentions when Feishu does not provide mentions metadata."""
    cleaned = text.strip()
    while cleaned.startswith("@"):
        parts = cleaned.split(maxsplit=1)
        if len(parts) == 1:
            return ""
        cleaned = parts[1].strip()
    return cleaned


def _is_long_running_command(text: str) -> bool:
    return text in LONG_RUNNING_COMMANDS or bool(re.match(r"^发送文件\s*.+$", text))


def _send_long_task_result(client: Any, chat_id: str, command: str, result: str, success: bool = True) -> None:
    card = build_long_task_result_card(command, result, success=success)
    if hasattr(client, "send_card"):
        client.send_card(chat_id, card)
    else:
        prefix = "任务已完成" if success else "任务失败"
        client.send_text(chat_id, f"{prefix}：{command}\n{result}")


def _run_long_command(bot: PresalesBot, client: Any, chat_id: str, sender_id: str, text: str, chat_type: str) -> None:
    try:
        response = bot.handle_text(
            chat_id=chat_id,
            sender_id=sender_id,
            text=text,
            chat_type=chat_type,
            mentioned=True,
        )
        if response:
            _send_long_task_result(client, chat_id, text, response, success=True)
    except Exception as exc:
        logger.exception("failed to finish long-running command chat_id=%s text=%s", chat_id, text)
        _send_long_task_result(client, chat_id, text, f"执行失败：{exc}", success=False)


def _is_card_action(payload: Dict[str, Any]) -> bool:
    return (
        payload.get("type") == "card.action.trigger"
        or payload.get("header", {}).get("event_type") == "card.action.trigger"
        or "action" in payload
    )


def _extract_card_action(payload: Dict[str, Any]) -> Dict[str, str]:
    event = payload.get("event", {}) if isinstance(payload.get("event"), dict) else {}
    action = event.get("action", payload.get("action", {}))
    if not isinstance(action, dict):
        action = {}
    value = action.get("value", {})
    if not isinstance(value, dict):
        value = {}
    operator = event.get("operator", payload.get("operator", {}))
    if not isinstance(operator, dict):
        operator = {}
    context = event.get("context", payload.get("context", {}))
    if not isinstance(context, dict):
        context = {}
    operator_id = operator.get("operator_id", {})
    if not isinstance(operator_id, dict):
        operator_id = {}

    return {
        "menu_action": str(value.get("menu_action") or action.get("name") or action.get("tag") or ""),
        "chat_id": str(
            context.get("open_chat_id")
            or context.get("chat_id")
            or event.get("open_chat_id")
            or event.get("chat_id")
            or payload.get("open_chat_id")
            or payload.get("chat_id")
            or ""
        ),
        "sender_id": str(operator.get("open_id") or operator_id.get("open_id", "")),
    }


def handle_message(bot: PresalesBot, client: Any, payload: Dict[str, Any]) -> None:
    """Process an ``im.message.receive_v1`` event and reply in the source conversation.

    Called by both the Webhook HTTP handler and the WebSocket long-connection
    event callback.  Deduplication is handled by ``bot.store.claim_event``.
    """
    try:
        header = payload.get("header", {})
        event_type = header.get("event_type")
        if event_type != "im.message.receive_v1":
            logger.info("ignored unsupported event_type=%s", event_type)
            return
        event_id = str(header.get("event_id", ""))
        if not bot.store.claim_event(event_id):
            logger.info("ignored duplicate event %s", event_id)
            return
        event = payload.get("event", {})
        message = event.get("message", {})
        if message.get("message_type") != "text":
            logger.info("ignored non-text message event_id=%s type=%s", event_id, message.get("message_type"))
            return
        chat_type = message.get("chat_type", "p2p")
        chat_id = str(message.get("chat_id", ""))
        text = _extract_text(event)
        cleaned_text = bot._clean_text(_strip_leading_mentions(text))
        sender_id = str(event.get("sender", {}).get("sender_id", {}).get("open_id", ""))
        mentioned = _is_message_for_this_bot(bot, message, text, chat_type)
        logger.info(
            "received text message event_id=%s chat_id=%s chat_type=%s mentioned=%s command=%s",
            event_id,
            chat_id,
            chat_type,
            mentioned,
            cleaned_text,
        )
        if mentioned and cleaned_text in {"菜单", "menu", "/menu"}:
            client.reply_card(str(message.get("message_id", "")), build_bot_menu_card())
            logger.info("replied with menu card event_id=%s message_id=%s", event_id, message.get("message_id", ""))
            return
        if mentioned and _is_long_running_command(cleaned_text):
            client.reply_text(str(message.get("message_id", "")), "已开始同步，我会在完成后把结果发到本群。")
            worker = threading.Thread(
                target=_run_long_command,
                args=(bot, client, chat_id, sender_id, cleaned_text, chat_type),
                daemon=True,
            )
            worker.start()
            logger.info("started long-running command event_id=%s chat_id=%s command=%s", event_id, chat_id, cleaned_text)
            return
        response = bot.handle_text(
            chat_id=chat_id,
            sender_id=sender_id,
            text=text,
            chat_type=chat_type,
            mentioned=mentioned,
        )
        if response:
            client.reply_text(str(message.get("message_id", "")), response)
            logger.info("replied to message event_id=%s message_id=%s", event_id, message.get("message_id", ""))
        else:
            logger.info("no reply generated for event_id=%s", event_id)
    except Exception:
        logger.exception("failed to handle Feishu message")


def handle_card_action(bot: PresalesBot, client: Any, payload: Dict[str, Any]) -> Dict[str, Any]:
    """Process a ``card.action.trigger`` event and reply in the source conversation.

    Called by both the Webhook HTTP handler and the WebSocket long-connection
    event callback.
    """
    action = _extract_card_action(payload)
    menu_action = action["menu_action"]
    command = MENU_ACTION_COMMANDS.get(menu_action)
    if not command:
        logger.info("ignored unknown card menu_action=%s", menu_action)
        return {"toast": {"type": "warning", "content": "未识别的菜单动作"}}
    chat_id = action["chat_id"]
    if not chat_id:
        logger.warning("card action missing chat_id menu_action=%s", menu_action)
        return {"toast": {"type": "warning", "content": "无法识别当前会话"}}
    action_key = f"{chat_id}:{action['sender_id']}:{menu_action}"
    if not bot.store.claim_card_action(action_key):
        logger.info("ignored duplicate card menu_action=%s chat_id=%s", menu_action, chat_id)
        return {"toast": {"type": "success", "content": "已执行"}}
    chat_type = "group" if chat_id.startswith("oc_") else "p2p"
    if _is_long_running_command(command):
        client.send_text(chat_id, "已开始同步，我会在完成后把结果发到本会话。")
        worker = threading.Thread(
            target=_run_long_command,
            args=(bot, client, chat_id, action["sender_id"], command, chat_type),
            daemon=True,
        )
        worker.start()
        logger.info("started long-running card menu_action=%s chat_id=%s", menu_action, chat_id)
        return {"toast": {"type": "success", "content": "已开始同步"}}
    response = bot.handle_text(
        chat_id=chat_id,
        sender_id=action["sender_id"],
        text=command,
        chat_type=chat_type,
        mentioned=True,
    )
    if response:
        client.send_text(chat_id, response)
    logger.info("handled card menu_action=%s chat_id=%s", menu_action, chat_id)
    return {"toast": {"type": "success", "content": "已执行"}}
