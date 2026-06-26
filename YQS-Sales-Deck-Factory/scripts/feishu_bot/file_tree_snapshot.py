"""Fast local Excel snapshots and diffs for project file trees.

The bot keeps one latest ``.xlsx`` snapshot per project.  Each sync writes a
fresh workbook, compares it with the previous workbook, then replaces the old
snapshot.  The previous file never remains alongside the current one, so future
comparisons always use exactly one local baseline.
"""

from __future__ import annotations

import os
import re
import shutil
import tempfile
import zipfile
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Iterable, List, Tuple
from xml.etree import ElementTree as ET

from dashboard_engine import FileTreeEntry


HEADERS = ["项目名称", "相对路径", "名称", "父目录", "类型", "扩展名", "文件大小", "层级", "本地修改时间"]
NS_MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
NS_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"


@dataclass
class FileTreeDiff:
    added: List[FileTreeEntry] = field(default_factory=list)
    updated: List[FileTreeEntry] = field(default_factory=list)
    deleted: List[str] = field(default_factory=list)
    unchanged: int = 0
    snapshot_path: Path = Path()

    @property
    def has_changes(self) -> bool:
        return bool(self.added or self.updated or self.deleted)


class FileTreeSnapshotManager:
    def __init__(self, snapshot_dir: Path):
        self.snapshot_dir = snapshot_dir
        self.snapshot_dir.mkdir(parents=True, exist_ok=True)

    def compare_and_replace(self, project_name: str, entries: List[FileTreeEntry]) -> FileTreeDiff:
        """Create a new snapshot, compare with the previous one, then replace it."""
        current_path = self._snapshot_path(project_name)
        fd, temp_name = tempfile.mkstemp(
            prefix=f"{self._safe_name(project_name)}-",
            suffix=".xlsx",
            dir=str(self.snapshot_dir),
        )
        Path(temp_name).unlink(missing_ok=True)
        temp_path = Path(temp_name)
        try:
            self.write_snapshot(temp_path, entries)
            previous_rows = self.read_snapshot(current_path) if current_path.exists() else {}
            current_rows = self._entry_rows(entries)
            diff = self._diff_rows(previous_rows, current_rows, entries)
            if current_path.exists():
                current_path.unlink()
            shutil.move(str(temp_path), current_path)
            diff.snapshot_path = current_path
            return diff
        finally:
            if temp_path.exists():
                temp_path.unlink()
            try:
                os.close(fd)
            except OSError:
                pass

    def _snapshot_path(self, project_name: str) -> Path:
        return self.snapshot_dir / f"{self._safe_name(project_name)}.xlsx"

    @staticmethod
    def _safe_name(project_name: str) -> str:
        safe = re.sub(r"[^0-9A-Za-z_.\-\u4e00-\u9fff]+", "_", project_name).strip("_")
        return safe or "project"

    @staticmethod
    def _entry_rows(entries: Iterable[FileTreeEntry]) -> Dict[str, Tuple[str, ...]]:
        rows: Dict[str, Tuple[str, ...]] = {}
        for entry in entries:
            rows[entry.relative_path] = (
                entry.project_name,
                entry.relative_path,
                entry.name,
                entry.parent,
                entry.entry_type,
                entry.extension,
                str(entry.size_bytes),
                str(entry.depth),
                entry.modified_at,
            )
        return rows

    @staticmethod
    def _diff_rows(
        previous_rows: Dict[str, Tuple[str, ...]],
        current_rows: Dict[str, Tuple[str, ...]],
        entries: List[FileTreeEntry],
    ) -> FileTreeDiff:
        entries_by_path = {entry.relative_path: entry for entry in entries}
        added_paths = sorted(set(current_rows) - set(previous_rows))
        deleted_paths = sorted(set(previous_rows) - set(current_rows))
        shared_paths = sorted(set(current_rows) & set(previous_rows))
        updated_paths = [path for path in shared_paths if current_rows[path] != previous_rows[path]]
        unchanged = len(shared_paths) - len(updated_paths)
        return FileTreeDiff(
            added=[entries_by_path[path] for path in added_paths],
            updated=[entries_by_path[path] for path in updated_paths],
            deleted=deleted_paths,
            unchanged=unchanged,
        )

    @staticmethod
    def write_snapshot(path: Path, entries: List[FileTreeEntry]) -> None:
        rows = [HEADERS]
        for row in FileTreeSnapshotManager._entry_rows(sorted(entries, key=lambda item: item.relative_path)).values():
            rows.append(list(row))
        _write_minimal_xlsx(path, rows)

    @staticmethod
    def read_snapshot(path: Path) -> Dict[str, Tuple[str, ...]]:
        if not path.exists():
            return {}
        rows = _read_minimal_xlsx(path)
        if not rows:
            return {}
        data: Dict[str, Tuple[str, ...]] = {}
        for row in rows[1:]:
            padded = row + [""] * max(0, len(HEADERS) - len(row))
            relative_path = padded[1]
            if relative_path:
                data[relative_path] = tuple(padded[:len(HEADERS)])
        return data


def _column_name(index: int) -> str:
    name = ""
    while index:
        index, remainder = divmod(index - 1, 26)
        name = chr(65 + remainder) + name
    return name


def _xml_escape(value: str) -> str:
    return (
        value.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def _write_minimal_xlsx(path: Path, rows: List[List[str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    sheet_rows = []
    for row_index, row in enumerate(rows, start=1):
        cells = []
        for col_index, value in enumerate(row, start=1):
            ref = f"{_column_name(col_index)}{row_index}"
            cells.append(f'<c r="{ref}" t="inlineStr"><is><t>{_xml_escape(str(value))}</t></is></c>')
        sheet_rows.append(f'<row r="{row_index}">{"".join(cells)}</row>')
    dimension = f"A1:{_column_name(len(HEADERS))}{max(len(rows), 1)}"
    sheet_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<worksheet xmlns="{NS_MAIN}" xmlns:r="{NS_REL}">'
        f'<dimension ref="{dimension}"/>'
        f'<sheetData>{"".join(sheet_rows)}</sheetData>'
        "</worksheet>"
    )
    now = datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
<Default Extension="xml" ContentType="application/xml"/>
<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>
<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>
<Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>
<Override PartName="/docProps/app.xml" ContentType="application/vnd.openxmlformats-officedocument.extended-properties+xml"/>
</Types>""")
        zf.writestr("_rels/.rels", """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>
<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/>
<Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/extended-properties" Target="docProps/app.xml"/>
</Relationships>""")
        zf.writestr("xl/workbook.xml", f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<workbook xmlns="{NS_MAIN}" xmlns:r="{NS_REL}">
<sheets><sheet name="文件结构快照" sheetId="1" r:id="rId1"/></sheets>
</workbook>""")
        zf.writestr("xl/_rels/workbook.xml.rels", """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>
</Relationships>""")
        zf.writestr("xl/worksheets/sheet1.xml", sheet_xml)
        zf.writestr("docProps/core.xml", f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:dcterms="http://purl.org/dc/terms/" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">
<dc:creator>Feishu Presales Bot</dc:creator><cp:lastModifiedBy>Feishu Presales Bot</cp:lastModifiedBy>
<dcterms:created xsi:type="dcterms:W3CDTF">{now}</dcterms:created><dcterms:modified xsi:type="dcterms:W3CDTF">{now}</dcterms:modified>
</cp:coreProperties>""")
        zf.writestr("docProps/app.xml", """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/extended-properties"><Application>Feishu Presales Bot</Application></Properties>""")


def _read_minimal_xlsx(path: Path) -> List[List[str]]:
    with zipfile.ZipFile(path) as zf:
        root = ET.fromstring(zf.read("xl/worksheets/sheet1.xml"))
    rows: List[List[str]] = []
    ns = {"x": NS_MAIN}
    for row in root.findall(".//x:sheetData/x:row", ns):
        values: List[str] = []
        for cell in row.findall("x:c", ns):
            cell_ref = cell.attrib.get("r", "")
            col_match = re.match(r"([A-Z]+)", cell_ref)
            if col_match:
                col_index = 0
                for char in col_match.group(1):
                    col_index = col_index * 26 + ord(char) - 64
                while len(values) < col_index - 1:
                    values.append("")
            text_node = cell.find("x:is/x:t", ns)
            values.append(text_node.text if text_node is not None and text_node.text is not None else "")
        rows.append(values)
    return rows
