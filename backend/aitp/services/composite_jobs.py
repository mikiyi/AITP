"""任务队列：自由编排的顺序执行后台跑批。

顺序执行最多 12 步、每步都真实调用模型，放在 HTTP 请求线程里跑会让页面
一直转圈、刷新即丢，也无法按任务取消。这里把它入队：请求只拿任务号，
进度按步数汇报，取消走 ``task_control`` 信号（每一步边界检查）。

同步接口 ``POST /lab/composite/run`` 保留，供门禁脚本与接口直调使用。
"""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

from ..common.time_utils import utcnow_iso
from . import composite_service, job_queue, task_control

KIND_COMPOSITE = "composite.run"


def run_composite_job(conn: sqlite3.Connection, task: dict[str, Any],
                      payload: dict[str, Any], db_path: Path) -> dict[str, Any]:
    task_id = int(task.get("id") or 0)
    cancel_check = (
        (lambda: task_control.is_cancelled(f"task:{task_id}")) if task_id else None
    )

    def report_progress(done: int, total: int) -> None:
        """每跑完一步刷一次进度：任务中心与页面进度条都看这个数。"""
        if not task_id:
            return
        percent = int(done * 100 / total) if total else 0
        conn.execute(
            "UPDATE sys_task SET progress = ?, updated_at = ? WHERE id = ?",
            (max(0, min(100, percent)), utcnow_iso(), task_id),
        )
        conn.commit()

    result = composite_service.run_composite(
        conn,
        steps=payload.get("steps") or [],
        session_id=payload.get("sessionId"),
        profile_id=payload.get("profileId"),
        module_id=payload.get("moduleId"),
        project_id=payload.get("projectId"),
        title=str(payload.get("title") or ""),
        route=payload.get("route") or [],
        continue_on_error=bool(payload.get("continueOnError")),
        chain=bool(payload.get("chain")),
        retry_of=int(payload["retryOf"]) if payload.get("retryOf") else None,
        cancel_check=cancel_check,
        progress_hook=report_progress,
    )
    return result


job_queue.register(KIND_COMPOSITE, run_composite_job)
