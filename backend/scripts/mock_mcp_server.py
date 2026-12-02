"""钉住工具 MCP 桩服务器（GAP-45 门禁用）。

stdio JSON-RPC：从 stdin 逐行读请求、向 stdout 逐行写响应，模拟浏览器工具。
不依赖真实浏览器/模型，异常由环境变量确定性注入：

    AITP_MCP_ANOMALY_STEPS   逗号分隔的快照序号（1 起），这些步注入异常，如 "2,4"
    AITP_MCP_ANOMALY_KIND    http / console / page / business（默认 http）
    AITP_MCP_MISSING_TOOL    置为某工具名时 tools/list 不返回它（测钉住校验）
    AITP_MCP_HEAL_FAIL       逗号分隔的定位器，点击/输入这些定位器时报定位超时（模拟元素改版）
    AITP_MCP_HEAL_LOCATOR    页面上「真正可用」的定位器，browser_probe 只认它
    AITP_MCP_HEAL_CANDIDATES 逗号分隔，browser_find 返回的候选定位器清单

    三个变量都不设时走约定：定位器含 "broken" 即视为改版失效，
    browser_find 返回把 broken 换成 fixed 的候选，便于 E2E 不依赖进程环境。

用法：python backend/scripts/mock_mcp_server.py
"""

from __future__ import annotations

import base64
import json
import os
import sys
from typing import Any

PINNED = [
    "browser_navigate", "browser_click", "browser_type", "browser_snapshot",
    "browser_screenshot", "browser_console_messages", "browser_network_requests",
    "browser_find", "browser_probe",
]


def _csv(name: str) -> list[str]:
    return [part.strip() for part in os.environ.get(name, "").split(",") if part.strip()]


def _heal_fail() -> list[str]:
    return _csv("AITP_MCP_HEAL_FAIL")


def _fails(selector: str) -> bool:
    """该定位器是否视为「元素改版后已失效」。"""
    configured = _heal_fail()
    if configured:
        return selector in configured
    return "broken" in selector


def _heal_candidates(wanted: str, described: str) -> list[str]:
    configured = _csv("AITP_MCP_HEAL_CANDIDATES")
    if configured:
        return configured
    if "broken" in wanted:
        return [wanted.replace("broken", "fixed")]
    return [value for value in (wanted, described) if value]


def _heal_locator() -> str:
    return (_csv("AITP_MCP_HEAL_LOCATOR") or [""])[0]


def _anomaly_steps() -> set[int]:
    raw = os.environ.get("AITP_MCP_ANOMALY_STEPS", "")
    result: set[int] = set()
    for part in raw.split(","):
        part = part.strip()
        if part.isdigit():
            result.add(int(part))
    return result


def _kind() -> str:
    return os.environ.get("AITP_MCP_ANOMALY_KIND", "http").strip().lower()


class Stub:
    def __init__(self) -> None:
        self.snapshot_count = 0
        self.current_url = ""
        self.anomaly = False
        self.anomaly_kind = "http"
        self.shot_count = 0
        self.initialized = False

    def note(self, method: str) -> None:
        """记录客户端通知（用于校验 initialized 是否按规范发送）。"""
        if method == "notifications/initialized":
            self.initialized = True

    def handle(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        if method == "initialize":
            return {
                "protocolVersion": "2024-11-05",
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "aitp-stub-mcp", "version": "1.0"},
            }
        if method == "tools/list":
            if (os.environ.get("AITP_MCP_REQUIRE_INIT", "").strip() == "1"
                    and not self.initialized):
                raise ValueError("client did not send notifications/initialized")
            missing = os.environ.get("AITP_MCP_MISSING_TOOL", "")
            tools = [
                {"name": name, "description": f"stub {name}", "inputSchema": {"type": "object"}}
                for name in PINNED if name != missing
            ]
            return {"tools": tools}
        if method == "tools/call":
            return self.call_tool(str(params.get("name") or ""), params.get("arguments") or {})
        raise ValueError(f"未知方法：{method}")

    def call_tool(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        payload: dict[str, Any]
        if name == "browser_navigate":
            self.current_url = str(args.get("url") or "")
            payload = {"url": self.current_url, "title": "Stub 页面"}
        elif name in ("browser_click", "browser_type"):
            selector = str(args.get("selector") or "")
            if os.environ.get("AITP_MCP_REQUIRE_NAV", "").strip() == "1" and not self.current_url:
                raise ValueError(
                    f"Page.{'click' if name == 'browser_click' else 'fill'}: "
                    "no page navigated in this session (blank page)"
                )
            if _fails(selector):
                raise ValueError(f"Page.{'click' if name == 'browser_click' else 'fill'}: "
                                 f"Timeout 10000ms exceeded. waiting for locator \"{selector}\"")
            payload = {"ok": True}
        elif name == "browser_snapshot":
            self.snapshot_count += 1
            self.anomaly = self.snapshot_count in _anomaly_steps()
            self.anomaly_kind = _kind()
            text = "订单列表 页面正常 共 12 条"
            if self.anomaly and self.anomaly_kind == "page":
                text = "Internal Server Error (500) 页面崩溃"
            elif self.anomaly and self.anomaly_kind == "business":
                text = '响应 {"code":1,"msg":"余额不足"}'
            payload = {"snapshot": text, "url": self.current_url,
                       "traceId": f"trace-{self.snapshot_count:03d}"}
        elif name == "browser_screenshot":
            self.shot_count += 1
            payload = {
                "fileName": f"shot-{self.shot_count:03d}.png",
                "content": base64.b64encode(b"stub-png-bytes").decode("ascii"),
            }
        elif name == "browser_console_messages":
            messages = []
            if self.anomaly and self.anomaly_kind == "console":
                messages = [{"level": "error", "text": "Uncaught TypeError: cannot read property 'id'"}]
            payload = {"messages": messages}
        elif name == "browser_network_requests":
            requests = [{"url": self.current_url + "/api/orders", "method": "GET", "status": 200}]
            if self.anomaly and self.anomaly_kind == "http":
                requests = [{"url": self.current_url + "/api/orders", "method": "GET",
                             "status": 500, "traceId": f"trace-{self.snapshot_count:03d}"}]
            payload = {"requests": requests}
        elif name == "browser_find":
            wanted = str(args.get("selector") or "")
            described = str(args.get("text") or "")
            candidates = _heal_candidates(wanted, described)
            payload = {
                "candidates": [{"selector": item, "kind": "testid", "score": 0.8,
                                "text": described, "visible": True} for item in candidates],
                "total": len(candidates), "url": self.current_url, "error": "",
            }
        elif name == "browser_probe":
            selector = str(args.get("selector") or "")
            target = _heal_locator()
            ok = bool(selector) and (selector == target if target else not _fails(selector))
            payload = {"ok": ok, "matched": 1 if ok else 0, "visible": ok,
                       "ambiguous": False, "url": self.current_url}
        else:
            raise ValueError(f"未知工具：{name}")
        if (os.environ.get("AITP_MCP_TOOL_ISERROR", "").strip() == "1"
                and name in ("browser_snapshot", "browser_click")):
            return {"content": [{"type": "text", "text": "stub tool-level failure"}],
                    "isError": True}
        return {"content": [{"type": "text", "text": json.dumps(payload, ensure_ascii=False)}],
                "isError": False}


def main() -> int:
    stub = Stub()
    if os.environ.get("AITP_MCP_STDERR_SPAM", "").strip() == "1":
        # 超过 64KB 管道缓冲：客户端不抽干 stderr 就会卡死
        sys.stderr.write("stub-stderr-" + ("x" * 100000) + "\n")
        sys.stderr.flush()
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            request = json.loads(line)
        except ValueError:
            continue
        if "id" not in request:
            stub.note(str(request.get("method") or ""))
            continue  # JSON-RPC 通知不回复
        request_id = request.get("id")
        try:
            result = stub.handle(str(request.get("method") or ""), request.get("params") or {})
            response = {"jsonrpc": "2.0", "id": request_id, "result": result}
        except Exception as exc:  # noqa: BLE001 - 桩把异常作为 JSON-RPC error 返回
            response = {"jsonrpc": "2.0", "id": request_id,
                        "error": {"code": -32000, "message": str(exc)}}
        if os.environ.get("AITP_MCP_NOTIFY_BEFORE_REPLY", "").strip() == "1":
            # 响应前插一条通知：客户端必须按 id 取结果，不能把通知当成自己的响应
            sys.stdout.write(json.dumps(
                {"jsonrpc": "2.0", "method": "notifications/progress", "params": {"progress": 1}}
            ) + "\n")
        sys.stdout.write(json.dumps(response, ensure_ascii=False) + "\n")
        sys.stdout.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())