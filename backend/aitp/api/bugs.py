"""缺陷 API：CRUD + 状态机流转 + 流转日志。"""

from __future__ import annotations

from typing import Any

from flask import Blueprint, Response, request

from ..common.enums import BUG_RELATION, BUG_SEVERITY, BUG_STATUS, BUG_TYPE
from ..common.validators import check_choice, optional_int, optional_str, require_int, require_str
from ..envelope import ok
from ..errors import AppError, ErrorCode
from ..repositories.base import dumps, loads
from ..repositories.bug_repo import BugRepository
from ..repositories.test_case_repo import TestCaseRepository
from ..services import (
    audit_service,
    bug_draft_service,
    bug_screenshot_service,
    execution_protocol,
    export_jobs,
    tabular_export,
)
from .helpers import (
    attach_version_codes,
    audit,
    batch_soft_delete,
    body,
    check_ref_project,
    commit,
    db,
    download_response,
    guard_project_scope,
    ids_of,
    keyword_of,
    project_scope,
    page_args,
    page_payload,
    path_int,
    query_filters,
    reject_project_move,
    require_project,
    scope_arg,
    tabular_format_of,
)

bp = Blueprint("bugs", __name__)

FILTERS = {
    "projectId": "project_id",
    "moduleId": "module_id",
    "status": "status",
    "severity": "severity",
    "bugType": "bug_type",
    "assignee": "assignee",
    "versionId": "version_id",
}
# 引用类列（module_id/version_id）不进白名单，统一走驼峰 check_ref 校验
WRITE_FIELDS = {
    "title", "severity", "priority", "bug_type", "description",
    "expected_result", "actual_result", "assignee", "reporter", "version", "env",
    "module",
}


def _with_steps(row: dict[str, Any]) -> dict[str, Any]:
    """列表接口把 steps_json 还原成 steps。"""
    if "steps" in row:
        return row
    item = dict(row)
    item["steps"] = loads(item.pop("steps_json", None), []) or []
    return item


def _linked_cases(
    conn: Any, case_ids: list[int], project_id: int | None = None
) -> list[dict[str, Any]]:
    """缺陷详情里回显关联用例，形成「轮次失败 → 缺陷 → 用例」的双向入口。

    回显带上项目条件：脏关联不能把别的项目的用例标题暴露到本项目的缺陷详情里。
    """
    if not case_ids:
        return []
    placeholders = ",".join("?" for _ in case_ids)
    scope = " AND project_id = ?" if project_id is not None else ""
    params: list[Any] = [*case_ids]
    if project_id is not None:
        params.append(int(project_id))
    rows = conn.execute(
        "SELECT id, case_no, title, status, priority FROM biz_test_case"
        f" WHERE is_deleted = 0 AND id IN ({placeholders}){scope} ORDER BY case_no",
        params,
    ).fetchall()
    return [
        {
            "id": int(row["id"]),
            "caseNo": row["case_no"],
            "title": row["title"],
            "status": row["status"],
            "priority": row["priority"],
        }
        for row in rows
    ]


def _to_public(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": row.get("id"),
        "projectId": row.get("project_id"),
        "moduleId": row.get("module_id"),
        "versionId": row.get("version_id"),
        "bugNo": row.get("bug_no"),
        "source": row.get("source") or "manual",
        "sourceRef": row.get("source_ref") or "",
        "title": row.get("title"),
        "severity": row.get("severity"),
        "status": row.get("status"),
        "priority": row.get("priority"),
        "bugType": row.get("bug_type"),
        "description": row.get("description"),
        "steps": row.get("steps") if "steps" in row else [],
        "expectedResult": row.get("expected_result"),
        "actualResult": row.get("actual_result"),
        "assignee": row.get("assignee"),
        "reporter": row.get("reporter"),
        "version": row.get("version"),
        "env": row.get("env"),
        "module": row.get("module"),
        "aiTaskId": row.get("ai_task_id"),
        "createdAt": row.get("created_at"),
        "updatedAt": row.get("updated_at"),
    }


def _foreign_project_cases(
    conn: Any, case_ids: list[int], project_id: Any
) -> list[int]:
    """返回不属于该项目的用例 id；跨项目关联会污染覆盖矩阵和轮次统计。"""
    if not case_ids or project_id is None:
        return []
    placeholders = ",".join("?" for _ in case_ids)
    rows = conn.execute(
        f"SELECT id FROM biz_test_case WHERE project_id <> ? AND id IN ({placeholders})",
        [int(project_id), *case_ids],
    ).fetchall()
    return sorted(int(row["id"]) for row in rows)


@bp.get("")
def list_bugs() -> Response:
    conn = db()
    page_num, page_size = page_args()
    repo = BugRepository(conn)
    filters = query_filters(FILTERS)
    page = repo.list(
        filters, keyword_of() or None, page_num=page_num, page_size=page_size,
        order_by=request.args.get("orderBy"), order=request.args.get("orderDir"),
    )
    payload = page_payload(page)
    payload["list"] = attach_version_codes(conn, [_to_public(_with_steps(row)) for row in payload["list"]])
    return ok(payload)


@bp.get("/stats")
def bug_stats() -> Response:
    conn = db()
    project_id = request.args.get("projectId")
    pid = require_int(project_id, "projectId") if project_id else None
    vid = scope_arg(field="versionId")
    repo = BugRepository(conn)
    counts = repo.status_counts(pid, vid)
    result = {status: counts.get(status, 0) for status in BUG_STATUS}
    return ok({
        "statusCounts": result,
        "openCount": repo.open_bug_count(pid, vid),
        "total": sum(result.values()),
    })


BUG_TABULAR_COLUMNS: tuple[tuple[str, str], ...] = (
    ("bugNo", "缺陷编号"),
    ("title", "标题"),
    ("severity", "严重级别"),
    ("priority", "优先级"),
    ("status", "状态"),
    ("bugType", "缺陷类型"),
    ("module", "所属模块"),
    ("assignee", "处理人"),
    ("reporter", "报告人"),
    ("version", "版本"),
    ("env", "环境"),
    ("description", "描述"),
    ("expectedResult", "预期结果"),
    ("actualResult", "实际结果"),
    ("createdAt", "创建时间"),
)


def _bug_repo(conn: Any) -> BugRepository:
    return BugRepository(conn)


@bp.get("/export")
def export_bugs() -> Response:
    """导出缺陷清单为 CSV / JSON，筛选条件与列表接口一致。

    数据按批扫描（单批 SCAN_PAGE_SIZE 行）；行数超过直连上限时改用后台导出任务
    （POST /api/v1/bugs/export/async），不再一次 list_all(limit=10000)。
    """
    conn = db()
    fmt = tabular_format_of(request.args.get("format"))
    filters = query_filters(FILTERS)
    if "project_id" not in filters:
        raise AppError(ErrorCode.PARAM_ERROR, "projectId 必填：导出不允许全库口径")
    keyword = keyword_of()
    total = export_jobs.rows_total(_bug_repo)(conn, filters, keyword)
    export_jobs.guard_sync_rows(total, "/api/v1/bugs/export/async")
    rows = export_jobs.scan_rows(conn, _bug_repo, _to_public, filters, keyword)
    content, mimetype, extension = tabular_export.render(fmt, BUG_TABULAR_COLUMNS, rows)
    audit(conn, audit_service.AUDIT_ACTION_EXPORT, audit_service.RESOURCE_BUG, None, "",
          {"format": fmt, "count": len(rows)})
    return download_response(
        content, tabular_export.safe_filename("缺陷清单", extension), mimetype, count=len(rows)
    )


@bp.get("/<pk>")
def get_bug(pk: str) -> Response:
    conn = db()
    repo = BugRepository(conn)
    row = repo.get_detail(path_int(pk))
    if not row:
        raise AppError(ErrorCode.RESOURCE_NOT_FOUND, "缺陷不存在")
    guard_project_scope(row, scope_arg(), "缺陷")
    payload = _to_public(row)
    linked_case_ids = repo.linked_case_ids(path_int(pk))
    payload["linkedCaseIds"] = linked_case_ids
    payload["linkedCases"] = _linked_cases(conn, linked_case_ids, row.get("project_id"))
    payload["logs"] = repo.list_logs(path_int(pk))
    payload["evidenceCount"] = len(execution_protocol.evidence_for_bug(conn, path_int(pk)))
    payload["screenshots"] = bug_screenshot_service.list_screenshots(conn, path_int(pk))
    return ok(payload)


@bp.get("/<pk>/evidence")
def list_bug_evidence(pk: str) -> Response:
    """缺陷详情下钻执行证据（GAP-35 验收标准 1）。

    两处来源合并成一份清单：直接挂了本缺陷的快照，加上本缺陷来源轮次用例的快照；
    保留期已过的不在其中。缺陷不存在时按既有口径给 404 中文提示，而不是空清单。
    """
    conn = db()
    target = path_int(pk)
    row = BugRepository(conn).get(target)
    if not row:
        raise AppError(ErrorCode.RESOURCE_NOT_FOUND, "缺陷不存在")
    guard_project_scope(row, scope_arg(), "缺陷")
    items = execution_protocol.evidence_for_bug(conn, target)
    return ok({
        "list": items,
        "total": len(items),
        "latest": items[0] if items else None,
        "hint": (
            "" if items else
            "这条缺陷还没有关联的执行证据：可能创建于证据快照上线之前，"
            "或已超过保留期被清理；可从失败的轮次用例用「转缺陷」重新建立关联。"
        ),
    })


@bp.get("/<pk>/screenshots")
def list_bug_screenshots(pk: str) -> Response:
    conn = db()
    target = path_int(pk)
    row = BugRepository(conn).get(target)
    if not row:
        raise AppError(ErrorCode.RESOURCE_NOT_FOUND, "缺陷不存在")
    guard_project_scope(row, scope_arg(), "缺陷")
    return ok({"list": bug_screenshot_service.list_screenshots(conn, target)})


@bp.post("/<pk>/screenshots")
def upload_bug_screenshots(pk: str) -> Response:
    conn = db()
    target = path_int(pk)
    row = BugRepository(conn).get(target)
    if not row:
        raise AppError(ErrorCode.RESOURCE_NOT_FOUND, "缺陷不存在")
    guard_project_scope(row, scope_arg(), "缺陷")
    uploads = request.files.getlist("files")
    created = bug_screenshot_service.save_screenshots(
        conn, row, [(item.filename or "screenshot", item.read()) for item in uploads],
    )
    commit(conn)
    audit(conn, audit_service.AUDIT_ACTION_CREATE, audit_service.RESOURCE_BUG, target,
          str(row.get("title") or ""), {"screenshots": [item["fileName"] for item in created]})
    return ok({"list": created})


@bp.get("/<pk>/screenshots/<sid>/file")
def get_bug_screenshot_file(pk: str, sid: str) -> Response:
    conn = db()
    target = path_int(pk)
    row = BugRepository(conn).get(target)
    if not row:
        raise AppError(ErrorCode.RESOURCE_NOT_FOUND, "缺陷不存在")
    guard_project_scope(row, scope_arg(), "缺陷")
    shot = bug_screenshot_service.get_screenshot(conn, target, path_int(sid))
    if not shot:
        raise AppError(ErrorCode.RESOURCE_NOT_FOUND, "截图不存在或已删除")
    path = bug_screenshot_service.file_path(conn, {**shot, "bug_no": row.get("bug_no")})
    if not path.is_file():
        raise AppError(ErrorCode.RESOURCE_NOT_FOUND, "截图文件已丢失")
    from urllib.parse import quote

    return Response(
        path.read_bytes(),
        mimetype=str(shot.get("mime") or "application/octet-stream"),
        headers={
            "Content-Disposition": f"inline; filename*=UTF-8''{quote(str(shot.get('file_name') or ''))}",
            "Cache-Control": "private, no-store",
        },
    )


@bp.delete("/<pk>/screenshots/<sid>")
def delete_bug_screenshot(pk: str, sid: str) -> Response:
    conn = db()
    target = path_int(pk)
    row = BugRepository(conn).get(target)
    if not row:
        raise AppError(ErrorCode.RESOURCE_NOT_FOUND, "缺陷不存在")
    guard_project_scope(row, scope_arg(), "缺陷")
    shot = bug_screenshot_service.get_screenshot(conn, target, path_int(sid))
    if not shot:
        raise AppError(ErrorCode.RESOURCE_NOT_FOUND, "截图不存在或已删除")
    bug_screenshot_service.delete_screenshot(conn, row, shot)
    commit(conn)
    audit(conn, audit_service.AUDIT_ACTION_DELETE, audit_service.RESOURCE_BUG, target,
          str(row.get("title") or ""), {"screenshot": shot.get("file_name")})
    return ok({"deleted": True, "id": int(shot["id"])})


@bp.post("")
def create_bug() -> Response:
    conn = db()
    data = body()
    project_id = require_int(data.get("projectId"), "projectId")
    title = require_str(data.get("title"), "title", 500)
    require_project(conn, project_id)
    module_id = check_ref_project(
        conn, "biz_module", data.get("moduleId"), project_id, "功能点", "moduleId"
    )
    version_id = check_ref_project(
        conn, "biz_project_version", data.get("versionId"), project_id, "项目版本", "versionId"
    )
    severity = check_choice(data.get("severity"), BUG_SEVERITY, "severity", "P2") or "P2"
    bug_type = check_choice(data.get("bugType"), BUG_TYPE, "bugType", "functional") or "functional"
    repo = BugRepository(conn)
    new_id = repo.insert({
        "project_id": project_id,
        "bug_no": repo.next_bug_no("manual"),
        "source": "manual",
        "source_ref": optional_str(data.get("sourceRef"), "sourceRef", 200) or "",
        "version_id": version_id,
        "title": title,
        "severity": severity,
        "status": "open",
        "priority": optional_str(data.get("priority"), "priority", 20) or severity,
        "bug_type": bug_type,
        "description": optional_str(data.get("description"), "description", 100000),
        "steps_json": dumps(data.get("steps") or []),
        "expected_result": optional_str(data.get("expectedResult"), "expectedResult", 10000),
        "actual_result": optional_str(data.get("actualResult"), "actualResult", 10000),
        "assignee": optional_str(data.get("assignee"), "assignee", 64),
        "reporter": optional_str(data.get("reporter"), "reporter", 64),
        "version": optional_str(data.get("version"), "version", 64),
        "env": optional_str(data.get("env"), "env", 200),
        "module": optional_str(data.get("module"), "module", 200),
        "module_id": module_id,
    })
    commit(conn)
    audit(conn, audit_service.AUDIT_ACTION_CREATE, audit_service.RESOURCE_BUG, new_id, title,
          {"severity": severity})
    return ok(_to_public(BugRepository(conn).get_detail(new_id) or {}))


@bp.put("/<pk>")
def update_bug(pk: str) -> Response:
    conn = db()
    repo = BugRepository(conn)
    target = path_int(pk)
    row = repo.get_detail(target)
    if not row:
        raise AppError(ErrorCode.RESOURCE_NOT_FOUND, "缺陷不存在")
    data = body()
    if "status" in data:
        raise AppError(ErrorCode.PARAM_ERROR, "请通过详情页状态流转修改")
    payload = {k: v for k, v in data.items() if k in WRITE_FIELDS}
    reject_project_move(data, row.get("project_id"), "缺陷")
    payload.pop("project_id", None)
    if "versionId" in data:
        payload["version_id"] = check_ref_project(
            conn, "biz_project_version", data["versionId"],
            row.get("project_id"), "项目版本", "versionId",
        )
    if "moduleId" in data:
        payload["module_id"] = check_ref_project(
            conn, "biz_module", data["moduleId"],
            row.get("project_id"), "功能点", "moduleId",
        )
    if "bugType" in data:
        payload["bug_type"] = data["bugType"]
    if "expectedResult" in data:
        payload["expected_result"] = data["expectedResult"]
    if "actualResult" in data:
        payload["actual_result"] = data["actualResult"]
    if "severity" in payload:
        payload["severity"] = check_choice(payload["severity"], BUG_SEVERITY, "severity", row["severity"])
    if "bug_type" in payload:
        payload["bug_type"] = check_choice(payload["bug_type"], BUG_TYPE, "bug_type", row["bug_type"])
    if "steps" in data:
        payload["steps_json"] = dumps(data.get("steps") or [])
    repo.update(target, payload)
    commit(conn)
    audit(conn, audit_service.AUDIT_ACTION_UPDATE, audit_service.RESOURCE_BUG, target,
          str(payload.get("title", row.get("title", "")) or ""), {"fields": sorted(payload.keys())})
    return ok(_to_public(repo.get_detail(target) or {}))


@bp.delete("/<pk>")
def delete_bug(pk: str) -> Response:
    conn = db()
    repo = BugRepository(conn)
    target = path_int(pk)
    row = repo.get(target)
    if not row:
        raise AppError(ErrorCode.RESOURCE_NOT_FOUND, "缺陷不存在")
    project_id = scope_arg()
    if project_id is not None:
        guard_project_scope(row, project_id, "缺陷")
    repo.soft_delete(target)
    commit(conn)
    audit(conn, audit_service.AUDIT_ACTION_DELETE, audit_service.RESOURCE_BUG, target,
          row.get("title", ""))
    return ok({"id": target, "deleted": True})


@bp.post("/batch-delete")
def batch_delete_bugs() -> Response:
    """批量删除缺陷；已删除或不存在的 id 归入 skipped。"""
    conn = db()
    data = body()
    ids = ids_of(data)
    project_id = require_project(conn, require_int(data.get("projectId"), "projectId"))
    return ok(batch_soft_delete(
        conn, BugRepository(conn), ids, audit_service.RESOURCE_BUG,
        project_id=project_id,
    ))


@bp.post("/<pk>/transition")
def transition_bug(pk: str) -> Response:
    conn = db()
    repo = BugRepository(conn)
    target = path_int(pk)
    row = repo.get(target)
    if not row:
        raise AppError(ErrorCode.RESOURCE_NOT_FOUND, "缺陷不存在")
    data = body()
    guard_project_scope(row, project_scope(data), "缺陷")
    to_status = check_choice(data.get("toStatus"), BUG_STATUS, "toStatus")
    if not to_status:
        raise AppError(ErrorCode.PARAM_ERROR, "参数 toStatus 不能为空")
    operator = optional_str(data.get("operator"), "operator", 64)
    comment = optional_str(data.get("comment"), "comment", 2000)
    result = repo.transition(target, to_status, operator=operator, comment=comment)
    commit(conn)
    audit(conn, audit_service.AUDIT_ACTION_TRANSITION, audit_service.RESOURCE_BUG, target,
          row.get("title", ""), {"from": result["fromStatus"], "to": result["toStatus"]})
    return ok(result)


@bp.get("/<pk>/logs")
def bug_logs(pk: str) -> Response:
    conn = db()
    target = path_int(pk)
    if not BugRepository(conn).get(target):
        raise AppError(ErrorCode.RESOURCE_NOT_FOUND, "缺陷不存在")
    return ok(BugRepository(conn).list_logs(target))


@bp.post("/<pk>/cases")
def link_bug_cases(pk: str) -> Response:
    conn = db()
    repo = BugRepository(conn)
    target = path_int(pk)
    bug_row = repo.get(target)
    if not bug_row:
        raise AppError(ErrorCode.RESOURCE_NOT_FOUND, "缺陷不存在")
    data = body()
    case_ids = data.get("caseIds")
    if not isinstance(case_ids, list):
        raise AppError(ErrorCode.PARAM_ERROR, "caseIds 必须是数组")
    ids = [require_int(c, "caseIds[]") for c in case_ids]
    relation = check_choice(data.get("relationType"), BUG_RELATION, "relationType", "related") or "related"
    missing = sorted(set(ids) - TestCaseRepository(conn).existing_ids(ids))
    if missing:
        raise AppError(
            ErrorCode.RESOURCE_NOT_FOUND,
            f"用例不存在：{ '、'.join(str(i) for i in missing) }",
        )
    foreign = _foreign_project_cases(conn, ids, bug_row.get("project_id"))
    if foreign:
        raise AppError(
            ErrorCode.ILLEGAL_OPERATION,
            f"用例 {'、'.join(str(i) for i in foreign)} 不属于该缺陷所在项目",
        )
    linked = repo.link_cases(target, ids, relation)
    commit(conn)
    audit(conn, audit_service.AUDIT_ACTION_UPDATE, audit_service.RESOURCE_BUG, target, "",
          {"linkedCases": linked})
    return ok({"bugId": target, "linked": linked, "caseIds": repo.linked_case_ids(target)})


@bp.delete("/<pk>/cases")
def unlink_bug_cases(pk: str) -> Response:
    conn = db()
    repo = BugRepository(conn)
    target = path_int(pk)
    if not repo.get(target):
        raise AppError(ErrorCode.RESOURCE_NOT_FOUND, "缺陷不存在")
    data = body()
    case_ids = data.get("caseIds")
    if not isinstance(case_ids, list):
        raise AppError(ErrorCode.PARAM_ERROR, "caseIds 必须是数组")
    ids = [require_int(c, "caseIds[]") for c in case_ids]
    removed = repo.unlink_cases(target, ids)
    commit(conn)
    return ok({"bugId": target, "removed": removed, "caseIds": repo.linked_case_ids(target)})


@bp.get("/drafts")
def list_bug_drafts() -> Response:
    """缺陷待审区：自动化 / App 场景 / MCP 提交的候选缺陷。"""
    conn = db()
    project_id = optional_int(request.args.get("projectId"), "projectId")
    status = optional_str(request.args.get("status"), "status", 20) or None
    return ok(bug_draft_service.list_drafts(conn, project_id, status))


@bp.post("/drafts/<pk>/confirm")
def confirm_bug_draft(pk: str) -> Response:
    conn = db()
    target = path_int(pk)
    data = body()
    draft = bug_draft_service.get_draft(conn, target)
    if draft is None:
        raise AppError(ErrorCode.RESOURCE_NOT_FOUND, "待审缺陷不存在")
    guard_project_scope(draft, project_scope(data), "待审缺陷")
    try:
        result = bug_draft_service.confirm(conn, target, str(data.get("reporter") or ""))
    except ValueError as exc:
        raise AppError(ErrorCode.ILLEGAL_OPERATION, str(exc)) from exc
    audit(conn, audit_service.AUDIT_ACTION_EXECUTE, audit_service.RESOURCE_BUG,
          result["bugId"], str(result.get("title") or ""),
          {"draftId": target}, result="success")
    return ok(result)


@bp.post("/drafts/<pk>/ignore")
def ignore_bug_draft(pk: str) -> Response:
    conn = db()
    target = path_int(pk)
    data = body()
    draft = bug_draft_service.get_draft(conn, target)
    if draft is None:
        raise AppError(ErrorCode.RESOURCE_NOT_FOUND, "待审缺陷不存在")
    guard_project_scope(draft, project_scope(data), "待审缺陷")
    try:
        result = bug_draft_service.ignore(conn, target, str(data.get("note") or ""))
    except ValueError as exc:
        raise AppError(ErrorCode.ILLEGAL_OPERATION, str(exc)) from exc
    audit(conn, audit_service.AUDIT_ACTION_UPDATE, audit_service.RESOURCE_BUG, target,
          "忽略待审缺陷", {"note": str(data.get("note") or "")[:200]})
    return ok(result)


export_jobs.register(export_jobs.ExportSpec(
    resource="bug",
    label="缺陷清单",
    formats=tabular_export.TABULAR_FORMATS,
    filters=FILTERS,
    columns=BUG_TABULAR_COLUMNS,
    pages=export_jobs.row_batches(_bug_repo, _to_public),
    count=export_jobs.rows_total(_bug_repo),
    name_of=lambda conn, filters, fmt: "缺陷清单",
    audit_resource=audit_service.RESOURCE_BUG,
    project_required=True,
))
export_jobs.install_routes(bp, "bug")
