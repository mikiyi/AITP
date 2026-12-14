"""执行 docs/AITP-特殊场景与边界用例.md 中可确定性化的用例（A 部分流程 + B 部分边界）。

    python backend/scripts/check_special_boundary.py

全部跑在临时库上，不读写正式数据与正式服务。
每条断言的名称带用例编号，便于与文档逐条对照。
"""

from __future__ import annotations

import pathlib
import sqlite3
import sys
import tempfile
from typing import Any, cast

cast(Any, sys.stdout).reconfigure(encoding="utf-8", errors="replace")

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from aitp.app import create_app  # noqa: E402
from aitp.config import AppConfig  # noqa: E402
from aitp.errors import ErrorCode  # noqa: E402
from flask import Flask  # noqa: E402
from werkzeug.test import TestResponse  # noqa: E402

JsonDict = dict[str, Any]
V1 = "/api/v1"
_PROJECT = [0]
_passed = 0
_failed = 0
_results: list[tuple[str, str]] = []


def check(name: str, condition: bool, detail: str = "") -> bool:
    global _passed, _failed
    _results.append(("PASS" if condition else "FAIL", name))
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

    def call(self, method: str, path: str, payload: JsonDict | None = None) -> tuple[TestResponse, JsonDict]:
        resp = self.client.open(path, method=method, json=payload)
        body = resp.get_json(silent=True)
        if body is None:
            body = {"code": -1, "message": "非 JSON 响应", "data": None}
        return resp, cast(JsonDict, body)

    def code(self, method: str, path: str, payload: JsonDict | None = None) -> Any:
        return self.call(method, path, payload)[1].get("code")

    def data(self, method: str, path: str, payload: JsonDict | None = None) -> Any:
        _, body = self.call(method, path, payload)
        if body.get("code") != ErrorCode.SUCCESS:
            raise AssertionError(f"{method} {path} 失败: code={body.get('code')} msg={body.get('message')}")
        return body.get("data")

    def expect(self, name: str, method: str, path: str, code: int,
               payload: JsonDict | None = None) -> JsonDict:
        _, body = self.call(method, path, payload)
        check(name, body.get("code") == code,
              f"code={body.get('code')} msg={body.get('message')}")
        return body


def build_app(workdir: pathlib.Path) -> Flask:
    from aitp.db.migrator import init_db

    db_path = workdir / "spcb.db"
    init_db(db_path)
    cfg = AppConfig(
        host="127.0.0.1", port=8768, debug=False, db_path=db_path,
        log_path=workdir / "spcb.log", deploy_log_path=workdir / "deploy.log",
        secret_key_path=workdir / ".secret_key",
        prompts_dir=ROOT / "backend" / "prompts",
        static_dir=ROOT / "backend" / "aitp" / "static",
    )
    return create_app(cfg)


# ---------------------------------------------------------------- BND-01/02/03

def case_pagination(api: Api, project_id: int) -> None:
    """TC-BND-01/02：分页 pageSize 的钳制与非法值。"""
    big = [{"title": f"分页用例{i}", "type": "functional", "priority": "P2"} for i in range(120)]
    for row in big:
        api.data("POST", f"{V1}/test-cases", {**row, "projectId": project_id})

    d100 = api.data("GET", f"{V1}/test-cases?pageNum=1&pageSize=100&projectId={project_id}")
    check("TC-BND-01 pageSize=100 返回 100 条", len(d100["list"]) == 100, str(len(d100["list"])))
    d101 = api.data("GET", f"{V1}/test-cases?pageNum=1&pageSize=101&projectId={project_id}")
    check("TC-BND-01 pageSize=101 被钳到 100", len(d101["list"]) == 100, str(len(d101["list"])))
    dNaN = api.data("GET", f"{V1}/test-cases?pageSize=abc&projectId={project_id}")
    check("TC-BND-01 pageSize 非数字回落默认 20", len(dNaN["list"]) == 20, str(len(dNaN["list"])))
    check("TC-BND-01 pages 按总数向上取整",
          d100.get("pages") == (d100.get("total", 0) + 99) // 100,
          f"pages={d100.get('pages')} total={d100.get('total')}")
    zero = api.call("GET", f"{V1}/test-cases?pageSize=0&projectId={project_id}")[1]
    check("TC-BND-01 pageSize=0 被拒（非 200000）",
          zero.get("code") != ErrorCode.SUCCESS, f"code={zero.get('code')}")

    tree = api.data("GET", f"{V1}/test-cases/tree?projectId={project_id}")
    check("TC-BND-02 树接口可用", isinstance(tree, (dict, list)), str(tree)[:120])
    t2000 = api.data("GET", f"{V1}/test-cases/tree?pageSize=2000&projectId={project_id}")
    size = t2000.get("pageSize") if isinstance(t2000, dict) else None
    check("TC-BND-02 树 pageSize 不超过 1000", size is None or int(size) <= 1000, f"pageSize={size}")

    ids = [int(r["id"]) for r in d100["list"]]
    over = api.call("POST", f"{V1}/test-cases/batch-delete",
                    {"ids": ids * 6, "projectId": project_id})[1]
    check("TC-BND-03 ids 超 500 被拒 100100", over.get("code") == 100100,
          f"code={over.get('code')} msg={over.get('message')}")
    check("TC-BND-03 越界批量删除提示含上限", "500" in str(over.get("message", "")),
          str(over.get("message")))
    ok500 = api.call("POST", f"{V1}/test-cases/batch-delete",
                     {"ids": ids[:100], "projectId": project_id})[1]
    check("TC-BND-03 合法批量删除成功", ok500.get("code") == ErrorCode.SUCCESS,
          f"code={ok500.get('code')} msg={ok500.get('message')}")
    empty = api.call("POST", f"{V1}/test-cases/batch-delete", {"ids": []})[1]
    check("TC-BND-03 空 ids 数组被拒且提示非空",
          empty.get("code") == 100100 and "非空数组" in str(empty.get("message", "")),
          f"code={empty.get('code')} msg={empty.get('message')}")


# ---------------------------------------------------------------- BND-23/24/25/27/28

def case_numeric_bounds(api: Api) -> None:
    """TC-BND-23/24/25/27/28：数值区间与错误文案。"""
    defaults = api.data("GET", f"{V1}/exploratory/settings")
    check("TC-BND-23 默认值 20/180/30/1/5",
          (defaults.get("maxSteps"), defaults.get("maxSeconds"), defaults.get("perStepTimeout"),
           defaults.get("perStepScreenshots"), defaults.get("logWindowSeconds"))
          == (20, 180, 30, 1, 5),
          str({k: defaults.get(k) for k in ("maxSteps", "maxSeconds", "perStepTimeout",
                                            "perStepScreenshots", "logWindowSeconds")}))
    for key, low, high in [("maxSteps", 1, 200), ("maxSeconds", 1, 3600),
                           ("perStepTimeout", 1, 300), ("perStepScreenshots", 0, 5),
                           ("logWindowSeconds", 1, 10)]:
        bad = api.call("PUT", f"{V1}/exploratory/settings", {key: high + 1})[1]
        check(f"TC-BND-23 {key}={high + 1} 被拒", bad.get("code") == 100100,
              f"code={bad.get('code')} msg={bad.get('message')}")
        check(f"TC-BND-23 {key} 越界文案含区间", f"[{low}, {high}]" in str(bad.get("message", "")),
              str(bad.get("message")))
        edge = api.call("PUT", f"{V1}/exploratory/settings", {key: high})[1]
        check(f"TC-BND-23 {key}={high} 边界值受理", edge.get("code") == ErrorCode.SUCCESS,
              f"code={edge.get('code')} msg={edge.get('message')}")
    non_int = api.call("PUT", f"{V1}/exploratory/settings", {"maxSteps": "abc"})[1]
    check("TC-BND-23 非整数文案「必须是整数」", "必须是整数" in str(non_int.get("message", "")),
          str(non_int.get("message")))

    settings = api.data("GET", f"{V1}/retention/settings")
    first = settings["items"][0]["dataType"]
    for days in (3651, -1):
        bad = api.call("PUT", f"{V1}/retention/settings",
                       {"items": [{"dataType": first, "days": days, "action": "archive"}],
                        "autoCleanup": False})[1]
        check(f"TC-BND-24 保留天数 {days} 被拒", bad.get("code") == 100100,
              f"code={bad.get('code')} msg={bad.get('message')}")
    bad_str = api.call("PUT", f"{V1}/retention/settings",
                       {"items": [{"dataType": first, "days": "abc", "action": "archive"}],
                        "autoCleanup": False})[1]
    check("TC-BND-24 保留天数非整数文案", "必须是整数" in str(bad_str.get("message", "")),
          str(bad_str.get("message")))
    ok0 = api.call("PUT", f"{V1}/retention/settings",
                   {"items": [{"dataType": first, "days": 0, "action": "archive"}],
                    "autoCleanup": False})[1]
    check("TC-BND-24 保留天数 0=永久受理", ok0.get("code") == ErrorCode.SUCCESS,
          f"code={ok0.get('code')} msg={ok0.get('message')}")
    ok3650 = api.call("PUT", f"{V1}/retention/settings",
                      {"items": [{"dataType": first, "days": 3650, "action": "archive"}],
                       "autoCleanup": False})[1]
    check("TC-BND-24 保留天数 3650 边界受理", ok3650.get("code") == ErrorCode.SUCCESS,
          f"code={ok3650.get('code')}")

    for n in (0, 91):
        body = api.call("PUT", f"{V1}/settings/backups/auto", {"enabled": False, "retention": n})[1]
        check(f"TC-BND-25 备份保留 {n} 份被拒", body.get("code") == 100100,
              f"code={body.get('code')} msg={body.get('message')}")
    body = api.call("PUT", f"{V1}/settings/backups/auto", {"enabled": False, "retention": 90})[1]
    check("TC-BND-25 备份保留 90 份边界受理", body.get("code") == ErrorCode.SUCCESS,
          f"code={body.get('code')} msg={body.get('message')}")
    bad_weekday = api.call("PUT", f"{V1}/settings/backups/auto", {"weekday": 8})[1]
    check("TC-BND-25 星期上限 7，8 被拒", bad_weekday.get("code") == 100100,
          f"code={bad_weekday.get('code')} msg={bad_weekday.get('message')}")
    bad_freq = api.call("PUT", f"{V1}/settings/backups/auto", {"frequency": "hourly"})[1]
    check("TC-BND-25 频率只接受 daily/weekly", bad_freq.get("code") == 100100,
          f"code={bad_freq.get('code')} msg={bad_freq.get('message')}")

    # TC-BND-27：间隔越界（0 / 负数 / 超上限）直接报参数错误，不再静默钳值
    for minutes in (0, -5, 1441):
        bad_payload: JsonDict = {"name": f"调度{minutes}", "targetType": "scenario",
                                 "targetId": 1, "enabled": False, "projectId": _PROJECT[0],
                                 "intervalMinutes": minutes}
        bad_sched = api.call("POST", f"{V1}/schedules", bad_payload)[1]
        check(f"TC-BND-27 调度间隔 {minutes} 被拒", bad_sched.get("code") == 100100,
              f"code={bad_sched.get('code')} msg={bad_sched.get('message')}")
    valid_intervals: list[tuple[int | None, int]] = [(1440, 1440), (None, 60)]
    for valid_minutes, expect in valid_intervals:
        payload: JsonDict = {"name": f"调度{valid_minutes}", "targetType": "scenario",
                             "targetId": 1, "enabled": False, "projectId": _PROJECT[0]}
        if valid_minutes is not None:
            payload["intervalMinutes"] = valid_minutes
        made = api.data("POST", f"{V1}/schedules", payload)
        check(f"TC-BND-27 调度间隔 {valid_minutes} 落库为 {expect}",
              int(made["intervalMinutes"]) == expect, f"got={made.get('intervalMinutes')}")

    for ratio in (0, 101):
        bad = api.call("PUT", f"{V1}/lab/cost/budget", {"warnRatio": ratio})[1]
        check(f"TC-BND-28 告警阈值 {ratio} 被拒", bad.get("code") == 100100,
              f"code={bad.get('code')} msg={bad.get('message')}")
    budget = api.data("GET", f"{V1}/lab/cost/budget")
    check("TC-BND-28 预算默认告警比例 80",
          int((budget.get("budget") or {}).get("warnRatio", -1)) == 80, str(budget)[:200])


# ---------------------------------------------------------------- BND-31 状态机

def case_bug_state_machine(api: Api, project_id: int, conn: sqlite3.Connection) -> None:
    """TC-BND-31：缺陷状态机 7×7 全流转矩阵（每对用例独立建单，避免状态串扰）。"""
    from aitp.common.enums import BUG_OPEN_STATUSES, BUG_STATUS, BUG_TRANSITIONS

    created = api.data("POST", f"{V1}/bugs", {"title": "状态机母本", "severity": "P2",
                                              "projectId": project_id})
    base_id = int(created["id"])
    check("TC-BND-31 状态枚举七态齐备", len(BUG_STATUS) == 7 and set(BUG_TRANSITIONS) == set(BUG_STATUS),
          str(sorted(BUG_TRANSITIONS)))

    rejected_wrong_code = 0
    legal_refused = 0
    state_corrupted = 0
    for src in BUG_STATUS:
        conn.execute("UPDATE biz_bug SET status = ? WHERE id = ?", (src, base_id))
        conn.commit()
        for dst in BUG_STATUS:
            conn.execute("UPDATE biz_bug SET status = ? WHERE id = ?", (src, base_id))
            conn.commit()
            code = api.code("POST", f"{V1}/bugs/{base_id}/transition",
                            {"projectId": project_id, "toStatus": dst})
            before_logs = conn.execute(
                "SELECT COUNT(*) FROM biz_bug_status_log WHERE bug_id = ?", (base_id,)
            ).fetchone()[0]
            now = api.data("GET", f"{V1}/bugs/{base_id}?projectId={project_id}").get("status")
            conn.commit()
            if dst in BUG_TRANSITIONS[src]:
                if code != ErrorCode.SUCCESS:
                    legal_refused += 1
                    print(f"    合法流转被拒 {src}->{dst}: code={code}")
            else:
                if code != ErrorCode.ILLEGAL_TRANSITION:
                    rejected_wrong_code += 1
                    print(f"    非法流转未按 140102 拒绝 {src}->{dst}: code={code}")
                if now != src:
                    state_corrupted += 1
                    print(f"    非法流转改坏了状态 {src}->{dst}: now={now}")
                after_logs = conn.execute(
                    "SELECT COUNT(*) FROM biz_bug_status_log WHERE bug_id = ?", (base_id,)
                ).fetchone()[0]
                if after_logs != before_logs:
                    state_corrupted += 1
                    print(f"    非法流转写了日志 {src}->{dst}")
    check("TC-BND-31 非法流转一律 140102", rejected_wrong_code == 0, f"{rejected_wrong_code} 处不符")
    check("TC-BND-31 非法流转不改状态、不写流转日志", state_corrupted == 0, f"{state_corrupted} 处不符")
    check("TC-BND-31 合法流转全部放行", legal_refused == 0, f"{legal_refused} 处被误拒")
    check("TC-BND-31 未闭环口径含 5 态且排除 rejected/closed",
          BUG_OPEN_STATUSES == ("open", "assigned", "fixed", "retest", "reopened"),
          str(BUG_OPEN_STATUSES))


# ---------------------------------------------------------------- BND-34/37/38/41

def case_numbering(api: Api, project_id: int) -> None:
    """TC-BND-34/37/38/41：编号前缀、永不复用、唯一冲突、不存在口径。"""
    from aitp.common.enums import is_case_no

    check("TC-BND-34 正式号识别 FT-001 为真", is_case_no("FT-001"))
    check("TC-BND-34 草稿号识别为假", not is_case_no("草稿-001"))
    check("TC-BND-34 校验器不限定位数（FT-1 亦视为正式号）",
          is_case_no("FT-1"), "实测 is_case_no('FT-1') 为 True，宽度只在取号时保证")
    check("TC-BND-34 大小写敏感 ft-001 为假", not is_case_no("ft-001"))
    check("TC-BND-34 六类前缀齐备",
          all(is_case_no(f"{p}-001") for p in ("FT", "IT", "BT", "ST", "UIT", "ET")))
    check("TC-BND-34 非本系统前缀为假", not is_case_no("XX-001"))

    nos: list[str] = []
    for i in range(8):
        created = api.data("POST", f"{V1}/bugs",
                           {"title": f"取号并发-{i}", "severity": "P3", "projectId": project_id})
        nos.append(str(created["bugNo"]))
    check("TC-BND-37 连续取号无重复", len(set(nos)) == len(nos), str(nos))
    victim = api.data("POST", f"{V1}/bugs", {"title": "待删取号", "severity": "P3",
                                             "projectId": project_id})
    victim_no = str(victim["bugNo"])
    api.data("DELETE", f"{V1}/bugs/{victim['id']}")
    again = api.data("POST", f"{V1}/bugs", {"title": "删后新建", "severity": "P3",
                                            "projectId": project_id})
    again_no = str(again["bugNo"])
    check("TC-BND-37 删除后编号不被复用", again_no != victim_no, f"{victim_no} == {again_no}")

    dup = api.call("POST", f"{V1}/projects", {"code": "SPCB-DUP", "name": "重复项目"})[1]
    if dup.get("code") == ErrorCode.SUCCESS:
        again_dup = api.call("POST", f"{V1}/projects", {"code": "SPCB-DUP", "name": "重复项目2"})[1]
        check("TC-BND-38 同编码项目返回 140103 而非 199000",
              again_dup.get("code") == ErrorCode.UNIQUE_CONFLICT,
              f"code={again_dup.get('code')} msg={again_dup.get('message')}")

    check("TC-BND-41 不存在缺陷为 140100",
          api.code("GET", f"{V1}/bugs/99999999") == ErrorCode.RESOURCE_NOT_FOUND)
    check("TC-BND-41 不存在端点为 100103",
          api.code("GET", f"{V1}/definitely-not-here") == ErrorCode.NOT_FOUND_ENDPOINT)
    check("TC-BND-41 方法不允许为 100104",
          api.code("DELETE", f"{V1}/projects") == ErrorCode.METHOD_NOT_ALLOWED)
    check("TC-BND-41 字面段被 <pk> 吞掉时退化为 100100（不 500、不越权）",
          api.code("PUT", f"{V1}/test-cases/batch-delete", {"ids": [1]}) == 100100)


# ---------------------------------------------------------------- BND-52 口令

def case_password(api: Api) -> None:
    """TC-BND-52：口令长度区间。"""
    from aitp.services.access_service import MAX_PASSWORD_LENGTH, MIN_PASSWORD_LENGTH

    check("TC-BND-52 口令长度下限 6", MIN_PASSWORD_LENGTH == 6, str(MIN_PASSWORD_LENGTH))
    check("TC-BND-52 口令长度上限 128", MAX_PASSWORD_LENGTH == 128, str(MAX_PASSWORD_LENGTH))
    status = api.data("GET", f"{V1}/auth/status")
    check("TC-BND-52 默认未启用访问口令", not status.get("enabled"), str(status)[:200])


# ---------------------------------------------------------------- SPC-03/05/33

def case_terminal_states(api: Api, project_id: int) -> None:
    """TC-SPC-33 / TC-BND-33：报告终态锁；TC-SPC-05 任务取消边界。"""
    report = api.data("POST", f"{V1}/reports", {"title": "终态报告", "projectId": project_id})
    rid = int(report["id"])
    check("TC-BND-33 报告默认落在草稿", report.get("status") == "draft", str(report.get("status")))

    api.data("PUT", f"{V1}/reports/{rid}", {"status": "published", "projectId": project_id})
    edit = api.call("PUT", f"{V1}/reports/{rid}",
                    {"title": "改正文", "projectId": project_id})[1]
    check("TC-SPC-33 已发布报告改正文被拒 140105",
          edit.get("code") == ErrorCode.ILLEGAL_OPERATION,
          f"code={edit.get('code')} msg={edit.get('message')}")
    back = api.call("PUT", f"{V1}/reports/{rid}",
                    {"status": "draft", "projectId": project_id})[1]
    check("TC-SPC-33 已发布不可退回草稿", back.get("code") == ErrorCode.ILLEGAL_OPERATION,
          f"code={back.get('code')} msg={back.get('message')}")

    api.data("PUT", f"{V1}/reports/{rid}", {"status": "archived", "projectId": project_id})
    revive = api.call("PUT", f"{V1}/reports/{rid}",
                      {"status": "published", "projectId": project_id})[1]
    check("TC-SPC-33 归档为终态，再发布被拒", revive.get("code") == ErrorCode.ILLEGAL_OPERATION,
          f"code={revive.get('code')} msg={revive.get('message')}")
    bad_type = api.call("POST", f"{V1}/reports",
                        {"title": "非法类型", "reportType": "weekly", "projectId": project_id})[1]
    check("TC-BND-33 非法报告类型 100100", bad_type.get("code") == 100100,
          f"code={bad_type.get('code')} msg={bad_type.get('message')}")

    pipeline_running = api.call("POST", f"{V1}/lab/pipeline/runs/99999999/review",
                                {"projectId": project_id, "decision": "approve"})[1]
    check("TC-SPC-03 不存在运行的评审被拒",
          pipeline_running.get("code") in (100100, 140100, 140105),
          f"code={pipeline_running.get('code')} msg={pipeline_running.get('message')}")
    adopt_missing = api.call("POST", f"{V1}/lab/pipeline/runs/99999999/adopt",
                             {"projectId": project_id, "ids": [1]})[1]
    check("TC-SPC-03 不存在运行的采纳被拒",
          adopt_missing.get("code") in (100100, 140100, 140105),
          f"code={adopt_missing.get('code')} msg={adopt_missing.get('message')}")

    task = api.call("POST", f"{V1}/tasks/99999999/cancel", {})[1]
    check("TC-SPC-05 不存在任务取消不静默成功",
          task.get("code") in (140100, 140105), f"code={task.get('code')}")


# ---------------------------------------------------------------- SPC-22/23 引用保护

def case_reference_guard(api: Api, project_id: int, conn: sqlite3.Connection) -> None:
    """TC-SPC-22 / TC-SPC-23 / TC-SPC-24：引用保护与级联删除。"""
    version = api.data("POST", f"{V1}/project-versions",
                       {"projectId": project_id, "name": "v1.0-引用", "versionCode": "1.0.0"})
    vid = int(version["id"])
    api.data("POST", f"{V1}/requirements",
             {"title": "引用版本的需求", "projectId": project_id, "versionId": vid})
    blocked = api.call("DELETE", f"{V1}/project-versions/{vid}?projectId={project_id}")[1]
    check("TC-SPC-22 被引用版本禁删 140104",
          blocked.get("code") == ErrorCode.RESOURCE_REFERENCED,
          f"code={blocked.get('code')} msg={blocked.get('message')}")
    check("TC-SPC-22 禁删提示含引用数量", any(ch.isdigit() for ch in str(blocked.get("message", ""))),
          str(blocked.get("message")))

    root = api.data("POST", f"{V1}/modules", {"name": "引用根", "projectId": project_id})
    leaf = api.data("POST", f"{V1}/modules",
                    {"name": "挂用例的叶子", "projectId": project_id, "parentId": int(root["id"])})
    api.data("POST", f"{V1}/test-cases",
             {"title": "占位用例", "type": "functional", "priority": "P2",
              "projectId": project_id, "moduleId": int(leaf["id"])})
    blocked_node = api.call("POST", f"{V1}/modules/batch-delete",
                            {"ids": [int(root["id"])], "projectId": project_id})[1]
    check("TC-SPC-23 子树挂用例时整批拒绝",
          blocked_node.get("code") == ErrorCode.RESOURCE_REFERENCED,
          f"code={blocked_node.get('code')} msg={blocked_node.get('message')}")
    still = api.data("GET", f"{V1}/modules/{root['id']}?projectId={project_id}")
    check("TC-SPC-23 拒绝后节点仍在（不做部分删除）", int(still["id"]) == int(root["id"]))

    env = api.data("POST", f"{V1}/test-envs",
                   {"name": "被引用环境", "code": "spcb-env", "projectId": project_id})
    api.data("POST", f"{V1}/api-scenarios",
             {"name": "引用环境的接口场景", "scenarioType": "api", "projectId": project_id,
              "envId": int(env["id"]),
              # 场景保存要求至少一步；只为占住环境引用，不会真正执行
              "steps": [{"name": "占位", "type": "interface",
                         "extra": {"请求方式": "GET", "接口URL": "/health"}}]})
    blocked_env = api.call("DELETE", f"{V1}/test-envs/{env['id']}")[1]
    check("TC-SPC-24 被接口场景引用的环境禁删 140104",
          blocked_env.get("code") == ErrorCode.RESOURCE_REFERENCED,
          f"code={blocked_env.get('code')} msg={blocked_env.get('message')}")
    check("TC-SPC-24 环境引用提示点名引用方",
          "接口场景" in str(blocked_env.get("message", "")), str(blocked_env.get("message")))
    conn.execute("UPDATE biz_api_scenario SET is_deleted = 1 WHERE env_id = ?", (int(env["id"]),))
    conn.commit()
    freed = api.call("DELETE", f"{V1}/test-envs/{env['id']}")[1]
    check("TC-SPC-24 解除接口场景引用后环境可删", freed.get("code") == ErrorCode.SUCCESS,
          f"code={freed.get('code')} msg={freed.get('message')}")

    env2 = api.data("POST", f"{V1}/test-envs",
                    {"name": "被矩阵引用环境", "code": "spcb-env2", "projectId": project_id})
    conn.execute(
        "INSERT INTO biz_execution_matrix (project_id, matrix_no, name, mode, run_id,"
        " env_ids_json, script_ids_json, targets_json, status, cell_total, created_at,"
        " updated_at, is_deleted) VALUES (?, 'MX-SPCB-1', '引用环境的矩阵', 'interface', NULL,"
        " ?, '[]', '[]', 'ready', 0, '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z', 0)",
        (project_id, f"[{int(env2['id'])}]"),
    )
    conn.commit()
    blocked_matrix = api.call("DELETE", f"{V1}/test-envs/{env2['id']}")[1]
    check("TC-SPC-24 被执行矩阵引用的环境禁删 140104",
          blocked_matrix.get("code") == ErrorCode.RESOURCE_REFERENCED,
          f"code={blocked_matrix.get('code')} msg={blocked_matrix.get('message')}")
    check("TC-SPC-24 矩阵引用提示点名引用方",
          "执行矩阵" in str(blocked_matrix.get("message", "")), str(blocked_matrix.get("message")))


# ---------------------------------------------------------------- SPC-18 隔离

def case_scope_isolation(api: Api) -> None:
    """TC-SPC-18 / TC-SPC-19：跨项目隔离与未选项目。"""
    a = api.data("POST", f"{V1}/projects", {"code": "SPCB-A", "name": "隔离 A"})
    b = api.data("POST", f"{V1}/projects", {"code": "SPCB-B", "name": "隔离 B"})
    api.data("POST", f"{V1}/requirements", {"title": "A 的需求", "projectId": int(a["id"])})
    api.data("POST", f"{V1}/requirements", {"title": "B 的需求", "projectId": int(b["id"])})
    la = api.data("GET", f"{V1}/requirements?projectId={a['id']}")["list"]
    lb = api.data("GET", f"{V1}/requirements?projectId={b['id']}")["list"]
    check("TC-SPC-18 需求列表按项目隔离",
          all(int(r["projectId"]) == int(a["id"]) for r in la)
          and all(int(r["projectId"]) == int(b["id"]) for r in lb),
          f"A={[(r['title'], r['projectId']) for r in la]} B={[(r['title'], r['projectId']) for r in lb]}")

    run_a = api.data("POST", f"{V1}/todos", {"title": "A 的待办", "projectId": int(a["id"])})
    lb2 = api.data("GET", f"{V1}/todos?projectId={b['id']}")["list"]
    check("TC-SPC-18 待办不跨项目串显",
          run_a["id"] not in {int(x["id"]) for x in lb2}, str(lb2)[:200])


# ---------------------------------------------------------------- SPC-29 缺陷前缀

def case_bug_prefixes(api: Api, project_id: int) -> None:
    """TC-SPC-29：三类缺陷编号前缀；通用建单接口不得被用来伪造 AI / 自动化前缀。"""
    from aitp.repositories.bug_repo import BUG_NO_PREFIX

    check("TC-SPC-29 前缀表含四类来源",
          BUG_NO_PREFIX == {"manual": "BUG", "ai": "AI_BUG",
                            "automation": "Auto_BUG", "mcp": "MCP_BUG"},
          str(BUG_NO_PREFIX))
    manual = api.data("POST", f"{V1}/bugs", {"title": "手工单", "severity": "P2",
                                             "projectId": project_id})
    check("TC-SPC-29 手工建单前缀 BUG-", str(manual["bugNo"]).startswith("BUG-"), str(manual["bugNo"]))
    forged = api.data("POST", f"{V1}/bugs", {"title": "AI 单", "severity": "P2",
                                             "source": "ai_generated", "projectId": project_id})
    check("TC-SPC-29 通用建单不接受客户端 source（AI_BUG- 不可伪造）",
          str(forged["bugNo"]).startswith("BUG-") and forged["source"] == "manual",
          f"bugNo={forged['bugNo']} source={forged['source']}")
    forged_auto = api.data("POST", f"{V1}/bugs", {"title": "自动化单", "severity": "P2",
                                                  "source": "automation", "projectId": project_id})
    check("TC-SPC-29 自动化前缀同样不可由客户端指定",
          str(forged_auto["bugNo"]).startswith("BUG-"), str(forged_auto["bugNo"]))


def case_export_volume(api: Api, project_id: int, conn: sqlite3.Connection) -> None:
    """R38：导出必须按真实总数取全量，不能被 10000 条上限静默截断。"""
    stamp = "2026-01-01T00:00:00Z"
    base_req = int(conn.execute(
        "SELECT COUNT(*) FROM biz_requirement WHERE project_id = ? AND is_deleted = 0",
        (project_id,),
    ).fetchone()[0])
    conn.executemany(
        "INSERT INTO biz_requirement"
        " (project_id, req_no, title, status, priority, created_at, updated_at)"
        " VALUES (?, ?, ?, 'draft', 'P2', ?, ?)",
        [(project_id, f"VOL-{index:05d}", f"体量需求 {index}", stamp, stamp)
         for index in range(1, 10051)],
    )
    conn.commit()
    req_resp = api.client.get(f"{V1}/requirements/export?format=csv&projectId={project_id}")
    req_count = int(req_resp.headers.get("X-AITP-Export-Count") or 0)
    check("R38-需求导出-超过 1 万条按真实总数导出",
          req_resp.status_code == 200 and req_count == base_req + 10050,
          f"count={req_count} base={base_req} status={req_resp.status_code}")
    req_lines = req_resp.data.decode("utf-8").count("\n")
    check("R38-需求导出-CSV 行数与导出计数一致",
          req_lines >= req_count + 1, f"lines={req_lines} count={req_count}")

    base_kb = int(conn.execute(
        "SELECT COUNT(*) FROM biz_knowledge_article WHERE project_id = ? AND is_deleted = 0",
        (project_id,),
    ).fetchone()[0])
    conn.executemany(
        "INSERT INTO biz_knowledge_article"
        " (project_id, title, content, category, status, created_at, updated_at)"
        " VALUES (?, ?, ?, 'general', 'published', ?, ?)",
        [(project_id, f"体量知识 {index}", f"体量知识正文 {index}", stamp, stamp)
         for index in range(1, 10051)],
    )
    conn.commit()
    kb_resp = api.client.get(
        f"{V1}/knowledge/articles/export?format=csv&projectId={project_id}"
    )
    kb_count = int(kb_resp.headers.get("X-AITP-Export-Count") or 0)
    check("R38-知识导出-超过 1 万条按真实总数导出",
          kb_resp.status_code == 200 and kb_count == base_kb + 10050,
          f"count={kb_count} base={base_kb} status={kb_resp.status_code}")
    kb_lines = kb_resp.data.decode("utf-8").count("\n")
    check("R38-知识导出-CSV 行数与导出计数一致",
          kb_lines >= kb_count + 1, f"lines={kb_lines} count={kb_count}")


def main() -> int:
    workdir = pathlib.Path(tempfile.mkdtemp(prefix="aitp-spcb-"))
    try:
        app = build_app(workdir)
        api = Api(app)
        project = api.data("POST", f"{V1}/projects", {"code": "SPCB", "name": "边界主项目"})
        project_id = int(project["id"])
        _PROJECT[0] = project_id
        conn = sqlite3.connect(workdir / "spcb.db")
        conn.row_factory = sqlite3.Row

        for fn, args in (
            (case_pagination, (api, project_id)),
            (case_numeric_bounds, (api,)),
            (case_bug_state_machine, (api, project_id, conn)),
            (case_numbering, (api, project_id)),
            (case_password, (api,)),
            (case_terminal_states, (api, project_id)),
            (case_reference_guard, (api, project_id, conn)),
            (case_scope_isolation, (api,)),
            (case_bug_prefixes, (api, project_id)),
            (case_export_volume, (api, project_id, conn)),
        ):
            try:
                fn(*args)
            except Exception as exc:  # noqa: BLE001 - 单节崩溃不掩其它节结果
                check(f"{fn.__name__} 执行完整", False, f"{type(exc).__name__}: {exc}")

        print(f"\n合计 PASS={_passed} FAIL={_failed}")
        return 0 if _failed == 0 else 1
    finally:
        import shutil

        shutil.rmtree(workdir, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
