"""Conversation-first model routing with durable direct-message memory."""

from __future__ import annotations

from typing import Any


class ConversationEngine:
    def __init__(self, store: Any, model: Any):
        self.store = store
        self.model = model

    def reply(self, chat_id: str, text: str, chat_type: str) -> str:
        if chat_type == "p2p":
            history = self.store._data.setdefault("conversations", {}).setdefault(chat_id, [])
            history.append({"role": "user", "content": text})
            recent = history[-24:]
            context = "\n".join(f"{item['role']}: {item['content']}" for item in recent)
            answer = self.model.complete("你是可靠、简洁的中文售前工作流助手。", context)
            history.append({"role": "assistant", "content": answer})
            self.store._data.setdefault("conversation_summaries", {})[chat_id] = "\n".join(item["content"] for item in history[:-24])[-6000:]
            self.store._save()
            return answer
        return self.model.complete("你是可靠、简洁的中文售前工作流助手。不要假定任何项目资料或群聊历史。", text)
