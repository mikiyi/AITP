"""项目干系人 API：项目与版本页的「项目干系人」子页签。"""

from __future__ import annotations

import re
from typing import Any

from flask import Blueprint, Response, request

from ..common.validators import optional_int, require_int
from ..envelope import ok
from ..errors import AppError, ErrorCode
from ..repositories.project_stakeholder_repo import ProjectStakeholderRepository
from ..services import audit_service
from .helpers import audit, body, commit, db, page_args, path_int, require_project

bp = Blueprint("project_stakeholders", __name__)

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
ENTITY_TYPES = ("internal", "external")
STATUSES = ("active", "left")


def _email_of(value: Any) -> str:
    text = str(value or "").strip()
    if text and not EMAIL_RE.match(text):
        raise AppError(ErrorCode.PARAM_ERROR, "邮箱格式不正确")
    return text


def _choice(value: Any, allowed: tuple[str, ...], default: str) -> str:
    text = str(value or "").strip()
    return text if text in allowed else default


def _to_public(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": row.get("id"),
        "projectId": row.get("project_id"),
        "projectName": row.get("projectName", ""),
        "name": row.get("name") or "",
        "roleTitle": row.get("role_title") or "",
        "entityType": row.get("entity_type") or "internal",
        "phone": row.get("phone") or "",
        "email": row.get("email") or "",
        "status": row.get("status") or "active",
        "remark": row.get("remark") or "",
        "createdAt": row.get("created_at"),
        "updatedAt": row.get("updated_at"),
    }


def _attach_project_names(conn: Any, rows: list[dict[str, Any]]) -> None:
    ids = sorted({int(row["project_id"]) for row in rows if row.get("project_id")})
    if not ids:
        return
    placeholders = ",".join("?" * len(ids))
    names = {
        int(row["id"]): row["name"]
        for row in conn.execute(
            f"SELECT id, name FROM biz_project WHERE id IN ({placeholders})", ids
        ).fetchall()
    }
    for row in rows:
        row["projectName"] = names.get(int(row.get("project_id") or 0), "")


@bp.get("")
def list_stakeholders() -> Response:
    conn = db()
    project_id = optional_int(request.args.get("projectId"), "projectId")
    keyword = str(request.args.get("keyword") or "").strip()
    page_num, page_size = page_args()
    repo = ProjectStakeholderRepository(conn)
    filters = {"project_id": project_id} if project_id else None
    page = repo.list(filters, keyword or None, page_num=page_num, page_size=page_size)
    _attach_project_names(conn, page.list)
    return ok({
        "list": [_to_public(row) for row in page.list],
        "total": page.total,
        "pageNum": page_num,
        "pageSize": page_size,
    })


@bp.post("")
def create_stakeholder() -> Response:
    conn = db()
    data = body()
    project_id = require_int(data.get("projectId"), "projectId")
    require_project(conn, project_id)
    repo = ProjectStakeholderRepository(conn)
    new_id = repo.insert({
        "project_id": project_id,
        "name": str(data.get("name") or "").strip(),
        "role_title": str(data.get("roleTitle") or "").strip(),
        "entity_type": _choice(data.get("entityType"), ENTITY_TYPES, "internal"),
        "phone": str(data.get("phone") or "").strip(),
        "email": _email_of(data.get("email")),
        "status": _choice(data.get("status"), STATUSES, "active"),
        "remark": str(data.get("remark") or "").strip(),
    })
    commit(conn)
    audit(conn, audit_service.AUDIT_ACTION_CREATE,
          audit_service.RESOURCE_PROJECT_STAKEHOLDER, new_id,
          str(data.get("name") or ""), {"projectId": project_id})
    row = repo.get(new_id) or {}
    _attach_project_names(conn, [row])
    return ok(_to_public(row))


@bp.put("/<pk>")
def update_stakeholder(pk: str) -> Response:
    conn = db()
    target = path_int(pk)
    repo = ProjectStakeholderRepository(conn)
    row = repo.get(target)
    if not row:
        raise AppError(ErrorCode.RESOURCE_NOT_FOUND, "项目干系人不存在")
    data = body()
    project_id = require_int(data.get("projectId", row.get("project_id")), "projectId")
    require_project(conn, project_id)
    repo.update(target, {
        "project_id": project_id,
        "name": str(data.get("name", row.get("name")) or "").strip(),
        "role_title": str(data.get("roleTitle", row.get("role_title")) or "").strip(),
        "entity_type": _choice(data.get("entityType", row.get("entity_type")),
                               ENTITY_TYPES, "internal"),
        "phone": str(data.get("phone", row.get("phone")) or "").strip(),
        "email": _email_of(data.get("email", row.get("email"))),
        "status": _choice(data.get("status", row.get("status")), STATUSES, "active"),
        "remark": str(data.get("remark", row.get("remark")) or "").strip(),
    })
    commit(conn)
    updated = repo.get(target) or row
    _attach_project_names(conn, [updated])
    audit(conn, audit_service.AUDIT_ACTION_UPDATE,
          audit_service.RESOURCE_PROJECT_STAKEHOLDER, target,
          str(updated.get("name") or ""), {"projectId": project_id})
    return ok(_to_public(updated))


@bp.delete("/<pk>")
def delete_stakeholder(pk: str) -> Response:
    conn = db()
    target = path_int(pk)
    repo = ProjectStakeholderRepository(conn)
    row = repo.get(target)
    if not row:
        raise AppError(ErrorCode.RESOURCE_NOT_FOUND, "项目干系人不存在")
    repo.soft_delete(target)
    commit(conn)
    audit(conn, audit_service.AUDIT_ACTION_DELETE,
          audit_service.RESOURCE_PROJECT_STAKEHOLDER, target,
          str(row.get("name") or ""), {"projectId": row.get("project_id")})
    return ok({"id": target, "deleted": True})
