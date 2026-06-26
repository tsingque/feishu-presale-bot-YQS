"""User-facing phase labels.

Internal state still uses ids such as ``phase_1``. This module only formats
labels shown in Feishu messages and Base rows.
"""

from __future__ import annotations

import re
from typing import Optional


def phase_number(value: object) -> Optional[int]:
    """Extract a phase number from an int, ``phase_1``, or ``Phase 1``."""
    if isinstance(value, int):
        return value
    text = str(value or "").strip()
    if text.isdigit():
        return int(text)
    match = re.search(r"(?:phase_|phase\s*|第\s*|阶段\s*)?(\d+)", text, flags=re.IGNORECASE)
    return int(match.group(1)) if match else None


def phase_label(value: object, name: str = "") -> str:
    """Format a clear phase label for humans."""
    number = phase_number(value)
    if number is None:
        return str(name or value or "未识别阶段")
    clean_name = str(name or "").strip()
    return f"第 {number} 阶段｜{clean_name}" if clean_name else f"第 {number} 阶段"


def phase_badge(value: object, name: str = "") -> str:
    """A more visible label for chat messages."""
    return f"【{phase_label(value, name)}】"
