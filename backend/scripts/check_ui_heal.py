"""UI 自愈验收门禁（V2.9.0 Sprint 1）。

覆盖两条链路：
  A. 服务层（桩 MCP 客户端，确定性）：模式三档、失败分类、候选来源与优先级、
     只读验证、可信度阈值、缓存复用、事件落库、元素库写回必须人工确认；
  B. 场景执行层（真起 mock MCP 子进程）：Web 步骤定位失败 → 自愈重试成功，
     healed 标记与事件关联到执行记录。

    python backend/scripts/check_ui_heal.py

输出逐条 [PASS]/[FAIL]，FAIL>0 时退出码 1。全程用临时库与桩，不碰正式服务。
"""

from __future__ import annotations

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
from aitp.errors import AppError, ErrorCode  # noqa: E402
from aitp.repositories.base import dumps, loads  # noqa: E402
from aitp.repositories.sys_config_repo import SysConfigRepository  # noqa: E402
from aitp.repositories.ui_heal_repo import UiHealCacheRepository, UiHealEventRepository  # noqa: E402
from aitp.services import ui_heal_service  # noqa: E402
from flask import Flask  # noqa: E402
from werkzeug.test import TestResponse  # noqa: E402

JsonDict = dict[str, Any]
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


def new_db(path: pathlib.Path) -> sqlite3.Connection:
    init_db(path)
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=OFF")
    now = "2026-11-30T00:00:00Z"
    conn.execute(
        "INSERT INTO biz_project (id, code, name, status, created_at, updated_at, is_deleted)"
        " VALUES (1, 'GATE-HEAL', '自愈门禁', 'active', ?, ?, 0)", (now, now))
    conn.commit()
    return conn


def add_element(conn: sqlite3.Connection, name: str, selector: str, page: str = "/orders") -> int:
    now = "2026-11-30T00:00:00Z"
    cursor = conn.execute(
        "INSERT INTO biz_ui_element (project_id, page, name, selector, kind, description,"
        " created_at, updated_at, is_deleted) VALUES (1, ?, ?, ?, 'css', '', ?, ?, 0)",
        (page, name, selector, now, now))
    conn.commit()
    return int(cast(int, cursor.lastrowid))


def set_mode_direct(conn: sqlite3.Connection, value: str) -> None:
    SysConfigRepository(conn).set_value(ui_heal_service.CONFIG_MODE_KEY, value, "string", "门禁")
    conn.commit()


class StubClient:
    """桩 MCP 客户端：find 报候选、probe 只读验证、click/type 只认能用定位器。"""

    def __init__(self, *, find_candidates: list[str], working: list[str],
                 tools: tuple[str, ...] = ("browser_find", "browser_probe")) -> None:
        self.find_candidates = find_candidates
        self.working = set(working)
        self.tools = set(tools)
        self.calls: list[tuple[str, JsonDict]] = []

    def has_tool(self, name: str) -> bool:
        return name in self.tools

    def call_tool(self, name: str, args: JsonDict) -> JsonDict:
        self.calls.append((name, dict(args)))
        if name == "browser_find":
            return {"candidates": [{"selector": s, "kind": "dom", "score": 0.8}
                                   for s in self.find_candidates]}
        if name == "browser_probe":
            ok = str(args.get("selector") or "") in self.working
            return {"ok": ok, "matched": 1 if ok else 0, "visible": ok}
        if name in ("browser_click", "browser_type"):
            if str(args.get("selector") or "") not in self.working:
                raise RuntimeError("Page.click: Timeout 10000ms exceeded. waiting for locator")
            return {"ok": True}
        raise AssertionError(f"桩未预期的工具：{name}")

    def used(self, name: str) -> bool:
        return any(item[0] == name for item in self.calls)


def events(conn: sqlite3.Connection) -> list[JsonDict]:
    return [dict(r) for r in conn.execute(
        "SELECT * FROM biz_ui_heal_event ORDER BY id").fetchall()]


def heal(conn: sqlite3.Connection, client: StubClient, **kwargs: Any) -> JsonDict:
    base: JsonDict = {
        "project_id": 1, "action": "click", "selector": "#old",
        "page_url": "http://x/orders", "step_name": "点提交",
        "error": "Page.click: Timeout 10000ms exceeded. waiting for locator \"#old\"",
    }
    base.update(kwargs)
    return ui_heal_service.heal_step(conn, client, **base)


# ---------------- A. 服务层 ----------------

def part_a(conn: sqlite3.Connection) -> None:
    check("默认模式 auto", ui_heal_service.mode(conn) == "auto", ui_heal_service.mode(conn))
    set_mode_direct(conn, "bogus")
    check("非法模式回退 auto", ui_heal_service.mode(conn) == "auto", ui_heal_service.mode(conn))
    check("set_mode 拒绝非法值", _raises_mode(conn, "everything"))

    check("分类：点击超时算定位失效",
          ui_heal_service.classify("Page.click: Timeout 10000ms exceeded. waiting for locator")
          == ui_heal_service.KIND_LOCATOR)
    check("分类：连接拒绝算环境问题",
          ui_heal_service.classify("net::ERR_CONNECTION_REFUSED at http://x")
          == ui_heal_service.KIND_ENVIRONMENT)
    check("分类：纯超时算 timeout",
          ui_heal_service.classify("MCP 响应超时（30s）") == ui_heal_service.KIND_TIMEOUT)

    # 关闭档：不救、不留事件、结果与原行为一致
    set_mode_direct(conn, "off")
    client = StubClient(find_candidates=["#new"], working=["#new"])
    result = heal(conn, client)
    check("off 不自愈", result["attempted"] is False and result["healed"] is False, str(result))
    check("off 不调用探针", not client.used("browser_find"))
    check("off 不写事件", not events(conn))

    # 自动档：候选 → 验证 → 重试
    set_mode_direct(conn, "auto")
    client = StubClient(find_candidates=["#new"], working=["#new"])
    result = heal(conn, client)
    event_id = result.get("eventId")
    check("auto 自愈成功", result["healed"] is True and result["newLocator"] == "#new", str(result))
    check("auto 重试用了新定位器",
          ("browser_click", {"selector": "#new"}) in client.calls, str(client.calls))
    check("auto 先只读验证再重试",
          [c[0] for c in client.calls] == ["browser_find", "browser_probe", "browser_click"],
          str([c[0] for c in client.calls]))
    check("auto 元素库未被偷改",
          conn.execute("SELECT selector FROM biz_ui_element WHERE name='提交按钮'").fetchone() is None)
    rows = events(conn)
    check("自愈成功写一条 healed 事件", len(rows) == 1 and rows[0]["status"] == "healed", str(rows))
    check("事件带旧新定位器与失败类型",
          rows[0]["old_locator"] == "#old" and rows[0]["new_locator"] == "#new"
          and rows[0]["failure_kind"] == ui_heal_service.KIND_LOCATOR, str(rows[0]))
    check("事件带候选与证据",
          rows[0]["candidates_json"].count("selector") >= 1
          and "attempts" in rows[0]["evidence_json"], rows[0]["evidence_json"])

    # 缓存复用：第二次不再扫 DOM
    client2 = StubClient(find_candidates=[], working=["#new"])
    result2 = heal(conn, client2)
    check("缓存命中直接自愈", result2["healed"] is True and result2["newLocator"] == "#new",
          str(result2))
    check("缓存命中不查 DOM", not client2.used("browser_find"))
    cache = UiHealCacheRepository(conn).lookup(1, 0, "orders", "click:点提交")
    check("缓存落库并可查", cache is not None and cache["locator"] == "#new"
          and int(cache["hits"]) >= 1, str(cache))

    # 建议档：只记录不重试
    set_mode_direct(conn, "suggest")
    client3 = StubClient(find_candidates=["#alt"], working=["#alt"])
    result3 = heal(conn, client3, step_name="点取消")
    check("suggest 不自动重试", result3["healed"] is False
          and result3["status"] == "suggested" and not client3.used("browser_click"), str(result3))
    check("suggest 仍留待确认事件",
          conn.execute("SELECT COUNT(*) c FROM biz_ui_heal_event WHERE status='suggested'"
                       ).fetchone()["c"] == 1)

    # 不该救的三类
    set_mode_direct(conn, "auto")
    r_nav = heal(conn, StubClient(find_candidates=["#new"], working=["#new"]),
                 action="navigate", error="Page.goto: net::ERR_TIMED_OUT")
    check("非定位动作不自愈", r_nav["attempted"] is False, str(r_nav))
    r_env = heal(conn, StubClient(find_candidates=["#new"], working=["#new"]),
                 error="net::ERR_CONNECTION_REFUSED at http://x")
    check("环境问题不自愈", r_env["attempted"] is False
          and "环境" in str(r_env.get("reason")), str(r_env))
    r_none = heal(conn, StubClient(find_candidates=[], working=["#new"]), step_name="点空白")
    check("无候选不自愈", r_none["attempted"] is False and "候选" in str(r_none.get("reason")),
          str(r_none))

    # 候选全都验证不过 → failed 事件
    r_bad = heal(conn, StubClient(find_candidates=["#ghost"], working=[]), step_name="点幽灵")
    check("候选全失败记 failed 事件",
          r_bad["attempted"] is True and r_bad["status"] == "failed", str(r_bad))

    # 可信度阈值：只有低分候选（位置路径）不许盲试
    def _weak(_ctx: JsonDict, cands: list[JsonDict]) -> list[JsonDict]:
        return [{"selector": "#weak", "kind": "path", "score": 0.2, "source": "browser_find"}
                for _ in cands]

    r_weak = heal(conn, StubClient(find_candidates=["#weak"], working=["#weak"]),
                  step_name="点弱候选", ranker=_weak)
    check("低可信度候选不采信",
          r_weak["healed"] is False and "低于阈值" in dumps(r_weak["attempts"]), str(r_weak))

    # MCP 服务没有探针工具 → 降级为不自愈（不误报失败）
    r_notool = heal(conn, StubClient(find_candidates=["#new"], working=["#new"], tools=()),
                    step_name="点提交")
    check("缺探针工具时降级不自愈",
          r_notool["attempted"] is True and r_notool["status"] == "failed", str(r_notool))

    # 人工确认写回
    set_mode_direct(conn, "auto")
    healed_event_id = int(cast(Any, event_id))
    check("未登记元素时确认写回被挡",
          _raises(lambda: ui_heal_service.confirm_writeback(conn, healed_event_id,
                                                            project_id=1),
                  ErrorCode.PARAM_ERROR))
    element_id = add_element(conn, "提交按钮", "#old", page="/orders")
    writeback = ui_heal_service.confirm_writeback(conn, healed_event_id, project_id=1)
    conn.commit()
    element = conn.execute("SELECT selector, heal_count, last_healed_at FROM biz_ui_element"
                           " WHERE id = ?", (element_id,)).fetchone()
    check("确认写回更新元素定位器",
          writeback["written"] is True and element["selector"] == "#new", str(element))
    check("元素累计自愈次数 +1",
          int(element["heal_count"]) == 1 and str(element["last_healed_at"]) != "", str(element))
    check("写回后事件进 accepted 终态",
          conn.execute("SELECT status FROM biz_ui_heal_event WHERE id = ?",
                       (healed_event_id,)).fetchone()["status"] == "accepted")
    check("终态事件不可二次处理",
          _raises(lambda: ui_heal_service.confirm_writeback(conn, healed_event_id, project_id=1),
                  ErrorCode.ILLEGAL_OPERATION))
    check("写回写审计",
          conn.execute("SELECT COUNT(*) c FROM sys_audit_log WHERE resource_type='ui_heal_event'"
                       ).fetchone()["c"] >= 1)

    # 驳回 + 越权
    pending = conn.execute("SELECT id FROM biz_ui_heal_event WHERE status='suggested'").fetchone()
    if pending is None:
        check("存在待确认事件", False, "suggest 档未落事件")
    else:
        rejected = ui_heal_service.reject(conn, int(pending["id"]), project_id=1)
        conn.commit()
        check("驳回进终态", rejected["event"]["status"] == "rejected")
    conn.execute("UPDATE biz_ui_heal_event SET project_id = 2 WHERE id = ?",
                 (int(healed_event_id),))
    conn.commit()
    check("跨项目按不存在处理",
          _raises(lambda: ui_heal_service.get_event(conn, int(healed_event_id), 1),
                  ErrorCode.RESOURCE_NOT_FOUND))

    stats = ui_heal_service.stats(conn)
    check("统计口径可用",
          stats["total"] >= 5 and 0.0 <= stats["healRate"] <= 1.0
          and stats["cacheSize"] >= 1, str(stats))


def _raises(action: Any, code: int) -> bool:
    try:
        action()
    except AppError as exc:
        return bool(exc.code == code)
    return False


def _raises_mode(conn: sqlite3.Connection, value: str) -> bool:
    return _raises(lambda: ui_heal_service.set_mode(conn, value), ErrorCode.PARAM_ERROR)


# ---------------- B. 场景执行 ----------------

class Api:
    def __init__(self, app: Flask) -> None:
        self.client = app.test_client()
        self.project_id: int | None = None

    def data(self, method: str, path: str, payload: JsonDict | None = None) -> Any:
        target = path
        if self.project_id and "projectId=" not in target:
            target = f"{target}{'&' if '?' in target else '?'}projectId={self.project_id}"
        resp: TestResponse = self.client.open(target, method=method, json=payload)
        body = resp.get_json(silent=True) or {}
        if body.get("code") != ErrorCode.SUCCESS:
            raise AssertionError(f"{method} {path} code={body.get('code')} msg={body.get('message')}")
        return body.get("data")


def part_b(workdir: pathlib.Path) -> None:
    db_path = workdir / "check_ui_heal_http.db"
    init_db(db_path)
    app = create_app(AppConfig(
        host="127.0.0.1", port=8760, debug=False, db_path=db_path,
        log_path=workdir / "check.log", deploy_log_path=workdir / "deploy.log",
        secret_key_path=workdir / ".secret_key",
        prompts_dir=ROOT / "backend" / "prompts",
        static_dir=ROOT / "backend" / "aitp" / "static",
    ))
    api = Api(app)
    project = api.data("POST", "/api/v1/projects", {"name": "自愈场景门禁", "code": "GATE-HEAL2"})
    pid = int(project["id"])
    api.project_id = pid
    mock = ROOT / "backend" / "scripts" / "mock_mcp_server.py"
    api.data("PUT", "/api/v1/exploratory/settings",
             {"mcpCommand": f'"{sys.executable}" "{mock}"'})

    os.environ["AITP_MCP_HEAL_FAIL"] = "#broken"
    os.environ["AITP_MCP_HEAL_CANDIDATES"] = "#fixed"
    os.environ["AITP_MCP_HEAL_LOCATOR"] = "#fixed"
    steps = [{"name": "点击提交", "type": "browser", "action": "click", "selector": "#broken"}]
    scn = api.data("POST", "/api/v1/api-scenarios",
                   {"projectId": pid, "name": "坏定位器场景", "steps": steps})
    try:
        run = api.data("POST", f"/api/v1/api-scenarios/{scn['id']}/run", {})
        step = run["runs"][0]["steps"][0]
        check("真实 MCP 链路自愈后步骤通过", step["passed"] is True, str(step.get("message")))
        check("步骤带 healed 标记",
              step.get("healed", {}).get("healed") is True
              and step["healed"]["newLocator"] == "#fixed", str(step.get("healed")))
        listing = api.data("GET", f"/api/v1/ui-heal?projectId={pid}")
        check("事件列表可按项目查", listing["total"] >= 1, str(listing["total"]))
        first = listing["list"][0]
        check("事件关联到执行记录",
              int(first.get("scenarioRunId") or 0) == int(run["runId"]), str(first))
        check("事件带中文状态", first["statusLabel"] == "已自愈"
              and first["failureKindLabel"] == "定位器失效", str(first))
        check("元素库不因自愈被改",
              api.data("GET", f"/api/v1/automation/ui-elements?projectId={pid}")["list"] == [])

        # 关闭档：行为回到改造前
        api.data("PUT", "/api/v1/ui-heal/mode", {"mode": "off"})
        check("模式开关写读一致",
              api.data("GET", f"/api/v1/ui-heal/mode")["mode"] == "off")
        run_off = api.data("POST", f"/api/v1/api-scenarios/{scn['id']}/run", {})
        step_off = run_off["runs"][0]["steps"][0]
        check("关闭后步骤保持失败", step_off["passed"] is False, str(step_off))
        check("关闭后 healed 为空", not step_off.get("healed"), str(step_off.get("healed")))

        # 建议档：失败但给出建议
        api.data("PUT", "/api/v1/ui-heal/mode", {"mode": "suggest"})
        run_sug = api.data("POST", f"/api/v1/api-scenarios/{scn['id']}/run", {})
        step_sug = run_sug["runs"][0]["steps"][0]
        check("建议档步骤失败但留建议",
              step_sug["passed"] is False
              and step_sug["healed"]["status"] == "suggested"
              and "自愈建议" in str(step_sug["message"]), str(step_sug))

        # 写回入口在 auto 档也只认人工确认
        api.data("PUT", "/api/v1/ui-heal/mode", {"mode": "auto"})
        pending = [e for e in api.data("GET", f"/api/v1/ui-heal?projectId={pid}&status=suggested")
                   ["list"]]
        if pending:
            element = api.data("POST", "/api/v1/automation/ui-elements", {
                "projectId": pid, "name": "提交按钮", "page": "订单列表", "selector": "#broken"})
            done = api.data("POST", f"/api/v1/ui-heal/{pending[0]['id']}/confirm",
                            {"projectId": pid})
            check("API 人工确认写回成功", done["written"] is True
                  and done["event"]["status"] == "accepted", str(done))
            after = api.data("GET", f"/api/v1/automation/ui-elements?projectId={pid}")["list"]
            check("元素库拿到新定位器与自愈计数",
                  after[0]["selector"] == "#fixed" and after[0]["healCount"] == 1, str(after[0]))
        else:
            check("API 人工确认写回成功", False, "没有待确认事件")
        bad = api.client.open("/api/v1/ui-heal/mode", method="PUT", json={"mode": "yes"})
        check("非法模式被参数校验挡住",
              (bad.get_json() or {}).get("code") == ErrorCode.PARAM_ERROR,
              str(bad.get_json()))
        check("非法模式不会写进配置",
              api.data("GET", "/api/v1/ui-heal/mode")["mode"] == "auto")
    finally:
        for key in ("AITP_MCP_HEAL_FAIL", "AITP_MCP_HEAL_CANDIDATES", "AITP_MCP_HEAL_LOCATOR"):
            os.environ.pop(key, None)


# ---------------- C. Sprint 2：脚本建议 / 批量审批 / 指标 / 角标 ----------------

def _row_conn(db_path: pathlib.Path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    return conn


def _loads_json(value: Any) -> JsonDict:
    parsed = loads(str(value or ""), {})
    return parsed if isinstance(parsed, dict) else {}


def _add_element_api(api: Api, page: str, name: str, selector: str) -> int:
    row = api.data("POST", "/api/v1/automation/ui-elements", {
        "projectId": api.project_id, "page": page, "name": name, "selector": selector,
    })
    return int(row["id"])


def _script(pid: int, name: str = "下单脚本", code: str = "AUTO-901") -> JsonDict:
    return {"id": 901, "script_no": code, "name": name, "category": "web", "project_id": pid}


def _failed_run(run_no: str, selector: str) -> JsonDict:
    return {
        "run_no": run_no,
        "status": "failed",
        "stderr": f'locator("{selector}").click: Timeout 30000ms exceeded.\n'
                  f"  - waiting for locator(\"{selector}\")",
        "error_message": "",
    }


def part_c(workdir: pathlib.Path) -> None:
    db_path = workdir / "check_ui_heal_script.db"
    init_db(db_path)
    app = create_app(AppConfig(
        host="127.0.0.1", port=8760, debug=False, db_path=db_path,
        log_path=workdir / "check.log", deploy_log_path=workdir / "deploy.log",
        secret_key_path=workdir / ".secret_key",
        prompts_dir=ROOT / "backend" / "prompts",
        static_dir=ROOT / "backend" / "aitp" / "static",
    ))
    api = Api(app)
    pid = int(api.data("POST", "/api/v1/projects",
                       {"name": "脚本自愈门禁", "code": "GATE-HEAL3"})["id"])
    api.project_id = pid
    _add_element_api(api, "订单列表", "提交按钮", "#brokenBtn")
    _add_element_api(api, "订单列表", "提交订单按钮", "#fixedBtn")
    _add_element_api(api, "结算页", "结算按钮", "#brokenPay")
    _add_element_api(api, "结算页", "结算提交按钮", "#fixedPay")

    conn = _row_conn(db_path)
    try:
        # 1) 脚本失败建议：按日志定位旧定位器 → 同页面相近元素作为候选
        result = ui_heal_service.suggest_from_script(
            conn, _script(pid), _failed_run("RUN-901", "#brokenBtn"))
        conn.commit()
        check("脚本失败生成待确认建议",
              result.get("attempted") is True and result.get("status") == "suggested"
              and result.get("newLocator") == "#fixedBtn", str(result))
        event = UiHealEventRepository(conn).get(int(result.get("eventId") or 0)) or {}
        check("脚本事件标记来源与引用",
              event.get("source_type") == "script"
              and str(event.get("source_ref")) == "script:AUTO-901/run:RUN-901"
              and event.get("page_key") == "订单列表", str(dict(event)))
        check("脚本建议不碰元素库",
              (_element_by_selector(conn, "#brokenBtn") or {}).get("selector") == "#brokenBtn")
        check("脚本建议不做假验证",
              (_loads_json(event.get("verify_json")) or {}).get("skipped") is True)

        again = ui_heal_service.suggest_from_script(
            conn, _script(pid), _failed_run("RUN-902", "#brokenBtn"))
        check("同一元素 24h 内不重复记",
              again.get("attempted") is False and "24 小时" in str(again.get("reason")),
              str(again))

        ui_heal_service.set_mode(conn, "off")
        conn.commit()
        off = ui_heal_service.suggest_from_script(
            conn, _script(pid), _failed_run("RUN-903", "#brokenPay"))
        check("关闭档脚本不给建议", off.get("attempted") is False, str(off))
        ui_heal_service.set_mode(conn, "auto")
        conn.commit()

        api_only = ui_heal_service.suggest_from_script(
            conn, {**_script(pid), "category": "api"}, _failed_run("RUN-904", "#brokenPay"))
        check("接口脚本不参与自愈", api_only.get("attempted") is False)
        no_selector = ui_heal_service.suggest_from_script(
            conn, _script(pid), {"run_no": "RUN-905", "status": "failed",
                                 "stderr": "AssertionError: 余额不对", "error_message": ""})
        check("识别不到定位器就不建议", no_selector.get("attempted") is False)
        hardcoded = ui_heal_service.suggest_from_script(
            conn, _script(pid), _failed_run("RUN-906", "#notInLibrary"))
        check("写死定位器不在元素库时只说明原因",
              hardcoded.get("attempted") is False and "元素库" in str(hardcoded.get("reason")),
              str(hardcoded))

        _add_element_api(api, "页脚", "页眉标题", "#brokenHeader")
        _add_element_api(api, "页脚", "页脚版权", "#copyright")
        weak = ui_heal_service.suggest_from_script(
            conn, _script(pid), _failed_run("RUN-907", "#brokenHeader"))
        conn.commit()
        check("相近度不足时落失败事件而不是瞎建议",
              weak.get("attempted") is True and weak.get("status") == "failed"
              and weak.get("newLocator") == "", str(weak))

        # 2) 批量审批：确认写回 / 驳回带理由 / 终态不可重复处理
        pay = ui_heal_service.suggest_from_script(
            conn, _script(pid), _failed_run("RUN-908", "#brokenPay"))
        conn.commit()
        ids = [int(result["eventId"]), int(pay["eventId"])]
        done = api.data("POST", "/api/v1/ui-heal/batch-confirm",
                        {"ids": ids, "projectId": pid})
        check("批量确认写回全部成功",
              done.get("done") == 2 and done.get("skipped") == 0, str(done))
        elements = api.data("GET", "/api/v1/automation/ui-elements?projectId=" + str(pid))["list"]
        check("批量写回后元素库换成候选定位器",
              {e["selector"] for e in elements} >= {"#fixedBtn", "#fixedPay"}, str(elements))
        accepted = api.data("GET", f"/api/v1/ui-heal?projectId={pid}&status=accepted")
        check("批量确认后事件进入已写回", accepted.get("total") == 2, str(accepted.get("total")))

        redo = api.data("POST", "/api/v1/ui-heal/batch-reject",
                        {"ids": ids, "projectId": pid, "note": "重复处理"})
        check("终态事件批量处理被逐条跳过",
              redo.get("done") == 0 and redo.get("skipped") == 2
              and "终态" in str(redo["results"][0]["message"]), str(redo))

        header = ui_heal_service.suggest_from_script(
            conn, _script(pid), _failed_run("RUN-910", "#copyright"))
        conn.commit()
        rejected = api.data("POST", "/api/v1/ui-heal/batch-reject",
                            {"ids": [int(header["eventId"])], "projectId": pid,
                             "note": "误报，已人工核对"})
        check("批量驳回记录处理理由", rejected.get("done") == 1, str(rejected))
        rejected_event = api.data("GET", f"/api/v1/ui-heal/{int(header['eventId'])}")
        check("驳回理由写入处理意见",
              rejected_event.get("reviewNote") == "误报，已人工核对", str(rejected_event))

        empty = api.client.open("/api/v1/ui-heal/batch-confirm", method="POST",
                                json={"ids": [], "projectId": pid}).get_json() or {}
        check("批量接口拒绝空选择", empty.get("code") == ErrorCode.PARAM_ERROR, str(empty))
        bad_source = api.client.open(f"/api/v1/ui-heal?projectId={pid}&source=bogus").get_json() or {}
        check("非法来源筛选被参数校验挡住",
              bad_source.get("code") == ErrorCode.PARAM_ERROR, str(bad_source))
        only_script = api.data("GET", f"/api/v1/ui-heal?projectId={pid}&source=script")
        check("按来源筛选只返回脚本事件",
              only_script["total"] >= 1
              and all(item["sourceType"] == "script" for item in only_script["list"]),
              str(only_script["total"]))

        # 3) 指标：来源/类型/页面分布与 14 日趋势
        stats = api.data("GET", "/api/v1/ui-heal/stats")
        check("指标带来源分布",
              any(item["source"] == "script" and item["total"] >= 2
                  for item in stats.get("bySource") or []), str(stats.get("bySource")))
        check("指标带失败类型分布",
              any(item["kind"] == "locator_invalid" for item in stats.get("byKind") or []),
              str(stats.get("byKind")))
        check("指标带高频页面",
              any(item["pageKey"] == "订单列表" for item in stats.get("topPages") or []),
              str(stats.get("topPages")))
        trend = stats.get("trend") or []
        check("趋势按 14 天补齐且今天有数",
              len(trend) == 14 and int(trend[-1]["total"]) >= 1, str(trend[-1] if trend else []))

        # 4) 待确认角标：suggested / healed 都算，处理完归零
        _add_element_api(api, "详情页", "详情按钮", "#brokenDetail")
        _add_element_api(api, "详情页", "详情提交按钮", "#fixedDetail")
        pending = ui_heal_service.suggest_from_script(
            conn, _script(pid), _failed_run("RUN-911", "#brokenDetail"))
        conn.commit()
        check("待确认建议已生成", pending.get("status") == "suggested", str(pending))
        badge = api.data("GET", f"/api/v1/badges?projectId={pid}")
        check("待确认自愈事件进导航角标",
              int(badge["items"]["ui_heal"]) == 1, str(badge["items"]))
        api.data("POST", f"/api/v1/ui-heal/{int(pending['eventId'])}/reject",
                 {"projectId": pid, "note": ""})
        badge2 = api.data("GET", f"/api/v1/badges?projectId={pid}")
        check("处理完角标归零", int(badge2["items"]["ui_heal"]) == 0, str(badge2["items"]))
    finally:
        conn.close()


def _element_by_selector(conn: sqlite3.Connection, selector: str) -> JsonDict | None:
    row = conn.execute("SELECT * FROM biz_ui_element WHERE selector = ? LIMIT 1",
                       (selector,)).fetchone()
    return dict(row) if row else None


def main() -> int:
    workdir = pathlib.Path(tempfile.mkdtemp(prefix="aitp_ui_heal_"))
    conn: sqlite3.Connection | None = None
    try:
        conn = new_db(workdir / "check_ui_heal.db")
        part_a(conn)
        conn.close()
        conn = None
        part_b(workdir)
        part_c(workdir)
    finally:
        if conn is not None:
            conn.close()
        shutil.rmtree(workdir, ignore_errors=True)
    print(f"\nPASS={_passed} FAIL={_failed}")
    if _failures:
        print("失败项：" + "、".join(_failures))
    return 1 if _failed else 0


if __name__ == "__main__":
    sys.exit(main())
