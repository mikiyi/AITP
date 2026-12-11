"""MCP 工具注册表：JSON Schema、注解推断、分发入口与类型查询。"""

from __future__ import annotations

from typing import Any, Callable

from .common import MAX_ROWS, McpError, _EXEC_CONTEXT, _validate_args
from .tools_execute import automation_run, pipeline_start, scenarios_run, schedules_trigger
from .tools_read import (
    case_impact,
    environments_list,
    failure_clusters,
    get_case,
    knowledge_search,
    exploratory_sessions,
    plans_list,
    project_context,
    quality_dashboard,
    recent_runs,
    release_gates_list,
    reports_get,
    reports_list,
    requirements_get,
    run_summary,
    runs_cases,
    search_bugs,
    search_cases,
    search_requirements,
    traceability_matrix,
    uiheal_events,
    automation_scripts,
    list_projects,
    cases_dedup,
)
from .tools_write import create_bug_draft, knowledge_draft_create, todo_create

_PROJECT_PROP = {
    "type": "integer",
    "description": "项目 ID；令牌只绑定一个项目时可省略，传未授权项目会被拒绝",
}
_KEYWORD_PROP = {"type": "string", "description": "标题/编号模糊匹配关键字"}
_LIMIT_PROP = {
    "type": "integer", "minimum": 1, "maximum": MAX_ROWS,
    "description": "单页条数，默认 20，最大 50",
}
_OFFSET_PROP = {"type": "integer", "minimum": 0, "description": "跳过条数，用于翻页"}


TOOLS: list[dict[str, Any]] = [
    {
        "name": "projects.list",
        "description": "列出 AITP 项目（只读；受令牌项目作用域约束）",
        "inputSchema": {
            "type": "object",
            "properties": {"limit": _LIMIT_PROP, "offset": _OFFSET_PROP},
            "additionalProperties": False,
        },
        "handler": list_projects,
        "kind": "read",
    },
    {
        "name": "cases.search",
        "description": "按项目/关键字检索测试用例（只读，支持分页）",
        "inputSchema": {
            "type": "object",
            "properties": {
                "projectId": _PROJECT_PROP, "keyword": _KEYWORD_PROP,
                "limit": _LIMIT_PROP, "offset": _OFFSET_PROP,
            },
            "additionalProperties": False,
        },
        "handler": search_cases,
        "kind": "read",
    },
    {
        "name": "cases.get",
        "description": "读取单条测试用例详情（只读）",
        "inputSchema": {
            "type": "object",
            "properties": {"id": {"type": "integer", "description": "用例 ID"}},
            "required": ["id"],
            "additionalProperties": False,
        },
        "handler": get_case,
        "kind": "read",
    },
    {
        "name": "requirements.search",
        "description": "检索需求（只读，支持分页）",
        "inputSchema": {
            "type": "object",
            "properties": {
                "projectId": _PROJECT_PROP, "keyword": _KEYWORD_PROP,
                "limit": _LIMIT_PROP, "offset": _OFFSET_PROP,
            },
            "additionalProperties": False,
        },
        "handler": search_requirements,
        "kind": "read",
    },
    {
        "name": "runs.recent",
        "description": "列出最近的测试轮次（只读，支持分页）",
        "inputSchema": {
            "type": "object",
            "properties": {
                "projectId": _PROJECT_PROP, "limit": _LIMIT_PROP, "offset": _OFFSET_PROP,
            },
            "additionalProperties": False,
        },
        "handler": recent_runs,
        "kind": "read",
    },
    {
        "name": "runs.summary",
        "description": "读取轮次汇总与失败用例（只读）",
        "inputSchema": {
            "type": "object",
            "properties": {"runId": {"type": "integer", "description": "轮次 ID"}},
            "required": ["runId"],
            "additionalProperties": False,
        },
        "handler": run_summary,
        "kind": "read",
    },
    {
        "name": "bugs.search",
        "description": "检索正式缺陷（只读，支持分页）",
        "inputSchema": {
            "type": "object",
            "properties": {
                "projectId": _PROJECT_PROP,
                "status": {"type": "string", "description": "缺陷状态精确匹配"},
                "keyword": _KEYWORD_PROP,
                "limit": _LIMIT_PROP, "offset": _OFFSET_PROP,
            },
            "additionalProperties": False,
        },
        "handler": search_bugs,
        "kind": "read",
    },
    {
        "name": "insights.failure_clusters",
        "description": "跨轮次失败聚类（只读）",
        "inputSchema": {
            "type": "object",
            "properties": {
                "projectId": _PROJECT_PROP,
                "rounds": {"type": "integer", "minimum": 1, "maximum": 20,
                           "description": "回看最近多少轮，默认 5"},
            },
            "additionalProperties": False,
        },
        "handler": failure_clusters,
        "kind": "read",
    },
    {
        "name": "insights.case_impact",
        "description": "按用例/需求计算依赖影响面（只读）",
        "inputSchema": {
            "type": "object",
            "properties": {
                "projectId": _PROJECT_PROP,
                "caseIds": {"type": "array", "items": {"type": "integer"},
                            "description": "变更用例 ID 列表"},
                "requirementIds": {"type": "array", "items": {"type": "integer"},
                                   "description": "变更需求 ID 列表"},
            },
            "additionalProperties": False,
        },
        "handler": case_impact,
        "kind": "read",
    },
    {
        "name": "bugs.draft.create",
        "description": "提交缺陷草稿（写入待审区，人工确认后才创建正式缺陷）",
        "inputSchema": {
            "type": "object",
            "properties": {
                "projectId": _PROJECT_PROP,
                "title": {"type": "string", "description": "缺陷标题（必填）"},
                "description": {"type": "string", "description": "复现步骤与说明"},
                "actualResult": {"type": "string", "description": "实际结果"},
                "severity": {"type": "string", "description": "严重级别，默认 P2"},
                "priority": {"type": "string", "description": "优先级，默认 P2"},
                "bugType": {"type": "string", "description": "缺陷类型，默认 functional"},
                "reporter": {"type": "string", "description": "报告人/客户端标识"},
                "sourceRef": {"type": "string", "description": "外部来源引用"},
                "caseIds": {"type": "array", "items": {"type": "integer"},
                            "description": "关联用例 ID"},
            },
            "required": ["title"],
            "additionalProperties": False,
        },
        "handler": create_bug_draft,
        "kind": "write",
    },
    {
        "name": "projects.context",
        "description": "读取项目上下文：版本、测试节点树、干系人与资产计数（只读）",
        "inputSchema": {
            "type": "object",
            "properties": {"projectId": _PROJECT_PROP},
            "additionalProperties": False,
        },
        "handler": project_context,
        "kind": "read",
    },
    {
        "name": "requirements.get",
        "description": "读取单条需求详情与关联用例（只读）",
        "inputSchema": {
            "type": "object",
            "properties": {"id": {"type": "integer", "description": "需求 ID"}},
            "required": ["id"],
            "additionalProperties": False,
        },
        "handler": requirements_get,
        "kind": "read",
    },
    {
        "name": "traceability.matrix",
        "description": "需求-用例-执行结果覆盖矩阵（只读）",
        "inputSchema": {
            "type": "object",
            "properties": {
                "projectId": _PROJECT_PROP,
                "versionId": {"type": "integer", "description": "可选：只看某版本"},
                "runId": {"type": "integer", "description": "可选：按某轮次冻结结果统计"},
            },
            "additionalProperties": False,
        },
        "handler": traceability_matrix,
        "kind": "read",
    },
    {
        "name": "plans.list",
        "description": "列出测试计划（只读，支持分页）",
        "inputSchema": {
            "type": "object",
            "properties": {
                "projectId": _PROJECT_PROP, "limit": _LIMIT_PROP, "offset": _OFFSET_PROP,
            },
            "additionalProperties": False,
        },
        "handler": plans_list,
        "kind": "read",
    },
    {
        "name": "runs.cases",
        "description": "读取轮次逐用例结果与证据引用（只读，支持结果过滤与分页）",
        "inputSchema": {
            "type": "object",
            "properties": {
                "runId": {"type": "integer", "description": "轮次 ID"},
                "result": {"type": "string", "description": "可选：passed/failed/blocked/skipped/not_executed"},
                "limit": _LIMIT_PROP, "offset": _OFFSET_PROP,
            },
            "required": ["runId"],
            "additionalProperties": False,
        },
        "handler": runs_cases,
        "kind": "read",
    },
    {
        "name": "reports.list",
        "description": "列出测试报告（只读，支持分页）",
        "inputSchema": {
            "type": "object",
            "properties": {
                "projectId": _PROJECT_PROP, "limit": _LIMIT_PROP, "offset": _OFFSET_PROP,
            },
            "additionalProperties": False,
        },
        "handler": reports_list,
        "kind": "read",
    },
    {
        "name": "reports.get",
        "description": "读取报告正文与分节内容（只读）",
        "inputSchema": {
            "type": "object",
            "properties": {"id": {"type": "integer", "description": "报告 ID"}},
            "required": ["id"],
            "additionalProperties": False,
        },
        "handler": reports_get,
        "kind": "read",
    },
    {
        "name": "knowledge.search",
        "description": "全文检索正式知识库（只读，按项目作用域过滤）",
        "inputSchema": {
            "type": "object",
            "properties": {
                "keyword": {"type": "string", "description": "检索关键字"},
                "projectId": _PROJECT_PROP,
                "limit": _LIMIT_PROP, "offset": _OFFSET_PROP,
            },
            "required": ["keyword"],
            "additionalProperties": False,
        },
        "handler": knowledge_search,
        "kind": "read",
    },
    {
        "name": "environments.list",
        "description": "列出测试环境与应用服务器（只读，绝不返回数据库口令）",
        "inputSchema": {
            "type": "object",
            "properties": {"limit": _LIMIT_PROP, "offset": _OFFSET_PROP},
            "additionalProperties": False,
        },
        "handler": environments_list,
        "kind": "read",
    },
    {
        "name": "automation.scripts",
        "description": "列出 Web/App/接口/性能自动化脚本（只读）",
        "inputSchema": {
            "type": "object",
            "properties": {
                "projectId": _PROJECT_PROP,
                "category": {"type": "string", "description": "可选：web/app/api/performance/db"},
                "limit": _LIMIT_PROP, "offset": _OFFSET_PROP,
            },
            "additionalProperties": False,
        },
        "handler": automation_scripts,
        "kind": "read",
    },
    {
        "name": "exploratory.sessions",
        "description": "列出 Web 探索性测试会话与异常/草稿计数（只读）",
        "inputSchema": {
            "type": "object",
            "properties": {
                "projectId": _PROJECT_PROP,
                "status": {"type": "string", "description": "可选：draft/queued/running/done/failed/cancelled"},
                "limit": _LIMIT_PROP, "offset": _OFFSET_PROP,
            },
            "additionalProperties": False,
        },
        "handler": exploratory_sessions,
        "kind": "read",
    },
    {
        "name": "uiheal.events",
        "description": "列出 UI 自愈事件与候选定位器（只读）",
        "inputSchema": {
            "type": "object",
            "properties": {
                "projectId": _PROJECT_PROP,
                "status": {"type": "string", "description": "可选事件状态"},
                "limit": _LIMIT_PROP, "offset": _OFFSET_PROP,
            },
            "additionalProperties": False,
        },
        "handler": uiheal_events,
        "kind": "read",
    },
    {
        "name": "release_gates.list",
        "description": "列出发布准入结论（只读）",
        "inputSchema": {
            "type": "object",
            "properties": {
                "projectId": _PROJECT_PROP, "limit": _LIMIT_PROP, "offset": _OFFSET_PROP,
            },
            "additionalProperties": False,
        },
        "handler": release_gates_list,
        "kind": "read",
    },
    {
        "name": "quality.dashboard",
        "description": "质量看板：需求/用例/缺陷/轮次/计划/报告计数（只读）",
        "inputSchema": {
            "type": "object",
            "properties": {"projectId": _PROJECT_PROP},
            "additionalProperties": False,
        },
        "handler": quality_dashboard,
        "kind": "read",
    },
    {
        "name": "knowledge.draft.create",
        "description": "提交知识草稿到待审池（人工审核后才进正式库）",
        "inputSchema": {
            "type": "object",
            "properties": {
                "projectId": _PROJECT_PROP,
                "title": {"type": "string", "description": "标题（必填）"},
                "content": {"type": "string", "description": "Markdown 正文（必填）"},
                "summary": {"type": "string", "description": "摘要"},
                "category": {"type": "string", "description": "分类"},
                "tags": {"type": "string", "description": "标签，逗号分隔"},
                "moduleId": {"type": "integer", "description": "可选：挂到测试节点"},
                "sourceRef": {"type": "string", "description": "外部来源引用"},
            },
            "required": ["title", "content"],
            "additionalProperties": False,
        },
        "handler": knowledge_draft_create,
        "kind": "write",
    },
    {
        "name": "todo.create",
        "description": "创建本机待办（低风险直写，需开启写权限）",
        "inputSchema": {
            "type": "object",
            "properties": {
                "title": {"type": "string", "description": "待办标题（必填）"},
                "description": {"type": "string", "description": "说明"},
                "priority": {"type": "string", "description": "low/medium/high/urgent，默认 medium"},
                "dueDate": {"type": "string", "description": "到期日 YYYY-MM-DD"},
                "projectId": _PROJECT_PROP,
                "category": {"type": "string", "description": "分类"},
                "tags": {"type": "string", "description": "标签"},
            },
            "required": ["title"],
            "additionalProperties": False,
        },
        "handler": todo_create,
        "kind": "write",
    },
    {
        "name": "automation.run",
        "description": "按脚本 ID 触发自动化执行（执行类工具，需开启执行权限）",
        "inputSchema": {
            "type": "object",
            "properties": {"scriptId": {"type": "integer", "description": "自动化脚本 ID"}},
            "required": ["scriptId"],
            "additionalProperties": False,
        },
        "handler": automation_run,
        "kind": "execute",
    },
    {
        "name": "scenarios.run",
        "description": "按场景 ID 触发场景自动化执行（执行类工具）",
        "inputSchema": {
            "type": "object",
            "properties": {"scenarioId": {"type": "integer", "description": "场景 ID"}},
            "required": ["scenarioId"],
            "additionalProperties": False,
        },
        "handler": scenarios_run,
        "kind": "execute",
    },
    {
        "name": "schedules.trigger",
        "description": "手动触发一条定时调度（执行类工具）",
        "inputSchema": {
            "type": "object",
            "properties": {"scheduleId": {"type": "integer", "description": "调度 ID"}},
            "required": ["scheduleId"],
            "additionalProperties": False,
        },
        "handler": schedules_trigger,
        "kind": "execute",
    },
    {
        "name": "pipeline.start",
        "description": "发起需求→用例流水线（执行类；草稿需人工审核）",
        "inputSchema": {
            "type": "object",
            "properties": {
                "projectId": _PROJECT_PROP,
                "requirementId": {"type": "integer", "description": "需求 ID"},
                "gateMode": {"type": "string", "description": "warn/block，默认 warn"},
                "dedupMode": {"type": "string", "description": "可选：mark/remove"},
                "count": {"type": "integer", "minimum": 1, "maximum": 50,
                          "description": "生成用例条数，默认由配置决定"},
            },
            "required": ["requirementId"],
            "additionalProperties": False,
        },
        "handler": pipeline_start,
        "kind": "execute",
    },
    {
        "name": "cases.dedup",
        "description": "对一批用例草案做本地确定性判重（只读计算，不调模型）",
        "inputSchema": {
            "type": "object",
            "properties": {
                "projectId": _PROJECT_PROP,
                "items": {"type": "array", "items": {"type": "object"},
                          "description": "待判重用例草案，最多 50 条"},
                "moduleId": {"type": "integer", "description": "可选：限定模块基线"},
                "requirementId": {"type": "integer", "description": "可选：限定需求基线"},
                "caseTypes": {"type": "array", "items": {"type": "string"},
                              "description": "可选：限定用例类型"},
                "threshold": {"type": "number", "minimum": 0.4, "maximum": 0.95,
                              "description": "判重阈值，默认 0.6"},
            },
            "required": ["items"],
            "additionalProperties": False,
        },
        "handler": cases_dedup,
        "kind": "read",
    },
]

_BY_NAME: dict[str, dict[str, Any]] = {tool["name"]: tool for tool in TOOLS}


def _annotations(kind: str) -> dict[str, Any]:
    return {
        "readOnlyHint": kind == "read",
        "destructiveHint": False,
        "idempotentHint": kind == "read",
        "openWorldHint": kind == "execute",
    }


def tool_definitions() -> list[dict[str, Any]]:
    """返回 tools/list 需要的定义（剔除 handler 等内部字段）。"""
    return [
        {
            "name": tool["name"],
            "description": tool["description"],
            "inputSchema": tool["inputSchema"],
            "annotations": _annotations(str(tool["kind"])),
        }
        for tool in TOOLS
    ]


def tool_kind(name: str) -> str | None:
    tool = _BY_NAME.get(name)
    return str(tool["kind"]) if tool else None


def is_write_tool(name: str) -> bool:
    return tool_kind(name) == "write"


def is_execute_tool(name: str) -> bool:
    return tool_kind(name) == "execute"


def call_tool(conn: Any, name: str, arguments: dict[str, Any] | None = None,
              scope: list[int] | None = None,
              context: dict[str, Any] | None = None) -> dict[str, Any]:
    tool = _BY_NAME.get(name)
    if tool is None:
        raise McpError(f"未知工具：{name}")
    args = arguments if isinstance(arguments, dict) else {}
    _validate_args(tool, args)
    handler: Callable[..., dict[str, Any]] = tool["handler"]
    token = _EXEC_CONTEXT.set(context or {})
    try:
        return handler(conn, args, scope)
    finally:
        _EXEC_CONTEXT.reset(token)
