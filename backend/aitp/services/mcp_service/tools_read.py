"""MCP 只读工具：项目、用例、需求、轮次、缺陷、洞察与分页检索。"""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from .common import (
    MAX_TEXT,
    McpError,
    _count,
    _ensure_project_allowed,
    _int_arg,
    _limit,
    _offset,
    _project_clause,
    _rows,
    _scope_ids,
    _scoped_project,
    _text,
)

# --------------------------------------------------------------------------- 只读工具

def list_projects(conn: sqlite3.Connection, args: dict[str, Any],
                  scope: list[int] | None = None) -> dict[str, Any]:
    allowed = _scope_ids(scope)
    where = " WHERE is_deleted = 0"
    params: list[Any] = []
    if allowed:
        where += f" AND id IN ({','.join('?' for _ in allowed)})"
        params.extend(allowed)
    total = _count(conn, f"SELECT COUNT(*) FROM biz_project{where}", params)
    limit, offset = _limit(args, 50), _offset(args)
    rows = _rows(conn, f"""
        SELECT id, code, name, owner, status, updated_at AS updatedAt
        FROM biz_project{where} ORDER BY id DESC LIMIT ? OFFSET ?
    """, (*params, limit, offset))
    return {"total": total, "items": rows, "hasMore": offset + len(rows) < total}


def search_cases(conn: sqlite3.Connection, args: dict[str, Any],
                 scope: list[int] | None = None) -> dict[str, Any]:
    where, params, _ = _project_clause(args, "", scope)
    keyword = str(args.get("keyword") or "").strip()
    if keyword:
        where += " AND (title LIKE ? OR case_no LIKE ?)"
        params += [f"%{keyword}%", f"%{keyword}%"]
    total = _count(conn, f"SELECT COUNT(*) FROM biz_test_case WHERE is_deleted = 0{where}", params)
    limit, offset = _limit(args), _offset(args)
    rows = _rows(conn, f"""
        SELECT id, project_id AS projectId, case_no AS caseNo, title, case_type AS caseType,
               priority, status, module_id AS moduleId, requirement_id AS requirementId,
               updated_at AS updatedAt
        FROM biz_test_case WHERE is_deleted = 0{where}
        ORDER BY id DESC LIMIT ? OFFSET ?
    """, (*params, limit, offset))
    return {"total": total, "items": rows, "hasMore": offset + len(rows) < total}


def get_case(conn: sqlite3.Connection, args: dict[str, Any],
             scope: list[int] | None = None) -> dict[str, Any]:
    try:
        case_id = int(str(args.get("id")))
    except (TypeError, ValueError) as exc:
        raise McpError("id 必须是整数") from exc
    row = conn.execute("""
        SELECT id, project_id AS projectId, case_no AS caseNo, title, case_type AS caseType,
               priority, status, preconditions, steps_json AS stepsJson,
               expected_result AS expectedResult, actual_result AS actualResult,
               module_id AS moduleId, requirement_id AS requirementId, updated_at AS updatedAt
        FROM biz_test_case WHERE id = ? AND is_deleted = 0
    """, (case_id,)).fetchone()
    if row is None:
        raise McpError(f"用例 {case_id} 不存在")
    item = dict(row)
    _ensure_project_allowed(item.get("projectId"), scope)
    try:
        item["steps"] = json.loads(str(item.pop("stepsJson") or "[]"))
    except (TypeError, ValueError):
        item["steps"] = []
    for key in ("preconditions", "expectedResult", "actualResult"):
        item[key] = _text(item.get(key), MAX_TEXT)
    return item


def search_requirements(conn: sqlite3.Connection, args: dict[str, Any],
                        scope: list[int] | None = None) -> dict[str, Any]:
    where, params, _ = _project_clause(args, "", scope)
    keyword = str(args.get("keyword") or "").strip()
    if keyword:
        where += " AND (title LIKE ? OR req_no LIKE ?)"
        params += [f"%{keyword}%", f"%{keyword}%"]
    total = _count(conn, f"SELECT COUNT(*) FROM biz_requirement WHERE is_deleted = 0{where}", params)
    limit, offset = _limit(args), _offset(args)
    rows = _rows(conn, f"""
        SELECT id, project_id AS projectId, req_no AS reqNo, title, status, priority,
               version, updated_at AS updatedAt
        FROM biz_requirement WHERE is_deleted = 0{where}
        ORDER BY id DESC LIMIT ? OFFSET ?
    """, (*params, limit, offset))
    return {"total": total, "items": rows, "hasMore": offset + len(rows) < total}


def recent_runs(conn: sqlite3.Connection, args: dict[str, Any],
                scope: list[int] | None = None) -> dict[str, Any]:
    where, params, _ = _project_clause(args, "", scope)
    total = _count(conn, f"SELECT COUNT(*) FROM biz_test_run WHERE is_deleted = 0{where}", params)
    limit, offset = _limit(args, 10), _offset(args)
    rows = _rows(conn, f"""
        SELECT id, project_id AS projectId, name, status, total, passed, failed, blocked,
               not_executed AS notExecuted, started_at AS startedAt, finished_at AS finishedAt
        FROM biz_test_run WHERE is_deleted = 0{where}
        ORDER BY id DESC LIMIT ? OFFSET ?
    """, (*params, limit, offset))
    return {"total": total, "items": rows, "hasMore": offset + len(rows) < total}


def run_summary(conn: sqlite3.Connection, args: dict[str, Any],
                scope: list[int] | None = None) -> dict[str, Any]:
    try:
        run_id = int(str(args.get("runId")))
    except (TypeError, ValueError) as exc:
        raise McpError("runId 必须是整数") from exc
    run = conn.execute("""
        SELECT id, project_id AS projectId, name, status, total, passed, failed, blocked,
               skipped, not_executed AS notExecuted, started_at AS startedAt,
               finished_at AS finishedAt
        FROM biz_test_run WHERE id = ? AND is_deleted = 0
    """, (run_id,)).fetchone()
    if run is None:
        raise McpError(f"轮次 {run_id} 不存在")
    _ensure_project_allowed(dict(run).get("projectId"), scope)
    failures = _rows(conn, """
        SELECT case_id AS caseId, case_no AS caseNo, title, result,
               actual_result AS actualResult, remark
        FROM biz_test_run_case
        WHERE run_id = ? AND is_deleted = 0 AND result IN ('failed', 'blocked')
        ORDER BY seq ASC LIMIT 20
    """, (run_id,))
    return {"run": dict(run), "failedCases": failures}


def search_bugs(conn: sqlite3.Connection, args: dict[str, Any],
                scope: list[int] | None = None) -> dict[str, Any]:
    where, params, _ = _project_clause(args, "", scope)
    status = str(args.get("status") or "").strip()
    if status:
        where += " AND status = ?"
        params.append(status)
    keyword = str(args.get("keyword") or "").strip()
    if keyword:
        where += " AND (title LIKE ? OR bug_no LIKE ?)"
        params += [f"%{keyword}%", f"%{keyword}%"]
    total = _count(conn, f"SELECT COUNT(*) FROM biz_bug WHERE is_deleted = 0{where}", params)
    limit, offset = _limit(args), _offset(args)
    rows = _rows(conn, f"""
        SELECT id, project_id AS projectId, bug_no AS bugNo, title, severity, status,
               priority, bug_type AS bugType, assignee, reporter,
               source, source_ref AS sourceRef, created_at AS createdAt
        FROM biz_bug WHERE is_deleted = 0{where}
        ORDER BY id DESC LIMIT ? OFFSET ?
    """, (*params, limit, offset))
    return {"total": total, "items": rows, "hasMore": offset + len(rows) < total}


def failure_clusters(conn: sqlite3.Connection, args: dict[str, Any],
                     scope: list[int] | None = None) -> dict[str, Any]:
    from .. import insight_service  # 局部导入，避免服务间循环依赖

    project_id = _scoped_project(args, scope)
    if project_id is None and len(_scope_ids(scope)) > 1:
        raise McpError("该令牌限定了多个项目，请指定 projectId")
    rounds = args.get("rounds") or 5
    try:
        return insight_service.failure_clusters(
            conn, project_id, int(rounds)
        )
    except (TypeError, ValueError) as exc:
        raise McpError("projectId / rounds 必须是整数") from exc


def case_impact(conn: sqlite3.Connection, args: dict[str, Any],
                scope: list[int] | None = None) -> dict[str, Any]:
    from .. import insight_service

    raw_ids = args.get("caseIds") or []
    if not isinstance(raw_ids, list):
        raise McpError("caseIds 必须是数组")
    try:
        case_ids = [int(item) for item in raw_ids]
        requirement_ids = [int(item) for item in (args.get("requirementIds") or [])]
    except (TypeError, ValueError) as exc:
        raise McpError("caseIds / requirementIds 必须全部是整数") from exc
    project_id = _scoped_project(args, scope)
    if project_id is None and len(_scope_ids(scope)) > 1:
        raise McpError("该令牌限定了多个项目，请指定 projectId")
    return insight_service.impact(
        conn, project_id=project_id,
        case_ids=case_ids, requirement_ids=requirement_ids,
    )


# --------------------------------------------------------------------------- 第 1 层：只读扩展

def project_context(conn: sqlite3.Connection, args: dict[str, Any],
                    scope: list[int] | None = None) -> dict[str, Any]:
    project_id = _scoped_project(args, scope, required=True)
    assert project_id is not None
    project = conn.execute(
        "SELECT id, code, name, description, owner, status, updated_at AS updatedAt"
        " FROM biz_project WHERE id = ? AND is_deleted = 0", (project_id,)
    ).fetchone()
    if project is None:
        raise McpError(f"项目 {project_id} 不存在")
    versions = _rows(conn, "SELECT id, version_code AS versionCode, name, status"
                           " FROM biz_project_version WHERE project_id = ? AND is_deleted = 0"
                           " ORDER BY sort_order, id", (project_id,))
    modules = _rows(conn, "SELECT id, parent_id AS parentId, node_type AS nodeType, name"
                          " FROM biz_module WHERE project_id = ? AND is_deleted = 0"
                          " ORDER BY sort_order, id LIMIT 500", (project_id,))
    stakeholders = _rows(conn, "SELECT name, role_title AS roleTitle,"
                               " entity_type AS entityType, status"
                               " FROM biz_project_stakeholder"
                               " WHERE project_id = ? AND is_deleted = 0 ORDER BY id",
                         (project_id,))
    counts = conn.execute(
        "SELECT"
        " (SELECT COUNT(*) FROM biz_requirement WHERE project_id = ? AND is_deleted = 0) AS requirements,"
        " (SELECT COUNT(*) FROM biz_test_case WHERE project_id = ? AND is_deleted = 0) AS cases,"
        " (SELECT COUNT(*) FROM biz_bug WHERE project_id = ? AND is_deleted = 0) AS bugs,"
        " (SELECT COUNT(*) FROM biz_bug WHERE project_id = ? AND is_deleted = 0"
        "   AND status NOT IN ('closed', 'verified', 'rejected')) AS openBugs,"
        " (SELECT COUNT(*) FROM biz_test_run WHERE project_id = ? AND is_deleted = 0) AS runs",
        (project_id,) * 5,
    ).fetchone()
    return {"project": dict(project), "versions": versions, "modules": modules,
            "stakeholders": stakeholders, "counts": dict(counts) if counts else {}}


def requirements_get(conn: sqlite3.Connection, args: dict[str, Any],
                     scope: list[int] | None = None) -> dict[str, Any]:
    requirement_id = _int_arg(args, "id", required=True)
    assert requirement_id is not None
    row = conn.execute(
        "SELECT id, project_id AS projectId, req_no AS reqNo, title, status, priority,"
        " version, content, version_id AS versionId, updated_at AS updatedAt"
        " FROM biz_requirement WHERE id = ? AND is_deleted = 0", (requirement_id,)
    ).fetchone()
    if row is None:
        raise McpError(f"需求 {requirement_id} 不存在")
    item = dict(row)
    _ensure_project_allowed(item.get("projectId"), scope)
    item["content"] = _text(item.get("content"), 6000)
    cases = _rows(conn, "SELECT id, case_no AS caseNo, title, case_type AS caseType,"
                        " priority, status FROM biz_test_case"
                        " WHERE requirement_id = ? AND is_deleted = 0 ORDER BY id LIMIT 100",
                  (requirement_id,))
    return {"requirement": item, "linkedCases": cases}


def traceability_matrix(conn: sqlite3.Connection, args: dict[str, Any],
                        scope: list[int] | None = None) -> dict[str, Any]:
    from .. import traceability_service

    project_id = _scoped_project(args, scope, required=True)
    assert project_id is not None
    return traceability_service.build_traceability(
        conn, project_id,
        version_id=_int_arg(args, "versionId"),
        run_id=_int_arg(args, "runId"),
    )


def plans_list(conn: sqlite3.Connection, args: dict[str, Any],
               scope: list[int] | None = None) -> dict[str, Any]:
    where, params, _ = _project_clause(args, "", scope)
    total = _count(conn, f"SELECT COUNT(*) FROM biz_test_plan WHERE is_deleted = 0{where}", params)
    limit, offset = _limit(args), _offset(args)
    rows = _rows(conn, f"SELECT id, project_id AS projectId, version_id AS versionId, name,"
                       f" description, owner, default_env_id AS defaultEnvId, status,"
                       f" updated_at AS updatedAt FROM biz_test_plan"
                       f" WHERE is_deleted = 0{where} ORDER BY id DESC LIMIT ? OFFSET ?",
                 (*params, limit, offset))
    return {"total": total, "items": rows, "hasMore": offset + len(rows) < total}


def runs_cases(conn: sqlite3.Connection, args: dict[str, Any],
               scope: list[int] | None = None) -> dict[str, Any]:
    run_id = _int_arg(args, "runId", required=True)
    assert run_id is not None
    run = conn.execute("SELECT project_id AS projectId FROM biz_test_run"
                       " WHERE id = ? AND is_deleted = 0", (run_id,)).fetchone()
    if run is None:
        raise McpError(f"轮次 {run_id} 不存在")
    _ensure_project_allowed(dict(run).get("projectId"), scope)
    where = ""
    params: list[Any] = [run_id]
    result = str(args.get("result") or "").strip()
    if result:
        where = " AND result = ?"
        params.append(result)
    total = _count(conn, "SELECT COUNT(*) FROM biz_test_run_case"
                         f" WHERE run_id = ? AND is_deleted = 0{where}", params)
    limit, offset = _limit(args), _offset(args)
    rows = _rows(conn, "SELECT id, case_id AS caseId, case_no AS caseNo, title, result,"
                       " actual_result AS actualResult, remark, bug_id AS bugId,"
                       " executed_at AS executedAt FROM biz_test_run_case"
                       f" WHERE run_id = ? AND is_deleted = 0{where}"
                       " ORDER BY seq, id LIMIT ? OFFSET ?",
                 (*params, limit, offset))
    for item in rows:
        item["actualResult"] = _text(item.get("actualResult"), 1000)
    return {"total": total, "items": rows, "hasMore": offset + len(rows) < total}


def reports_list(conn: sqlite3.Connection, args: dict[str, Any],
                 scope: list[int] | None = None) -> dict[str, Any]:
    where, params, _ = _project_clause(args, "", scope)
    total = _count(conn, f"SELECT COUNT(*) FROM biz_report WHERE is_deleted = 0{where}", params)
    limit, offset = _limit(args), _offset(args)
    rows = _rows(conn, f"SELECT id, project_id AS projectId, report_no AS reportNo, title,"
                       f" report_type AS reportType, status, period_start AS periodStart,"
                       f" period_end AS periodEnd, version_id AS versionId, updated_at AS updatedAt"
                       f" FROM biz_report WHERE is_deleted = 0{where}"
                       f" ORDER BY id DESC LIMIT ? OFFSET ?", (*params, limit, offset))
    return {"total": total, "items": rows, "hasMore": offset + len(rows) < total}


def reports_get(conn: sqlite3.Connection, args: dict[str, Any],
                scope: list[int] | None = None) -> dict[str, Any]:
    report_id = _int_arg(args, "id", required=True)
    assert report_id is not None
    row = conn.execute("SELECT id, project_id AS projectId, report_no AS reportNo, title,"
                       " report_type AS reportType, status, summary, content, version_id AS versionId,"
                       " updated_at AS updatedAt FROM biz_report"
                       " WHERE id = ? AND is_deleted = 0", (report_id,)).fetchone()
    if row is None:
        raise McpError(f"报告 {report_id} 不存在")
    item = dict(row)
    _ensure_project_allowed(item.get("projectId"), scope)
    item["summary"] = _text(item.get("summary"), 2000)
    item["content"] = _text(item.get("content"), 12000)
    items = _rows(conn, "SELECT section, title, content FROM biz_report_item"
                        " WHERE report_id = ? AND is_deleted = 0 ORDER BY sort_order, id LIMIT 100",
                  (report_id,))
    for entry in items:
        entry["content"] = _text(entry.get("content"), 4000)
    return {"report": item, "items": items}


def knowledge_search(conn: sqlite3.Connection, args: dict[str, Any],
                     scope: list[int] | None = None) -> dict[str, Any]:
    from ...db.fts import hybrid_search

    keyword = str(args.get("keyword") or "").strip()
    if not keyword:
        raise McpError("keyword 不能为空")
    project_id = _scoped_project(args, scope)
    allowed = _scope_ids(scope)
    extra_where = ""
    extra_params: list[Any] = []
    if project_id is not None:
        extra_where = "a.project_id = ?"
        extra_params = [project_id]
    elif allowed:
        extra_where = f"a.project_id IN ({','.join('?' for _ in allowed)})"
        extra_params = list(allowed)
    limit, offset = _limit(args), _offset(args)
    if offset % limit != 0:
        raise McpError("offset 必须是 limit 的整数倍（检索接口按页取数）")
    result = hybrid_search(
        conn, fts_table="biz_knowledge_fts", content_table="biz_knowledge_article",
        keyword=keyword, columns=["title", "content", "tags"],
        extra_where=extra_where, extra_params=tuple(extra_params),
        page_num=(offset // limit) + 1, page_size=limit,
    )
    items = [
        {
            "id": int(row.get("id") or 0),
            "title": row.get("title") or "",
            "summary": _text(row.get("summary"), 500),
            "category": row.get("category") or "",
            "snippet": _text(row.get("content"), 400),
            "updatedAt": row.get("updated_at") or "",
            "hitMode": row.get("hit_mode") or "",
        }
        for row in result.get("list") or []
    ]
    return {"total": int(result.get("total") or 0), "items": items,
            "hasMore": offset + len(items) < int(result.get("total") or 0)}


def environments_list(conn: sqlite3.Connection, args: dict[str, Any],
                      scope: list[int] | None = None) -> dict[str, Any]:
    allowed = _scope_ids(scope)
    where = " WHERE is_deleted = 0"
    params: list[Any] = []
    if allowed:
        # 环境是全局表：项目作用域令牌只能看到被授权项目实际引用过的环境
        marks = ",".join("?" for _ in allowed)
        referenced: set[int] = set()
        for table, column in (
            ("biz_api_scenario", "env_id"),
            ("biz_test_plan", "default_env_id"),
            ("biz_test_run", "env_id"),
            ("biz_automation_script", "env_id"),
        ):
            for row in conn.execute(
                f"SELECT DISTINCT {column} AS env_id FROM {table}"
                f" WHERE project_id IN ({marks}) AND {column} IS NOT NULL"
                f" AND is_deleted = 0", list(allowed)
            ).fetchall():
                value = int(dict(row).get("env_id") or 0)
                if value:
                    referenced.add(value)
        if not referenced:
            return {"total": 0, "items": [], "hasMore": False}
        ids = sorted(referenced)
        where += f" AND id IN ({','.join('?' for _ in ids)})"
        params.extend(ids)
    total = _count(conn, f"SELECT COUNT(*) FROM biz_test_env{where}", params)
    limit, offset = _limit(args), _offset(args)
    rows = _rows(conn, "SELECT id, name, description, app_base_url AS appBaseUrl,"
                       " app_health_path AS appHealthPath, is_default AS isDefault,"
                       " env_kind AS envKind, db_type AS dbType, db_host AS dbHost,"
                       " db_port AS dbPort, db_name AS dbName, db_username AS dbUsername,"
                       " updated_at AS updatedAt FROM biz_test_env"
                       f"{where} ORDER BY sort_order, id LIMIT ? OFFSET ?",
                 (*params, limit, offset))
    if rows:
        ids = [int(item["id"]) for item in rows]
        marks = ",".join("?" for _ in ids)
        servers = _rows(conn, f"SELECT env_id AS envId, base_url AS baseUrl,"
                              f" health_path AS healthPath FROM biz_test_env_app_server"
                              f" WHERE is_deleted = 0 AND env_id IN ({marks})", ids)
        grouped: dict[int, list[dict[str, Any]]] = {}
        for server in servers:
            grouped.setdefault(int(server.get("envId") or 0), []).append(server)
        for item in rows:
            item["appServers"] = grouped.get(int(item["id"]), [])
    return {"total": total, "items": rows, "hasMore": offset + len(rows) < total}


def automation_scripts(conn: sqlite3.Connection, args: dict[str, Any],
                       scope: list[int] | None = None) -> dict[str, Any]:
    where, params, _ = _project_clause(args, "", scope)
    category = str(args.get("category") or "").strip()
    if category:
        where += " AND category = ?"
        params.append(category)
    total = _count(conn, "SELECT COUNT(*) FROM biz_automation_script"
                         f" WHERE is_deleted = 0{where}", params)
    limit, offset = _limit(args), _offset(args)
    rows = _rows(conn, "SELECT id, script_no AS scriptNo, name, category, project_id AS projectId,"
                       " framework, status, last_run_status AS lastRunStatus,"
                       " last_run_at AS lastRunAt, updated_at AS updatedAt"
                       f" FROM biz_automation_script WHERE is_deleted = 0{where}"
                       " ORDER BY id DESC LIMIT ? OFFSET ?", (*params, limit, offset))
    return {"total": total, "items": rows, "hasMore": offset + len(rows) < total}


def exploratory_sessions(conn: sqlite3.Connection, args: dict[str, Any],
                         scope: list[int] | None = None) -> dict[str, Any]:
    where, params, _ = _project_clause(args, "", scope)
    status = str(args.get("status") or "").strip()
    if status:
        where += " AND status = ?"
        params.append(status)
    total = _count(conn, "SELECT COUNT(*) FROM biz_exploration_session"
                         f" WHERE is_deleted = 0{where}", params)
    limit, offset = _limit(args), _offset(args)
    rows = _rows(conn, "SELECT id, session_no AS sessionNo, project_id AS projectId, name,"
                       " target_url AS targetUrl, driver, status, step_total AS stepTotal,"
                       " step_done AS stepDone, anomaly_count AS anomalyCount,"
                       " draft_count AS draftCount, started_at AS startedAt,"
                       " finished_at AS finishedAt, created_at AS createdAt"
                       f" FROM biz_exploration_session WHERE is_deleted = 0{where}"
                       " ORDER BY id DESC LIMIT ? OFFSET ?", (*params, limit, offset))
    return {"total": total, "items": rows, "hasMore": offset + len(rows) < total}


def uiheal_events(conn: sqlite3.Connection, args: dict[str, Any],
                  scope: list[int] | None = None) -> dict[str, Any]:
    where, params, _ = _project_clause(args, "", scope)
    status = str(args.get("status") or "").strip()
    if status:
        where += " AND status = ?"
        params.append(status)
    total = _count(conn, "SELECT COUNT(*) FROM biz_ui_heal_event"
                         f" WHERE 1 = 1{where}", params)
    limit, offset = _limit(args), _offset(args)
    rows = _rows(conn, "SELECT id, project_id AS projectId, step_name AS stepName,"
                       " source_type AS sourceType, page_url AS pageUrl, action,"
                       " failure_kind AS failureKind, old_locator AS oldLocator,"
                       " new_locator AS newLocator, confidence, status, created_at AS createdAt"
                       f" FROM biz_ui_heal_event WHERE 1 = 1{where}"
                       " ORDER BY id DESC LIMIT ? OFFSET ?", (*params, limit, offset))
    return {"total": total, "items": rows, "hasMore": offset + len(rows) < total}


def release_gates_list(conn: sqlite3.Connection, args: dict[str, Any],
                       scope: list[int] | None = None) -> dict[str, Any]:
    where, params, _ = _project_clause(args, "", scope)
    total = _count(conn, "SELECT COUNT(*) FROM biz_release_gate"
                         f" WHERE is_deleted = 0{where}", params)
    limit, offset = _limit(args), _offset(args)
    rows = _rows(conn, "SELECT id, project_id AS projectId, version_id AS versionId,"
                       " run_id AS runId, name, status, conclusion, created_at AS createdAt"
                       f" FROM biz_release_gate WHERE is_deleted = 0{where}"
                       " ORDER BY id DESC LIMIT ? OFFSET ?", (*params, limit, offset))
    return {"total": total, "items": rows, "hasMore": offset + len(rows) < total}


def quality_dashboard(conn: sqlite3.Connection, args: dict[str, Any],
                      scope: list[int] | None = None) -> dict[str, Any]:
    project_id = _scoped_project(args, scope)
    allowed = _scope_ids(scope)

    def total(table: str) -> int:
        where = "WHERE is_deleted = 0"
        params: list[Any] = []
        if project_id is not None:
            where += " AND project_id = ?"
            params.append(project_id)
        elif allowed:
            where += f" AND project_id IN ({','.join('?' for _ in allowed)})"
            params.extend(allowed)
        return _count(conn, f"SELECT COUNT(*) FROM {table} {where}", params)

    return {
        "projectId": project_id,
        "counts": {
            "requirements": total("biz_requirement"),
            "cases": total("biz_test_case"),
            "bugs": total("biz_bug"),
            "runs": total("biz_test_run"),
            "plans": total("biz_test_plan"),
            "reports": total("biz_report"),
        },
    }


def cases_dedup(conn: sqlite3.Connection, args: dict[str, Any],
                scope: list[int] | None = None) -> dict[str, Any]:
    from .. import dedup_service

    project_id = _scoped_project(args, scope, required=True)
    assert project_id is not None
    items = args.get("items") or []
    if not isinstance(items, list) or not items:
        raise McpError("items 必须是非空数组")
    if len(items) > 50:
        raise McpError("items 最多 50 条，请分批扫描")
    try:
        threshold = float(str(args.get("threshold") or 0.6))
    except (TypeError, ValueError) as exc:
        raise McpError("threshold 必须是 0.4~0.95 之间的小数") from exc
    threshold = max(0.4, min(0.95, threshold))
    case_types = [str(item) for item in (args.get("caseTypes") or []) if str(item).strip()]
    existing, scope_desc = dedup_service.existing_cases(
        conn, project_id=project_id,
        module_id=_int_arg(args, "moduleId"),
        requirement_id=_int_arg(args, "requirementId"),
        case_types=case_types,
    )
    results: list[dict[str, Any]] = []
    for index, item in enumerate(items):
        comparable = dedup_service.comparable_of("case_generation", item, index)
        if comparable is None:
            results.append({"index": index, "title": "", "duplicate": False,
                            "similarity": 0.0, "matched": ""})
            continue
        best = None
        score = 0.0
        for candidate in existing:
            current = dedup_service.similarity(comparable, candidate)
            if current > score:
                score = current
                best = candidate
        results.append({
            "index": index,
            "title": comparable.title,
            "duplicate": score >= threshold,
            "similarity": round(score, 3),
            "matched": f"{best.ref} {best.title}" if best is not None else "",
        })
    return {"threshold": threshold, "scope": scope_desc,
            "existing": len(existing), "results": results}
