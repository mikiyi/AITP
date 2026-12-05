"""四级模块树 API：项目 → 角色1 → 角色2 → …（层级数量由「层级角色名」配置决定）。"""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from flask import Blueprint, Response, request

from ..ai.capability_codes import BINDABLE_CAPABILITIES, label_of
from ..common.time_utils import utcnow_iso
from ..common.validators import optional_int, optional_str, require_int, require_str
from ..envelope import ok
from ..errors import AppError, ErrorCode
from ..repositories.module_repo import (
    NODE_TYPES,
    ModuleCapabilityRepository,
    ModuleRepository,
    module_role_capabilities,
    module_role_label,
    module_role_names,
    role_capability_defaults,
)
from ..repositories.project_repo import ProjectRepository
from ..repositories.sys_config_repo import SysConfigRepository
from ..services import audit_service
from .helpers import (
    audit,
    body,
    check_ref_project,
    commit,
    db,
    guard_project_scope,
    path_int,
    project_scope,
    require_project,
    scope_arg,
)

bp = Blueprint("modules", __name__)


def _to_public(node: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": node.get("id"),
        "projectId": node.get("project_id"),
        "parentId": node.get("parent_id"),
        "nodeType": node.get("node_type"),
        "name": node.get("name"),
        "code": node.get("code"),
        "description": node.get("description"),
        "sortOrder": node.get("sort_order"),
        "status": node.get("status"),
        "depth": node.get("depth"),
        "path": node.get("path"),
        "references": node.get("references"),
        "children": node.get("children", []),
        "createdAt": node.get("created_at"),
        "updatedAt": node.get("updated_at"),
    }


def _project_name(conn: sqlite3.Connection, project_id: int) -> str:
    row = ProjectRepository(conn).get(project_id)
    return str(row.get("name", "") or "") if row else ""


def _public_tree(node: dict[str, Any]) -> dict[str, Any]:
    public = _to_public(node)
    public["children"] = [_public_tree(child) for child in node.get("children", [])]
    return public


#: 层级角色按深度顺推：角色名来自 module.default_types 配置
def _default_node_type(repo: ModuleRepository, parent_id: int | None) -> str:
    roles = module_role_names(repo.conn)
    if parent_id is None:
        return roles[0]
    parent = repo.get_node(parent_id)
    if not parent:
        return roles[0]
    depth = len(repo.path_of(parent_id))
    return roles[min(depth, len(roles) - 1)]


@bp.get("/tree")
def module_tree() -> Response:
    conn = db()
    project_id = require_int(request.args.get("projectId"), "projectId")
    if not ProjectRepository(conn).get(project_id):
        raise AppError(ErrorCode.RESOURCE_NOT_FOUND, "项目不存在")
    tree = ModuleRepository(conn).tree(project_id, _project_name(conn, project_id))
    return ok({"projectId": project_id, "tree": [_public_tree(node) for node in tree]})


@bp.get("/options")
def module_options() -> Response:
    conn = db()
    project_id = require_int(request.args.get("projectId"), "projectId")
    leaf_only = request.args.get("all", "").strip().lower() not in {"1", "true", "yes"}
    options = ModuleRepository(conn).feature_options(project_id, leaf_only=leaf_only)
    return ok([
        {
            "id": item["id"],
            "name": item["name"],
            "nodeType": item["nodeType"],
            "projectId": item["projectId"],
            "path": item["path"],
        }
        for item in options
    ])


@bp.get("/role-capabilities")
def get_role_capabilities() -> Response:
    """层级角色级全局能力：节点未单独配置时按角色配置生效。"""
    conn = db()
    roles = module_role_names(conn)
    bindings = module_role_capabilities(conn)
    defaults = role_capability_defaults()
    return ok({
        "roles": [
            {"role": role, "label": module_role_label(role)}
            for role in roles
        ],
        # 没显式配置过的角色返回默认全开；显式保存过（含空数组）按保存值返回
        "bindings": {role: bindings.get(role, defaults) for role in roles},
    })


@bp.put("/role-capabilities")
def set_role_capabilities() -> Response:
    conn = db()
    data = body()
    raw = data.get("bindings")
    if not isinstance(raw, dict):
        raise AppError(ErrorCode.PARAM_ERROR, "bindings 必须是对象")
    roles = module_role_names(conn)
    cleaned: dict[str, list[str]] = {}
    for role, values in raw.items():
        role_name = str(role)
        if role_name not in roles:
            raise AppError(ErrorCode.PARAM_ERROR, f"未知层级角色：{role_name}")
        if not isinstance(values, list):
            raise AppError(ErrorCode.PARAM_ERROR, f"角色 {role_name} 的能力必须是数组")
        picked: list[str] = []
        for value in values:
            capability = str(value)
            if capability not in BINDABLE_CAPABILITIES:
                raise AppError(ErrorCode.PARAM_ERROR, f"未知能力：{capability}")
            if capability not in picked:
                picked.append(capability)
        cleaned[role_name] = picked
    payload = {role: cleaned.get(role, []) for role in roles}
    SysConfigRepository(conn).set_value(
        "module.role_capabilities",
        json.dumps(payload, ensure_ascii=False, sort_keys=True),
        "json",
        "层级角色级全局 AI 能力（节点单独配置优先）",
    )
    commit(conn)
    audit(conn, audit_service.AUDIT_ACTION_UPDATE, audit_service.RESOURCE_MODULE_CAPABILITY,
          None, "层级角色AI能力", {"roles": list(payload.keys())})
    return ok({"roles": [{"role": role, "label": module_role_label(role)} for role in roles],
               "bindings": payload})


@bp.get("/<pk>")
def get_module(pk: str) -> Response:
    conn = db()
    repo = ModuleRepository(conn)
    target = path_int(pk)
    node = repo.get_node(target)
    if not node:
        raise AppError(ErrorCode.RESOURCE_NOT_FOUND, "模块节点不存在")
    guard_project_scope(node, scope_arg(), "模块节点")
    chain = repo.path_of(target)
    # 与 tree() 保持同一套层级口径：模块=1、子模块=2、功能=3
    node["depth"] = max(1, len(chain))
    node["path"] = repo.path_text(target, _project_name(conn, node["project_id"]))
    node["references"] = repo.reference_counts(target)
    return ok(_to_public(node))


@bp.post("")
def create_module() -> Response:
    conn = db()
    data = body()
    project_id = require_int(data.get("projectId"), "projectId")
    name = require_str(data.get("name"), "name", 200)
    parent_id = data.get("parentId")
    if parent_id in (None, ""):
        parent_id = None
    else:
        parent_id = require_int(parent_id, "parentId")
    require_project(conn, project_id)

    repo = ModuleRepository(conn)
    if data.get("nodeType") in (None, ""):
        # 未显式选层级时按父级顺推，避免整棵树都落第一层
        node_type = _default_node_type(repo, parent_id)
    else:
        node_type = str(data.get("nodeType") or "").strip()
        if node_type not in module_role_names(conn) and node_type not in NODE_TYPES:
            raise AppError(ErrorCode.PARAM_ERROR, f"节点角色非法：{node_type}")
    new_id = repo.create_node(
        project_id,
        name,
        node_type=node_type,
        parent_id=parent_id,
        description=optional_str(data.get("description"), "description", 2000),
        code=optional_str(data.get("code"), "code", 64),
    )
    commit(conn)
    audit(conn, audit_service.AUDIT_ACTION_CREATE, audit_service.RESOURCE_MODULE, new_id, name,
          {"nodeType": node_type, "parentId": parent_id})
    return ok(_to_public(repo.get_node(new_id) or {}))


@bp.put("/<pk>")
def update_module(pk: str) -> Response:
    conn = db()
    repo = ModuleRepository(conn)
    target = path_int(pk)
    node = repo.get_node(target)
    if not node:
        raise AppError(ErrorCode.RESOURCE_NOT_FOUND, "模块节点不存在")
    data = body()
    guard_project_scope(node, project_scope(data), "功能点")
    payload: dict[str, Any] = {}
    if "name" in data:
        payload["name"] = require_str(data["name"], "name", 200)
    if "nodeType" in data:
        node_type = str(data.get("nodeType") or "").strip()
        if node_type not in module_role_names(conn) and node_type not in NODE_TYPES:
            raise AppError(ErrorCode.PARAM_ERROR, f"节点角色非法：{node_type}")
        payload["node_type"] = node_type
    if "description" in data:
        payload["description"] = optional_str(data["description"], "description", 2000)
    if "code" in data:
        payload["code"] = optional_str(data["code"], "code", 64)
    if "sortOrder" in data and data["sortOrder"] not in (None, ""):
        payload["sort_order"] = require_int(data["sortOrder"], "sortOrder")
    repo.update(target, payload)
    commit(conn)
    audit(conn, audit_service.AUDIT_ACTION_UPDATE, audit_service.RESOURCE_MODULE, target,
          str(payload.get("name", node.get("name", "")) or ""), {"fields": sorted(payload.keys())})
    return ok(_to_public(repo.get_node(target) or {}))


@bp.post("/<pk>/move")
def move_module(pk: str) -> Response:
    conn = db()
    repo = ModuleRepository(conn)
    target = path_int(pk)
    node = repo.get_node(target)
    if not node:
        raise AppError(ErrorCode.RESOURCE_NOT_FOUND, "模块节点不存在")
    data = body()
    project_id = project_scope(data)
    guard_project_scope(node, project_id, "功能点")
    raw_parent = data.get("parentId")
    new_parent = None if raw_parent in (None, "") else check_ref_project(
        conn, "biz_module", raw_parent, project_id, "父功能点", "parentId",
    )
    repo.move_node(target, new_parent)
    commit(conn)
    audit(conn, audit_service.AUDIT_ACTION_UPDATE, audit_service.RESOURCE_MODULE, target,
          "", {"movedTo": new_parent})
    node = repo.get_node(target) or {}
    node["path"] = repo.path_text(target, _project_name(conn, node.get("project_id", 0)))
    return ok(_to_public(node))


@bp.post("/batch-delete")
def batch_delete_modules() -> Response:
    """批量删除测试点（含空下级）；任一子树仍挂用例/缺陷/知识时整批不删。"""
    conn = db()
    data = body()
    project_id = require_int(data.get("projectId"), "projectId")
    require_project(conn, project_id)
    raw_ids = data.get("ids")
    if not isinstance(raw_ids, list) or not raw_ids:
        raise AppError(ErrorCode.PARAM_ERROR, "ids 必须是非空数组")
    selected: list[int] = []
    for raw in raw_ids:
        node_id = require_int(raw, "ids")
        if node_id not in selected:
            selected.append(node_id)

    repo = ModuleRepository(conn)
    # 选中的子孙节点并入其祖先处理，避免重复统计
    roots = [
        node_id for node_id in selected
        if not any(node_id != other and repo.is_descendant(node_id, other) for other in selected)
    ]
    blocked: list[dict[str, Any]] = []
    all_ids: list[int] = []
    for root in roots:
        node = repo.get_node(root)
        if not node:
            raise AppError(ErrorCode.RESOURCE_NOT_FOUND, "测试点不存在")
        if int(node["project_id"]) != project_id:
            raise AppError(ErrorCode.PARAM_ERROR, "选中的测试点不属于当前项目")
        sub_ids = repo.subtree_ids(root)
        counts = repo.subtree_reference_counts(sub_ids)
        all_ids.extend(sub_ids)
        if any(counts.values()):
            blocked.append({
                "id": root,
                "name": node.get("name"),
                "path": repo.path_text(root),
                "nodes": len(sub_ids),
                "references": counts,
            })
    if blocked:
        names = "、".join(f"「{item['name']}」" for item in blocked[:3])
        suffix = "等" if len(blocked) > 3 else ""
        raise AppError(
            ErrorCode.RESOURCE_REFERENCED,
            f"选中范围中 {len(blocked)} 棵子树仍挂有数据（{names}{suffix}），"
            "本次未删除任何节点，请先处理后重试",
            {"blocked": blocked},
        )
    repo.purge_subtrees(all_ids)
    commit(conn)
    deleted = len(set(all_ids))
    audit(conn, audit_service.AUDIT_ACTION_DELETE, audit_service.RESOURCE_MODULE, None,
          "", {"roots": len(roots), "nodes": deleted})
    return ok({"roots": len(roots), "deleted": deleted})


@bp.delete("/<pk>")
def delete_module(pk: str) -> Response:
    conn = db()
    repo = ModuleRepository(conn)
    target = path_int(pk)
    node = repo.get_node(target)
    if not node:
        raise AppError(ErrorCode.RESOURCE_NOT_FOUND, "模块节点不存在")
    guard_project_scope(node, project_scope(), "功能点")
    deleted = repo.delete_node(target)
    commit(conn)
    audit(conn, audit_service.AUDIT_ACTION_DELETE, audit_service.RESOURCE_MODULE, target,
          node.get("name", ""), {"nodes": deleted})
    return ok({"id": target, "deleted": True, "nodes": deleted})


@bp.post("/auto-create")
def auto_create_from_requirements() -> Response:
    """按「项目(+版本)」需求的建议功能点路径补全功能点树；只追加，不覆盖已有节点。"""
    conn = db()
    data = body()
    project_id = require_int(data.get("projectId"), "projectId")
    require_project(conn, project_id)
    version_id = optional_int(data.get("versionId"), "versionId")
    if version_id is not None:
        check_ref_project(conn, "biz_project_version", version_id, project_id, "项目版本", "versionId")

    repo = ModuleRepository(conn)
    # 现有节点按 (父, 名称小写) 建索引：同父同名直接复用，绝不覆盖或重建
    index: dict[tuple[int | None, str], int] = {}
    for row in repo.list_all(project_id):
        pid = int(row["parent_id"]) if row.get("parent_id") else None
        index[(pid, str(row.get("name") or "").strip().lower())] = int(row["id"])

    sql = "SELECT id, title, tags, module_id, source FROM biz_requirement WHERE project_id = ? AND is_deleted = 0"
    params: list[Any] = [project_id]
    if version_id is not None:
        sql += " AND version_id = ?"
        params.append(int(version_id))
    requirements = conn.execute(sql, params).fetchall()

    levels = module_role_names(conn)
    created = 0
    linked = 0
    skipped = 0
    for req in requirements:
        if req["module_id"]:
            skipped += 1  # 已有测试节点归属，跳过不覆盖
            continue
        path = str(req["tags"] or "").strip()
        segments = [seg.strip() for seg in path.split("/") if seg.strip()][:len(levels)]
        if not segments:
            # 没有「建议功能点」路径（tags 为空）：用需求标题兜底建一个测试点
            title = str(req["title"] or "").strip()
            if not title:
                skipped += 1
                continue
            segments = [title[:200]]
        elif len(segments) == 1 and str(req["source"] or "") != "ai":
            title = str(req["title"] or "").strip()
            if not title:
                skipped += 1
                continue
            segments.append(title[:200])
        parent: int | None = None
        for depth, seg in enumerate(segments):
            key = (parent, seg.lower())
            node_id = index.get(key)
            if node_id is None:
                node_id = repo.create_node(
                    project_id,
                    seg,
                    node_type=levels[min(depth, len(levels) - 1)],
                    parent_id=parent,
                )
                index[key] = node_id
                created += 1
            parent = node_id
        if parent is not None:
            conn.execute(
                "UPDATE biz_requirement SET module_id = ?, updated_at = ?"
                " WHERE id = ? AND module_id IS NULL",
                (parent, utcnow_iso(), int(req["id"])),
            )
            linked += 1
    commit(conn)
    audit(conn, audit_service.AUDIT_ACTION_CREATE, audit_service.RESOURCE_MODULE, None,
          "按需求自动创建功能点", {"created": created, "linked": linked, "skipped": skipped})
    return ok({"created": created, "linked": linked, "skipped": skipped, "total": len(requirements)})


@bp.get("/<pk>/capabilities")
def get_capabilities(pk: str) -> Response:
    conn = db()
    repo = ModuleRepository(conn)
    target = path_int(pk)
    if not repo.get_node(target):
        raise AppError(ErrorCode.RESOURCE_NOT_FOUND, "模块节点不存在")
    bindings = ModuleCapabilityRepository(conn).list_by_module(target)
    return ok({
        "moduleId": target,
        "capabilities": [
            {
                "capability": item["capability"],
                "label": label_of(item["capability"]),
                "promptCode": item.get("prompt_code"),
                "enabled": bool(item.get("enabled")),
                "config": item.get("config") or {},
            }
            for item in bindings
        ],
    })


@bp.put("/<pk>/capabilities")
def set_capabilities(pk: str) -> Response:
    conn = db()
    module_repo = ModuleRepository(conn)
    target = path_int(pk)
    node = module_repo.get_node(target)
    if not node:
        raise AppError(ErrorCode.RESOURCE_NOT_FOUND, "模块节点不存在")

    data = body()
    guard_project_scope(node, project_scope(data), "功能点")
    items = data.get("capabilities")
    if not isinstance(items, list):
        raise AppError(ErrorCode.PARAM_ERROR, "capabilities 必须是数组")

    cap_repo = ModuleCapabilityRepository(conn)
    for item in items:
        if not isinstance(item, dict):
            raise AppError(ErrorCode.PARAM_ERROR, "capabilities 元素必须是对象")
        capability = require_str(item.get("capability"), "capability", 64)
        if capability not in BINDABLE_CAPABILITIES:
            raise AppError(ErrorCode.PARAM_ERROR, f"未知能力：{capability}")
        prompt_code = optional_str(item.get("promptCode"), "promptCode", 120) or None
        config = item.get("config")
        if config is not None and not isinstance(config, dict):
            raise AppError(ErrorCode.PARAM_ERROR, "config 必须是对象")
        cap_repo.set_binding(
            target,
            capability,
            enabled=bool(item.get("enabled", True)),
            prompt_code=prompt_code,
            config=config,
        )
    commit(conn)
    audit(conn, audit_service.AUDIT_ACTION_UPDATE, audit_service.RESOURCE_MODULE_CAPABILITY,
          target, "", {"count": len(items)})
    return ok({"moduleId": target, "updated": len(items)})
