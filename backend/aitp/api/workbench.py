"""工作台首页概览 + 编排入口管理。"""

from __future__ import annotations

import sqlite3
from typing import Any

from flask import Blueprint, Response, request

from ..ai.capability_codes import CAPABILITIES, label_of
from ..common.enums import BUG_SEVERITY, BUG_STATUS, CASE_STATUS, REQUIREMENT_STATUS
from ..common.time_utils import utcnow_iso
from ..common.validators import optional_int, require_str
from ..envelope import ok
from ..errors import AppError, ErrorCode
from ..repositories.ai_session_repo import AITaskRepository
from ..repositories.bug_repo import BugRepository
from ..repositories.case_execution_repo import CaseExecutionRepository
from ..repositories.knowledge_draft_repo import KnowledgeDraftRepository
from ..repositories.knowledge_repo import KnowledgeRepository
from ..repositories.project_repo import ProjectRepository
from ..repositories.test_case_repo import TestCaseRepository
from ..repositories.workbench_entry_repo import (
    ENTRY_PUBLISHED,
    WorkbenchEntryRepository,
    entry_summary,
)
from ..services import audit_service, workbench_service
from .helpers import audit, body, commit, db, page_args, path_int

bp = Blueprint("workbench", __name__)


def _count(conn: sqlite3.Connection, sql: str, params: tuple[Any, ...] = ()) -> int:
    return int(conn.execute(sql, params).fetchone()[0])


#: 首页只展示使用频率最高的若干个快捷入口
QUICK_ENTRY_LIMIT = 10


def _all_shortcuts() -> list[dict[str, Any]]:
    items = [
        {"key": "modules", "label": "功能点", "path": "/assets/nodes", "group": "结构"},
        {"key": "cases", "label": "测试用例", "path": "/test-cases", "group": "资产"},
        {"key": "bugs", "label": "缺陷", "path": "/bugs", "group": "资产"},
        {"key": "knowledge", "label": "知识库", "path": "/knowledge", "group": "资产"},
        {"key": "reports", "label": "测试报告", "path": "/reports", "group": "资产"},
        {"key": "requirements", "label": "需求", "path": "/requirements", "group": "资产"},
        {"key": "settings", "label": "操作日志", "path": "/audit-logs", "group": "系统"},
    ]
    for code, spec in CAPABILITIES.items():
        items.append({
            "key": code,
            "label": spec.label,
            "path": f"/lab/{code}",
            "group": "AI 能力",
        })
    return items


def _shortcuts(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    """按点击次数从高到低取前 10；没点过的保持原始顺序排在后面。"""
    items = _all_shortcuts()
    usage = {
        str(row["entry_key"]): int(row["use_count"] or 0)
        for row in conn.execute("SELECT entry_key, use_count FROM sys_quick_entry_usage")
    }
    order = {item["key"]: index for index, item in enumerate(items)}
    ranked = sorted(items, key=lambda item: (-usage.get(str(item["key"]), 0), order[str(item["key"])]))
    return ranked[:QUICK_ENTRY_LIMIT]


@bp.post("/quick-entry/usage")
def record_quick_entry_usage() -> Response:
    """首页快捷入口点击上报：只统计真实存在的入口，脏 key 直接拒绝。"""
    conn = db()
    data = body()
    key = require_str(data.get("key"), "key", 60)
    if key not in {item["key"] for item in _all_shortcuts()}:
        raise AppError(ErrorCode.PARAM_ERROR, "未知的快捷入口")
    now = utcnow_iso()
    conn.execute(
        """
        INSERT INTO sys_quick_entry_usage (entry_key, use_count, last_used_at)
        VALUES (?, 1, ?)
        ON CONFLICT(entry_key) DO UPDATE SET
            use_count = use_count + 1,
            last_used_at = excluded.last_used_at
        """,
        (key, now),
    )
    commit(conn)
    return ok({"key": key})


@bp.get("/overview")
def overview() -> Response:
    conn = db()
    project_id = optional_int(request.args.get("projectId"), "projectId")
    version_id = optional_int(request.args.get("versionId"), "versionId")
    scope_sql = " AND project_id = ?" if project_id else ""
    scope_params: list[Any] = [project_id] if project_id else []
    if version_id:
        scope_sql += " AND version_id = ?"
        scope_params.append(version_id)
    scope_args: tuple[Any, ...] = tuple(scope_params)

    case_total = _count(conn, f"SELECT COUNT(*) FROM biz_test_case WHERE is_deleted = 0{scope_sql}", scope_args)
    case_pass = _count(
        conn,
        f"SELECT COUNT(*) FROM biz_test_case WHERE is_deleted = 0 AND status = 'pass'{scope_sql}",
        scope_args,
    )
    bug_total = _count(conn, f"SELECT COUNT(*) FROM biz_bug WHERE is_deleted = 0{scope_sql}", scope_args)
    bug_open = BugRepository(conn).open_bug_count(project_id, version_id)
    requirement_total = _count(
        conn, f"SELECT COUNT(*) FROM biz_requirement WHERE is_deleted = 0{scope_sql}", scope_args
    )
    report_total = _count(conn, f"SELECT COUNT(*) FROM biz_report WHERE is_deleted = 0{scope_sql}", scope_args)
    # AI 任务、功能点没有版本维度，只按项目收敛；不给 projectId 时才是全库口径
    plain_args: tuple[Any, ...] = (project_id,) if project_id else ()
    plain_sql = " AND project_id = ?" if project_id else ""
    task_total = _count(
        conn, f"SELECT COUNT(*) FROM biz_ai_task WHERE is_deleted = 0{plain_sql}", plain_args
    )
    task_success = _count(
        conn,
        f"SELECT COUNT(*) FROM biz_ai_task WHERE is_deleted = 0 AND status = 'success'{plain_sql}",
        plain_args,
    )
    module_total = _count(
        conn, f"SELECT COUNT(*) FROM biz_module WHERE is_deleted = 0{plain_sql}", plain_args
    )

    knowledge_repo = KnowledgeRepository(conn)
    draft_repo = KnowledgeDraftRepository(conn)

    case_status = {status: 0 for status in CASE_STATUS}
    for row in conn.execute(
        f"SELECT status, COUNT(*) AS c FROM biz_test_case WHERE is_deleted = 0{scope_sql} GROUP BY status",
        scope_args,
    ).fetchall():
        case_status[row["status"]] = int(row["c"])

    bug_counts = BugRepository(conn).status_counts(int(project_id) if project_id else None, version_id)
    bug_status = {status: bug_counts.get(status, 0) for status in BUG_STATUS}

    # 首页候选卡片：需求状态、缺陷级别、能力使用量、最新报告
    requirement_status = {status: 0 for status in REQUIREMENT_STATUS}
    for row in conn.execute(
        f"SELECT status, COUNT(*) AS c FROM biz_requirement WHERE is_deleted = 0{scope_sql} GROUP BY status",
        scope_args,
    ).fetchall():
        requirement_status[row["status"]] = int(row["c"])

    bug_severity = {severity: 0 for severity in BUG_SEVERITY}
    for row in conn.execute(
        f"SELECT severity, COUNT(*) AS c FROM biz_bug WHERE is_deleted = 0{scope_sql} GROUP BY severity",
        scope_args,
    ).fetchall():
        bug_severity[str(row["severity"])] = int(row["c"])

    ai_usage = [
        {
            "capability": str(row["capability"] or row["task_type"]),
            "label": label_of(str(row["capability"] or row["task_type"])),
            "count": int(row["c"]),
        }
        for row in conn.execute(
            f"""
            SELECT capability, task_type, COUNT(*) AS c FROM biz_ai_task
            WHERE is_deleted = 0{plain_sql}
            GROUP BY capability, task_type
            ORDER BY c DESC LIMIT 8
            """,
            plain_args,
        ).fetchall()
    ]

    recent_reports = [
        {
            "id": row["id"],
            "title": row["title"],
            "reportType": row["report_type"],
            "status": row["status"],
            "createdAt": row["created_at"],
        }
        for row in conn.execute(
            f"""
            SELECT id, title, report_type, status, created_at FROM biz_report
            WHERE is_deleted = 0{scope_sql} ORDER BY id DESC LIMIT 5
            """,
            scope_args,
        ).fetchall()
    ]

    task_rows = AITaskRepository(conn).recent(5, project_id)
    # 「能力」列显示会话标题（与会话记录页的「会话」列一致），没有会话时回落到能力编号
    session_ids = {int(r["session_id"]) for r in task_rows if r.get("session_id")}
    session_titles: dict[int, str] = {}
    if session_ids:
        placeholders = ", ".join("?" for _ in session_ids)
        for row in conn.execute(
            f"SELECT id, title FROM biz_ai_session WHERE id IN ({placeholders})",
            tuple(session_ids),
        ).fetchall():
            session_titles[int(row["id"])] = str(row["title"] or "")
    recent_tasks = [
        {
            "id": row["id"],
            "taskType": row["task_type"],
            "capability": row.get("capability"),
            "sessionId": row.get("session_id"),
            "sessionTitle": session_titles.get(
                int(row["session_id"]), ""
            ) if row.get("session_id") else "",
            "status": row["status"],
            "moduleId": row.get("module_id"),
            "createdAt": row["created_at"],
            "finishedAt": row.get("finished_at"),
        }
        for row in task_rows
    ]

    knowledge_total = knowledge_repo.published_count(project_id)

    case_not_executed = int(case_status.get("not_executed", 0))
    case_executed = max(0, case_total - case_not_executed)
    return ok({
        "metrics": {
            "caseTotal": case_total,
            "caseExecuted": case_executed,
            "caseNotExecuted": case_not_executed,
            # 未执行不计入分母；没有执行记录时给 null，前端显示「—」而不是 0%
            "casePassRate": round(case_pass / case_executed, 4) if case_executed else None,
            "bugTotal": bug_total,
            "bugOpen": bug_open,
            "requirementTotal": requirement_total,
            "knowledgeTotal": knowledge_total,
            "reportTotal": report_total,
            "moduleTotal": module_total,
            "aiTaskTotal": task_total,
            "aiTaskSuccessRate": round(task_success / task_total, 4) if task_total else 0.0,
        },
        "assets": {
            # 项目视图里「项目数」不是本项目的资产，选了就不再摆，避免被读成项目内数量
            **({} if project_id else {"project": ProjectRepository(conn).count()}),
            "requirement": requirement_total,
            "case": case_total,
            "bug": bug_total,
            "knowledge": knowledge_total,
            "report": report_total,
            "task": task_total,
        },
        "pendingKnowledge": draft_repo.pending_count(project_id),
        "recentTasks": recent_tasks,
        "shortcuts": _shortcuts(conn),
        "caseStatus": case_status,
        "bugStatus": bug_status,
        "requirementStatus": requirement_status,
        "bugSeverity": bug_severity,
        "aiUsage": ai_usage,
        "recentReports": recent_reports,
    })


@bp.get("/coverage")
def coverage() -> Response:
    conn = db()
    project_id = request.args.get("projectId")
    if not project_id:
        return ok({"list": []})
    return ok(TestCaseRepository(conn).coverage_matrix(
        int(project_id), optional_int(request.args.get("versionId"), "versionId")
    ))


@bp.get("/executions")
def execution_summary() -> Response:
    conn = db()
    pid = optional_int(request.args.get("projectId"), "projectId")
    return ok(CaseExecutionRepository(conn).result_counts(
        pid, optional_int(request.args.get("versionId"), "versionId")
    ))


# ---------------- 编排入口 ----------------

@bp.get("/entries")
def list_entries() -> Response:
    conn = db()
    repo = WorkbenchEntryRepository(conn)
    filters: dict[str, Any] = {}
    status = request.args.get("status")
    if status:
        filters["status"] = status
    keyword = str(request.args.get("keyword") or "").strip()
    page_num, page_size = page_args()
    rows = repo.list_detail(filters, keyword or None, page_num=page_num, page_size=page_size)
    return ok({
        "list": [entry_summary(row) for row in rows.list],
        "total": rows.total,
        "pageNum": page_num,
        "pageSize": page_size,
    })


@bp.get("/entries/<pk>")
def get_entry(pk: str) -> Response:
    conn = db()
    detail = WorkbenchEntryRepository(conn).get_detail(path_int(pk))
    if not detail:
        raise AppError(ErrorCode.RESOURCE_NOT_FOUND, "入口不存在")
    payload = entry_summary(detail)
    payload["versions"] = [
        {
            "id": row.get("id"),
            "version": row.get("version"),
            "status": row.get("status"),
            "createdAt": row.get("created_at"),
        }
        for row in WorkbenchEntryRepository(conn).versions_of(path_int(pk))
    ]
    return ok(payload)


@bp.post("/entries")
def create_entry() -> Response:
    conn = db()
    data = body()
    new_id = workbench_service.create_entry(
        conn,
        code=require_str(data.get("code"), "code", 60),
        name=require_str(data.get("name"), "name", 100),
        capability=require_str(data.get("capability"), "capability", 60),
        description=str(data.get("description") or ""),
        triggers=data.get("triggers") or [],
        required=data.get("required") or [],
        knowledge=data.get("knowledge") or [],
        workflow=data.get("workflow") or [],
        status=str(data.get("status") or "draft"),
    )
    commit(conn)
    audit(conn, audit_service.AUDIT_ACTION_CREATE, audit_service.RESOURCE_WORKBENCH_ENTRY,
          new_id, str(data.get("name") or ""), {"code": str(data.get("code") or "")})
    detail = WorkbenchEntryRepository(conn).get_detail(new_id)
    return ok(entry_summary(detail or {}))


@bp.put("/entries/<pk>")
def update_entry(pk: str) -> Response:
    conn = db()
    target = path_int(pk)
    data = body()
    detail = workbench_service.update_entry(conn, target, data)
    commit(conn)
    audit(conn, audit_service.AUDIT_ACTION_UPDATE, audit_service.RESOURCE_WORKBENCH_ENTRY,
          target, str(detail.get("name") or ""), {"fields": sorted(data.keys())})
    return ok(entry_summary(detail))


@bp.post("/entries/<pk>/publish")
def publish_entry(pk: str) -> Response:
    conn = db()
    target = path_int(pk)
    detail = workbench_service.publish_entry(conn, target)
    commit(conn)
    audit(conn, audit_service.AUDIT_ACTION_UPDATE, audit_service.RESOURCE_WORKBENCH_ENTRY,
          target, str(detail.get("name") or ""), {"version": detail.get("version")})
    return ok(entry_summary(detail))


@bp.post("/entries/<pk>/archive")
def archive_entry(pk: str) -> Response:
    """归档编排：草稿与已发布都可归档，归档后锁定编辑，可在状态筛选「已归档」中找回。"""
    conn = db()
    target = path_int(pk)
    detail = workbench_service.archive_entry(conn, target)
    commit(conn)
    audit(conn, audit_service.AUDIT_ACTION_TRANSITION, audit_service.RESOURCE_WORKBENCH_ENTRY,
          target, str(detail.get("name") or ""), {"status": "archived"})
    return ok(entry_summary(detail))


@bp.delete("/entries/<pk>")
def delete_entry(pk: str) -> Response:
    """删除编排入口：已发布为终态不可删，草稿/归档可删，删除后不能直接跑。"""
    conn = db()
    target = path_int(pk)
    repo = WorkbenchEntryRepository(conn)
    row = repo.get(target)
    if not row:
        raise AppError(ErrorCode.RESOURCE_NOT_FOUND, "入口不存在")
    if row.get("status") == ENTRY_PUBLISHED:
        raise AppError(ErrorCode.ILLEGAL_OPERATION, "已发布的编排为终态，不能删除")
    repo.delete(target)
    commit(conn)
    audit(conn, audit_service.AUDIT_ACTION_DELETE, audit_service.RESOURCE_WORKBENCH_ENTRY,
          target, str(row.get("name") or ""))
    return ok({"id": target, "deleted": True})


@bp.post("/entries/<pk>/run")
def run_entry(pk: str) -> Response:
    """按入口定义的工作流顺序执行。"""
    conn = db()
    data = body()
    variables = data.get("variables") or {}
    if not isinstance(variables, dict):
        raise AppError(ErrorCode.PARAM_ERROR, "参数 variables 必须是对象")
    session_id = data.get("sessionId")
    profile_id = data.get("profileId")
    module_id = data.get("moduleId")
    result = workbench_service.run_entry(
        conn,
        path_int(pk),
        variables=variables,
        session_id=int(session_id) if session_id else None,
        profile_id=int(profile_id) if profile_id else None,
        module_id=int(module_id) if module_id else None,
        continue_on_error=bool(data.get("continueOnError")),
    )
    commit(conn)
    audit(conn, audit_service.AUDIT_ACTION_GENERATE, audit_service.RESOURCE_AI_TASK,
          int(result.get("parentTaskId") or 0), str(result.get("entryCode") or ""),
          {"entryId": path_int(pk), "status": result.get("status")})
    return ok(result)
