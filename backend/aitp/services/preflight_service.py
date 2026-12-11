"""执行前预检。

跑一次 AI 之前先说清楚三件事：

1. **缺什么**：哪些必填变量没给、哪些可选变量没给。
2. **完整度**：必填信息填了几成，结论会被削到多细。
3. **按什么顺序跑**：谁是主任务、谁是辅助任务，步骤怎么排。

预检不调用模型，纯本地计算，缺项直接指出来，不让用户等到模型返回才发现漏填。
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from typing import Any

from ..ai.capability_codes import (
    CAPABILITIES,
    LAB_CAPABILITIES,
    label_of,
    spec_of,
    upstream_variables_of,
)
from ..errors import AppError, ErrorCode
from ..prompts.registry import get_registry
from ..repositories.module_repo import (
    ModuleCapabilityRepository,
    ModuleRepository,
    effective_capability,
)
from . import lab_service

#: 主任务 / 辅助任务
ROLE_PRIMARY = "primary"
ROLE_AUXILIARY = "auxiliary"

#: 完整度低于该值视为信息严重不足
LOW_COMPLETENESS = 0.5

#: 路由零命中时的用户指引
ZERO_HIT_HINT = "没匹配到合适的能力：换个说法再试，或在下方手动选择一个能力执行"


@dataclass(slots=True)
class PreflightTask:
    """一个能力的预检结论。"""
    capability: str
    label: str
    role: str
    order: int
    score: float
    required: list[str] = field(default_factory=list)
    optional: list[str] = field(default_factory=list)
    provided: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    missing_optional: list[str] = field(default_factory=list)
    #: 接力执行时由「上一步产出」自动填充的变量
    from_upstream: list[str] = field(default_factory=list)
    completeness: float = 1.0
    blockers: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "capability": self.capability,
            "label": self.label,
            "role": self.role,
            "order": self.order,
            "score": self.score,
            "required": self.required,
            "optional": self.optional,
            "provided": self.provided,
            "missing": self.missing,
            "missingOptional": self.missing_optional,
            "fromUpstream": self.from_upstream,
            "completeness": round(self.completeness, 3),
            "blockers": self.blockers,
            "warnings": self.warnings,
            "ready": not self.blockers,
        }


def _variables_of_prompt(prompt_code: str) -> tuple[list[str], list[str]]:
    """取提示词的必填变量与可选变量。"""
    if not prompt_code:
        return [], []
    try:
        template = get_registry().get(prompt_code)
    except AppError:
        return [], []
    optional = list(template.optional)
    required = [name for name in template.variables if name not in optional]
    return required, optional


def _filled(variables: dict[str, Any], name: str) -> bool:
    value = variables.get(name)
    if value is None:
        return False
    if isinstance(value, str):
        return bool(value.strip())
    if isinstance(value, (list, dict)):
        return bool(value)
    return True


def _module_blocker(
    conn: sqlite3.Connection,
    capability: str,
    module_id: int | None,
    project_id: int | None = None,
) -> tuple[str, str]:
    """功能点维度的前置条件。

    返回 (类型, 提示语)，类型含义：
    - `owner`：功能点不属于当前项目——归属错了会把产物落进别的项目，所有步骤都阻断；
    - `capability`：节点上没启用该能力——只阻断主任务，辅助任务降级为提示；
    - 空串：没有阻断。
    """
    if module_id is None:
        return "", ""
    module_repo = ModuleRepository(conn)
    node = module_repo.get_node(module_id)
    if not node:
        return "owner", "测试节点不存在，请重新选择计划归属"
    if project_id is not None and int(node.get("project_id") or 0) != int(project_id):
        return "owner", "该功能点不属于当前项目，请重新选择计划归属"
    binding = ModuleCapabilityRepository(conn).get_binding(module_id, capability)
    enabled, source = effective_capability(conn, node, capability)
    if not enabled:
        if source == "node":
            return (
                "capability",
                f"测试节点「{module_repo.path_text(module_id, project_name='')}」已停用"
                f"「{label_of(capability)}」能力",
            )
        return (
            "capability",
            f"测试节点「{module_repo.path_text(module_id, project_name='')}」未启用"
            f"「{label_of(capability)}」能力（节点与层级角色均未启用）",
        )
    if binding is None:
        # 角色级默认能力：无节点级绑定也可执行
        return "", "该能力来自层级角色全局配置"
    return "", ""


def _task_for(
    conn: sqlite3.Connection,
    capability: str,
    variables: dict[str, Any],
    module_id: int | None,
    role: str,
    order: int,
    score: float,
    chained: bool = False,
    project_id: int | None = None,
) -> PreflightTask:
    """单个能力的预检结论。

    功能点校验分两类：归属错（跨项目）对所有步骤都阻断；节点未启用该能力
    只阻断主任务——辅助任务缺这一步仍能跑通整条计划，降级成提示即可。
    """
    enforce_module = role == ROLE_PRIMARY
    spec = spec_of(capability)
    prompt_code = spec.prompt_code if spec else ""
    required, optional = _variables_of_prompt(prompt_code)
    provided = [name for name in required if _filled(variables, name)]
    missing = [name for name in required if not _filled(variables, name)]
    missing_optional = [name for name in optional if not _filled(variables, name)]
    # 接力执行：上一步产出会填进这些变量，所以本轮不该报「缺必填」
    from_upstream = (
        [name for name in missing if name in upstream_variables_of(capability)]
        if chained else []
    )
    if from_upstream:
        missing = [name for name in missing if name not in from_upstream]
    filled = len(required) - len(missing)
    completeness = 1.0 if not required else filled / len(required)

    task = PreflightTask(
        capability=capability,
        label=label_of(capability),
        role=role,
        order=order,
        score=score,
        required=required,
        optional=optional,
        provided=provided,
        missing=missing,
        missing_optional=missing_optional,
        from_upstream=from_upstream,
        completeness=completeness,
    )

    if missing:
        task.blockers.append(f"缺少必填变量：{'、'.join(missing)}")
    if from_upstream:
        task.warnings.append(f"将由上一步产出自动填充：{'、'.join(from_upstream)}")
    kind, message = _module_blocker(conn, capability, module_id, project_id)
    if kind == "owner":
        task.blockers.append(message)
    elif kind == "capability":
        if enforce_module:
            task.blockers.append(message)
        else:
            task.warnings.append(f"辅助任务仅提示：{message}（不影响整条计划执行）")
    if completeness < LOW_COMPLETENESS and required:
        task.warnings.append(f"必填完整度仅 {round(completeness * 100)}%，产出结论可能过于笼统")
    if missing_optional:
        task.warnings.append(f"未提供可选信息：{'、'.join(missing_optional)}")
    return task


def preflight(
    conn: sqlite3.Connection,
    *,
    text: str = "",
    capabilities: list[str] | None = None,
    variables: dict[str, Any] | None = None,
    module_id: int | None = None,
    project_id: int | None = None,
    top_k: int = 3,
    chain: bool = False,
) -> dict[str, Any]:
    """给一次执行做事前体检。

    - 传 `capabilities` 时按给定顺序预检；
    - 传 `text` 时先智能路由，用路由结果当候选；
    - 两者都不传则预检全部实验室主能力；
    - `chain=True` 表示后续步骤会接力上一步产出，此时第二步起不报「缺必填」。

    路由零命中时不再回退成「全部能力」：那种计划每一步分数都是 0，
    用户看到的是一份假装有依据的清单，点执行只会撞阻断项。
    """
    values = variables or {}
    source = "manual"
    routes: list[dict[str, Any]] = []
    candidates: list[tuple[str, float]] = []
    zero_hit = False

    if capabilities:
        for code in capabilities:
            if code not in CAPABILITIES:
                raise AppError(ErrorCode.PARAM_ERROR, f"未知 AI 能力：{code}")
            candidates.append((code, 1.0))
        source = "manual"
    elif text.strip():
        routed = lab_service.route_text(conn, text, project_id=project_id, top_k=top_k)
        routes = list(routed.get("capabilityRoutes") or [])
        candidates = [(str(item.get("capability")), float(item.get("score") or 0)) for item in routes]
        source = str(routed.get("source") or "fallback")
        if not candidates:
            zero_hit = True
    else:
        candidates = [(code, 0.0) for code in LAB_CAPABILITIES]

    tasks: list[PreflightTask] = []
    for index, (code, score) in enumerate(candidates):
        role = ROLE_PRIMARY if index == 0 else ROLE_AUXILIARY
        tasks.append(_task_for(
            conn, code, values, module_id, role, index + 1, score,
            chained=chain and index > 0,
            project_id=project_id,
        ))

    # 没有可用模型时，所有任务都阻断——这是全局前提
    model_candidates = lab_service.available_candidates(None)
    model_ready = bool(model_candidates)
    # 只显示「模型可用」看不出用的是哪个档案：首个候选就是这次会优先跑的
    model_label = (
        lab_service.model_label_of(model_candidates[0]) if model_candidates else ""
    )
    if not model_ready:
        for task in tasks:
            task.blockers.append("没有可用的 AI 模型，请先在「设置 → AI 设置」点「新增AI档案」")

    overall = 0.0
    if tasks:
        overall = sum(task.completeness for task in tasks) / len(tasks)

    blockers = [f"{task.label}：{item}" for task in tasks for item in task.blockers]
    warnings = [f"{task.label}：{item}" for task in tasks for item in task.warnings]

    return {
        "source": source,
        "routes": routes,
        "tasks": [task.as_dict() for task in tasks],
        "order": [task.capability for task in tasks],
        "primary": tasks[0].capability if tasks else "",
        "auxiliary": [task.capability for task in tasks[1:]],
        "overallCompleteness": round(overall, 3),
        "modelReady": model_ready,
        "modelLabel": model_label,
        # 零命中时没有可执行步骤，不能因为「没有阻断项」就算 ready
        "ready": bool(tasks) and not blockers,
        "zeroHit": zero_hit,
        "zeroHitHint": ZERO_HIT_HINT if zero_hit else "",
        "blockers": blockers,
        "warnings": warnings,
    }
