"""MCP 低风险写入：缺陷草稿、知识草稿与待办，全部进入人工待审区。"""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from ...common.time_utils import utcnow_iso
from .. import audit_service
from .common import MAX_TEXT, McpError, _int_arg, _scope_ids, _scoped_project, _text

# --------------------------------------------------------------------------- 唯一写工具

def create_bug_draft(conn: sqlite3.Connection, args: dict[str, Any],
                     scope: list[int] | None = None) -> dict[str, Any]:
    """写操作只进待审区：外部 AI 不能直接创建正式缺陷。"""
    project_id = _scoped_project(args, scope, required=True)
    assert project_id is not None
    project = conn.execute(
        "SELECT name FROM biz_project WHERE id = ? AND is_deleted = 0", (project_id,)
    ).fetchone()
    if project is None:
        raise McpError(f"项目 {project_id} 不存在")
    title = str(args.get("title") or "").strip()
    if not title:
        raise McpError("title 不能为空")
    now = utcnow_iso()
    cursor = conn.execute("""
        INSERT INTO biz_bug_draft
            (project_id, source, source_ref, title, description, actual_result,
             severity, priority, bug_type, reporter, case_ids_json, status,
             created_at, updated_at, is_deleted)
        VALUES (?, 'mcp', ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?, 0)
    """, (
        project_id, _text(args.get("sourceRef"), 200), _text(title, 200),
        _text(args.get("description"), MAX_TEXT), _text(args.get("actualResult"), MAX_TEXT),
        _text(args.get("severity") or "P2", 20), _text(args.get("priority") or "P2", 20),
        _text(args.get("bugType") or "functional", 40),
        _text(args.get("reporter") or "MCP 客户端", 100),
        json.dumps(args.get("caseIds") or [], ensure_ascii=False), now, now,
    ))
    conn.commit()
    draft_id = int(cursor.lastrowid or 0)
    audit_service.record(
        conn, audit_service.AUDIT_ACTION_CREATE, audit_service.RESOURCE_BUG, None,
        _text(title, 200), {"draftId": draft_id, "source": "mcp", "status": "pending"},
    )
    conn.commit()
    return {
        "draftId": draft_id,
        "status": "pending",
        "message": "已进入缺陷待审区，需在 AITP「缺陷管理」中人工确认后才会创建正式缺陷",
    }


# --------------------------------------------------------------------------- 第 2 层：草稿 / 低风险写入

def knowledge_draft_create(conn: sqlite3.Connection, args: dict[str, Any],
                           scope: list[int] | None = None) -> dict[str, Any]:
    from ...repositories.knowledge_draft_repo import KnowledgeDraftRepository

    title = str(args.get("title") or "").strip()
    content = str(args.get("content") or "").strip()
    if not title:
        raise McpError("title 不能为空")
    if not content:
        raise McpError("content 不能为空")
    project_id = _scoped_project(args, scope)
    if project_id is None and _scope_ids(scope):
        raise McpError("该令牌限定了多个项目，请指定 projectId")
    draft_id = KnowledgeDraftRepository(conn).create_draft(
        _text(title, 200), _text(content, 20000),
        summary=_text(args.get("summary"), 500),
        category=_text(args.get("category"), 100),
        tags=_text(args.get("tags"), 200),
        module_id=_int_arg(args, "moduleId"),
        project_id=project_id,
        source_type="manual",
        ref_type="mcp",
        ref_label=_text(args.get("sourceRef"), 200),
        producer="mcp",
    )
    conn.commit()
    audit_service.record(
        conn, audit_service.AUDIT_ACTION_CREATE, audit_service.RESOURCE_KNOWLEDGE_DRAFT,
        int(draft_id), _text(title, 200), {"source": "mcp", "producer": "mcp"},
    )
    conn.commit()
    return {"draftId": int(draft_id), "status": "pending",
            "message": "已进入知识待审池，需在 AITP「知识库」中人工审核后才进入正式库"}


def todo_create(conn: sqlite3.Connection, args: dict[str, Any],
                scope: list[int] | None = None) -> dict[str, Any]:
    from .. import todo_service

    project_id = _scoped_project(args, scope)
    if project_id is None and _scope_ids(scope):
        raise McpError("该令牌限定了多个项目，请指定 projectId")
    data: dict[str, Any] = {}
    for key in ("title", "description", "priority", "dueDate", "category", "tags"):
        if args.get(key) not in (None, ""):
            data[key] = args.get(key)
    if project_id is not None:
        data["projectId"] = project_id
    todo = todo_service.create_todo(conn, data)
    conn.commit()
    todo_id = int(todo.get("id") or 0)
    audit_service.record(
        conn, audit_service.AUDIT_ACTION_CREATE, audit_service.RESOURCE_TODO,
        todo_id, _text(todo.get("title"), 200),
        {"todoNo": todo.get("todo_no") or todo.get("todoNo") or "", "source": "mcp"},
    )
    conn.commit()
    return {"todoId": todo.get("id"),
            "todoNo": todo.get("todo_no") or todo.get("todoNo") or "",
            "status": todo.get("status") or ""}
