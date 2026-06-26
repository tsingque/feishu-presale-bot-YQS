#!/usr/bin/env python3
"""Safe wrapper around feishu-cli document synchronization commands."""

import argparse
import subprocess
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
BOT_DIR = ROOT / "YQS-Sales-Deck-Factory" / "scripts" / "feishu_bot"
sys.path.insert(0, str(BOT_DIR))
from sync_map import SyncMap, validate_sync_map  # noqa: E402


def load_map(path: Path) -> SyncMap:
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    entries = data.get("entries", [])
    if not isinstance(entries, list):
        raise ValueError("sync map 的 entries 必须是列表")
    return SyncMap(entries=entries)


def run_cli(args: list[str], dry_run: bool) -> None:
    if dry_run:
        print("DRY RUN:", " ".join(args))
        return
    subprocess.run(args, check=True)


def main() -> int:
    parser = argparse.ArgumentParser(description="Markdown ↔ 飞书文档安全同步")
    parser.add_argument("action", choices=("check", "push", "pull"))
    parser.add_argument("--map", default=str(Path(__file__).with_name("sync-map.yaml")))
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    mapping = load_map(Path(args.map))
    errors = validate_sync_map(mapping, ROOT, require_doc_id=args.action in {"check", "push", "pull"})
    if errors:
        print("同步映射校验失败：", *errors, sep="\n- ")
        return 2
    if args.action == "check":
        print(f"映射校验通过：{len(mapping.entries)} 个文档")
        return 0
    for entry in mapping.entries:
        source = ROOT / entry["source"]
        doc_id = entry["doc_id"]
        if args.action == "push":
            run_cli(["feishu-cli", "doc", "content-update", doc_id, "--mode", "replace", "--markdown-file", str(source)], args.dry_run)
        else:
            incoming = Path(__file__).with_name("incoming") / entry["source"]
            incoming.parent.mkdir(parents=True, exist_ok=True)
            run_cli(["feishu-cli", "doc", "export", doc_id, "-o", str(incoming), "--download-images"], args.dry_run)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
