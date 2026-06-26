#!/usr/bin/env python3
"""Manually synchronize one local project into the configured Feishu Bitable."""

import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BOT_DIR = ROOT / "YQS-Sales-Deck-Factory" / "scripts" / "feishu_bot"
sys.path.insert(0, str(BOT_DIR))
from automation_bridge import AutomationFacade, collect_project_status  # noqa: E402
from lark_sdk_client import LarkSdkClient  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("project_name")
    parser.add_argument("--reason", choices=("phase_changed", "agent_completed"), default="phase_changed")
    args = parser.parse_args()
    required = ("FEISHU_APP_ID", "FEISHU_APP_SECRET", "FEISHU_PIPELINE_APP_TOKEN", "FEISHU_PIPELINE_TABLE_ID", "FEISHU_NOTIFY_CHAT_ID")
    missing = [key for key in required if not os.environ.get(key)]
    if missing:
        print("缺少环境变量：" + ", ".join(missing), file=sys.stderr)
        return 2
    project = ROOT / "YQS-Sales-Deck-Factory" / "projects" / args.project_name
    if not project.is_dir():
        print("未找到项目：" + args.project_name, file=sys.stderr)
        return 2
    facade = AutomationFacade(
        LarkSdkClient(os.environ["FEISHU_APP_ID"], os.environ["FEISHU_APP_SECRET"]),
        os.environ["FEISHU_PIPELINE_APP_TOKEN"], os.environ["FEISHU_PIPELINE_TABLE_ID"], os.environ["FEISHU_NOTIFY_CHAT_ID"],
        ROOT / "YQS-Sales-Deck-Factory" / ".feishu-automation-state.json",
    )
    result = facade.sync_project(collect_project_status(project), args.reason)
    print(f"看板已更新；卡片已发送：{result.notified}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
