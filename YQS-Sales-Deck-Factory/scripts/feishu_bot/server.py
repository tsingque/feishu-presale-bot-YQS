#!/usr/bin/env python3
"""Feishu event gateway for the YQS Sales Deck Factory.

Run behind an HTTPS public URL. This service receives ``im.message.receive_v1``
events, delegates conversation decisions to :mod:`presales_bot`, and replies in
the source conversation through Feishu's Server API.
"""

from __future__ import annotations

import argparse
import hmac
import json
import logging
import os
import threading
from pathlib import Path
from typing import Any, Dict, Optional

from flask import Flask, jsonify, request

from agent_orchestrator import AgentOrchestrator, OpenAICompatibleClient
from automation_bridge import AutomationFacade, collect_project_status, ensure_pipeline_table
from conversation import ConversationEngine
from lark_sdk_client import LarkSdkClient
from dashboard_bitable import DashboardBitable
from dashboard_engine import DashboardEngine
from message_handler import (
    handle_card_action,
    handle_message,
    _is_card_action,
)
from presales_bot import BotStore, PresalesBot
from commands.file_commands import FileCommands
from services.feishu_file_sender import FeishuFileSender, FileOperationLogger
from services.file_index_service import FileIndexService
from services.file_security import FileSecurity, FileSecurityRules
from services.local_file_service import LocalFileService


logger = logging.getLogger("feishu_presales_bot")
FACTORY_ROOT = Path(__file__).resolve().parents[2]
AGENTS_ROOT = FACTORY_ROOT.parent / "sales-proposal-main"
DEFAULT_PORT = 5053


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


def _runtime_config(config: Optional[Dict[str, str]] = None) -> Dict[str, str]:
    env_files = [
        FACTORY_ROOT / ".env",
        Path(__file__).resolve().parent / ".env",
    ]
    values: Dict[str, str] = {}
    for env_file in env_files:
        file_values = _load_env_file(env_file)
        for key, value in file_values.items():
            os.environ.setdefault(key, value)
        values.update(file_values)
    values.update({key: value for key, value in os.environ.items() if isinstance(value, str)})
    values.update(config or {})
    return values


def _event_token(payload: Dict[str, Any]) -> str:
    return str(payload.get("token") or payload.get("header", {}).get("token") or "")


def _is_url_verification(payload: Dict[str, Any]) -> bool:
    return (
        payload.get("type") == "url_verification"
        or payload.get("header", {}).get("event_type") == "url_verification"
    )


def create_app(config: Optional[Dict[str, str]] = None) -> Flask:
    values = _runtime_config(config)
    app_id = values.get("FEISHU_APP_ID", "")
    app_secret = values.get("FEISHU_APP_SECRET", "")
    verification_token = values.get("FEISHU_VERIFICATION_TOKEN", "")
    admin_token = values.get("FEISHU_ADMIN_TOKEN", "")
    projects_dir = Path(values.get("PROJECTS_DIR") or FACTORY_ROOT / "projects")
    state_path = Path(values.get("BOT_STATE_PATH") or FACTORY_ROOT / ".feishu-bot-state.json")

    if not all((app_id, app_secret, verification_token)):
        raise RuntimeError("FEISHU_APP_ID, FEISHU_APP_SECRET and FEISHU_VERIFICATION_TOKEN are required")

    pipeline_app_token = values.get("FEISHU_PIPELINE_APP_TOKEN", "")
    pipeline_table_id = values.get("FEISHU_PIPELINE_TABLE_ID", "")
    notify_chat_id = values.get("FEISHU_NOTIFY_CHAT_ID", "")
    runtime_state_path = FACTORY_ROOT / ".feishu-runtime-state.json"
    if not pipeline_table_id:
        try:
            pipeline_table_id = str(json.loads(runtime_state_path.read_text(encoding="utf-8")).get("pipeline_table_id", ""))
        except (OSError, json.JSONDecodeError):
            pass
    automation = None
    sdk_client = None
    if pipeline_app_token and notify_chat_id:
        try:
            sdk_client = LarkSdkClient(app_id, app_secret)
            pipeline_table_id = ensure_pipeline_table(sdk_client, pipeline_app_token, pipeline_table_id)
            runtime_state_path.write_text(json.dumps({"pipeline_table_id": pipeline_table_id}), encoding="utf-8")
            automation = AutomationFacade(
                sdk_client, pipeline_app_token, pipeline_table_id, notify_chat_id,
                FACTORY_ROOT / ".feishu-automation-state.json",
            )
        except RuntimeError as exc:
            logger.warning("automation/bitable unavailable: %s", exc)

    def _on_agent_completed(project_path: Path, _output_path: Path) -> None:
        if automation is not None:
            automation.sync_project(collect_project_status(project_path), reason="agent_completed")

    model_client = OpenAICompatibleClient.from_environment()
    agent_runner = AgentOrchestrator(projects_dir, AGENTS_ROOT, model_client, on_completed=_on_agent_completed) if model_client else None

    # Dashboard engine
    config_path = Path(values.get("DASHBOARD_CONFIG_PATH") or FACTORY_ROOT / "config" / "phase_material_map.yaml")
    dashboard_engine = DashboardEngine(projects_dir, config_path) if config_path.exists() else None

    dashboard_bitable = None
    file_commands = None
    if pipeline_app_token and dashboard_engine:
        try:
            dash_sdk = sdk_client or LarkSdkClient(app_id, app_secret)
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

    app = Flask(__name__)
    store = BotStore(state_path)
    app.config["BOT"] = PresalesBot(
        projects_dir, store,
        agent_runner=agent_runner,
        conversation=ConversationEngine(store, model_client) if model_client else None,
        dashboard=dashboard_engine,
        dashboard_bitable=dashboard_bitable,
        file_commands=file_commands,
        bot_open_ids=values.get("FEISHU_BOT_OPEN_ID", ""),
        bot_user_ids=values.get("FEISHU_BOT_USER_ID", ""),
        bot_names=values.get("FEISHU_BOT_NAME", ""),
    )
    app.config["CLIENT"] = LarkSdkClient(app_id, app_secret)
    app.config["VERIFICATION_TOKEN"] = verification_token
    app.config["ADMIN_TOKEN"] = admin_token

    def _require_admin() -> Optional[Any]:
        configured = app.config.get("ADMIN_TOKEN", "")
        supplied = request.headers.get("X-Admin-Token", "")
        if not configured:
            return jsonify({"error": "admin routes disabled; set FEISHU_ADMIN_TOKEN"}), 404
        if not hmac.compare_digest(str(supplied), str(configured)):
            return jsonify({"error": "invalid admin token"}), 403
        return None

    @app.get("/healthz")
    def healthz():
        return jsonify({"status": "ok", "projects_dir": str(projects_dir), "routes": len(store.list_bindings())})

    @app.get("/admin/routes")
    def list_routes():
        error = _require_admin()
        if error is not None:
            return error
        bindings = store.list_bindings()
        return jsonify({
            "routes": [{"chat_id": chat_id, "project": project} for chat_id, project in bindings.items()],
            "count": len(bindings),
        })

    @app.put("/admin/routes")
    def upsert_route():
        error = _require_admin()
        if error is not None:
            return error
        body = request.get_json(silent=True)
        if not isinstance(body, dict):
            return jsonify({"error": "invalid JSON"}), 400
        chat_id = str(body.get("chat_id", "")).strip()
        project = str(body.get("project", "")).strip()
        if not chat_id or not project:
            return jsonify({"error": "chat_id and project are required"}), 400
        if project not in app.config["BOT"].list_projects():
            return jsonify({"error": f"project not found: {project}"}), 404
        store.bind_project(chat_id, project)
        return jsonify({"chat_id": chat_id, "project": project})

    @app.delete("/admin/routes/<chat_id>")
    def delete_route(chat_id: str):
        error = _require_admin()
        if error is not None:
            return error
        store.unbind_project(chat_id)
        return jsonify({"chat_id": chat_id, "deleted": True})

    @app.post("/feishu/events")
    def feishu_events():
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return jsonify({"error": "invalid JSON"}), 400
        logger.info(
            "received Feishu callback type=%s schema=%s event_type=%s",
            payload.get("type", ""),
            payload.get("schema", ""),
            payload.get("header", {}).get("event_type", ""),
        )
        if _is_url_verification(payload):
            return jsonify({"challenge": payload.get("challenge", "")})
        if _is_card_action(payload):
            return jsonify(handle_card_action(app.config["BOT"], app.config["CLIENT"], payload))
        actual_token = _event_token(payload)
        if not hmac.compare_digest(actual_token, app.config["VERIFICATION_TOKEN"]):
            logger.warning("rejected Feishu request with invalid verification token")
            return jsonify({"error": "invalid verification token"}), 403

        # Ack Feishu promptly and send the reply in a daemon worker. Its retry
        # semantics plus BotStore idempotency make this safe across deliveries.
        worker = threading.Thread(
            target=handle_message,
            args=(app.config["BOT"], app.config["CLIENT"], payload),
            daemon=True,
        )
        worker.start()
        return jsonify({"code": 0})

    return app


def main() -> int:
    parser = argparse.ArgumentParser(description="YQS Feishu presales workflow bot")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--host", default="0.0.0.0")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="[%(asctime)s] %(levelname)s %(message)s")
    app = create_app()
    app.run(host=args.host, port=args.port, debug=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
