"""验证 Web 探索性测试（GAP-45）：MCP 驱动→留证据→产物进待审池→审核转缺陷。

    python backend/scripts/check_exploratory_web.py

全部在临时库 + 本机临时 stdio MCP 桩上运行，不读写正式数据、不调模型、不起浏览器；
探索执行走任务队列，门禁轮询会话状态直到收口。
"""

from __future__ import annotations

import base64
import json
import os
import pathlib
import sqlite3
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone
from typing import Any, cast

cast(Any, sys.stdout).reconfigure(encoding="utf-8", errors="replace")

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from aitp.app import create_app  # noqa: E402
from aitp.config import AppConfig  # noqa: E402
from aitp.db.migrator import applied_versions, init_db  # noqa: E402
from aitp.errors import ErrorCode  # noqa: E402
from aitp.repositories.sys_config_repo import SysConfigRepository  # noqa: E402
from aitp.services import exploratory_service as es  # noqa: E402
from flask import Flask  # noqa: E402

JsonDict = dict[str, Any]
V1 = "/api/v1"
STUB = ROOT / "backend" / "scripts" / "mock_mcp_server.py"
_passed = 0
_failed = 0


def check(name: str, condition: bool, detail: str = "") -> bool:
    global _passed, _failed
    if condition:
        _passed += 1
        print(f"[PASS] {name}")
        return True
    _failed += 1
    print(f"[FAIL] {name}  {detail}")
    return False


class Api:
    def __init__(self, app: Flask) -> None:
        self.client = app.test_client()
        self.scope_project_id: int | None = None

    def _scoped(self, path: str) -> str:
        if self.scope_project_id and "projectId=" not in path:
            sep = "&" if "?" in path else "?"
            return f"{path}{sep}projectId={self.scope_project_id}"
        return path

    def call(self, method: str, path: str, payload: JsonDict | None = None) -> tuple[Any, JsonDict]:
        path = self._scoped(path)
        resp = self.client.open(path, method=method, json=payload)
        body = resp.get_json(silent=True)
        if body is None:
            body = {"code": -1, "message": "非 JSON 响应", "data": None}
        if method == "POST" and path.split("?")[0].rstrip("/").endswith("/projects"):
            data = body.get("data")
            if isinstance(data, dict) and data.get("id"):
                self.scope_project_id = int(data["id"])
        return resp, cast(JsonDict, body)

    def data(self, method: str, path: str, payload: JsonDict | None = None) -> Any:
        _, body = self.call(method, path, payload)
        if body.get("code") != ErrorCode.SUCCESS:
            raise AssertionError(f"{method} {path} 失败: code={body.get('code')} msg={body.get('message')}")
        return body.get("data")

    def expect(self, name: str, method: str, path: str, code: int,
               payload: JsonDict | None = None) -> JsonDict:
        _, body = self.call(method, path, payload)
        check(name, body.get("code") == code, f"code={body.get('code')} msg={body.get('message')}")
        return body


def build_app(workdir: pathlib.Path) -> Flask:
    db_path = workdir / "exploratory.db"
    init_db(db_path)
    # 门禁串行化任务队列：默认并发=2 的 worker 线程会与进程级 os.environ
    # （AITP_MCP_ANOMALY_STEPS/KIND、MISSING_TOOL，桩子进程 spawn 时继承）交叉，
    # 满载时表现为「单跑绿、套内偶发红」。本门禁只关心单个会话，降到 1 即可确定性复现。
    cfg_conn = sqlite3.connect(db_path)
    try:
        SysConfigRepository(cfg_conn).set_value(
            "task.queue.concurrency", "1", "int", "探索门禁串行执行")
        cfg_conn.commit()
    finally:
        cfg_conn.close()
    cfg = AppConfig(
        host="127.0.0.1", port=8771, debug=False, db_path=db_path,
        log_path=workdir / "exploratory.log", deploy_log_path=workdir / "deploy.log",
        secret_key_path=workdir / ".secret_key", prompts_dir=ROOT / "backend" / "prompts",
        static_dir=ROOT / "backend" / "aitp" / "static",
    )
    return create_app(cfg)


def mcp_command() -> str:
    return f'"{sys.executable}" "{STUB}"'


_TERMINAL = ("done", "failed", "cancelled")
#: 轮询截止：worker 线程 + 桩子进程 + 5 步执行在满载 CI 上仍可能偏慢，
#: 给足预算；可用 AITP_EXP_POLL_TIMEOUT 覆盖。
_POLL_TIMEOUT = float(os.environ.get("AITP_EXP_POLL_TIMEOUT", "180") or 180)


def _poll_session(api: Api, session_id: int) -> JsonDict | None:
    """读会话详情；瞬时失败（DB 锁 / 500 / data 为空）返回 None 让调用方重试，不判死。

    探索执行由后台 worker 线程写库，轮询读与写并发时可能撞 SQLite 锁并短暂返回非成功码；
    这才是「单跑绿、套内偶发红」的来源——不能把一次抖动当成业务失败。
    """
    try:
        _, body = api.call("GET", f"{V1}/exploratory/sessions/{session_id}")
    except Exception:  # noqa: BLE001 - 读失败交给轮询重试
        return None
    if body.get("code") != ErrorCode.SUCCESS:
        return None
    data = body.get("data")
    if not isinstance(data, dict) or "session" not in data:
        return None
    return cast(JsonDict, data)


def wait_session(api: Api, session_id: int, timeout: float | None = None) -> JsonDict:
    deadline = time.time() + (_POLL_TIMEOUT if timeout is None else timeout)
    last = ""
    while time.time() < deadline:
        detail = _poll_session(api, session_id)
        if detail is not None:
            last = str(detail["session"].get("status") or last)
            if last in _TERMINAL:
                return detail
        time.sleep(0.4)
    raise AssertionError(f"探索会话 {session_id} 执行超时（最后状态 {last or '未知'}）")


def wait_any(api: Api, session_id: int, timeout: float | None = None) -> str:
    """轮询直到收口，返回最终状态；不因 failed 抛错（测失败路径用）。"""
    deadline = time.time() + (_POLL_TIMEOUT if timeout is None else timeout)
    status = ""
    while time.time() < deadline:
        detail = _poll_session(api, session_id)
        if detail is not None:
            status = str(detail["session"].get("status") or status)
            if status in _TERMINAL:
                return status
        time.sleep(0.4)
    raise AssertionError(f"探索会话 {session_id} 等待超时（最后 {status or '未知'}）")


def write_log(workdir: pathlib.Path, window: int = es.MAX_LOG_WINDOW) -> tuple[pathlib.Path, str, str]:
    """写一份带时间戳的日志：inside 用当前时刻（贴近即将发生的异常步），
    outside 放到窗口（±window 秒）之外，保证切片只命中 inside。

    切片窗口锚在 [min(detected,last_ok)-W, max(detected,last_ok)+W]，last_ok 是异常步前
    的 OK 步；所以 inside 时间戳只要贴近「发起运行」时刻就必落在窗口内，与执行耗时的
    绝对长短无关——这是消除「单跑绿、套内偶发红」的关键（提前很久写死的时间戳会随
    负载漂出窗口）。
    """
    now = datetime.now(timezone.utc)
    inside = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    outside = (now - timedelta(seconds=window + 25)).strftime("%Y-%m-%dT%H:%M:%SZ")
    log_path = workdir / "app.log"
    log_path.write_text(
        f"{outside} INFO order service boot\n"
        f"{inside} ERROR payment callback duplicate amount=200\n",
        encoding="utf-8",
    )
    return log_path, inside, outside


def main() -> int:
    workdir = pathlib.Path(tempfile.mkdtemp(prefix="aitp-exploratory-"))
    db_path = workdir / "exploratory.db"
    try:
        app = build_app(workdir)
        api = Api(app)
        project_id = int(api.data("POST", f"{V1}/projects", {"code": "EXP", "name": "探索项目"})["id"])

        # ---- 迁移与表 ----
        conn = sqlite3.connect(db_path)
        conn.row_factory = sqlite3.Row
        check("迁移 056 已应用", 56 in applied_versions(conn))
        check("迁移 068 已应用", 68 in applied_versions(conn))
        check("探索会话表已建立", conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='biz_exploration_session'"
        ).fetchone() is not None)
        check("探索步骤表已建立", conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='biz_exploration_step'"
        ).fetchone() is not None)
        check("待审池带 bug_id 列", "bug_id" in {
            r[1] for r in conn.execute("PRAGMA table_info(biz_knowledge_draft)").fetchall()})
        check("探索步带 bug_id 列", "bug_id" in {
            r[1] for r in conn.execute("PRAGMA table_info(biz_exploration_step)").fetchall()})
        conn.close()

        # ---- 配置读写与边界 ----
        settings = api.data("GET", f"{V1}/exploratory/settings")
        check("默认配置可读", settings["maxSteps"] == 20 and settings["logWindowSeconds"] == 5,
              str(settings))
        check("钉住工具齐全", len(settings["pinnedTools"]) == 7, str(settings.get("pinnedTools")))
        bad = api.expect("步数越界被拒", "PUT", f"{V1}/exploratory/settings",
                          ErrorCode.PARAM_ERROR, {"maxSteps": 999})
        check("越界返回参数错误", bad["code"] == ErrorCode.PARAM_ERROR, str(bad))
        bad_window = api.expect("日志窗口越界被拒", "PUT", f"{V1}/exploratory/settings",
                                 ErrorCode.PARAM_ERROR, {"logWindowSeconds": 0})
        check("窗口下界=1", bad_window["code"] == ErrorCode.PARAM_ERROR, str(bad_window))
        too_many_logs = api.expect("日志来源超 5 个被拒", "PUT", f"{V1}/exploratory/settings",
                                    ErrorCode.PARAM_ERROR, {
                                        "logSources": [{"name": f"s{i}", "path": f"/tmp/{i}.log"}
                                                       for i in range(6)]})
        check("日志来源上限 5", too_many_logs["code"] == ErrorCode.PARAM_ERROR, str(too_many_logs))
        log_path, _inside, outside = write_log(workdir)
        saved = api.data("PUT", f"{V1}/exploratory/settings", {
            "mcpCommand": mcp_command(), "logWindowSeconds": es.MAX_LOG_WINDOW,
            "logSources": [{"name": "app", "path": str(log_path), "source": "file"}],
        })
        check("配置保存成功", saved["mcpCommand"] == mcp_command() and len(saved["logSources"]) == 1,
              str(saved))

        meta = api.data("GET", f"{V1}/exploratory/meta")
        check("meta 提供驱动/状态/异常枚举",
              len(meta["drivers"]) == 2 and len(meta["statuses"]) == 6 and len(meta["anomalyTypes"]) == 4,
              str(meta)[:200])

        # ---- 未配置 MCP 命令时拒绝运行 ----
        conn = sqlite3.connect(db_path)
        conn.execute("UPDATE sys_config SET config_value=? WHERE config_key=?",
                     (json.dumps({**es.DEFAULT_SETTINGS, "mcpCommand": ""}, ensure_ascii=False),
                      es.SETTINGS_KEY))
        conn.commit()
        sess_no_mcp = api.data("POST", f"{V1}/exploratory/sessions", {
            "projectId": project_id, "targetUrl": "http://x.local/", "plan": [],
        })
        api.expect("无 MCP 命令拒绝运行", "POST",
                   f"{V1}/exploratory/sessions/{sess_no_mcp['id']}/run",
                   ErrorCode.ILLEGAL_OPERATION)
        # 恢复配置
        api.data("PUT", f"{V1}/exploratory/settings", {"mcpCommand": mcp_command(),
                                                        "logSources": [{"name": "app", "path": str(log_path)}]})
        conn.close()

        # ---- 钉住工具缺失时运行失败（服务缺工具）----
        plan_missing = [
            {"action": "navigate", "url": "http://stub.local/"},
            {"action": "snapshot"},
        ]
        s_missing = api.data("POST", f"{V1}/exploratory/sessions", {
            "projectId": project_id, "targetUrl": "http://stub.local/", "driver": "scripted",
            "plan": plan_missing, "maxSteps": 2,
        })
        check("会话创建为草稿", s_missing["status"] == "draft", str(s_missing["status"]))
        # 直接调 service 层：注入缺失工具环境，同步执行以拿到 McpError
        os.environ["AITP_MCP_MISSING_TOOL"] = "browser_snapshot"
        try:
            srow = api.data("GET", f"{V1}/exploratory/sessions/{s_missing['id']}")
            from aitp.services import exploratory_service as _es
            direct = sqlite3.connect(db_path)
            direct.row_factory = sqlite3.Row
            try:
                _es.execute_session(direct, s_missing["id"], db_path)
                check("缺工具时探索失败", False, "should have raised")
            except Exception as exc:
                check("缺工具时探索失败", "缺少钉住工具" in str(exc), str(exc)[:120])
            finally:
                direct.close()
        finally:
            os.environ.pop("AITP_MCP_MISSING_TOOL", None)
        api.data("POST", f"{V1}/exploratory/sessions/{s_missing['id']}/run")
        _resp, body = api.call("POST", f"{V1}/exploratory/sessions/{s_missing['id']}/run")
        check("重复运行被拒", body["code"] == ErrorCode.ILLEGAL_OPERATION, str(body))
        # 等这个早先的会话收口，避免它在本轮注入异常的环境下执行、污染产物断言
        wait_any(api, s_missing["id"])

        # ---- 主流程：异常注入（http_error on step 2 & 4）----
        os.environ["AITP_MCP_ANOMALY_STEPS"] = "2,4"
        os.environ["AITP_MCP_ANOMALY_KIND"] = "http"
        log_inside = None
        now = datetime.now(timezone.utc)
        main_plan = [
            {"action": "navigate", "url": "http://stub.local/orders"},
            {"action": "click", "selector": "#reload"},
            {"action": "type", "selector": "#password", "value": "SuperSecret123!"},
            {"action": "snapshot"},
            {"action": "click", "selector": "#pay"},
        ]
        sess = api.data("POST", f"{V1}/exploratory/sessions", {
            "projectId": project_id, "name": "下单探索", "targetUrl": "http://stub.local/orders",
            "driver": "scripted", "plan": main_plan, "maxSteps": 5,
        })
        check("会话编号 EX- 前缀", str(sess["sessionNo"]).startswith("EX-"), sess["sessionNo"])
        # 贴近发起时刻刷新日志时间戳：inside 行锚到即将执行的 step1，避免随负载漂出 ±窗口
        write_log(workdir)
        api.data("POST", f"{V1}/exploratory/sessions/{sess['id']}/run")
        detail = wait_session(api, sess["id"])
        srow = detail["session"]
        check("会话执行完成", srow["status"] == "done", srow.get("errorMessage"))
        check("未降级（有脚本驱动）", not srow["degraded"], str(srow.get("degraded")))
        check("步数收口", srow["stepDone"] == 5 and srow["stepTotal"] == 5, str(srow["stepDone"]))
        check("异常步数为 2", srow["anomalyCount"] == 2, str(srow["anomalyCount"]))

        listed = api.data("GET",
                          f"{V1}/exploratory/sessions?keyword={sess['sessionNo']}&pageSize=5")
        check("会话列表支持关键词筛选",
              any(int(item["id"]) == int(sess["id"]) for item in listed["list"]),
              str(listed)[:200])
        empty = api.data("GET", f"{V1}/exploratory/sessions?keyword=NO-SUCH-SESSION&pageSize=5")
        check("关键词无命中返回空列表", empty["list"] == [], str(empty)[:200])

        steps = detail["steps"]
        check("步骤按序留痕", [s["stepNo"] for s in steps] == [1, 2, 3, 4, 5], str([s["stepNo"] for s in steps]))
        anom = [s for s in steps if s["isAnomaly"]]
        check("异常步定位正确", [s["stepNo"] for s in anom] == [2, 4], str([s["stepNo"] for s in anom]))
        check("异常类型为接口错误",
              all(s["anomalyType"] == "http_error" for s in anom), str([s["anomalyType"] for s in anom]))
        check("检测锚点非空", all(s["detectedAt"] for s in anom), str([s["detectedAt"] for s in anom]))
        ok_step = [s for s in steps if s["stepNo"] == 3][0]
        check("正常步无锚点", not ok_step["detectedAt"] and not ok_step["isAnomaly"], str(ok_step))

        # ---- 输入脱敏 ----
        type_step = [s for s in steps if s["stepNo"] == 3][0]
        check("口令输入已脱敏", type_step["inputMasked"] == "[输入已脱敏]", str(type_step["inputMasked"]))
        check("脱敏后无明文口令", "SuperSecret" not in (type_step["inputMasked"] or ""),
              str(type_step["inputMasked"]))

        # ---- 证据包：双锚点窗口 / 3 截图 / traceId / 网络 ----
        ev_ids = [s["evidenceId"] for s in anom]
        check("每个异常步都有证据", all(ev_ids), str(ev_ids))
        first_ev = api.data("GET", f"{V1}/exploratory/steps/{anom[0]['id']}/evidence")
        check("证据来源为 exploratory", first_ev["sourceType"] == "exploratory", str(first_ev["sourceType"]))
        check("证据结论为失败", first_ev["result"] == "failed", str(first_ev["result"]))
        check("异常强制 3 张截图", len(first_ev["attachments"]) == 3,
              str(len(first_ev["attachments"])))
        att = first_ev["attachments"][0]
        check("截图内容非空 base64", bool(base64.b64decode(att.get("data") or "") or att.get("filePath")),
              str(att))
        check("证据带 traceId", bool(first_ev["traceId"]), str(first_ev.get("traceId")))
        ref = first_ev["sourceRef"]
        check("证据引用异常步", ref.get("table") == "biz_exploration_step" and ref.get("id"),
              str(ref)[:200])
        check("证据网络快照含 5xx", "500" in (first_ev["requestSummary"] or ""),
              first_ev["requestSummary"][:200])
        log_summary = first_ev["logSummary"] or ""
        check("日志切片命中窗口内行", "payment callback duplicate" in log_summary, log_summary[:120])
        check("日志切片排除窗口外行", "order service boot" not in log_summary, log_summary[:120])

        # ---- 产物进待审池，不直接写缺陷 ----
        conn = sqlite3.connect(db_path)
        conn.row_factory = sqlite3.Row
        bug_count = int(conn.execute("SELECT COUNT(*) FROM biz_bug").fetchone()[0])
        conn.close()
        check("探索异常未直接写缺陷库", bug_count == 0, str(bug_count))
        drafts = api.data("GET", f"{V1}/knowledge/drafts", )
        draft_list = drafts["list"]
        main_step_ids = {int(item["id"]) for item in steps}
        exp_drafts = [
            d for d in draft_list
            if d["sourceType"] == "exploratory" and int(d.get("refId") or 0) in main_step_ids
        ]
        check("异常产物进待审池", len(exp_drafts) >= 1, str(len(exp_drafts)))
        check("产物标记需人工审核", all(d.get("reviewRequired") for d in exp_drafts),
              str([d.get("reviewRequired") for d in exp_drafts]))
        first_draft = exp_drafts[0]
        check("产物引用探索步", first_draft["refType"] == "exploration_step" and first_draft["refId"],
              str((first_draft.get("refType"), first_draft.get("refId"))))
        draft_step = next(
            (s for s in anom if int(s["id"]) == int(first_draft["refId"] or 0)), None)
        direct_step = next(
            (s for s in anom if int(s["id"]) != int(first_draft["refId"] or 0)), None)
        check("待审产物能定位到异常步", draft_step is not None, str(first_draft.get("refId")))
        check("至少一条异常没有待审产物（可测直接登记）", direct_step is not None,
              str([s["id"] for s in anom]))
        assert draft_step is not None and direct_step is not None

        # ---- 去重：同会话第二个相同异常被跳过 ----
        check("重复异常被去重跳过（只 1 条产物）", len(exp_drafts) == 1, str(len(exp_drafts)))

        # ---- P1-7 异常一键登记缺陷：无产物（被去重跳过）直接建缺陷 ----
        second = direct_step if direct_step is not None else anom[1]
        direct = api.data("POST",
                          f"{V1}/exploratory/sessions/{sess['id']}/steps/{second['id']}/to-bug")
        check("去重跳过的异常也能一键登记缺陷",
              bool(direct["bugId"]) and not direct["alreadyLinked"], str(direct))
        check("直接登记带出 AI 缺陷编号", str(direct["bugNo"]).startswith("AI_BUG-"), str(direct["bugNo"]))
        again = api.data("POST",
                         f"{V1}/exploratory/sessions/{sess['id']}/steps/{second['id']}/to-bug")
        check("重复登记幂等返回同一缺陷",
              again["bugId"] == direct["bugId"] and again["alreadyLinked"], str(again))
        conn = sqlite3.connect(db_path)
        conn.row_factory = sqlite3.Row
        check("直接登记缺陷已落库", conn.execute(
            "SELECT COUNT(*) FROM biz_bug WHERE id = ?", (int(direct["bugId"]),)).fetchone()[0] == 1)
        check("直接登记证据挂到缺陷", conn.execute(
            "SELECT COUNT(*) FROM biz_execution_evidence WHERE source_type='exploratory'"
            " AND source_row_id = ? AND bug_id = ?",
            (int(second["id"]), int(direct["bugId"]))).fetchone()[0] >= 1)
        step_row = conn.execute("SELECT bug_id FROM biz_exploration_step WHERE id = ?",
                                (int(second["id"]),)).fetchone()
        check("异常步回写 bug_id",
              int(step_row["bug_id"] or 0) == int(direct["bugId"]), str(dict(step_row)))
        conn.close()
        api.expect("正常步不能登记缺陷", "POST",
                   f"{V1}/exploratory/sessions/{sess['id']}/steps/{steps[0]['id']}/to-bug",
                   ErrorCode.ILLEGAL_OPERATION)
        api.expect("不存在的步骤按 404 处理", "POST",
                   f"{V1}/exploratory/sessions/{sess['id']}/steps/999999/to-bug",
                   ErrorCode.RESOURCE_NOT_FOUND)

        # ---- 审核通过 → 转缺陷 + 证据挂载 ----
        review = api.data("POST", f"{V1}/knowledge/drafts/{first_draft['id']}/review",
                          {"action": "approve", "reviewer": "门禁", "comment": "确认是真缺陷"})
        bug_id = review.get("bugId")
        check("审核通过转出缺陷", bool(bug_id), str(review))
        conn = sqlite3.connect(db_path)
        conn.row_factory = sqlite3.Row
        bug = conn.execute("SELECT * FROM biz_bug WHERE id=?", (int(bug_id),)).fetchone()
        check("缺陷已落库且 open", bug is not None and bug["status"] == "open", str(dict(bug) if bug else None))
        check("缺陷挂探索步证据", int(conn.execute(
            "SELECT COUNT(*) FROM biz_execution_evidence WHERE source_type='exploratory' AND bug_id=?",
            (int(bug_id),)).fetchone()[0]) >= 1)
        draft_row = conn.execute("SELECT review_status, bug_id FROM biz_knowledge_draft WHERE id=?",
                                 (int(first_draft["id"]),)).fetchone()
        check("待审条目标记已通过并登记 bug_id",
              draft_row["review_status"] == "approved" and int(draft_row["bug_id"] or 0) == int(bug_id),
              str(dict(draft_row)))
        synced = api.data("POST",
                          f"{V1}/exploratory/sessions/{sess['id']}/steps/{draft_step['id']}/to-bug")
        check("审核转缺陷后一键入口返回同一缺陷",
              synced["bugId"] == int(bug_id) and synced["alreadyLinked"], str(synced))
        rev_step = conn.execute("SELECT bug_id FROM biz_exploration_step WHERE id = ?",
                                (int(draft_step["id"]),)).fetchone()
        check("审核转缺陷回写异常步",
              int(rev_step["bug_id"] or 0) == int(bug_id), str(dict(rev_step)))
        conn.close()

        # 重复审核被拒
        api.expect("重复审核被拒", "POST",
                   f"{V1}/knowledge/drafts/{first_draft['id']}/review",
                   ErrorCode.ILLEGAL_OPERATION, {"action": "approve"})

        # ---- 有待审产物时一键登记：人工确认后自动走审核转缺陷 ----
        os.environ["AITP_MCP_ANOMALY_STEPS"] = "1"
        os.environ["AITP_MCP_ANOMALY_KIND"] = "http"
        try:
            psess = api.data("POST", f"{V1}/exploratory/sessions", {
                "projectId": project_id, "name": "待审异常一键转缺陷",
                "targetUrl": "http://stub.local/pending", "driver": "scripted",
                "plan": [{"action": "navigate", "url": "http://stub.local/pending"}], "maxSteps": 1,
            })
            api.data("POST", f"{V1}/exploratory/sessions/{psess['id']}/run")
            pdetail = wait_session(api, psess["id"])
            pstep = [s for s in pdetail["steps"] if s["isAnomaly"]][0]
            if not pstep.get("draftId"):
                # 去重会跳过重复异常，这里直接补一条待审产物，专测确认路径
                from aitp.repositories.knowledge_draft_repo import KnowledgeDraftRepository

                pconn = sqlite3.connect(db_path)
                pconn.row_factory = sqlite3.Row
                KnowledgeDraftRepository(pconn).create_draft(
                    "P1-7 待审异常确认", "探索异常待审产物",
                    summary="待审", category="踩坑记录", project_id=project_id,
                    source_type="exploratory", ref_type="exploration_step",
                    ref_id=int(pstep["id"]), ref_label="待审异常一键转缺陷",
                    producer="exploratory_web", review_required=True,
                )
                pconn.commit()
                pconn.close()
            once = api.data("POST",
                            f"{V1}/exploratory/sessions/{psess['id']}/steps/{pstep['id']}/to-bug")
            check("待审异常确认后一键转缺陷",
                  bool(once["bugId"]) and bool(once["draftId"]), str(once))
            pconn = sqlite3.connect(db_path)
            pconn.row_factory = sqlite3.Row
            pdraft = pconn.execute(
                "SELECT review_status, bug_id FROM biz_knowledge_draft WHERE id = ?",
                (int(once["draftId"]),)).fetchone()
            check("一键确认同时审核通过待审产物",
                  pdraft["review_status"] == "approved"
                  and int(pdraft["bug_id"] or 0) == int(once["bugId"]), str(dict(pdraft)))
            pconn.close()
        finally:
            os.environ.pop("AITP_MCP_ANOMALY_STEPS", None)
            os.environ.pop("AITP_MCP_ANOMALY_KIND", None)

        # ---- 无模型降级（driver=model 但无可用模型）----
        _original = getattr(es, "resolve_candidates")
        setattr(es, "resolve_candidates", lambda *a, **k: [])
        try:
            os.environ["AITP_MCP_ANOMALY_STEPS"] = ""
            model_plan = [{"action": "snapshot"}]
            msess = api.data("POST", f"{V1}/exploratory/sessions", {
                "projectId": project_id, "name": "模型驱动探索", "targetUrl": "http://stub.local/",
                "driver": "model", "plan": model_plan, "maxSteps": 1,
            })
            api.data("POST", f"{V1}/exploratory/sessions/{msess['id']}/run")
            mdetail = wait_session(api, msess["id"])
            mrow = mdetail["session"]
            check("无模型时降级完成探索", mrow["status"] == "done", mrow.get("errorMessage"))
            check("降级标记为真", bool(mrow["degraded"]), str(mrow.get("degraded")))
            check("降级说明已记录", "降级" in json.dumps(mrow.get("summary", {}), ensure_ascii=False)
                  or "降级" in json.dumps(mdetail.get("session", {}).get("summary", {}), ensure_ascii=False),
                  str(mrow.get("summary")))
        finally:
            setattr(es, "resolve_candidates", _original)
            os.environ.pop("AITP_MCP_ANOMALY_STEPS", None)
            os.environ.pop("AITP_MCP_ANOMALY_KIND", None)

        # ---- 跨项目隔离 ----
        other = int(api.data("POST", f"{V1}/projects", {"code": "EXP2", "name": "另一项目"})["id"])
        cross = api.expect("跨项目读会话按不存在处理", "GET",
                           f"{V1}/exploratory/sessions/{sess['id']}?projectId={other}",
                           ErrorCode.RESOURCE_NOT_FOUND)
        check("跨项目隔离返回 404", cross["code"] == ErrorCode.RESOURCE_NOT_FOUND, str(cross))
        api.expect("跨项目不能登记异常缺陷", "POST",
                   f"{V1}/exploratory/sessions/{sess['id']}/steps/{second['id']}/to-bug"
                   f"?projectId={other}",
                   ErrorCode.RESOURCE_NOT_FOUND)

        # ---- 删除与非法删除 ----
        # 上面造了隔壁项目，作用域切回主项目再删本轮会话
        api.scope_project_id = project_id
        api.expect("探索进行中/已完成可删除", "DELETE", f"{V1}/exploratory/sessions/{msess['id']}",
                   ErrorCode.SUCCESS)
        # ---- 审计留痕 ----
        conn = sqlite3.connect(db_path)
        audits = int(conn.execute(
            "SELECT COUNT(*) FROM sys_audit_log WHERE resource_type='exploration_session'").fetchone()[0])
        conn.close()
        check("探索会话有审计留痕", audits >= 1, str(audits))

    finally:
        os.environ.pop("AITP_MCP_ANOMALY_STEPS", None)
        os.environ.pop("AITP_MCP_ANOMALY_KIND", None)
        os.environ.pop("AITP_MCP_MISSING_TOOL", None)
    print("-" * 40)
    print(f"PASS={_passed} FAIL={_failed}")
    return 0 if _failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())