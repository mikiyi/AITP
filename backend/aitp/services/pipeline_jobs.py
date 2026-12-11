"""任务队列：需求→用例流水线后台执行。

流水线会真实调用模型，不能放在 HTTP 请求线程里跑；MCP 的 ``pipeline.start``
只投递任务并立即返回 taskId，结果仍进流水线产物表等待人工审核。
"""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

from . import job_queue, pipeline_service, task_control

KIND_PIPELINE = "pipeline.run"


def run_pipeline_job(conn: sqlite3.Connection, task: dict[str, Any],
                     payload: dict[str, Any], db_path: Path) -> dict[str, Any]:
    parent_run_id = int(payload.get("runId") or 0)
    project_id = int(payload.get("projectId") or 0)
    requirement_id = int(payload.get("requirementId") or 0)
    if not parent_run_id and (not project_id or not requirement_id):
        raise ValueError("pipeline.run 缺少 projectId / requirementId")
    extra: dict[str, Any] = {}
    if payload.get("count"):
        extra["count"] = int(payload["count"])
    if payload.get("dedupMode"):
        extra["dedupMode"] = str(payload["dedupMode"])
    if payload.get("profileId"):
        extra["profile_id"] = int(payload["profileId"])
    if payload.get("sessionId"):
        extra["session_id"] = int(payload["sessionId"])
    if isinstance(payload.get("caseTypes"), list) and payload["caseTypes"]:
        extra["case_types"] = [str(item) for item in payload["caseTypes"] if item]
    if "versionId" in payload:
        extra["version_id"] = payload["versionId"]
    # 任务中心取消是给排队任务用的信号；流水线要逐步检查，否则取消只改库、
    # 模型还在继续跑并计费。
    task_id = int(task.get("id") or 0)
    cancel_check = (
        (lambda: task_control.is_cancelled(f"task:{task_id}")) if task_id else None
    )
    if parent_run_id:
        # 带修订重跑：基于原运行的输入与人工判定再跑一轮，形成轮次谱系
        run = pipeline_service.rerun_run(
            conn,
            parent_run_id,
            gate_mode=str(payload.get("gateMode") or ""),
            profile_id=extra.get("profile_id"),
            reuse_revisions=bool(payload.get("reuseRevisions", True)),
            dedup_mode=extra.get("dedupMode"),
            cancel_check=cancel_check,
        )
    else:
        run = pipeline_service.start_requirement_pipeline(
            conn,
            project_id=project_id,
            requirement_id=requirement_id,
            gate_mode=str(payload.get("gateMode") or "warn"),
            cancel_check=cancel_check,
            **extra,
        )
    return {"runId": int(run.get("id") or 0), "status": str(run.get("status") or "")}


job_queue.register(KIND_PIPELINE, run_pipeline_job)
