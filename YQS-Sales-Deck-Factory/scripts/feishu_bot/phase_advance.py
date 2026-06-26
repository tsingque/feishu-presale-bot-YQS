"""Stage advancement logic: normal (gap-checked) and force-advance."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional

from dashboard_engine import BusinessPhaseState, DashboardEngine, TransitionRecord
from phase_display import phase_label


@dataclass
class AdvanceResult:
    success: bool
    blocked: bool = False
    gaps: List[str] = field(default_factory=list)
    new_phase: str = ""
    new_phase_name: str = ""
    mode: str = "normal"
    message: str = ""


class PhaseAdvanceEngine:
    """Handles 推进到 Phase X and 强制推进到 Phase X commands."""

    def __init__(self, dashboard: DashboardEngine):
        self.dashboard = dashboard

    def advance(
        self,
        project_name: str,
        target_phase: int,
        operator_id: str,
        force: bool = False,
    ) -> AdvanceResult:
        project_path = self.dashboard.projects_dir / project_name
        if not project_path.is_dir():
            return AdvanceResult(success=False, blocked=True, message=f"项目目录不存在：{project_name}")

        state = self.dashboard._read_project_state(project_path)
        current_num = self._phase_number(state.current_phase)

        target_id = f"phase_{target_phase}"
        target_def = self.dashboard._phase_by_id.get(target_id)
        if not target_def:
            valid = "、".join(phase_label(p["number"], p.get("name", "")) for p in self.dashboard.config["phases"])
            return AdvanceResult(success=False, blocked=True, message=f"无效的目标阶段。可选：{valid}")

        if target_phase <= current_num:
            return AdvanceResult(
                success=False,
                blocked=True,
                message=f"当前已是 {phase_label(state.current_phase, state.current_phase_name)}，目标阶段 {phase_label(target_phase, target_def.get('name', ''))} 不高于当前阶段。",
            )

        # Scan current phase for gaps
        scan = self.dashboard.scan_project(project_name)
        gaps: List[str] = []
        for pkg in scan.packages:
            for f in pkg.files:
                if not f.is_present:
                    gaps.append(f.expected_name)
        for pkg in scan.cross_cutting_packages:
            for f in pkg.files:
                if not f.is_present:
                    gaps.append(f.expected_name)
        # A material may belong to both the current phase and the cross-cutting
        # package. Report each missing item once to keep the confirmation clear.
        gaps = list(dict.fromkeys(gaps))

        if gaps and not force:
            gap_list = "\n- ".join(gaps)
            return AdvanceResult(
                success=False,
                blocked=True,
                gaps=gaps,
                message=f"当前 {phase_label(state.current_phase, state.current_phase_name)} 仍有 {len(gaps)} 项缺口：\n- {gap_list}\n\n是否仍然推进到 {phase_label(target_phase, target_def['name'])}？\n请回复：确认推进 / 取消",
            )

        now = datetime.now(timezone.utc).isoformat()
        mode = "force" if force else "normal"

        new_state = BusinessPhaseState(
            current_phase=target_id,
            current_phase_name=target_def["name"],
            bound_chat_id=state.bound_chat_id,
            last_dashboard_updated_at=now,
            last_transition=TransitionRecord(
                from_phase=state.current_phase,
                to_phase=target_id,
                mode=mode,
                missing_items=gaps,
                operator=operator_id,
                time=now,
            ),
        )

        self.dashboard.update_dashboard_state(project_path, new_state)

        force_note = "（强制推进）" if force else ""
        gap_note = f"\n推进前缺口：{len(gaps)} 项" if gaps and force else ""

        return AdvanceResult(
            success=True,
            blocked=False,
            gaps=gaps,
            new_phase=target_id,
            new_phase_name=target_def["name"],
            mode=mode,
            message=f"已推进到 {phase_label(target_phase, target_def['name'])}{force_note}。{gap_note}",
        )

    @staticmethod
    def _phase_number(phase_id: str) -> int:
        try:
            return int(phase_id.split("_")[-1])
        except (ValueError, IndexError):
            return 0
