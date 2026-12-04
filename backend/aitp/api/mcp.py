"""AITP MCP 服务端（V2.7.0）：JSON-RPC 2.0 over HTTP。

端点：``POST /api/v1/mcp``，支持 MCP 的 initialize / tools/list / tools/call / ping。
安全边界：
  - 只接受本机回环请求；可在设置页额外配置令牌（Authorization: Bearer 或 X-AITP-MCP-Token）。
  - 令牌可绑定项目白名单；绑定后工具只能访问这些项目。
  - 默认只读；写工具 ``bugs.draft.create`` 需要显式开启「允许写操作」，
    且只写入缺陷待审区，不直接创建正式缺陷。
  - 每次调用留痕到 ``sys_mcp_call_log``，只记录参数摘要（键名 + 截断值），
    不记录请求体全文，避免泄露业务数据；通知（无 id）不落留痕。
  - 可选调用限流（``mcp.rate_limit_per_min``，默认 120 次/分钟，0 = 不限）。
"""

from __future__ import annotations

import json
import threading
import time
from typing import Any

from flask import Blueprint, Response, request

from ..common.time_utils import utcnow_iso
from ..repositories.sys_config_repo import SysConfigRepository
from ..services import mcp_service, mcp_token_service

bp = Blueprint("mcp", __name__)

SERVER_NAME = "aitp"
SERVER_VERSION = "2.9.2"
MAX_LOG_DETAIL = 300
RATE_WINDOW_SECONDS = 60.0
MAX_BATCH_ITEMS = 50
#: 参数摘要里单个值的最大长度；长文本（正文、描述）只留前缀
DIGEST_VALUE_CHARS = 40

_LOOPBACK = {"127.0.0.1", "::1", "localhost", None}

_rate_lock = threading.Lock()
_rate_hits: dict[str, list[float]] = {}
_rate_ticks = 0


def _int_config(repo: SysConfigRepository, key: str, default: int) -> int:
    try:
        return int(str(repo.get_value(key, str(default)) or default))
    except (TypeError, ValueError):
        return default


def _truthy_config(repo: SysConfigRepository, key: str) -> bool:
    return str(repo.get_value(key, "0") or "0").strip().lower() in ("1", "true", "on")


def _scope_of(row: Any) -> list[int]:
    return mcp_token_service.scope_of(row)


def _config(conn: Any) -> dict[str, Any]:
    repo = SysConfigRepository(conn)
    active, token_required = mcp_token_service.state(conn)
    enabled = _truthy_config(repo, "mcp.enabled")
    # 权限逐级依赖（开放 → 写入 → 执行 → 生产执行）：
    # 即使配置被直接改库留下越权组合，运行时也只认收敛后的值。
    allow_write = enabled and _truthy_config(repo, "mcp.allow_write")
    allow_execute = allow_write and _truthy_config(repo, "mcp.allow_execute")
    allow_production = allow_execute and _truthy_config(repo, "mcp.allow_production_execute")
    return {
        "enabled": enabled,
        "token": active,
        "tokenRequired": token_required,
        "allowWrite": allow_write,
        "allowExecute": allow_execute,
        "allowProductionExecute": allow_production,
        "rateLimitPerMin": max(0, _int_config(repo, "mcp.rate_limit_per_min", 120)),
        "scope": _scope_of(active),
    }


def _json(payload: Any, status: int = 200) -> Response:
    return Response(json.dumps(payload, ensure_ascii=False), status=status,
                    mimetype="application/json")


def _rpc_error(request_id: Any, code: int, message: str, http_status: int = 200) -> Response:
    return _json({"jsonrpc": "2.0", "id": request_id,
                  "error": {"code": code, "message": message}}, http_status)


def _authorized(conn: Any, config: dict[str, Any]) -> bool:
    """回环 + 令牌校验；令牌只比对哈希，命中后更新最后使用时间与客户端。"""
    if request.remote_addr not in _LOOPBACK:
        return False
    if not config["tokenRequired"]:
        return True
    header = request.headers.get("Authorization", "")
    supplied = header[7:].strip() if header.lower().startswith("bearer ") else ""
    supplied = supplied or request.headers.get("X-AITP-MCP-Token", "").strip()
    row = mcp_token_service.verify(conn, supplied)
    if row is None:
        return False
    mcp_token_service.touch(conn, int(row["id"]), request.headers.get("User-Agent") or "")
    return True


def _log(conn: Any, method: str, tool: str, status: str, started: float,
         detail: str = "") -> None:
    conn.execute("""
        INSERT INTO sys_mcp_call_log
            (method, tool, status, duration_ms, detail, client, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
    """, (
        method[:80], tool[:120], status, int((time.monotonic() - started) * 1000),
        detail[:MAX_LOG_DETAIL],
        (request.headers.get("User-Agent") or "")[:200], utcnow_iso(),
    ))
    conn.commit()


def _args_digest(arguments: dict[str, Any]) -> str:
    """参数摘要：键名 + 截断值，列表/对象只记结构规模，不落正文。"""
    parts: list[str] = []
    for key, value in list(arguments.items())[:10]:
        if isinstance(value, (int, float, bool)) or value is None:
            text = str(value)
        elif isinstance(value, str):
            text = value if len(value) <= DIGEST_VALUE_CHARS else value[:DIGEST_VALUE_CHARS] + "…"
        elif isinstance(value, (list, dict)):
            text = f"<{type(value).__name__}:{len(value)}>"
        else:
            text = type(value).__name__
        parts.append(f"{key}={text}")
    if len(arguments) > 10:
        parts.append(f"…(+{len(arguments) - 10})")
    return " ".join(parts)


def _rate_limited(key: str, limit: int) -> bool:
    if limit <= 0:
        return False
    global _rate_ticks
    now = time.monotonic()
    with _rate_lock:
        hits = [item for item in _rate_hits.get(key, []) if now - item < RATE_WINDOW_SECONDS]
        if len(hits) >= limit:
            _rate_hits[key] = hits
            return True
        hits.append(now)
        _rate_hits[key] = hits
        # 空闲令牌/旧 IP 不会自己消失，定期清掉过期键，避免进程长期运行时字典只增不减
        _rate_ticks += 1
        if _rate_ticks % 256 == 0 or len(_rate_hits) > 512:
            stale = [
                item for item, times in _rate_hits.items()
                if not times or times[-1] <= now - RATE_WINDOW_SECONDS
            ]
            for item in stale:
                _rate_hits.pop(item, None)
    return False


def _result(request_id: Any, result: dict[str, Any]) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": request_id, "result": result}


def _rate_blocked(config: dict[str, Any], method: str, name: str, started: float,
                  conn: Any, request_id: Any) -> dict[str, Any] | None:
    limit = int(config.get("rateLimitPerMin") or 0)
    if limit <= 0:
        return None
    token_id = (config.get("token") or {}).get("id")
    key = f"token:{token_id}" if token_id else f"ip:{request.remote_addr}"
    if not _rate_limited(key, limit):
        return None
    _log(conn, method, name, "denied", started, "调用过于频繁")
    return {"jsonrpc": "2.0", "id": request_id,
            "error": {"code": -32005, "message": "调用过于频繁，请稍后重试"}}


def _initialize_result(params: dict[str, Any]) -> dict[str, Any]:
    requested = str(params.get("protocolVersion") or "")
    version = requested if requested in mcp_service.PROTOCOL_VERSIONS else mcp_service.PROTOCOL_LATEST
    return {
        "protocolVersion": version,
        "capabilities": {
            "tools": {"listChanged": False},
            "resources": {"subscribe": False, "listChanged": False},
            "prompts": {"listChanged": False},
        },
        "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
        "instructions": (
            "AITP 本地测试工作台。默认只读；写操作只进入缺陷待审区，需要人工在 AITP 中确认。"
        ),
    }


def _tool_error(request_id: Any, message: str) -> dict[str, Any]:
    return _result(request_id, {
        "content": [{"type": "text", "text": message}],
        "isError": True,
    })


def _dispatch(payload: dict[str, Any], conn: Any, config: dict[str, Any],
              started: float) -> tuple[dict[str, Any] | None, int]:
    """处理单条 JSON-RPC 消息；通知返回 (None, 202)。"""
    method = str(payload.get("method") or "")
    if not method:
        return {"jsonrpc": "2.0", "id": payload.get("id"),
                "error": {"code": -32600, "message": "缺少 method"}}, 200
    # JSON-RPC 通知（无 id）不回复，包括 notifications/* 与客户端自定义事件。
    # 通知是协议心跳，不落调用留痕，避免把日志刷满。
    if "id" not in payload:
        return None, 202

    request_id = payload.get("id")
    raw_params: Any = payload.get("params")
    params: dict[str, Any] = raw_params if isinstance(raw_params, dict) else {}

    if method == "initialize":
        _log(conn, method, "", "ok", started)
        return _result(request_id, _initialize_result(params)), 200
    if method == "ping":
        _log(conn, method, "", "ok", started)
        return _result(request_id, {}), 200
    if method == "tools/list":
        _log(conn, method, "", "ok", started)
        return _result(request_id, {"tools": mcp_service.tool_definitions()}), 200
    if method == "tools/call":
        name = str(params.get("name") or "")
        raw_arguments = params.get("arguments")
        arguments: dict[str, Any] = raw_arguments if isinstance(raw_arguments, dict) else {}
        if not name:
            _log(conn, method, "", "error", started, "缺少工具名")
            return {"jsonrpc": "2.0", "id": request_id,
                    "error": {"code": -32602, "message": "tools/call 缺少 name"}}, 200
        blocked = _rate_blocked(config, method, name, started, conn, request_id)
        if blocked is not None:
            return blocked, 200
        kind = mcp_service.tool_kind(name)
        if kind == "write" and not config["allowWrite"]:
            _log(conn, method, name, "denied", started, "写操作未开启")
            return _tool_error(request_id, "写操作未开启：请在 AITP「设置 · MCP 服务」允许写操作"), 200
        if kind == "execute" and not config["allowWrite"]:
            # 先报写权限缺失：运行时 allowExecute 会被 allowWrite 收敛，只说「执行未开启」会误导
            _log(conn, method, name, "denied", started, "执行操作缺少写权限")
            return _tool_error(
                request_id,
                "执行类工具会触发脚本/场景并可能回写缺陷或知识；需同时开启「允许写入」与「允许执行」",
            ), 200
        if kind == "execute" and not config.get("allowExecute"):
            _log(conn, method, name, "denied", started, "执行操作未开启")
            return _tool_error(request_id, "执行操作未开启：请在 AITP「设置 · MCP 服务」允许执行"), 200
        try:
            data = mcp_service.call_tool(
                conn, name, arguments, scope=config["scope"],
                context={
                    "tokenId": (config.get("token") or {}).get("id"),
                    "client": request.headers.get("User-Agent") or "",
                },
            )
        except mcp_service.McpError as exc:
            _log(conn, method, name, "error", started, str(exc))
            return _tool_error(request_id, str(exc)), 200
        except Exception as exc:  # noqa: BLE001 - 工具异常统一回给客户端
            _log(conn, method, name, "error", started, str(exc))
            return _tool_error(request_id, f"工具执行失败：{exc}"), 200
        _log(conn, method, name, "ok", started, _args_digest(arguments))
        return {"jsonrpc": "2.0", "id": request_id, "result": {
            "content": [{"type": "text", "text": json.dumps(data, ensure_ascii=False)}],
            "isError": False,
        }}, 200
    if method == "resources/list":
        _log(conn, method, "", "ok", started)
        return _result(request_id, {
            "resources": mcp_service.resource_list(conn, config["scope"]),
        }), 200
    if method == "resources/templates/list":
        _log(conn, method, "", "ok", started)
        return _result(request_id, {
            "resourceTemplates": mcp_service.RESOURCE_TEMPLATES,
        }), 200
    if method == "resources/read":
        blocked = _rate_blocked(config, method, "resources/read", started, conn, request_id)
        if blocked is not None:
            return blocked, 200
        uri = str(params.get("uri") or "")
        try:
            data = mcp_service.read_resource(conn, uri, config["scope"])
        except mcp_service.McpError as exc:
            _log(conn, method, "", "error", started, str(exc))
            return {"jsonrpc": "2.0", "id": request_id,
                    "error": {"code": -32602, "message": str(exc)}}, 200
        _log(conn, method, uri[:120], "ok", started)
        return _result(request_id, data), 200
    if method == "prompts/list":
        _log(conn, method, "", "ok", started)
        return _result(request_id, {"prompts": mcp_service.prompt_definitions()}), 200
    if method == "prompts/get":
        blocked = _rate_blocked(config, method, "prompts/get", started, conn, request_id)
        if blocked is not None:
            return blocked, 200
        name = str(params.get("name") or "")
        raw_prompt_args = params.get("arguments")
        prompt_arguments: dict[str, Any] = (
            raw_prompt_args if isinstance(raw_prompt_args, dict) else {}
        )
        try:
            data = mcp_service.get_prompt(conn, name, prompt_arguments, config["scope"])
        except mcp_service.McpError as exc:
            _log(conn, method, name, "error", started, str(exc))
            return {"jsonrpc": "2.0", "id": request_id,
                    "error": {"code": -32602, "message": str(exc)}}, 200
        _log(conn, method, name, "ok", started)
        return _result(request_id, data), 200

    _log(conn, method, "", "error", started, "method not found")
    return {"jsonrpc": "2.0", "id": request_id,
            "error": {"code": -32601, "message": f"未知方法：{method}"}}, 200


@bp.route("", methods=["POST"])
@bp.route("/", methods=["POST"])
def handle_rpc() -> Response:
    started = time.monotonic()
    conn = _conn()
    config = _config(conn)
    if not config["enabled"]:
        return _rpc_error(None, -32000, "AITP MCP 服务未开启，请到「设置 · MCP 服务」启用", 403)
    if not _authorized(conn, config):
        return _rpc_error(None, -32001, "未通过本机回环或令牌校验", 403)

    try:
        payload = request.get_json(silent=True)
    except Exception:  # noqa: BLE001
        payload = None
    if not isinstance(payload, (dict, list)):
        return _rpc_error(None, -32700, "请求体不是合法 JSON-RPC 对象")
    items = payload if isinstance(payload, list) else [payload]
    if not items:
        return _rpc_error(None, -32600, "批量请求不能为空")
    if len(items) > MAX_BATCH_ITEMS:
        return _rpc_error(None, -32600,
                          f"批量请求最多 {MAX_BATCH_ITEMS} 条，收到 {len(items)} 条")

    responses: list[dict[str, Any]] = []
    statuses: list[int] = []
    for item in items:
        if not isinstance(item, dict):
            responses.append({"jsonrpc": "2.0", "id": None,
                              "error": {"code": -32600, "message": "批量项必须是对象"}})
            statuses.append(200)
            continue
        body, status = _dispatch(item, conn, config, started)
        if body is not None:
            responses.append(body)
        statuses.append(status)

    if not responses:
        return Response("", status=202)
    if isinstance(payload, dict):
        return _json(responses[0], statuses[0])
    return _json(responses, 200)


def _conn() -> Any:
    from .helpers import db  # 延迟导入，避免蓝图加载顺序问题

    return db()


__all__ = ["bp"]
