"""MCP 边界门禁（确定性）：访问口令开启后，MCP 仍走自己的令牌边界。

背景：本地访问口令是给「借用本机浏览器的人」准备的，MCP 客户端是本机进程，
两者不能互斥。本门禁在隔离临时库上：
  1. 开启访问口令；
  2. 给 MCP 生成令牌并直接调用工具；
  3. 同时确认普通设置接口仍被口令挡住。

    python backend/scripts/check_mcp.py
"""

from __future__ import annotations

import json
import os
import pathlib
import shutil
import sqlite3
import sys
import tempfile
from typing import Any, cast

cast(Any, sys.stdout).reconfigure(encoding="utf-8", errors="replace")

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from aitp.app import create_app  # noqa: E402
from aitp.config import AppConfig  # noqa: E402
from aitp.db.migrator import init_db  # noqa: E402
from aitp.services import access_service, mcp_token_service  # noqa: E402

_passed = 0
_failed = 0
_failures: list[str] = []


def check(name: str, condition: bool, detail: str = "") -> bool:
    global _passed, _failed
    if condition:
        _passed += 1
        print(f"[PASS] {name}")
        return True
    _failed += 1
    _failures.append(name)
    print(f"[FAIL] {name}  {detail}")
    return False


def main() -> int:
    workdir = pathlib.Path(tempfile.mkdtemp(prefix="aitp-mcp-"))
    try:
        db_path = workdir / "mcp.db"
        init_db(db_path)
        cfg = AppConfig(
            host="127.0.0.1",
            port=8791,
            debug=False,
            db_path=db_path,
            log_path=workdir / "mcp.log",
            deploy_log_path=workdir / "deploy.log",
            secret_key_path=workdir / ".secret_key",
            prompts_dir=ROOT / "backend" / "prompts",
            static_dir=ROOT / "backend" / "aitp" / "static",
        )
        app = create_app(cfg)
        client = app.test_client()

        # 先在未启用口令时打开 MCP 并建一个项目
        resp = client.put("/api/v1/settings/mcp", json={"enabled": True, "allowWrite": False})
        check("开启 MCP", resp.status_code == 200 and (resp.get_json() or {}).get("code") == 200000)
        resp = client.post("/api/v1/projects", json={"code": "MCP-GATE", "name": "MCP 门禁项目"})
        project_id = int(((resp.get_json() or {}).get("data") or {}).get("id") or 0)
        check("准备项目", project_id > 0)

        resp = client.post("/api/v1/requirements", json={
            "projectId": project_id, "title": "MCP 需求",
            "content": "登录后可以查看订单列表",
        })
        requirement_id = int(((resp.get_json() or {}).get("data") or {}).get("id") or 0)
        check("准备需求", requirement_id > 0)
        resp = client.post("/api/v1/test-cases", json={
            "projectId": project_id, "title": "MCP 判重用例", "caseType": "functional",
            "priority": "P2", "expectedResult": "通过", "steps": [],
        })
        check("准备用例", ((resp.get_json() or {}).get("data") or {}).get("id") is not None)

        def rpc(method: str, params: dict[str, Any] | None = None,
                request_id: int = 100) -> Any:
            response = client.post("/api/v1/mcp", json={
                "jsonrpc": "2.0", "id": request_id, "method": method, "params": params or {},
            })
            return response.get_json(silent=True) or {}

        def tool_call(name: str, arguments: dict[str, Any], request_id: int = 101) -> dict[str, Any]:
            body = rpc("tools/call", {"name": name, "arguments": arguments}, request_id)
            return body.get("result") or {}

        def set_config(key: str, value: str) -> None:
            config_conn = sqlite3.connect(db_path)
            try:
                from aitp.repositories.sys_config_repo import SysConfigRepository

                SysConfigRepository(config_conn).set_value(key, value, "bool")
                config_conn.commit()
            finally:
                config_conn.close()

        # 执行类必须同时有写权限，避免「只开执行」绕过写开关
        set_config("mcp.allow_execute", "1")
        no_write = tool_call("automation.run", {"scriptId": 999999})
        check("执行类工具需要写权限",
              bool(no_write.get("isError")) and "允许写入" in str(no_write), str(no_write)[:200])
        set_config("mcp.allow_execute", "0")
        client.put("/api/v1/settings/mcp", json={
            "enabled": True, "allowWrite": True, "rateLimitPerMin": 120,
        })

        # 开关级联：关闭开放服务要真的收回下层，置灰不算权限回收
        client.put("/api/v1/settings/mcp", json={
            "enabled": True, "allowWrite": True, "allowExecute": True,
            "allowProductionExecute": True, "rateLimitPerMin": 120,
        })
        full = ((client.get("/api/v1/settings/mcp").get_json() or {}).get("data") or {})
        check("四层开关可同时开启",
              all(bool(full.get(key)) for key in (
                  "enabled", "allowWrite", "allowExecute", "allowProductionExecute")),
              json.dumps(full, ensure_ascii=False)[:200])
        closed = ((client.put("/api/v1/settings/mcp", json={"enabled": False}).get_json() or {}).get("data") or {})
        check("关闭开放服务同步收回下层开关",
              not any(bool(closed.get(key)) for key in ("allowWrite", "allowExecute", "allowProductionExecute")),
              json.dumps(closed, ensure_ascii=False)[:200])
        stored_conn = sqlite3.connect(db_path)
        try:
            stored = {
                row[0]: row[1] for row in stored_conn.execute(
                    "SELECT config_key, config_value FROM sys_config"
                    " WHERE config_key LIKE 'mcp.allow%'"
                ).fetchall()
            }
        finally:
            stored_conn.close()
        check("下层开关在库里也被置 0",
              all(str(stored.get(key, "1")) == "0" for key in (
                  "mcp.allow_write", "mcp.allow_execute", "mcp.allow_production_execute")),
              str(stored))
        # 保存只改提交过的开关：重开上层不能把已收回的下层悄悄放回来
        reopened = ((client.put("/api/v1/settings/mcp", json={"enabled": True}).get_json() or {}).get("data") or {})
        check("重开开放服务不自动恢复下层权限",
              bool(reopened.get("enabled")) and not reopened.get("allowWrite")
              and not reopened.get("allowExecute") and not reopened.get("allowProductionExecute"),
              json.dumps(reopened, ensure_ascii=False)[:200])
        partial = ((client.put("/api/v1/settings/mcp", json={"allowWrite": True}).get_json() or {}).get("data") or {})
        check("局部保存只动被提交的开关",
              bool(partial.get("enabled")) and bool(partial.get("allowWrite"))
              and not partial.get("allowExecute") and not partial.get("allowProductionExecute"),
              json.dumps(partial, ensure_ascii=False)[:200])
        # 直接改库造出的越权组合（老库/手工改配置）运行时同样不生效
        set_config("mcp.enabled", "1")
        set_config("mcp.allow_write", "0")
        set_config("mcp.allow_execute", "1")
        set_config("mcp.allow_production_execute", "1")
        leaked = ((client.get("/api/v1/settings/mcp").get_json() or {}).get("data") or {})
        check("越权组合运行时收敛为关闭",
              not leaked.get("allowWrite") and not leaked.get("allowExecute")
              and not leaked.get("allowProductionExecute"),
              json.dumps(leaked, ensure_ascii=False)[:200])
        client.put("/api/v1/settings/mcp", json={
            "enabled": True, "allowWrite": True, "allowExecute": False,
            "allowProductionExecute": False, "rateLimitPerMin": 120,
        })

        # 设置页工具清单要带类型，读写执行分别标注，不能把执行类混成「写」
        settings_payload = client.get("/api/v1/settings/mcp").get_json(silent=True) or {}
        listed_tools = ((settings_payload.get("data") or {}).get("tools") or [])
        listed_kinds = {str(item.get("kind") or "") for item in listed_tools}
        check("工具清单带读/写/执行类型",
              {"read", "write", "execute"} <= listed_kinds, str(listed_kinds)[:200])
        execute_names = {item.get("name") for item in listed_tools if item.get("kind") == "execute"}
        check("执行类工具标注为 execute",
              {"automation.run", "pipeline.start"} <= execute_names, str(execute_names)[:200])

        def log_count() -> int:
            count_conn = sqlite3.connect(db_path)
            try:
                return int(count_conn.execute("SELECT COUNT(*) FROM sys_mcp_call_log").fetchone()[0])
            finally:
                count_conn.close()

        # 通知是协议心跳，不回复也不落调用留痕
        before_note = log_count()
        note = client.post("/api/v1/mcp", json={
            "jsonrpc": "2.0", "method": "notifications/initialized",
        })
        check("通知返回 202 且不落调用日志",
              note.status_code == 202 and log_count() == before_note,
              f"status={note.status_code} logs={before_note}->{log_count()}")

        # 批量请求有上限，避免一次带入过多工具调用放大限流与审计成本
        too_many = client.post("/api/v1/mcp", json=[
            {"jsonrpc": "2.0", "id": index, "method": "ping"} for index in range(51)
        ]).get_json(silent=True) or {}
        check("批量请求超过 50 条被拒",
              "error" in too_many and "50" in str(too_many), str(too_many)[:200])
        allowed_batch = client.post("/api/v1/mcp", json=[
            {"jsonrpc": "2.0", "id": index, "method": "ping"} for index in range(50)
        ]).get_json(silent=True)
        check("批量请求 50 条可用",
              isinstance(allowed_batch, list) and len(allowed_batch) == 50,
              str(type(allowed_batch)))

        context_res = tool_call("projects.context", {"projectId": project_id})
        context_text = (context_res.get("content") or [{}])[0].get("text") or "{}"
        try:
            context_data = json.loads(context_text)
        except (TypeError, ValueError):
            context_data = {}
        check("只读工具 projects.context",
              (context_data.get("project") or {}).get("id") == project_id,
              str(context_data)[:200])
        dashboard = tool_call("quality.dashboard", {"projectId": project_id})
        dashboard_text = (dashboard.get("content") or [{}])[0].get("text") or "{}"
        check("只读工具 quality.dashboard", "requirements" in dashboard_text, dashboard_text[:200])

        draft = tool_call("knowledge.draft.create", {
            "projectId": project_id, "title": "MCP 知识草稿", "content": "# 草稿正文",
        })
        check("知识草稿写入待审池", "draftId" in str(draft), str(draft)[:200])
        todo = tool_call("todo.create", {"projectId": project_id, "title": "MCP 待办"})
        check("待办可创建", "todoId" in str(todo), str(todo)[:200])
        bug_draft = tool_call("bugs.draft.create", {
            "projectId": project_id, "title": "MCP 门禁缺陷草稿",
            "description": "由门禁创建", "severity": "P1",
        })
        check("缺陷草稿写入待审区", "draftId" in str(bug_draft), str(bug_draft)[:200])

        # 三类草稿写入必须落业务审计，不能只有 MCP 调用留痕
        audit_conn = sqlite3.connect(db_path)
        try:
            audit_rows = dict(audit_conn.execute(
                "SELECT resource_type, COUNT(*) FROM sys_audit_log GROUP BY resource_type"
            ).fetchall())
            digest_row = audit_conn.execute(
                "SELECT detail FROM sys_mcp_call_log WHERE tool = 'knowledge.draft.create'"
                " ORDER BY id DESC LIMIT 1"
            ).fetchone()
        finally:
            audit_conn.close()
        check("知识草稿落业务审计", audit_rows.get("knowledge_draft", 0) >= 1, str(audit_rows))
        check("待办落业务审计", audit_rows.get("todo", 0) >= 1, str(audit_rows))
        check("缺陷草稿落业务审计", audit_rows.get("bug", 0) >= 1, str(audit_rows))
        check("调用留痕带参数摘要",
              bool(digest_row) and "title=" in str(digest_row[0]), str(digest_row)[:200])
        dedup = tool_call("cases.dedup", {
            "projectId": project_id,
            "items": [{"title": "MCP 判重用例", "steps": [], "expectedResult": "通过"}],
        })
        dedup_text = (dedup.get("content") or [{}])[0].get("text") or "{}"
        try:
            dedup_data = json.loads(dedup_text)
        except (TypeError, ValueError):
            dedup_data = {}
        check("用例判重命中库内基线",
              bool((dedup_data.get("results") or [{}])[0].get("duplicate")),
              dedup_text[:200])

        read_calls: list[tuple[str, dict[str, Any]]] = [
            ("requirements.get", {"id": requirement_id}),
            ("traceability.matrix", {"projectId": project_id}),
            ("plans.list", {"projectId": project_id}),
            ("reports.list", {"projectId": project_id}),
            ("knowledge.search", {"keyword": "登录", "projectId": project_id}),
            ("environments.list", {}),
            ("automation.scripts", {"projectId": project_id}),
            ("exploratory.sessions", {"projectId": project_id}),
            ("uiheal.events", {"projectId": project_id}),
            ("release_gates.list", {"projectId": project_id}),
        ]
        for index, (tool_name, arguments) in enumerate(read_calls):
            result = tool_call(tool_name, arguments, request_id=200 + index)
            check(f"只读工具 {tool_name}",
                  not result.get("isError") and bool(result.get("content")),
                  str(result)[:200])
        missing_run = tool_call("runs.cases", {"runId": 999999})
        check("runs.cases 对不存在轮次报错", bool(missing_run.get("isError")))

        resources = (rpc("resources/list").get("result") or {}).get("resources") or []
        check("资源列表含项目入口",
              any(item.get("uri") == "aitp://projects" for item in resources))
        templates = (rpc("resources/templates/list").get("result") or {}).get("resourceTemplates") or []
        check("资源模板含项目上下文",
              any(item.get("uriTemplate") == "aitp://project/{id}/context" for item in templates))
        project_res = (rpc("resources/read", {"uri": "aitp://projects"}).get("result") or {})
        project_text = (project_res.get("contents") or [{}])[0].get("text") or ""
        check("资源可读取项目列表", "MCP 门禁项目" in project_text, project_text[:200])

        prompts = (rpc("prompts/list").get("result") or {}).get("prompts") or []
        check("提示词清单含需求评审与用例生成",
              {"requirement_review", "case_generation"} <= {item.get("name") for item in prompts})
        prompt_res = (rpc("prompts/get", {
            "name": "requirement_review", "arguments": {"requirementId": requirement_id},
        }).get("result") or {})
        prompt_text = ((prompt_res.get("messages") or [{}])[0].get("content") or {}).get("text") or ""
        check("提示词可带需求上下文", "MCP 需求" in prompt_text, prompt_text[:200])

        blocked = tool_call("automation.run", {"scriptId": 999999})
        check("执行类工具默认关闭", bool(blocked.get("isError")) and "执行操作未开启" in str(blocked))
        conn = sqlite3.connect(db_path)
        try:
            from aitp.repositories.sys_config_repo import SysConfigRepository

            repo = SysConfigRepository(conn)
            repo.set_value("mcp.allow_execute", "1", "bool")
            conn.commit()
        finally:
            conn.close()
        passed_gate = tool_call("automation.run", {"scriptId": 999999})
        check("开启执行后进入参数校验",
              bool(passed_gate.get("isError")) and "不存在" in str(passed_gate)
              and "未开启" not in str(passed_gate), str(passed_gate)[:200])
        bad_pipeline = tool_call("pipeline.start", {
            "projectId": project_id, "requirementId": 999999,
        })
        check("pipeline.start 先校验需求",
              bool(bad_pipeline.get("isError")) and "不存在" in str(bad_pipeline),
              str(bad_pipeline)[:300])
        bad_scenario = tool_call("scenarios.run", {"scenarioId": 999999})
        check("scenarios.run 对不存在场景报错",
              bool(bad_scenario.get("isError")) and "不存在" in str(bad_scenario))
        bad_schedule = tool_call("schedules.trigger", {"scheduleId": 999999})
        check("schedules.trigger 对不存在调度报错",
              bool(bad_schedule.get("isError")) and "不存在" in str(bad_schedule))

        # 生产环境执行默认拒绝
        stamp = "2026-01-01T00:00:00Z"
        setup_conn = sqlite3.connect(db_path)
        try:
            cursor = setup_conn.execute(
                "INSERT INTO biz_test_env (name, env_kind, created_at, updated_at, is_deleted)"
                " VALUES ('MCP 生产环境', 'prod', ?, ?, 0)", (stamp, stamp),
            )
            prod_env_id = int(cursor.lastrowid or 0)
            cursor = setup_conn.execute(
                "INSERT INTO biz_api_scenario (scenario_no, project_id, name, env_id,"
                " steps_json, status, created_at, updated_at, is_deleted)"
                " VALUES ('MCP-SCN-PROD', ?, 'MCP 生产场景', ?, '[]', 'ready', ?, ?, 0)",
                (project_id, prod_env_id, stamp, stamp),
            )
            prod_scenario_id = int(cursor.lastrowid or 0)
            setup_conn.commit()
        finally:
            setup_conn.close()
        prod_block = tool_call("scenarios.run", {"scenarioId": prod_scenario_id})
        check("生产环境执行默认拒绝",
              bool(prod_block.get("isError")) and "生产环境" in str(prod_block),
              str(prod_block)[:200])

        # 开启访问口令
        access_service.configure(workdir, "mcp-gate-123")
        opened = client.post("/api/v1/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "ping"})
        opened_payload = opened.get_json(silent=True) or {}
        check("口令开启后 MCP 不再被访问口令拦截",
              opened.status_code == 200 and (opened_payload.get("result") or {}) == {},
              f"status={opened.status_code} body={str(opened_payload)[:200]}")

        conn = sqlite3.connect(db_path)
        conn.row_factory = sqlite3.Row
        raw, row, _ = mcp_token_service.create_token(conn)
        headers = {"Authorization": f"Bearer {raw}"}
        no_token = client.post("/api/v1/mcp",
                               json={"jsonrpc": "2.0", "id": 0, "method": "ping"})
        check("配置令牌后无令牌仍被拒", no_token.status_code == 403,
              f"status={no_token.status_code}")
        ok = client.post("/api/v1/mcp", json={"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
                         headers=headers)
        payload = ok.get_json(silent=True) or {}
        check("访问口令开启后 MCP 令牌仍可用",
              ok.status_code == 200 and bool((payload.get("result") or {}).get("tools")),
              str(payload)[:300])

        tools = (payload.get("result") or {}).get("tools") or []
        call = client.post("/api/v1/mcp", json={
            "jsonrpc": "2.0", "id": 3, "method": "tools/call",
            "params": {"name": "projects.list", "arguments": {}},
        }, headers=headers)
        call_payload = call.get_json(silent=True) or {}
        text = ((call_payload.get("result") or {}).get("content") or [{}])[0].get("text") or ""
        check("MCP 工具真实取数", "MCP 门禁项目" in text, text[:200])

        normal = client.get("/api/v1/settings/mcp")
        normal_payload = normal.get_json(silent=True) or {}
        check("普通接口仍受访问口令保护",
              int(normal_payload.get("code") or 0) == 150101, str(normal_payload)[:200])

        check("MCP 工具含只读注解",
              all("annotations" in item for item in tools), str(tools)[:200])
        tool_names = {item.get("name") for item in tools}
        check("工具清单含只读/草稿/执行扩展",
              {"projects.context", "knowledge.search", "knowledge.draft.create",
               "automation.run", "cases.dedup"} <= tool_names, str(tool_names)[:300])

        # ---- 客户端加固：initialized 通知 / id 匹配 / isError / stderr 抽干 ----
        from aitp.services import exploratory_service

        stub = ROOT / "backend" / "scripts" / "mock_mcp_server.py"
        command = f'"{sys.executable}" "{stub}"'

        def with_env(extra: dict[str, str], run: Any) -> Any:
            old = dict(os.environ)
            os.environ.update(extra)
            try:
                client = exploratory_service.McpClient(command, timeout=20)
                try:
                    client.initialize()
                    client.ensure_pinned()
                    return run(client)
                finally:
                    client.close()
            finally:
                os.environ.clear()
                os.environ.update(old)

        snap = with_env({"AITP_MCP_REQUIRE_INIT": "1"},
                        lambda c: c.call_tool("browser_snapshot", {}))
        check("客户端发送 initialized 通知", bool(snap.get("snapshot")))

        snap = with_env({"AITP_MCP_NOTIFY_BEFORE_REPLY": "1"},
                        lambda c: c.call_tool("browser_snapshot", {}))
        check("客户端按 id 忽略插入的通知", bool(snap.get("snapshot")))

        raised = False
        try:
            with_env({"AITP_MCP_TOOL_ISERROR": "1"},
                     lambda c: c.call_tool("browser_snapshot", {}))
        except exploratory_service.McpError:
            raised = True
        check("客户端识别工具级 isError", raised)

        snap = with_env({"AITP_MCP_STDERR_SPAM": "1"},
                        lambda c: c.call_tool("browser_snapshot", {}))
        check("客户端抽干 stderr 不阻塞", bool(snap.get("snapshot")))
        conn.close()
    finally:
        shutil.rmtree(workdir, ignore_errors=True)

    print(f"\nPASS={_passed} FAIL={_failed}")
    if _failures:
        print("失败项：")
        for item in _failures:
            print(f"  - {item}")
    return 1 if _failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
