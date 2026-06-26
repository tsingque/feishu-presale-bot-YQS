#!/usr/bin/env python3
"""Feishu WebSocket long-connection client for the YQS Sales Deck Factory.

This is an alternative to the Webhook + cloudflared setup.  It connects directly
to Feishu's WebSocket endpoint, receives events in real-time without needing a
public URL, cloudflared tunnel, or Request URL configuration.

Usage::

    cd scripts/feishu_bot
    python3 ws_client.py

Startup script::

    bash scripts/feishu_bot/start_ws.sh

Configuration is read from ``scripts/feishu_bot/.env`` (same file used by the
Webhook server).  ``FEISHU_APP_ID`` and ``FEISHU_APP_SECRET`` are required;
``FEISHU_VERIFICATION_TOKEN`` is kept for easy rollback to Webhook mode.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import signal
import threading
from pathlib import Path
from typing import Any, Dict, Optional

# ---------------------------------------------------------------------------
# Path setup — ensure imports work from the feishu_bot directory
# ---------------------------------------------------------------------------
_SCRIPT_DIR = Path(__file__).resolve().parent
import sys as _sys

_sys.path.insert(0, str(_SCRIPT_DIR))

from agent_orchestrator import AgentOrchestrator, OpenAICompatibleClient
from automation_bridge import (
    AutomationFacade,
    collect_project_status,
    ensure_pipeline_table,
)
from conversation import ConversationEngine
from dashboard_bitable import DashboardBitable
from dashboard_engine import DashboardEngine
from lark_sdk_client import LarkSdkClient
from message_handler import handle_card_action, handle_message
from presales_bot import BotStore, PresalesBot
from commands.file_commands import FileCommands
from services.feishu_file_sender import FeishuFileSender, FileOperationLogger
from services.file_index_service import FileIndexService
from services.file_security import FileSecurity, FileSecurityRules
from services.local_file_service import LocalFileService

logger = logging.getLogger("feishu_presales_bot")

FACTORY_ROOT = _SCRIPT_DIR.parents[1]
AGENTS_ROOT = FACTORY_ROOT.parent / "sales-proposal-main"

# ---------------------------------------------------------------------------
# Configuration (identical loader to server.py)
# ---------------------------------------------------------------------------


def _load_env_file(path: Path) -> Dict[str, str]:
    """Load simple KEY=VALUE lines without adding a runtime dependency."""
    if not path.exists():
        return {}
    values: Dict[str, str] = {}
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip("'\"")
        if key:
            values[key] = value
    return values


def _runtime_config() -> Dict[str, str]:
    env_files = [
        FACTORY_ROOT / ".env",
        _SCRIPT_DIR / ".env",
    ]
    values: Dict[str, str] = {}
    for env_file in env_files:
        file_values = _load_env_file(env_file)
        for key, value in file_values.items():
            os.environ.setdefault(key, value)
        values.update(file_values)
    values.update(
        {key: value for key, value in os.environ.items() if isinstance(value, str)}
    )
    return values


# ---------------------------------------------------------------------------
# Bot component factory
# ---------------------------------------------------------------------------


def _create_bot_components(
    env: Dict[str, str],
) -> tuple[PresalesBot, LarkSdkClient, Optional[AutomationFacade]]:
    """Create bot, SDK client, and optional automation facade.

    Mirrors the non-Flask portion of ``server.create_app()`` so the same bot
    instance handles commands regardless of transport.
    """
    app_id = env.get("FEISHU_APP_ID", "")
    app_secret = env.get("FEISHU_APP_SECRET", "")

    if not app_id or not app_secret:
        raise RuntimeError("FEISHU_APP_ID and FEISHU_APP_SECRET are required")

    projects_dir = Path(env.get("PROJECTS_DIR") or FACTORY_ROOT / "projects")
    state_path = Path(env.get("BOT_STATE_PATH") or FACTORY_ROOT / ".feishu-bot-state.json")

    # --- SDK client for automation (optional) ---
    pipeline_app_token = env.get("FEISHU_PIPELINE_APP_TOKEN", "")
    pipeline_table_id = env.get("FEISHU_PIPELINE_TABLE_ID", "")
    notify_chat_id = env.get("FEISHU_NOTIFY_CHAT_ID", "")
    runtime_state_path = FACTORY_ROOT / ".feishu-runtime-state.json"

    if not pipeline_table_id:
        try:
            pipeline_table_id = str(
                json.loads(runtime_state_path.read_text(encoding="utf-8")).get(
                    "pipeline_table_id", ""
                )
            )
        except (OSError, json.JSONDecodeError):
            pass

    automation: Optional[AutomationFacade] = None
    sdk_client: Optional[LarkSdkClient] = None

    if pipeline_app_token and notify_chat_id:
        try:
            sdk_client = LarkSdkClient(app_id, app_secret)
            pipeline_table_id = ensure_pipeline_table(
                sdk_client, pipeline_app_token, pipeline_table_id
            )
            runtime_state_path.write_text(
                json.dumps({"pipeline_table_id": pipeline_table_id}), encoding="utf-8"
            )
            automation = AutomationFacade(
                sdk_client,
                pipeline_app_token,
                pipeline_table_id,
                notify_chat_id,
                FACTORY_ROOT / ".feishu-automation-state.json",
            )
        except RuntimeError as exc:
            logger.warning("automation/bitable unavailable: %s", exc)

    # --- SDK client for messaging ---
    if sdk_client is None:
        sdk_client = LarkSdkClient(app_id, app_secret)

    # --- Model client (optional) ---
    model_client = OpenAICompatibleClient.from_environment()

    # --- Agent runner (optional) ---
    agent_runner: Optional[AgentOrchestrator] = None
    if model_client:

        def _on_agent_completed(project_path: Path, _output_path: Path) -> None:
            if automation is not None:
                automation.sync_project(
                    collect_project_status(project_path), reason="agent_completed"
                )

        agent_runner = AgentOrchestrator(
            projects_dir, AGENTS_ROOT, model_client, on_completed=_on_agent_completed
        )

    # --- Dashboard engine (optional) ---
    config_path = Path(
        env.get("DASHBOARD_CONFIG_PATH")
        or FACTORY_ROOT / "config" / "phase_material_map.yaml"
    )
    dashboard_engine: Optional[DashboardEngine] = None
    if config_path.exists():
        dashboard_engine = DashboardEngine(projects_dir, config_path)

    # --- Dashboard bitable (optional) ---
    dashboard_bitable: Optional[DashboardBitable] = None
    file_commands: Optional[FileCommands] = None
    if pipeline_app_token and dashboard_engine:
        try:
            dash_sdk = LarkSdkClient(app_id, app_secret) if not sdk_client else sdk_client
            dashboard_bitable = DashboardBitable(dash_sdk, pipeline_app_token)
            security = FileSecurity(FileSecurityRules.from_yaml(FACTORY_ROOT / "config" / "file_rules.yaml"))
            file_commands = FileCommands(
                projects_dir=projects_dir,
                index_service=FileIndexService(dash_sdk, pipeline_app_token),
                local_files=LocalFileService(projects_dir, dashboard_engine, security),
                security=security,
                sender=FeishuFileSender(dash_sdk),
                operation_logger=FileOperationLogger(projects_dir),
            )
        except RuntimeError as exc:
            logger.warning("dashboard bitable unavailable: %s", exc)
    logger.info("File commands: %s", "enabled" if file_commands else "disabled")

    # --- Bot ---
    store = BotStore(state_path)
    bot = PresalesBot(
        projects_dir,
        store,
        agent_runner=agent_runner,
        conversation=ConversationEngine(store, model_client) if model_client else None,
        dashboard=dashboard_engine,
        dashboard_bitable=dashboard_bitable,
        file_commands=file_commands,
        bot_open_ids=env.get("FEISHU_BOT_OPEN_ID", ""),
        bot_user_ids=env.get("FEISHU_BOT_USER_ID", ""),
        bot_names=env.get("FEISHU_BOT_NAME", ""),
    )

    return bot, sdk_client, automation


# ---------------------------------------------------------------------------
# Event handler (called by lark-oapi WebSocket client)
# ---------------------------------------------------------------------------

# Captured at startup time so the handler doesn't need closures
_bot: Optional[PresalesBot] = None
_client: Optional[LarkSdkClient] = None


def _event_to_dict(value: Any) -> Any:
    """Convert lark-oapi model objects into plain JSON-like dictionaries."""
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    if isinstance(value, list):
        return [_event_to_dict(item) for item in value]
    if isinstance(value, dict):
        return {key: _event_to_dict(item) for key, item in value.items()}
    if hasattr(value, "__dict__"):
        return {
            key: _event_to_dict(item)
            for key, item in value.__dict__.items()
            if item is not None
        }
    return value


def _normalise_ws_payload(event_data: Any) -> Dict[str, Any]:
    payload = _event_to_dict(event_data)
    return payload if isinstance(payload, dict) else {}


def _on_ws_message_event(event_data: Any) -> None:
    """WebSocket message callback — delegates to the shared message handler."""
    global _bot, _client

    if _bot is None or _client is None:
        logger.error("bot components not initialised; ignoring event")
        return

    payload = _normalise_ws_payload(event_data)
    header = event_data.get("header", {}) if isinstance(event_data, dict) else {}
    if not header and isinstance(payload.get("header"), dict):
        header = payload["header"]
    event_type = header.get("event_type", payload.get("type", ""))

    logger.info(
        "WS message event: type=%s schema=%s event_type=%s",
        payload.get("type", ""),
        payload.get("schema", ""),
        event_type,
    )

    try:
        worker = threading.Thread(
            target=handle_message,
            args=(_bot, _client, payload),
            daemon=True,
        )
        worker.start()
    except Exception:
        logger.exception("WS message handler crashed")


def _on_ws_card_action(event_data: Any) -> Any:
    """WebSocket card action callback. Must return SDK response model."""
    global _bot, _client

    from lark_oapi.event.dispatcher_handler import P2CardActionTriggerResponse

    if _bot is None or _client is None:
        logger.error("bot components not initialised; ignoring card action")
        return P2CardActionTriggerResponse({"toast": {"type": "warning", "content": "机器人尚未初始化"}})

    payload = _normalise_ws_payload(event_data)
    logger.info("WS card action event received")
    try:
        result = handle_card_action(_bot, _client, payload)
        return P2CardActionTriggerResponse(result)
    except Exception:
        logger.exception("WS card action handler crashed")
        return P2CardActionTriggerResponse({"toast": {"type": "warning", "content": "执行失败"}})


def _on_ws_bot_menu_event(event_data: Any) -> None:
    """Log native bot menu events for diagnosis.

    Native bot menus are usually configured to send text commands. If Feishu is
    configured to emit menu events instead, this log shows the raw shape so we
    can map event keys precisely.
    """
    payload = _normalise_ws_payload(event_data)
    logger.info("WS bot menu event payload=%s", json.dumps(payload, ensure_ascii=False))


def _build_event_handler(verification_token: str, encrypt_key: str = "") -> Any:
    from lark_oapi.event.dispatcher_handler import EventDispatcherHandler

    return (
        EventDispatcherHandler.builder(encrypt_key, verification_token)
        .register_p2_im_message_receive_v1(_on_ws_message_event)
        .register_p2_card_action_trigger(_on_ws_card_action)
        .register_p2_application_bot_menu_v6(_on_ws_bot_menu_event)
        .build()
    )


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

DEFAULT_LOG_LEVEL = "INFO"


def main() -> int:
    global _bot, _client

    parser = argparse.ArgumentParser(
        description="YQS Feishu WebSocket long-connection client"
    )
    parser.add_argument(
        "--log-level",
        default=DEFAULT_LOG_LEVEL,
        choices=("DEBUG", "INFO", "WARNING", "ERROR"),
    )
    args = parser.parse_args()

    logging.basicConfig(
        level=getattr(logging, args.log_level),
        format="[%(asctime)s] %(levelname)s %(message)s",
    )

    env = _runtime_config()
    app_id = env.get("FEISHU_APP_ID", "")
    app_secret = env.get("FEISHU_APP_SECRET", "")
    verification_token = env.get("FEISHU_VERIFICATION_TOKEN", "")
    encrypt_key = env.get("FEISHU_ENCRYPT_KEY", "")

    if not app_id or not app_secret or not verification_token:
        logger.error("FEISHU_APP_ID, FEISHU_APP_SECRET and FEISHU_VERIFICATION_TOKEN are required in .env")
        return 1

    logger.info("Creating bot components...")
    try:
        _bot, _client, automation = _create_bot_components(env)
    except RuntimeError as exc:
        logger.error("Failed to create bot components: %s", exc)
        return 1

    logger.info(
        "Bot ready — %d projects, %d chat bindings",
        len(_bot.list_projects()),
        len(_bot.store.list_bindings()),
    )

    # Import lark-oapi WebSocket client
    try:
        from lark_oapi.ws import Client as WsClient
    except ImportError:
        logger.error(
            "lark-oapi package is required for WebSocket mode. "
            "Install: pip install lark-oapi>=1.6.0"
        )
        return 1

    logger.info("Starting Feishu WebSocket long connection...")
    logger.info("App ID: %s", app_id[:12] + "***")
    logger.info("Press Ctrl+C to stop.")

    event_handler = _build_event_handler(verification_token, encrypt_key)
    ws_client = WsClient(app_id, app_secret, event_handler=event_handler)

    # Graceful shutdown
    shutdown_event = threading.Event()

    def _handle_signal(signum: int, _frame: Any) -> None:
        logger.info("Received signal %s, shutting down...", signum)
        shutdown_event.set()

    signal.signal(signal.SIGINT, _handle_signal)
    signal.signal(signal.SIGTERM, _handle_signal)

    try:
        ws_client.start()
    except KeyboardInterrupt:
        logger.info("Interrupted by user.")
    except Exception:
        logger.exception("WebSocket client crashed")
        return 1

    logger.info("WebSocket client stopped.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
