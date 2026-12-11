"""回归清单 API：清单 CRUD、明细维护、AI 生成与在线执行。"""

from __future__ import annotations

from typing import Any

from flask import Blueprint, Response, request

from ..common.validators import optional_int, require_int, require_str
from ..envelope import ok
from ..errors import AppError, ErrorCode
from ..repositories.regression_repo import (
    RegressionItemRepository,
    RegressionRepository,
    attach_evidence_summaries,
    item_summary,
    progress_of,
    regression_summary,
)
from ..services import audit_service, regression_service
from .helpers import (
    attach_version_codes,
    audit,
    body,
    commit,
    db,
    guard_project_scope,
    keyword_of,
    page_args,
    project_scope,
    page_payload,
    path_int,
    query_filters,
    require_project,
    scope_arg,
)

bp = Blueprint("regressions", __name__)


def _guard_regression(
    conn: Any, target: int, data: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """回归清单的写操作统一校验项目归属。"""
    row = RegressionRepository(conn).get(target)
    if not row:
        raise AppError(ErrorCode.RESOURCE_NOT_FOUND, "回归清单不存在")
    guard_project_scope(row, project_scope(data), "回归清单")
    return row


FILTERS = {
    "projectId": "project_id",
    "status": "status",
    "riskLevel": "risk_level",
    "source": "source",
    "version": "version",
    "versionId": "version_id",
}


@bp.get("")
def list_regressions() -> Response:
    conn = db()
    page_num, page_size = page_args()
    repo = RegressionRepository(conn)
    filters = query_filters(FILTERS)
    page = repo.list(
        filters, keyword_of() or None, page_num=page_num, page_size=page_size,
        order_by=request.args.get("orderBy"), order=request.args.get("orderDir"),
    )
    payload = page_payload(page)
    rows = payload["list"]
    # 列表要显示「几张清单各跑到哪了」，一次聚合取数，不逐行查
    bulk = repo.stats_bulk([int(row.get("id") or 0) for row in rows])
    listed = []
    for row in rows:
        summary = regression_summary(row)
        summary.update(progress_of(bulk.get(int(row.get("id") or 0))))
        listed.append(summary)
    payload["list"] = listed
    attach_version_codes(conn, listed)
    return ok(payload)


@bp.get("/<pk>")
def get_regression(pk: str) -> Response:
    conn = db()
    repo = RegressionRepository(conn)
    detail = repo.get_detail(path_int(pk))
    if not detail:
        raise AppError(ErrorCode.RESOURCE_NOT_FOUND, "回归清单不存在")
    guard_project_scope(detail, scope_arg(), "回归清单")
    payload = regression_summary(detail)
    payload["items"] = [item_summary(row) for row in detail.get("items", [])]
    payload["stats"] = repo.stats_of(path_int(pk))
    payload["coverage"] = regression_service.coverage(payload["stats"])
    payload.update(progress_of(payload["stats"]))
    attach_version_codes(conn, [payload])
    return ok(payload)


@bp.post("")
def create_regression() -> Response:
    conn = db()
    data = body()
    new_id = regression_service.create_regression(
        conn,
        project_id=require_project(conn, require_int(data.get("projectId"), "projectId")),
        title=require_str(data.get("title"), "title", 200),
        change_scope=str(data.get("changeScope") or ""),
        affected_modules=str(data.get("affectedModules") or ""),
        version=str(data.get("version") or ""),
        version_id=optional_int(data.get("versionId"), "versionId"),
        risk_level=str(data.get("riskLevel") or "low"),
        content=str(data.get("content") or ""),
        source=str(data.get("source") or "manual"),
    )
    commit(conn)
    audit(conn, audit_service.AUDIT_ACTION_CREATE, audit_service.RESOURCE_REGRESSION,
          new_id, str(data.get("title") or ""), {})
    detail = RegressionRepository(conn).get_detail(new_id)
    payload = regression_summary(detail or {})
    attach_version_codes(conn, [payload])
    return ok(payload)


@bp.put("/<pk>")
def update_regression(pk: str) -> Response:
    conn = db()
    target = path_int(pk)
    data = body()
    row = RegressionRepository(conn).get(target)
    if not row:
        raise AppError(ErrorCode.RESOURCE_NOT_FOUND, "回归清单不存在")
    guard_project_scope(row, project_scope(data), "回归清单")
    detail = regression_service.update_regression(conn, target, data)
    commit(conn)
    audit(conn, audit_service.AUDIT_ACTION_UPDATE, audit_service.RESOURCE_REGRESSION,
          target, str(detail.get("title") or ""), {"fields": sorted(data.keys())})
    return ok(regression_summary(detail))


@bp.delete("/<pk>")
def delete_regression(pk: str) -> Response:
    conn = db()
    target = path_int(pk)
    repo = RegressionRepository(conn)
    row = repo.get(target)
    if not row:
        raise AppError(ErrorCode.RESOURCE_NOT_FOUND, "回归清单不存在")
    guard_project_scope(row, project_scope(), "回归清单")
    repo.soft_delete(target)
    commit(conn)
    audit(conn, audit_service.AUDIT_ACTION_DELETE, audit_service.RESOURCE_REGRESSION,
          target, str(row.get("title") or ""))
    return ok({"id": target, "deleted": True})


@bp.post("/<pk>/generate")
def generate_items(pk: str) -> Response:
    """用「回归清单」能力生成条目。"""
    conn = db()
    data = body()
    target = path_int(pk)
    _guard_regression(conn, target, data)
    profile_id = optional_int(data.get("profileId"), "profileId")
    result = regression_service.generate_items(conn, target, profile_id=profile_id)
    commit(conn)
    audit(conn, audit_service.AUDIT_ACTION_GENERATE, audit_service.RESOURCE_REGRESSION,
          target, "", {"created": result.get("created")})
    return ok(result)


@bp.post("/<pk>/items")
def add_item(pk: str) -> Response:
    conn = db()
    data = body()
    target = path_int(pk)
    _guard_regression(conn, target, data)
    item = regression_service.add_item(conn, target, data)
    commit(conn)
    audit(conn, audit_service.AUDIT_ACTION_CREATE, audit_service.RESOURCE_REGRESSION,
          target, str(item.get("title") or ""), {"itemId": item.get("id")})
    return ok(item)


@bp.put("/<pk>/items/<item_id>")
def update_item(pk: str, item_id: str) -> Response:
    conn = db()
    data = body()
    target = path_int(pk)
    _guard_regression(conn, target, data)
    item = regression_service.update_item(conn, target, path_int(item_id, "itemId"), data)
    commit(conn)
    audit(conn, audit_service.AUDIT_ACTION_UPDATE, audit_service.RESOURCE_REGRESSION,
          target, str(item.get("title") or ""), {"itemId": path_int(item_id, "itemId")})
    return ok(item)


@bp.delete("/<pk>/items/<item_id>")
def delete_item(pk: str, item_id: str) -> Response:
    conn = db()
    target = path_int(pk)
    _guard_regression(conn, target)
    result = regression_service.delete_item(conn, target, path_int(item_id, "itemId"))
    commit(conn)
    audit(conn, audit_service.AUDIT_ACTION_DELETE, audit_service.RESOURCE_REGRESSION,
          target, "", {"itemId": path_int(item_id, "itemId")})
    return ok(result)


@bp.post("/<pk>/execute")
def execute_items(pk: str) -> Response:
    """在线执行：自动条目由服务端真跑，手工条目批量回写且必须带证据。"""
    conn = db()
    data = body()
    results = data.get("results")
    if not isinstance(results, list) or not results:
        raise AppError(ErrorCode.PARAM_ERROR, "参数 results 必须是非空数组")
    target = path_int(pk)
    _guard_regression(conn, target, data)
    payload = regression_service.execute_items(
        conn, target, results,
        env_id=optional_int(data.get("envId"), "envId"),
        executed_by=str(data.get("executedBy") or "local")[:64],
    )
    commit(conn)
    audit(conn, audit_service.AUDIT_ACTION_UPDATE, audit_service.RESOURCE_REGRESSION,
          target, "", {"updated": len(payload.get("updated") or []),
                       "executed": len(payload.get("executed") or [])})
    return ok(payload)


@bp.get("/<pk>/items")
def list_items(pk: str) -> Response:
    conn = db()
    target = path_int(pk)
    if RegressionRepository(conn).get(target) is None:
        raise AppError(ErrorCode.RESOURCE_NOT_FOUND, "回归清单不存在")
    rows = attach_evidence_summaries(conn, RegressionItemRepository(conn).list_by_regression(target))
    return ok({"list": [item_summary(row) for row in rows]})


@bp.post("/<pk>/suggest-scope")
def suggest_scope(pk: str) -> Response:
    """按清单挂的版本汇总项目内事实，产出「变更范围」草稿（全程本地，不调模型）。"""
    conn = db()
    target = path_int(pk)
    _guard_regression(conn, target)
    result = regression_service.suggest_scope(conn, target)
    commit(conn)
    return ok(result)


@bp.post("/<pk>/generate-draft")
def generate_draft(pk: str) -> Response:
    """两段式第一步：只产出草稿，不动明细，采纳由 `/items/adopt` 决定。"""
    conn = db()
    data = body()
    target = path_int(pk)
    _guard_regression(conn, target, data)
    result = regression_service.draft_items(
        conn, target,
        profile_id=optional_int(data.get("profileId"), "profileId"),
        change_scope=data.get("changeScope") if "changeScope" in data else None,
        affected_modules=data.get("affectedModules") if "affectedModules" in data else None,
    )
    commit(conn)
    audit(conn, audit_service.AUDIT_ACTION_GENERATE, audit_service.RESOURCE_REGRESSION,
          target, "", {"draft": len(result.get("items") or []), "adopted": False})
    return ok(result)


@bp.post("/<pk>/items/adopt")
def adopt_items(pk: str) -> Response:
    """两段式第二步：把草稿写进明细，`append` 追加 / `replace` 覆盖。"""
    conn = db()
    data = body()
    target = path_int(pk)
    _guard_regression(conn, target, data)
    raw_items = data.get("items")
    if not isinstance(raw_items, list) or not raw_items:
        raise AppError(ErrorCode.PARAM_ERROR, "参数 items 必须是非空数组")
    result = regression_service.adopt_items(
        conn, target, raw_items,
        mode=str(data.get("mode") or regression_service.ADOPT_APPEND),
        output=str(data.get("output") or ""),
    )
    commit(conn)
    audit(conn, audit_service.AUDIT_ACTION_GENERATE, audit_service.RESOURCE_REGRESSION,
          target, "", {"adopted": result.get("created"), "mode": result.get("mode")})
    return ok(result)
