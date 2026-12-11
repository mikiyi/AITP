"""MCP 执行类工具：自动化脚本、场景、调度与需求流水线（需写入+执行双开关）。"""

from __future__ import annotations

import sqlite3
from typing import Any

from .common import (
    McpError,
    _ensure_project_allowed,
    _guard_execution_env,
    _int_arg,
    _job_payload,
    _scoped_project,
)

# --------------------------------------------------------------------------- 第 3 层：执行类（需 allowExecute）

def automation_run(conn: sqlite3.Connection, args: dict[str, Any],
                   scope: list[int] | None = None) -> dict[str, Any]:
    from ...repositories.automation_repo import AutomationScriptRepository
    from .. import job_queue

    script_id = _int_arg(args, "scriptId", required=True)
    assert script_id is not None
    script = AutomationScriptRepository(conn).get(script_id)
    if script is None:
        raise McpError(f"脚本 {script_id} 不存在")
    _ensure_project_allowed(script.get("project_id"), scope)
    if str(script.get("status") or "") == "disabled":
        raise McpError("脚本已停用，先启用再执行")
    _guard_execution_env(conn, script.get("env_id"), "自动化执行")
    task = job_queue.submit(
        conn, kind="automation.run",
        title=f"MCP · {script.get('name') or script_id}",
        payload=_job_payload({"scriptId": script_id}), priority=70,
    )
    return {"taskId": task.get("id"), "kind": "automation.run",
            "status": task.get("status"), "message": "已进入任务队列"}


def scenarios_run(conn: sqlite3.Connection, args: dict[str, Any],
                  scope: list[int] | None = None) -> dict[str, Any]:
    from ...repositories.api_scenario_repo import ApiScenarioRepository
    from .. import job_queue

    scenario_id = _int_arg(args, "scenarioId", required=True)
    assert scenario_id is not None
    scenario = ApiScenarioRepository(conn).get(scenario_id)
    if scenario is None:
        raise McpError(f"场景 {scenario_id} 不存在")
    _ensure_project_allowed(scenario.get("project_id"), scope)
    if str(scenario.get("status") or "") == "disabled":
        raise McpError("场景已停用，先启用再执行")
    _guard_execution_env(conn, scenario.get("env_id"), "场景执行")
    task = job_queue.submit(
        conn, kind="scenario.run",
        title=f"MCP · {scenario.get('name') or scenario_id}",
        payload=_job_payload({"scenarioId": scenario_id}), priority=70,
    )
    return {"taskId": task.get("id"), "kind": "scenario.run",
            "status": task.get("status"), "message": "已进入任务队列"}


def schedules_trigger(conn: sqlite3.Connection, args: dict[str, Any],
                      scope: list[int] | None = None) -> dict[str, Any]:
    from ...repositories.schedule_repo import TestScheduleRepository
    from .. import job_queue

    schedule_id = _int_arg(args, "scheduleId", required=True)
    assert schedule_id is not None
    row = TestScheduleRepository(conn).get(schedule_id)
    if row is None:
        raise McpError(f"调度 {schedule_id} 不存在")
    _ensure_project_allowed(row.get("project_id"), scope)
    if not row.get("enabled"):
        raise McpError("调度已停用，先启用再触发")
    target_id = int(row.get("target_id") or 0)
    if str(row.get("target_type") or "scenario") == "scenario":
        from ...repositories.api_scenario_repo import ApiScenarioRepository

        target = ApiScenarioRepository(conn).get(target_id)
        if target is None:
            raise McpError(f"调度目标场景 {target_id} 不存在")
        _guard_execution_env(conn, target.get("env_id"), "定时场景执行")
        task = job_queue.submit(
            conn, kind="scenario.run", title=f"手动场景 · {row.get('name') or schedule_id}",
            payload=_job_payload({"scenarioId": target_id}), priority=70,
        )
        kind = "scenario.run"
    else:
        from ...repositories.automation_repo import AutomationScriptRepository

        target = AutomationScriptRepository(conn).get(target_id)
        if target is None:
            raise McpError(f"调度目标脚本 {target_id} 不存在")
        _guard_execution_env(conn, target.get("env_id"), "定时脚本执行")
        task = job_queue.submit(
            conn, kind="automation.run", title=f"手动脚本 · {row.get('name') or schedule_id}",
            payload=_job_payload({"scriptId": target_id}), priority=70,
        )
        kind = "automation.run"
    return {"taskId": task.get("id"), "kind": kind,
            "status": task.get("status"), "message": "已进入任务队列"}


def pipeline_start(conn: sqlite3.Connection, args: dict[str, Any],
                   scope: list[int] | None = None) -> dict[str, Any]:
    from .. import job_queue

    project_id = _scoped_project(args, scope, required=True)
    requirement_id = _int_arg(args, "requirementId", required=True)
    assert project_id is not None and requirement_id is not None
    requirement = conn.execute(
        "SELECT project_id FROM biz_requirement WHERE id = ? AND is_deleted = 0",
        (requirement_id,),
    ).fetchone()
    if requirement is None:
        raise McpError(f"需求 {requirement_id} 不存在")
    if int(requirement[0]) != project_id:
        raise McpError("需求不属于该项目")
    gate_mode = str(args.get("gateMode") or "warn")
    if gate_mode not in ("warn", "block"):
        raise McpError("gateMode 只能是 warn / block")
    dedup_mode = str(args.get("dedupMode") or "")
    if dedup_mode and dedup_mode not in ("mark", "remove"):
        raise McpError("dedupMode 只能是 mark / remove")
    payload: dict[str, Any] = {
        "projectId": project_id,
        "requirementId": requirement_id,
        "gateMode": gate_mode,
    }
    count = _int_arg(args, "count", minimum=1, maximum=50)
    if count is not None:
        payload["count"] = count
    if dedup_mode:
        payload["dedupMode"] = dedup_mode
    task = job_queue.submit(
        conn, kind="pipeline.run",
        title=f"MCP 需求流水线 · 需求 {requirement_id}",
        payload=_job_payload(payload), priority=70,
    )
    return {"taskId": task.get("id"), "kind": "pipeline.run",
            "status": task.get("status"),
            "message": "流水线已排队；草稿需人工审核后才落正式用例"}
