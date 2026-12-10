"""需求 API。"""

from __future__ import annotations

import sqlite3
from typing import Any

from flask import Blueprint, Response, request

from ..common.enums import REQUIREMENT_STATUS
from ..common.validators import check_choice, optional_int, optional_str, require_int, require_str
from ..envelope import ok
from ..errors import AppError, ErrorCode
from ..repositories.module_repo import ModuleRepository
from ..repositories.requirement_repo import RequirementRepository
from ..services import ai_input_service, audit_service, requirement_import_service, tabular_export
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
    page_args,
    page_payload,
    path_int,
    query_filters,
    reject_project_move,
    require_project,
    scope_arg,
    tabular_format_of,
)

bp = Blueprint("requirements", __name__)

FILTERS = {"projectId": "project_id", "status": "status", "priority": "priority", "versionId": "version_id",
           "moduleId": "module_id"}
# 引用类列（project_id/version_id/module_id）不进白名单，统一走驼峰 check_ref 校验
WRITE_FIELDS = {"title", "content", "source", "version", "status", "priority", "tags"}

REQUIREMENT_TABULAR_COLUMNS: tuple[tuple[str, str], ...] = (
    ("reqNo", "需求编号"),
    ("title", "标题"),
    ("status", "状态"),
    ("priority", "优先级"),
    ("version", "版本"),
    ("source", "来源"),
    ("tags", "标签"),
    ("content", "正文"),
    ("createdAt", "创建时间"),
    ("updatedAt", "更新时间"),
)


def _to_public(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": row.get("id"),
        "projectId": row.get("project_id"),
        "versionId": row.get("version_id"),
        "reqNo": row.get("req_no"),
        "title": row.get("title"),
        "content": row.get("content"),
        "source": row.get("source"),
        "version": row.get("version"),
        "status": row.get("status"),
        "priority": row.get("priority"),
        "tags": row.get("tags"),
        "aiTaskId": row.get("ai_task_id"),
        # GAP-36：需求直挂功能点（模块/子模块/功能点三级里的任一节点），可为空
        "moduleId": row.get("module_id"),
        "modulePath": row.get("module_path") or "",
        "createdAt": row.get("created_at"),
        "updatedAt": row.get("updated_at"),
    }


def _with_module_path(conn: sqlite3.Connection, item: dict[str, Any]) -> dict[str, Any]:
    """GAP-36：把功能点 id 翻成「父/子/功能点」路径，追溯与需求页共用同一口径。"""
    module_id = item.get("moduleId")
    item["modulePath"] = (
        ModuleRepository(conn).path_text(int(module_id), project_name="") if module_id else ""
    )
    return item


@bp.get("")
def list_requirements() -> Response:
    conn = db()
    page_num, page_size = page_args()
    repo = RequirementRepository(conn)
    filters = query_filters(FILTERS)
    page = repo.list(
        filters, keyword_of() or None, page_num=page_num, page_size=page_size,
        order_by=request.args.get("orderBy"), order=request.args.get("orderDir"),
    )
    payload = page_payload(page)
    payload["list"] = attach_version_codes(
        conn, [_with_module_path(conn, _to_public(row)) for row in payload["list"]]
    )
    return ok(payload)


@bp.get("/options")
def requirement_options() -> Response:
    conn = db()
    repo = RequirementRepository(conn)
    project_id = scope_arg()
    if project_id is None:
        raise AppError(ErrorCode.PARAM_ERROR, "projectId 必填：需求下拉按项目取，不返回全库")
    rows = repo.list_by_project(project_id)
    return ok([
        {"id": r["id"], "reqNo": r["req_no"], "title": r["title"], "projectId": r["project_id"]}
        for r in rows
    ])


@bp.get("/export")
def export_requirements() -> Response:
    """导出需求清单为 CSV / JSON，筛选条件与列表接口一致。"""
    conn = db()
    fmt = tabular_format_of(request.args.get("format"))
    filters = query_filters(FILTERS)
    if "project_id" not in filters:
        raise AppError(ErrorCode.PARAM_ERROR, "projectId 必填：导出不允许全库口径")
    repo = RequirementRepository(conn)
    keyword = keyword_of() or None
    # 分批扫描全量，不再用 list_all(limit=10000) 一次载入；条数取真实 COUNT
    rows = [row for batch in repo.iter_rows(filters, keyword, max_rows=0) for row in batch]
    total = repo.count(filters, keyword)
    content, mimetype, extension = tabular_export.render(
        fmt, REQUIREMENT_TABULAR_COLUMNS, [_to_public(row) for row in rows]
    )
    audit(conn, audit_service.AUDIT_ACTION_EXPORT, audit_service.RESOURCE_REQUIREMENT, None, "",
          {"format": fmt, "count": total})
    return download_response(
        content, tabular_export.safe_filename("需求清单", extension), mimetype, count=total
    )


@bp.post("/import/split")
def split_requirement_import() -> Response:
    """把文档拆成多条需求建议：只回勾选用条目，不落需求。"""
    conn = db()
    data = body()
    project_id = require_int(data.get("projectId"), "projectId")
    require_project(conn, project_id)
    text = optional_str(data.get("text"), "text", requirement_import_service.MAX_DOC_CHARS) or ""
    file_name = optional_str(data.get("fileName"), "fileName", 200)
    result = requirement_import_service.split(
        conn,
        project_id=project_id,
        text=text,
        file_name=file_name,
        profile_id=optional_int(data.get("profileId"), "profileId"),
        max_items=data.get("maxItems"),
        attachment_ids=ai_input_service.parse_attachment_ids(data),
    )
    commit(conn)
    audit(conn, audit_service.AUDIT_ACTION_IMPORT, audit_service.RESOURCE_REQUIREMENT, None,
          file_name, {"chars": result["chars"], "items": len(result["items"]),
                      "duplicated": result["duplicated"]})
    return ok(result)


@bp.post("/import/adopt")
def adopt_requirement_import() -> Response:
    """把勾选的需求建议批量落库为草稿，重复条目按外部键跳过。"""
    conn = db()
    data = body()
    project_id = require_int(data.get("projectId"), "projectId")
    require_project(conn, project_id)
    items = data.get("items")
    if not isinstance(items, list):
        raise AppError(ErrorCode.PARAM_ERROR, "参数 items 必须是数组")
    # 采纳时写入选定版本：批量拆分导入窗口可选版本，落库后需求列表才显示版本号/名称
    version_id = optional_int(data.get("versionId"), "versionId")
    if version_id is not None:
        version_id = check_ref_project(
            conn, "biz_project_version", version_id, project_id, "项目版本", "versionId"
        )
    result = requirement_import_service.adopt(
        conn,
        project_id=project_id,
        items=items,
        import_id=optional_int(data.get("importId"), "importId"),
        fingerprint_value=str(data.get("fingerprint") or ""),
        file_name=optional_str(data.get("fileName"), "fileName", 200),
        version_id=version_id,
    )
    commit(conn)
    audit(conn, audit_service.AUDIT_ACTION_CREATE, audit_service.RESOURCE_REQUIREMENT, None,
          f"批量采纳 {result['created']} 条", {
              "importId": result["importId"], "created": result["created"],
              "skipped": result["skipped"],
          })
    return ok(result)


@bp.get("/imports")
def list_requirement_imports() -> Response:
    """最近导入批次，用于重复导入提示与来源追溯。"""
    conn = db()
    project_id = scope_arg()
    if project_id is None:
        raise AppError(ErrorCode.PARAM_ERROR, "projectId 必填：导入批次按项目取，不返回全库")
    limit = optional_int(request.args.get("limit"), "limit") or 20
    return ok({"list": requirement_import_service.list_imports(conn, project_id, limit)})


@bp.get("/<pk>")
def get_requirement(pk: str) -> Response:
    conn = db()
    row = RequirementRepository(conn).get(path_int(pk))
    if not row:
        raise AppError(ErrorCode.RESOURCE_NOT_FOUND, "需求不存在")
    guard_project_scope(row, scope_arg(), "需求")
    return ok(_with_module_path(conn, _to_public(row)))


@bp.post("")
def create_requirement() -> Response:
    conn = db()
    data = body()
    project_id = require_int(data.get("projectId"), "projectId")
    title = require_str(data.get("title"), "title", 500)
    require_project(conn, project_id)
    version_id = check_ref_project(
        conn, "biz_project_version", data.get("versionId"), project_id, "项目版本", "versionId"
    )
    status = check_choice(data.get("status"), REQUIREMENT_STATUS, "status", "draft") or "draft"
    # GAP-36：需求可直挂功能点（模块 / 子模块 / 功能点任一节点），不挂则为空
    module_id = check_ref_project(
        conn, "biz_module", data.get("moduleId"), project_id, "功能点", "moduleId"
    )
    repo = RequirementRepository(conn)
    new_id = repo.insert({
        "project_id": project_id,
        "req_no": repo.next_req_no(project_id),
        "title": title,
        "content": optional_str(data.get("content"), "content", 200000),
        "source": optional_str(data.get("source"), "source", 200),
        "version": optional_str(data.get("version"), "version", 50),
        "version_id": version_id,
        "module_id": module_id,
        "status": status,
        "priority": optional_str(data.get("priority"), "priority", 20),
        "tags": optional_str(data.get("tags"), "tags", 500),
    })
    commit(conn)
    audit(conn, audit_service.AUDIT_ACTION_CREATE, audit_service.RESOURCE_REQUIREMENT, new_id, title)
    return ok(_with_module_path(conn, _to_public(RequirementRepository(conn).get(new_id) or {})))


@bp.put("/<pk>")
def update_requirement(pk: str) -> Response:
    conn = db()
    repo = RequirementRepository(conn)
    target = path_int(pk)
    row = repo.get(target)
    if not row:
        raise AppError(ErrorCode.RESOURCE_NOT_FOUND, "需求不存在")
    data = body()
    payload = {k: v for k, v in data.items() if k in WRITE_FIELDS}
    reject_project_move(data, row.get("project_id"), "需求")
    if "versionId" in data:
        payload["version_id"] = check_ref_project(
            conn, "biz_project_version", data["versionId"],
            row.get("project_id"), "项目版本", "versionId",
        )
    if "moduleId" in data or "module_id" in data:
        # GAP-36：挂 / 换 / 摘功能点都走同一条项目归属校验（跨项目直接拒）
        payload["module_id"] = check_ref_project(
            conn, "biz_module", data.get("moduleId", data.get("module_id")),
            row.get("project_id"), "功能点", "moduleId",
        )
    payload.pop("projectId", None)
    payload.pop("project_id", None)
    if "status" in payload:
        payload["status"] = check_choice(payload["status"], REQUIREMENT_STATUS, "status", row["status"])
    repo.update(target, payload)
    commit(conn)
    audit(conn, audit_service.AUDIT_ACTION_UPDATE, audit_service.RESOURCE_REQUIREMENT, target,
          str(payload.get("title", row.get("title", "")) or ""), {"fields": sorted(payload.keys())})
    return ok(_with_module_path(conn, _to_public(repo.get(target) or {})))


@bp.delete("/<pk>")
def delete_requirement(pk: str) -> Response:
    conn = db()
    repo = RequirementRepository(conn)
    target = path_int(pk)
    row = repo.get(target)
    if not row:
        raise AppError(ErrorCode.RESOURCE_NOT_FOUND, "需求不存在")
    project_id = scope_arg()
    if project_id is not None:
        guard_project_scope(row, project_id, "需求")
    repo.soft_delete(target)
    commit(conn)
    audit(conn, audit_service.AUDIT_ACTION_DELETE, audit_service.RESOURCE_REQUIREMENT, target,
          row.get("title", ""))
    return ok({"id": target, "deleted": True})


@bp.post("/batch-delete")
def batch_delete_requirements() -> Response:
    """批量删除需求；已删除或不存在的 id 归入 skipped。"""
    conn = db()
    data = body()
    ids = ids_of(data)
    project_id = require_project(conn, require_int(data.get("projectId"), "projectId"))
    return ok(batch_soft_delete(
        conn, RequirementRepository(conn), ids, audit_service.RESOURCE_REQUIREMENT,
        project_id=project_id,
    ))


@bp.post("/batch-update")
def batch_update_requirements() -> Response:
    """批量修改优先级 / 状态 / 版本号（版本名称随版本号联动，无需单独改版本名称）。"""
    conn = db()
    data = body()
    ids = ids_of(data)
    if not ids:
        raise AppError(ErrorCode.PARAM_ERROR, "ids 不能为空")
    status = None
    if str(data.get("status") or "").strip():
        status = check_choice(data.get("status"), REQUIREMENT_STATUS, "status", "")
    priority = None
    if str(data.get("priority") or "").strip():
        priority = optional_str(data.get("priority"), "priority", 20)
    has_version = "versionId" in data
    if status is None and priority is None and not has_version:
        raise AppError(ErrorCode.PARAM_ERROR, "请至少选择一个要修改的字段（状态 / 优先级 / 版本）")
    project_id = require_project(conn, require_int(data.get("projectId"), "projectId"))
    repo = RequirementRepository(conn)
    updated: list[int] = []
    skipped: list[int] = []
    for item in ids:
        row = repo.get(item)
        if row is None:
            skipped.append(item)
            continue
        owner = row.get("project_id")
        if project_id is not None and owner not in (None, "") and int(owner) != int(project_id):
            skipped.append(item)
            continue
        payload: dict[str, Any] = {}
        if status is not None:
            payload["status"] = status
        if priority is not None:
            payload["priority"] = priority
        if has_version:
            payload["version_id"] = check_ref_project(
                conn, "biz_project_version", data.get("versionId"),
                int(owner) if owner not in (None, "") else project_id,
                "项目版本", "versionId",
            )
        repo.update(item, payload)
        updated.append(item)
    commit(conn)
    fields = [name for name, value in (("status", status), ("priority", priority)) if value is not None]
    if has_version:
        fields.append("version_id")
    audit(conn, audit_service.AUDIT_ACTION_UPDATE, audit_service.RESOURCE_REQUIREMENT, None,
          f"批量修改 {len(updated)} 条需求", {"fields": fields})
    return ok({"updated": updated, "count": len(updated), "skipped": skipped})

