"""Explicit, auditable execution bridge for the sales-proposal agent profiles."""

from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Dict, Optional, Protocol, Tuple


@dataclass(frozen=True)
class Workflow:
    name: str
    agent_names: Tuple[str, ...]
    output_dir: str


@dataclass(frozen=True)
class AgentRunResult:
    summary: str
    output_path: Path
    automation_notice: str = ""


class ModelClient(Protocol):
    def complete(self, system_prompt: str, user_prompt: str) -> str:
        ...


AGENT_PROFILES: Dict[str, str] = {
    "Sales Engineer": "sales-engineer.md",
    "Account Strategist": "sales-account-strategist.md",
    "Proposal Strategist": "sales-proposal-strategist (1).md",
    "Product Manager": "product-manager.md",
    "UX Architect": "design-ux-architect.md",
    "Project Shepherd": "project-management-project-shepherd (1).md",
    "Sales Coach": "sales-coach.md",
}

WORKFLOWS: Dict[str, Workflow] = {
    "分析需求": Workflow("需求分析", ("Sales Engineer", "Account Strategist"), "01_discovery"),
    "构建方案": Workflow("方案构建", ("Proposal Strategist", "Product Manager", "UX Architect"), "02_solution"),
    "商务方案": Workflow("商务与信任", ("Sales Engineer", "Product Manager"), "04_demo_business"),
    "交付规划": Workflow("交付规划", ("Project Shepherd",), "05_delivery"),
    "方案自检": Workflow("方案自检", ("Sales Coach",), "08_review_archive"),
}


def resolve_workflow(text: str) -> Optional[Workflow]:
    content = (text or "").strip()
    for command, workflow in WORKFLOWS.items():
        if content == command or content.startswith(command + " "):
            return workflow
    return None


class OpenAICompatibleClient:
    """Small standard-library client for a configured OpenAI-compatible API."""

    def __init__(self, base_url: str, api_key: str, model: str):
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model = model

    @classmethod
    def from_environment(cls) -> Optional["OpenAICompatibleClient"]:
        base_url = os.environ.get("PRESALES_LLM_BASE_URL", "").strip()
        api_key = os.environ.get("PRESALES_LLM_API_KEY", "").strip()
        model = os.environ.get("PRESALES_LLM_MODEL", "").strip()
        if not all((base_url, api_key, model)):
            return None
        return cls(base_url, api_key, model)

    def complete(self, system_prompt: str, user_prompt: str) -> str:
        request = urllib.request.Request(
            f"{self.base_url}/chat/completions",
            data=json.dumps({
                "model": self.model,
                "temperature": 0.2,
                "max_tokens": 1800,
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
            }, ensure_ascii=False).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=45) as response:
                body = json.loads(response.read().decode("utf-8"))
            content = body["choices"][0]["message"]["content"].strip()
        except (urllib.error.HTTPError, urllib.error.URLError, KeyError, IndexError, TypeError, json.JSONDecodeError) as exc:
            raise RuntimeError("售前专家模型调用失败，请稍后重试或联系管理员。") from exc
        if not content:
            raise RuntimeError("售前专家没有生成有效内容，请补充客户背景后重试。")
        return content


class AgentOrchestrator:
    """Runs selected agent profiles against bounded project context, then archives output."""

    def __init__(self, projects_dir: Path, agents_root: Path, model: ModelClient, on_completed: Optional[Callable[[Path, Path], None]] = None):
        self.projects_dir = projects_dir
        self.agents_root = agents_root
        self.model = model
        self.on_completed = on_completed

    def run(self, project_name: str, workflow_command: str, task: str) -> AgentRunResult:
        workflow = resolve_workflow(workflow_command)
        if workflow is None:
            raise ValueError("未识别的售前专家指令")
        project_path = self.projects_dir / project_name
        if not project_path.is_dir():
            raise ValueError("绑定项目不存在")

        context = self._project_context(project_path)
        answers = []
        for agent_name in workflow.agent_names:
            profile_path = self.agents_root / AGENT_PROFILES[agent_name]
            if not profile_path.exists():
                raise RuntimeError(f"未找到专家配置：{agent_name}")
            profile = profile_path.read_text(encoding="utf-8")[:24000]
            user_prompt = (
                f"项目：{project_name}\n"
                f"用户任务：{task or workflow.name}\n\n"
                "以下是项目内已沉淀的材料（可能不完整，不能把缺失信息当事实）：\n"
                f"{context}\n\n"
                "请只基于给出的材料工作。先区分事实、假设与待确认项；不要编造客户、案例、指标或承诺。"
                "输出可直接给售前团队使用的中文 Markdown，控制在 800 字以内，并给出下一步动作。"
            )
            answer = self.model.complete(profile, user_prompt)
            answers.append(f"## {agent_name}\n\n{answer}")

        output_dir = project_path / workflow.output_dir
        output_dir.mkdir(parents=True, exist_ok=True)
        timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        output_path = output_dir / f"feishu_{workflow.name}_{timestamp}.md"
        output_path.write_text(
            f"# 飞书专家协作｜{workflow.name}\n\n"
            f"- 项目：{project_name}\n"
            f"- 触发任务：{task or workflow.name}\n"
            f"- 生成时间：{datetime.now(timezone.utc).isoformat()}\n\n"
            + "\n\n".join(answers) + "\n",
            encoding="utf-8",
        )
        automation_notice = ""
        if self.on_completed is not None:
            try:
                self.on_completed(project_path, output_path)
            except RuntimeError:
                automation_notice = "项目产物已保存，但飞书看板/通知同步失败；请联系管理员检查自动化配置。"
        preview = "；".join(f"{name} 已完成" for name in workflow.agent_names)
        return AgentRunResult(f"{preview}。结果已归档，可打开项目文件查看完整内容。", output_path, automation_notice)

    @staticmethod
    def _project_context(project_path: Path, max_chars: int = 30000) -> str:
        allowed = {".md", ".txt", ".json", ".csv"}
        chunks = []
        used = 0
        for path in sorted((project_path / "00_sources").rglob("*")):
            if not path.is_file() or path.suffix.lower() not in allowed:
                continue
            try:
                text = path.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError):
                continue
            remaining = max_chars - used
            if remaining <= 0:
                break
            excerpt = text[:remaining]
            chunks.append(f"### {path.relative_to(project_path)}\n{excerpt}")
            used += len(excerpt)
        return "\n\n".join(chunks) or "（当前尚无可读取的文本资料）"
