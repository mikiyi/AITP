"""MCP 原生 resources 与 prompts：URI 路由、提示词模板与外发上下文拼装。"""

from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path
from typing import Any

from .common import (
    McpError,
    _ensure_project_allowed,
    _int_arg,
    _rows,
    _scope_ids,
    _scoped_project,
    _text,
)
from .tools_read import get_case, list_projects, project_context, reports_get, run_summary

# --------------------------------------------------------------------------- resources / prompts

_PROMPT_DIR = Path(__file__).resolve().parents[3] / "prompts"

RESOURCE_TEMPLATES: list[dict[str, Any]] = [
    {"uriTemplate": "aitp://project/{id}/context", "name": "项目上下文",
     "description": "项目、版本、测试节点树、干系人与资产计数",
     "mimeType": "application/json"},
    {"uriTemplate": "aitp://case/{id}", "name": "测试用例",
     "description": "单条用例详情与步骤", "mimeType": "application/json"},
    {"uriTemplate": "aitp://run/{id}", "name": "测试轮次",
     "description": "轮次汇总与失败用例", "mimeType": "application/json"},
    {"uriTemplate": "aitp://report/{id}", "name": "测试报告",
     "description": "报告正文与分节内容", "mimeType": "application/json"},
    {"uriTemplate": "aitp://knowledge/{id}", "name": "知识条目",
     "description": "正式知识库条目的 Markdown 原文", "mimeType": "text/markdown"},
]

PROMPTS: list[dict[str, Any]] = [
    {"name": "requirement_review", "title": "需求评审",
     "description": "按 AITP 需求评审提示词检查需求可测性与缺失项",
     "file": "requirement-confirm.md",
     "arguments": [{"name": "requirementId", "description": "需求 ID", "required": True}]},
    {"name": "case_generation", "title": "用例生成",
     "description": "基于需求与测试点生成结构化测试用例",
     "file": "case-generation.md",
     "arguments": [
         {"name": "requirementId", "description": "需求 ID", "required": True},
         {"name": "count", "description": "期望条数（可选）", "required": False},
     ]},
    {"name": "failure_triage", "title": "失败归因",
     "description": "结合轮次失败用例给出归因与修复建议",
     "file": "bug-analysis.md",
     "arguments": [{"name": "runId", "description": "轮次 ID", "required": True}]},
    {"name": "regression_plan", "title": "回归清单",
     "description": "按项目上下文生成回归范围与回归点草稿",
     "file": "regression-generation.md",
     "arguments": [{"name": "projectId", "description": "项目 ID", "required": True}]},
]

_PROMPTS_BY_NAME: dict[str, dict[str, Any]] = {item["name"]: item for item in PROMPTS}


def resource_list(conn: sqlite3.Connection, scope: list[int] | None = None) -> list[dict[str, Any]]:
    allowed = _scope_ids(scope)
    where = " WHERE is_deleted = 0"
    params: list[Any] = []
    if allowed:
        where += f" AND id IN ({','.join('?' for _ in allowed)})"
        params.extend(allowed)
    projects = _rows(conn, f"SELECT id, name FROM biz_project{where} ORDER BY id DESC LIMIT 50", params)
    resources: list[dict[str, Any]] = [{
        "uri": "aitp://projects", "name": "AITP 项目列表",
        "description": "当前令牌可见项目", "mimeType": "application/json",
    }]
    resources.extend({
        "uri": f"aitp://project/{int(item['id'])}/context",
        "name": f"项目上下文：{item['name']}",
        "description": "项目、版本、测试节点树与资产计数",
        "mimeType": "application/json",
    } for item in projects)
    return resources


def read_resource(conn: sqlite3.Connection, uri: str,
                  scope: list[int] | None = None) -> dict[str, Any]:
    uri = str(uri or "").strip()
    if uri == "aitp://projects":
        data: Any = list_projects(conn, {"limit": 50}, scope)
        mime = "application/json"
    else:
        matched = re.fullmatch(r"aitp://project/(\d+)/context", uri)
        if matched:
            data = project_context(conn, {"projectId": int(matched.group(1))}, scope)
            mime = "application/json"
        else:
            matched = re.fullmatch(r"aitp://case/(\d+)", uri)
            if matched:
                data = get_case(conn, {"id": int(matched.group(1))}, scope)
                mime = "application/json"
            else:
                matched = re.fullmatch(r"aitp://run/(\d+)", uri)
                if matched:
                    data = run_summary(conn, {"runId": int(matched.group(1))}, scope)
                    mime = "application/json"
                else:
                    matched = re.fullmatch(r"aitp://report/(\d+)", uri)
                    if matched:
                        data = reports_get(conn, {"id": int(matched.group(1))}, scope)
                        mime = "application/json"
                    else:
                        matched = re.fullmatch(r"aitp://knowledge/(\d+)", uri)
                        if not matched:
                            raise McpError(f"未知资源 URI：{uri}")
                        article = conn.execute(
                            "SELECT id, title, content, category, project_id AS projectId,"
                            " updated_at AS updatedAt FROM biz_knowledge_article"
                            " WHERE id = ? AND is_deleted = 0",
                            (int(matched.group(1)),),
                        ).fetchone()
                        if article is None:
                            raise McpError(f"知识条目 {matched.group(1)} 不存在")
                        item = dict(article)
                        _ensure_project_allowed(item.get("projectId"), scope)
                        text = (f"# {item.get('title') or ''}\n\n"
                                f"> 分类：{item.get('category') or ''} · 更新：{item.get('updatedAt') or ''}\n\n"
                                f"{_text(item.get('content'), 12000)}")
                        return {"contents": [{"uri": uri, "mimeType": "text/markdown", "text": text}]}
    text = json.dumps(data, ensure_ascii=False)
    # JSON 资源不能截断，否则客户端拿到的是非法 JSON；字段级裁剪由各工具自己负责。
    return {"contents": [{"uri": uri, "mimeType": mime, "text": text}]}


def prompt_definitions() -> list[dict[str, Any]]:
    return [
        {"name": item["name"], "title": item["title"],
         "description": item["description"], "arguments": item["arguments"]}
        for item in PROMPTS
    ]


def _prompts_dir() -> Path:
    """优先跟随 AITP_PROMPTS_DIR；服务层被独立调用时回落到仓库默认目录。"""
    from flask import current_app

    try:
        configured = current_app.config.get("AITP_PROMPTS_DIR")
    except RuntimeError:
        configured = None
    return Path(str(configured)) if configured else _PROMPT_DIR


def get_prompt(conn: sqlite3.Connection, name: str, arguments: dict[str, Any] | None,
               scope: list[int] | None = None) -> dict[str, Any]:
    spec = _PROMPTS_BY_NAME.get(str(name or ""))
    if spec is None:
        raise McpError(f"未知提示词：{name}")
    args = arguments if isinstance(arguments, dict) else {}
    path = _prompts_dir() / str(spec["file"])
    if not path.is_file():
        raise McpError(f"提示词文件缺失：{spec['file']}")
    body = path.read_text(encoding="utf-8")
    context: list[str] = []

    if spec["name"] in ("requirement_review", "case_generation"):
        requirement_id = _int_arg(args, "requirementId", required=True)
        assert requirement_id is not None
        row = conn.execute(
            "SELECT project_id AS projectId, req_no AS reqNo, title, content"
            " FROM biz_requirement WHERE id = ? AND is_deleted = 0", (requirement_id,)
        ).fetchone()
        if row is None:
            raise McpError(f"需求 {requirement_id} 不存在")
        item = dict(row)
        _ensure_project_allowed(item.get("projectId"), scope)
        context.append(
            f"## 需求上下文\n- 编号：{item.get('reqNo') or ''}\n- 标题：{item.get('title') or ''}\n"
            f"- 正文：\n{_text(item.get('content'), 6000)}"
        )
        count = _int_arg(args, "count", minimum=1, maximum=50)
        if count:
            context.append(f"本次期望生成 {count} 条用例。")
    elif spec["name"] == "failure_triage":
        run_id = _int_arg(args, "runId", required=True)
        assert run_id is not None
        summary = run_summary(conn, {"runId": run_id}, scope)
        context.append("## 轮次上下文\n" + _text(json.dumps(summary, ensure_ascii=False), 6000))
    elif spec["name"] == "regression_plan":
        project_id = _scoped_project(args, scope, required=True)
        assert project_id is not None
        context.append("## 项目上下文\n" + _text(
            json.dumps(project_context(conn, {"projectId": project_id}, scope), ensure_ascii=False),
            6000,
        ))

    text = "\n\n".join(context + [body])
    return {"description": spec["description"], "messages": [{
        "role": "user",
        "content": {"type": "text", "text": text},
    }]}
