"""MCP 工具公共层：协议常量、错误类型、作用域收敛、参数校验与执行环境守卫。"""

from __future__ import annotations

import contextvars
import sqlite3
from typing import Any

MAX_ROWS = 50
MAX_TEXT = 4000
MAX_OFFSET = 1_000_000

PROTOCOL_VERSIONS = ("2024-11-05", "2025-03-26", "2025-06-18")
PROTOCOL_LATEST = PROTOCOL_VERSIONS[-1]
PROTOCOL_LABEL = "JSON-RPC 2.0 / MCP 2025-06-18（兼容 2024-11-05 / 2025-03-26）"


class McpError(Exception):
    """工具调用错误：由 API 层转成 JSON-RPC error / isError 内容。"""


def _text(value: Any, limit: int = 300) -> str:
    return str(value or "")[:limit]


def _rows(conn: sqlite3.Connection, sql: str, params: tuple[Any, ...] | list[Any] = ()) -> list[dict[str, Any]]:
    return [dict(row) for row in conn.execute(sql, params).fetchall()]


def _count(conn: sqlite3.Connection, sql: str, params: tuple[Any, ...] | list[Any]) -> int:
    row = conn.execute(sql, params).fetchone()
    return int(row[0] or 0) if row else 0


def _limit(args: dict[str, Any], default: int = 20) -> int:
    try:
        value = int(args.get("limit") or default)
    except (TypeError, ValueError):
        value = default
    return max(1, min(value, MAX_ROWS))


def _offset(args: dict[str, Any]) -> int:
    try:
        value = int(args.get("offset") or 0)
    except (TypeError, ValueError):
        return 0
    return max(0, min(value, MAX_OFFSET))


def _scope_ids(scope: Any) -> list[int]:
    """令牌项目白名单；空 = 全项目。"""
    result: list[int] = []
    for item in scope or []:
        try:
            value = int(item)
        except (TypeError, ValueError):
            continue
        if value > 0:
            result.append(value)
    return result


def _scoped_project(args: dict[str, Any], scope: Any, required: bool = False) -> int | None:
    """解析 projectId 并做作用域校验；令牌只绑一个项目时可省略。"""
    allowed = _scope_ids(scope)
    raw = args.get("projectId")
    if raw in (None, "", 0, "0"):
        if len(allowed) == 1:
            return allowed[0]
        if required:
            suffix = "（该令牌限定了多个项目，请显式指定）" if allowed else ""
            raise McpError(f"projectId 不能为空{suffix}")
        return None
    try:
        project_id = int(str(raw))
    except (TypeError, ValueError) as exc:
        raise McpError("projectId 必须是整数") from exc
    if allowed and project_id not in allowed:
        raise McpError(f"令牌未授权访问项目 {project_id}")
    return project_id


def _ensure_project_allowed(project_id: Any, scope: Any) -> None:
    allowed = _scope_ids(scope)
    try:
        value = int(project_id or 0)
    except (TypeError, ValueError) as exc:
        raise McpError("projectId 必须是整数") from exc
    if allowed and value not in allowed:
        raise McpError(f"令牌未授权访问项目 {value}")


_EXEC_CONTEXT: contextvars.ContextVar[dict[str, Any]] = contextvars.ContextVar(
    "mcp_call_context", default={}
)


def _call_context() -> dict[str, Any]:
    return _EXEC_CONTEXT.get()


def _prod_execute_allowed(conn: sqlite3.Connection) -> bool:
    from ...repositories.sys_config_repo import SysConfigRepository

    raw = str(SysConfigRepository(conn).get_value("mcp.allow_production_execute", "0") or "0")
    return raw.strip().lower() in ("1", "true", "on", "yes")


def _guard_execution_env(conn: sqlite3.Connection, env_id: Any, action: str) -> None:
    """生产环境执行必须显式开启；MCP 客户端不能靠一个布尔参数自我确认。"""
    try:
        target = int(env_id or 0)
    except (TypeError, ValueError):
        return
    if target <= 0:
        return
    row = conn.execute(
        "SELECT name, env_kind FROM biz_test_env WHERE id = ? AND is_deleted = 0", (target,)
    ).fetchone()
    if row is None:
        return
    if str(dict(row).get("env_kind") or "test") == "prod" and not _prod_execute_allowed(conn):
        raise McpError(
            f"{action}目标环境「{dict(row).get('name') or target}」是生产环境；"
            "需在 AITP「设置 · MCP 服务」开启「允许生产执行」"
        )


def _job_payload(extra: dict[str, Any]) -> dict[str, Any]:
    """执行任务附带发起方，任务中心可回溯到哪个令牌 / 客户端。"""
    payload = dict(extra)
    ctx = _call_context()
    if ctx.get("tokenId"):
        payload["mcpTokenId"] = int(ctx["tokenId"])
    if ctx.get("client"):
        payload["mcpClient"] = str(ctx["client"])[:200]
    return payload


def _validate_args(tool: dict[str, Any], args: dict[str, Any]) -> None:
    schema = tool.get("inputSchema") or {}
    props: dict[str, Any] = schema.get("properties") or {}
    for key in schema.get("required") or []:
        if key not in args:
            raise McpError(f"缺少参数 {key}")
    if schema.get("additionalProperties") is False:
        unknown = sorted(set(args) - set(props))
        if unknown:
            raise McpError(f"不支持参数：{'、'.join(unknown)}")
    for key, spec in props.items():
        if key not in args or args[key] is None:
            continue
        value = args[key]
        expected = str(spec.get("type") or "")
        if expected == "integer":
            if isinstance(value, bool) or not isinstance(value, int):
                raise McpError(f"参数 {key} 必须是整数")
        elif expected == "number":
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise McpError(f"参数 {key} 必须是数字")
        elif expected == "string":
            if not isinstance(value, str):
                raise McpError(f"参数 {key} 必须是字符串")
        elif expected == "array":
            if not isinstance(value, list):
                raise McpError(f"参数 {key} 必须是数组")
        elif expected == "object":
            if not isinstance(value, dict):
                raise McpError(f"参数 {key} 必须是对象")


def _int_arg(args: dict[str, Any], key: str, *, required: bool = False,
             default: int | None = None, minimum: int | None = None,
             maximum: int | None = None) -> int | None:
    raw = args.get(key)
    if raw in (None, ""):
        if required:
            raise McpError(f"{key} 不能为空")
        return default
    try:
        value = int(str(raw))
    except (TypeError, ValueError) as exc:
        raise McpError(f"{key} 必须是整数") from exc
    if minimum is not None and value < minimum:
        raise McpError(f"{key} 不能小于 {minimum}")
    if maximum is not None and value > maximum:
        raise McpError(f"{key} 不能大于 {maximum}")
    return value


def _project_clause(
    args: dict[str, Any], alias: str, scope: Any, required: bool = False
) -> tuple[str, list[Any], int | None]:
    """生成项目过滤 SQL；返回 (where 片段, 参数, 解析出的 projectId)。"""
    project_id = _scoped_project(args, scope, required=required)
    if project_id is not None:
        return f" AND {alias}project_id = ?", [project_id], project_id
    allowed = _scope_ids(scope)
    if allowed:
        marks = ",".join("?" for _ in allowed)
        return f" AND {alias}project_id IN ({marks})", list(allowed), None
    return "", [], None
