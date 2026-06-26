# Markdown / 飞书文档同步

`sync-map.yaml` 不入 Git。将 `sync-map.example.yaml` 复制为它，并把每条 Markdown 首次导入飞书后得到的 `doc_id` 填入。

```bash
python3 -m pip install -r feishu/02-doc-sync/requirements.txt
bash feishu/02-doc-sync/sync.sh check
bash feishu/02-doc-sync/sync.sh push --dry-run
bash feishu/02-doc-sync/sync.sh pull --dry-run
```

- `check`：检查映射、Markdown 路径和 doc_id，不调用飞书。
- `push`：用 `feishu-cli` 覆盖更新已有 doc_id；CI 只运行此命令。
- `pull`：导出到 `incoming/`，绝不覆盖 Git 工作区；人工审阅后再合并。

首次创建/移入知识库：`feishu-cli doc import <file.md> --title <标题>`，再使用 `feishu-cli wiki move-docs <doc_id> --space-id <space_id>`。 
