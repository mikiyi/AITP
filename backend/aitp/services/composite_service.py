"""多入口顺序执行。

一次输入可能要跑多个能力：先评审需求，再拆测试点，再生成用例。
这里把这些能力排成一条流水线：

- 父任务（composite）代表整条流水线，子任务代表每个入口；
- 每一步都真实调用模型，`biz_ai_step` 记录这一步的输入摘要、输出摘要、模型、耗时、状态；
- 任一步失败时默认停下，标清失败原因；也可以选择继续跑完剩下的步骤。

步骤轨迹来自真实执行结果，不做执行前预填。
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from typing import Any

from ..ai.capability_codes import (
    CAP_COMPOSITE,
    label_of,
    spec_of,
    upstream_variables_of,
)
from ..ai.masking import info_from_counts
from ..common.time_utils import utcnow_iso
from ..errors import AppError, ErrorCode
from ..prompts.registry import get_registry
from ..repositories.ai_record_repo import AIRecordRepository
from ..repositories.ai_session_repo import AITaskRepository
from ..repositories.ai_step_repo import AIStepRepository, step_summary
from ..repositories.base import dumps
from ..repositories.module_repo import ModuleRepository
from . import ai_record_service, lab_service

#: 父任务类型
COMPOSITE_TASK = "composite"
#: 父任务记录的能力标记
COMPOSITE_CAPABILITY = CAP_COMPOSITE

#: 单次流水线最多多少步
MAX_STEPS = 12


def _summarize(text: str, limit: int = 200) -> str:
    for line in (text or "").splitlines():
        clean = line.strip().lstrip("#").strip()
        if clean:
            return clean[:limit]
    return (text or "")[:limit]


def _merge_masks(masks: list[dict[str, Any]]) -> dict[str, Any]:
    """整条流水线的脱敏汇总：各步骤类型计数相加。"""
    counts: dict[str, int] = {}
    enabled = True
    applied = False
    for mask in masks:
        enabled = enabled and bool(mask.get("enabled", True))
        applied = applied or bool(mask.get("applied"))
        for item in mask.get("types") or []:
            code = str(item.get("code") or "")
            if code:
                counts[code] = counts.get(code, 0) + int(item.get("count") or 0)
    return info_from_counts(counts, enabled=enabled, applied=applied).as_dict()


def _input_summary(variables: dict[str, Any]) -> str:
    """把变量压成一行摘要，够看出这一步喂了什么。"""
    parts: list[str] = []
    for key, value in variables.items():
        if value in (None, ""):
            continue
        text = str(value).replace("\n", " ").strip()
        if not text:
            continue
        parts.append(f"{key}={text[:60]}")
    return "；".join(parts)[:400]


def _missing_variables(prompt_code: str, variables: dict[str, Any]) -> list[str]:
    """这一步还缺哪些必填变量。

    判定口径与提示词渲染（registry.render）保持一致：空串算没填，
    可选变量不参与拦截。
    """
    if not prompt_code:
        return []
    try:
        template = get_registry().get(prompt_code)
    except AppError:
        return []
    optional = set(template.optional)
    missing: list[str] = []
    for name in template.variables:
        if name in optional:
            continue
        if not str(variables.get(name, "") or "").strip():
            missing.append(name)
    return missing


def _validate_steps(steps: list[dict[str, Any]], *, chain: bool = False) -> None:
    """执行前体检：能力存在、必填变量齐全。

    两条入口（直接跑流水线、按编排入口跑）都走这道校验，
    保证「缺料」在开跑前就被指出来，而不是跑到一半才失败。

    `chain=True` 表示第二步起会接力上一步产出：白名单里的变量由运行时填充，
    这里不能再报缺失，否则用户开了接力开关反而被拦在门外。
    """
    for index, step in enumerate(steps, start=1):
        capability = str(step.get("capability") or "")
        spec = spec_of(capability)
        if spec is None:
            raise AppError(ErrorCode.PARAM_ERROR, f"steps[{index}] 的能力不存在：{capability}")
        variables = step.get("variables") or {}
        missing = _missing_variables(spec.prompt_code, variables)
        if chain and index > 1:
            relayed = set(upstream_variables_of(capability))
            missing = [name for name in missing if name not in relayed]
        if missing:
            raise AppError(
                ErrorCode.PARAM_ERROR,
                f"steps[{index}]「{label_of(capability)}」缺少必填变量：{'、'.join(missing)}",
                {"missing": missing, "index": index, "capability": capability},
            )


def normalize_steps(raw: Any, *, chain: bool = False) -> list[dict[str, Any]]:
    """校验并规整前端传来的步骤表。

    校验放在执行前：能力不存在、必填变量没给，都在开跑之前就拦下来，
    不让用户等到流水线跑了一半才发现第一步就缺料。
    """
    if not isinstance(raw, list) or not raw:
        raise AppError(ErrorCode.PARAM_ERROR, "参数 steps 必须是非空数组")
    if len(raw) > MAX_STEPS:
        raise AppError(ErrorCode.PARAM_ERROR, f"steps 一次最多 {MAX_STEPS} 步")
    steps: list[dict[str, Any]] = []
    for index, item in enumerate(raw, start=1):
        if not isinstance(item, dict):
            raise AppError(ErrorCode.PARAM_ERROR, f"steps[{index}] 必须是对象")
        capability = str(item.get("capability") or "")
        if not capability:
            raise AppError(ErrorCode.PARAM_ERROR, f"steps[{index}] 缺少 capability")
        variables = item.get("variables")
        if variables is None:
            variables = {k: v for k, v in item.items()
                         if k not in ("capability", "name", "moduleId", "title")}
        if not isinstance(variables, dict):
            raise AppError(ErrorCode.PARAM_ERROR, f"steps[{index}].variables 必须是对象")
        steps.append({
            "order": index,
            "capability": capability,
            "name": str(item.get("name") or label_of(capability)),
            "moduleId": item.get("moduleId"),
            "variables": {str(k): v for k, v in variables.items()},
        })
    _validate_steps(steps, chain=chain)
    return steps


def _reuse_outputs(
    conn: sqlite3.Connection,
    retry_of: int,
    steps: list[dict[str, Any]],
    project_id: int | None,
) -> dict[int, dict[str, Any]]:
    """取出上一次执行里已成功步骤的全文产出，供「只重跑失败步」复用。

    前端拿到的轨迹只有 200 字摘要，真接力需要完整产出，所以只能由后端从
    子任务的 `result_json.output` 取。步骤被改过就不再复用：顺序/能力对不上
    时明显是另一条流水线，硬套旧产出只会把错的内容喂给后面的步骤。
    """
    previous = AITaskRepository(conn).get_detail(int(retry_of))
    if not previous:
        raise AppError(ErrorCode.PARAM_ERROR, "上一次执行不存在，无法只重跑失败步骤")
    if str(previous.get("task_type") or "") != COMPOSITE_TASK:
        raise AppError(ErrorCode.PARAM_ERROR, "只能复用顺序执行任务的产出")
    previous_project = previous.get("project_id")
    if (project_id is not None and previous_project is not None
            and int(previous_project) != int(project_id)):
        raise AppError(ErrorCode.ILLEGAL_OPERATION, "上一次执行属于其它项目，无法复用其产出")
    previous_steps = (previous.get("result") or {}).get("steps") or []
    if len(previous_steps) != len(steps):
        raise AppError(
            ErrorCode.PARAM_ERROR,
            "步骤数量与上次执行不一致，无法只重跑失败步骤，请整体重新执行",
        )
    by_order: dict[int, dict[str, Any]] = {}
    for item in previous_steps:
        if isinstance(item, dict):
            by_order[int(item.get("order") or 0)] = item
    for index, step in enumerate(steps, start=1):
        row = by_order.get(index)
        if row is None or str(row.get("capability")) != str(step["capability"]):
            raise AppError(
                ErrorCode.PARAM_ERROR,
                f"第 {index} 步与上次执行不一致，无法只重跑失败步骤，请整体重新执行",
            )
    task_repo = AITaskRepository(conn)
    reused: dict[int, dict[str, Any]] = {}
    for index, row in by_order.items():
        if str(row.get("status")) != "success":
            continue
        child_id = int(row.get("taskId") or 0)
        if not child_id:
            continue
        child = task_repo.get_detail(child_id) or {}
        output = str((child.get("result") or {}).get("output") or "")
        if not output:
            continue
        reused[index] = {
            "output": output,
            "recordId": int(row.get("recordId") or 0) or None,
            "taskId": child_id,
            "model": str(row.get("model") or ""),
            "modelLabel": str(row.get("modelLabel") or row.get("model") or ""),
            "latencyMs": row.get("latencyMs"),
            "reviewRequired": bool(row.get("reviewRequired")),
        }
    return reused


def run_composite(
    conn: sqlite3.Connection,
    *,
    steps: list[dict[str, Any]],
    session_id: int | None = None,
    profile_id: int | None = None,
    module_id: int | None = None,
    project_id: int | None = None,
    title: str = "",
    route: list[dict[str, Any]] | None = None,
    continue_on_error: bool = False,
    variable_resolver: Callable[[dict[str, Any], dict[int, str]], dict[str, Any]] | None = None,
    step_success_hook: Callable[[dict[str, Any], Any], None] | None = None,
    cancel_check: Callable[[], bool] | None = None,
    chain: bool = False,
    progress_hook: Callable[[int, int], None] | None = None,
    retry_of: int | None = None,
) -> dict[str, Any]:
    """按顺序跑一条能力流水线，返回父任务与每一步的结果。

    `variable_resolver` / `step_success_hook` 是 V2.9.0 需求流水线的扩展点：
    前者在每步执行前把 `{{steps.N.output}}`、`artifact:*` 解析成真实输入；
    后者在模型成功返回后立即落步骤产物。普通顺序执行不传这两个回调，行为不变。

    `chain=True` 是自由编排的「接力执行」开关：第二步起，把上一步产出填进
    `UPSTREAM_VARIABLES` 白名单里且用户没手填的变量；手填值永远优先。

    `progress_hook(done, total)` 用于长任务队列汇报进度，每跑完一步回调一次。

    `retry_of` 是「只重跑失败步」：复用上一次执行里成功步骤的全文产出（不重新
    调用模型、不重复计费），只执行失败与跳过的步骤；复用产出同样参与接力，
    否则后续步骤会拿不到上一步输入。
    """
    _validate_steps(steps, chain=chain)
    # 复用映射必须在建父任务之前算：步骤对不上要直接报错，不能留下空的任务壳
    reused = _reuse_outputs(conn, retry_of, steps, project_id) if retry_of else {}
    task_repo = AITaskRepository(conn)
    step_repo = AIStepRepository(conn)
    # 节点可能已被删除（历史编排/工作台入口存的是旧 id）：收敛成「无绑定」继续跑，
    # 否则每一步都会在能力绑定解析处报「功能点不存在」。
    module_repo = ModuleRepository(conn)
    inherited_module_id = module_repo.active_id(module_id, project_id)

    parent_task_id = task_repo.start(
        COMPOSITE_TASK,
        session_id=session_id,
        profile_id=profile_id,
        module_id=inherited_module_id,
        # 顺序执行的产物必须带项目归属，否则按项目过滤的待审池和统计都查不到
        project_id=project_id,
        capability=COMPOSITE_CAPABILITY,
        request_json=dumps({"steps": steps, "title": title, "retryOf": retry_of}),
    )
    conn.commit()

    trajectories: list[dict[str, Any]] = []
    records: list[int] = []
    outputs: list[str] = []
    mask_snapshots: list[dict[str, Any]] = []
    failed = False
    error_message = ""

    step_outputs: dict[int, str] = {}
    for index, step in enumerate(steps, start=1):
        capability = str(step["capability"])
        variables = dict(step.get("variables") or {})
        if variable_resolver is not None:
            variables = variable_resolver(step, step_outputs)
        if chain and index > 1:
            # 接力执行：只填白名单字段，且只在用户没手填时填——手填永远优先。
            upstream_output = step_outputs.get(index - 1, "")
            if upstream_output:
                for name in upstream_variables_of(capability):
                    if not str(variables.get(name, "") or "").strip():
                        variables[name] = upstream_output
        step_module_id = module_repo.active_id(
            step.get("moduleId") or inherited_module_id, project_id
        )
        step_name = str(step.get("name") or label_of(capability))

        # 只重跑失败步：已成功的步骤沿用上次产出，不新建子任务、不调模型、不重复计费
        if index in reused:
            item = reused[index]
            reused_output = str(item["output"])
            step_outputs[index] = reused_output
            outputs.append(f"【{step_name}】\n{reused_output}")
            trajectories.append({
                "order": index,
                "capability": capability,
                "label": label_of(capability),
                "stepName": step_name,
                "status": "success",
                "reused": True,
                "taskId": item["taskId"],
                "recordId": item["recordId"],
                "model": item["model"],
                "modelLabel": item["modelLabel"],
                "latencyMs": item["latencyMs"],
                "summary": _summarize(reused_output),
                "reviewRequired": item["reviewRequired"],
            })
            if progress_hook is not None:
                progress_hook(index, len(steps))
            continue

        # 每一步边界重读父任务状态：用户在别的请求里点了取消，
        # 这里就得停下来，否则剩下的步骤会继续跑、继续计费。
        if (str((task_repo.get(parent_task_id) or {}).get("status")) == "cancelled"
                or (cancel_check is not None and cancel_check())):
            error_message = "用户取消"
            break

        child_task_id = task_repo.start(
            capability,
            session_id=session_id,
            profile_id=profile_id,
            module_id=step_module_id,
            project_id=project_id,
            parent_id=parent_task_id,
            capability=capability,
            request_json=dumps(variables),
        )
        step_id = step_repo.insert({
            "task_id": child_task_id,
            "parent_task_id": parent_task_id,
            "capability": capability,
            "step_order": index,
            "step_name": step_name,
            "status": "pending",
            "input_summary": _input_summary(variables),
        })
        conn.commit()

        try:
            result = lab_service.run_capability(
                conn, capability, variables,
                module_id=step_module_id, profile_id=profile_id,
                project_id=project_id,
            )
            if step_success_hook is not None:
                step_success_hook(step, result)
        except Exception as exc:  # noqa: BLE001 - 单步失败不让整条流水线崩掉
            code = getattr(exc, "code", ErrorCode.INTERNAL_ERROR)
            message = str(exc)
            step_repo.mark_failed(step_id, error_code=int(code), error_message=message)
            task_repo.finish(child_task_id, "failed", None, int(code), message)
            conn.commit()
            trajectories.append({
                "order": index,
                "capability": capability,
                "label": label_of(capability),
                "stepName": step_name,
                "status": "failed",
                "taskId": child_task_id,
                "errorCode": int(code),
                "errorMessage": message,
            })
            failed = True
            error_message = message
            if progress_hook is not None:
                progress_hook(index, len(steps))
            if not continue_on_error:
                break
            continue

        step_repo.mark_success(
            step_id,
            output_summary=_summarize(result.output),
            model=result.model,
            latency_ms=result.latency_ms,
        )
        # 模型跑完 ≠ 审核通过：需人工复核的子任务终态写 awaiting_review（迁移 096 口径）
        task_repo.finish(child_task_id, "awaiting_review" if result.review_required else "success", {
            "output": result.output,
            "model": result.model,
            "usage": result.usage,
            "latencyMs": result.latency_ms,
        })
        record_id = ai_record_service.create_record(conn, ai_record_service.build_record(
            conn,
            capability=capability,
            output=result.output,
            variables=variables,
            refs=result.refs,
            review_required=result.review_required,
            model=result.model,
            task_id=child_task_id,
            session_id=session_id,
            optional_names=lab_service.optional_variables_of(result.prompt_code),
            route=route or [],
            usage=result.usage,
            prompt_code=result.prompt_code,
            latency_ms=result.latency_ms,
            mask=result.mask,
            steps=[{
                "order": index,
                "capability": capability,
                "label": label_of(capability),
                "stepName": step_name,
                "status": "success",
                "model": result.model,
                "latencyMs": result.latency_ms,
                "summary": _summarize(result.output),
            }],
        ))
        records.append(record_id)
        step_outputs[index] = result.output
        mask_snapshots.append(result.mask)
        outputs.append(f"【{step_name}】\n{result.output}")
        trajectories.append({
            "order": index,
            "capability": capability,
            "label": label_of(capability),
            "stepName": step_name,
            "status": "success",
            "taskId": child_task_id,
            "recordId": record_id,
            "model": result.model,
            "modelLabel": result.model_label or result.model,
            "latencyMs": result.latency_ms,
            "summary": _summarize(result.output),
            "reviewRequired": result.review_required,
        })
        conn.commit()
        if progress_hook is not None:
            progress_hook(index, len(steps))

    # 取消可能发生在最后一步执行期间：收尾前再读一次父任务状态，
    # 否则会把用户明确叫停的流水线写成 success。
    if not failed and (
        str((task_repo.get(parent_task_id) or {}).get("status")) == "cancelled"
        or (cancel_check is not None and cancel_check())
    ):
        error_message = "用户取消"

    skipped = len(steps) - len(trajectories)
    cancelled = error_message == "用户取消" and not failed
    if skipped > 0:
        reason = "任务已取消，未执行" if cancelled else "前序步骤失败，已跳过"
        for order in range(len(trajectories) + 1, len(steps) + 1):
            pending = steps[order - 1]
            trajectories.append({
                "order": order,
                "capability": str(pending["capability"]),
                "label": label_of(str(pending["capability"])),
                "stepName": str(pending.get("name") or label_of(str(pending["capability"]))),
                "status": "skipped",
                "errorMessage": reason,
            })

    output_text = "\n\n".join(outputs)
    if cancelled:
        # 取消不是失败：写 success 会把用户明确叫停的流水线记成跑通了
        parent_status = "cancelled"
    else:
        parent_status = "failed" if failed else "success"
    task_repo.finish(
        parent_task_id,
        parent_status,
        {
            "steps": trajectories,
            "records": records,
            "output": output_text,
        },
        ErrorCode.INTERNAL_ERROR if failed else None,
        error_message or None,
    )

    parent_record_id = 0
    if output_text:
        parent_record_id = ai_record_service.create_record(
            conn, ai_record_service.build_record(
                conn,
                capability=COMPOSITE_CAPABILITY,
                output=output_text,
                variables={"steps": [str(item["capability"]) for item in steps]},
                review_required=any(bool(item.get("reviewRequired")) for item in trajectories),
                model="",
                task_id=parent_task_id,
                session_id=session_id,
                route=route or [],
                steps=trajectories,
                mask=_merge_masks(mask_snapshots),
            ),
        )
    conn.commit()

    return {
        "parentTaskId": parent_task_id,
        "sessionId": session_id,
        "status": parent_status,
        "steps": trajectories,
        "records": records,
        "parentRecordId": parent_record_id,
        "output": output_text,
        "errorMessage": error_message,
    }


def task_trajectory(conn: sqlite3.Connection, task_id: int) -> dict[str, Any]:
    """取一个任务的完整轨迹：子任务 + 步骤 + 关联执行记录。"""
    task_repo = AITaskRepository(conn)
    task = task_repo.get_detail(task_id)
    if task is None:
        raise AppError(ErrorCode.RESOURCE_NOT_FOUND, "任务不存在")
    step_repo = AIStepRepository(conn)
    # 父任务的步骤挂在 parent_task_id 上，叶子任务的步骤挂在 task_id 上
    steps = step_repo.list_by_parent(task_id)
    if not steps:
        steps = step_repo.list_by_task(task_id)
    children = conn.execute(
        "SELECT * FROM biz_ai_task WHERE parent_id = ? AND is_deleted = 0 ORDER BY id ASC",
        (task_id,),
    ).fetchall()
    child_ids = [int(row["id"]) for row in children]
    records = AIRecordRepository(conn).list({"task_id": task_id}, None, 1, 100)
    record_items = [AIRecordRepository(conn).decorate(row) for row in records.list]
    for child_id in child_ids:
        rows = conn.execute(
            "SELECT * FROM biz_ai_record WHERE task_id = ? AND is_deleted = 0"
            " ORDER BY id ASC",
            (child_id,),
        ).fetchall()
        record_items.extend(
            AIRecordRepository(conn).decorate(dict(row)) for row in rows
        )
    return {
        "task": task,
        "steps": [step_summary(row) for row in steps],
        "children": [dict(row) for row in children],
        "records": record_items,
        "finishedAt": utcnow_iso(),
    }
