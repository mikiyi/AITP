"""项目作用域矩阵门禁：写操作必须带 projectId，跨项目一律按「不存在」处理。

覆盖第一批 P0 入口：AI 记录审核、用例执行、批量删除/修改、模块、知识、
回归清单、项目版本。全部跑在临时库上，不读写正式数据与正式服务。

    python backend/scripts/check_project_scope.py
"""

from __future__ import annotations

import json
import pathlib
import sqlite3
import sys
import tempfile
from datetime import datetime, timezone
from typing import Any, cast

cast(Any, sys.stdout).reconfigure(encoding="utf-8", errors="replace")

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from aitp.app import create_app  # noqa: E402
from aitp.config import AppConfig  # noqa: E402
from aitp.db.migrator import init_db  # noqa: E402
from aitp.errors import ErrorCode  # noqa: E402
from flask import Flask  # noqa: E402
from werkzeug.test import TestResponse  # noqa: E402

JsonDict = dict[str, Any]
V1 = "/api/v1"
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


class Api:
    def __init__(self, app: Flask) -> None:
        self.client = app.test_client()

    def call(self, method: str, path: str,
             payload: JsonDict | None = None) -> tuple[TestResponse, JsonDict]:
        resp = self.client.open(path, method=method, json=payload)
        body = resp.get_json(silent=True)
        if body is None:
            body = {"code": -1, "message": "非 JSON 响应", "data": None}
        return resp, cast(JsonDict, body)

    def code(self, method: str, path: str, payload: JsonDict | None = None) -> int:
        return int(self.call(method, path, payload)[1].get("code") or -1)

    def data(self, method: str, path: str, payload: JsonDict | None = None) -> Any:
        _, body = self.call(method, path, payload)
        if body.get("code") != ErrorCode.SUCCESS:
            raise AssertionError(
                f"{method} {path} 期望成功，实际 code={body.get('code')}"
                f" msg={body.get('message')}")
        return body.get("data")


def build_app(workdir: pathlib.Path) -> tuple[Flask, pathlib.Path]:
    db_path = workdir / "project_scope.db"
    init_db(db_path)
    cfg = AppConfig(
        host="127.0.0.1", port=8769, debug=False,
        db_path=db_path, log_path=workdir / "project_scope.log",
        deploy_log_path=workdir / "deploy.log",
        secret_key_path=workdir / ".secret_key",
        prompts_dir=ROOT / "backend" / "prompts",
        static_dir=ROOT / "backend" / "aitp" / "static",
    )
    return create_app(cfg), db_path


def now_text() -> str:
    return datetime.now(timezone.utc).isoformat()


def insert_ai_record(conn: sqlite3.Connection, project_id: int) -> int:
    """直接构造一条带项目归属的待审 AI 记录（记录表本身没有 project_id）。"""
    now = now_text()
    task_id = int(conn.execute(
        "INSERT INTO biz_ai_task (task_type, status, result_json, project_id, started_at,"
        " finished_at, created_at, updated_at)"
        " VALUES ('case_generation', 'success', ?, ?, ?, ?, ?, ?)",
        (json.dumps({"output": "项目内产出", "model": "mock-model"}, ensure_ascii=False),
         project_id, now, now, now, now),
    ).lastrowid or 0)
    return int(conn.execute(
        "INSERT INTO biz_ai_record (task_id, capability, capability_label, model, summary,"
        " output_text, review_required, review_status, created_at, updated_at)"
        " VALUES (?, 'case_generation', '用例生成', 'mock-model', '摘要', '产出', 1, 'pending', ?, ?)",
        (task_id, now, now),
    ).lastrowid or 0)


def row_of(conn: sqlite3.Connection, sql: str, params: tuple[Any, ...]) -> sqlite3.Row:
    row = conn.execute(sql, params).fetchone()
    if row is None:
        raise AssertionError(f"fixture 缺失：{sql} {params}")
    return cast(sqlite3.Row, row)


# ---------------------------------------------------------------- AI 记录审核

def section_ai_review(api: Api, conn: sqlite3.Connection, a: int, b: int) -> None:
    record_id = insert_ai_record(conn, a)
    conn.commit()
    path = f"{V1}/ai-records/{record_id}/review"

    missing = api.code("POST", path, {"status": "approved"})
    check("P0-审核-AI记录缺少 projectId 被拒",
          missing == ErrorCode.PARAM_ERROR, f"code={missing}")
    denied = api.code("POST", path, {"projectId": b, "status": "approved"})
    check("P0-审核-B 项目不能审核 A 的记录",
          denied == ErrorCode.RESOURCE_NOT_FOUND, f"code={denied}")
    status = str(row_of(
        conn, "SELECT review_status FROM biz_ai_record WHERE id = ?", (record_id,),
    )["review_status"])
    check("P0-审核-跨项目拒绝后记录仍为 pending", status == "pending", status)

    api.data("POST", path, {"projectId": a, "status": "approved"})
    status = str(row_of(
        conn, "SELECT review_status FROM biz_ai_record WHERE id = ?", (record_id,),
    )["review_status"])
    check("P0-审核-A 项目正常审核通过", status == "approved", status)

    # 详情同样要认归属：换个 id 不能读到别的项目的产出
    leaked = api.code("GET", f"{V1}/ai-records/{record_id}?projectId={b}")
    check("P0-详情-B 项目读不到 A 的记录", leaked == ErrorCode.RESOURCE_NOT_FOUND, f"code={leaked}")
    own = api.code("GET", f"{V1}/ai-records/{record_id}?projectId={a}")
    check("P0-详情-A 项目能读自己的记录", own == ErrorCode.SUCCESS, f"code={own}")
    compat = api.code("GET", f"{V1}/ai-records/{record_id}")
    check("P0-详情-未带 projectId 时保持兼容", compat == ErrorCode.SUCCESS, f"code={compat}")


# ---------------------------------------------------------------- 用例执行

def section_case_execute(api: Api, conn: sqlite3.Connection, a: int, b: int) -> None:
    case = api.data("POST", f"{V1}/test-cases", {"projectId": a, "title": "A 的用例"})
    case_id = int(case["id"])
    path = f"{V1}/test-cases/{case_id}/execute"

    missing = api.code("POST", path, {"result": "pass"})
    check("P0-执行-用例缺少 projectId 被拒",
          missing == ErrorCode.PARAM_ERROR, f"code={missing}")
    denied = api.code("POST", path, {"projectId": b, "result": "pass"})
    check("P0-执行-B 项目不能执行 A 的用例",
          denied == ErrorCode.RESOURCE_NOT_FOUND, f"code={denied}")
    status = str(row_of(
        conn, "SELECT status FROM biz_test_case WHERE id = ?", (case_id,),
    )["status"])
    check("P0-执行-跨项目拒绝后用例状态不变", status == "not_executed", status)

    api.data("POST", path, {"projectId": a, "result": "pass"})
    status = str(row_of(
        conn, "SELECT status FROM biz_test_case WHERE id = ?", (case_id,),
    )["status"])
    check("P0-执行-A 项目正常执行", status == "pass", status)


# ---------------------------------------------------------------- 批量删除/修改

def section_batch_write(api: Api, conn: sqlite3.Connection, a: int, b: int) -> None:
    case = api.data("POST", f"{V1}/test-cases", {"projectId": a, "title": "批量用例"})
    case_id = int(case["id"])
    missing_case = api.code("POST", f"{V1}/test-cases/batch-delete", {"ids": [case_id]})
    check("P0-批量-用例缺 projectId 被拒",
          missing_case == ErrorCode.PARAM_ERROR, f"code={missing_case}")
    cross_case = api.data(
        "POST", f"{V1}/test-cases/batch-delete", {"projectId": b, "ids": [case_id]},
    )
    check("P0-批量-B 项目不能删 A 的用例", case_id not in cross_case.get("deleted", []),
          str(cross_case))
    alive = int(row_of(
        conn, "SELECT is_deleted FROM biz_test_case WHERE id = ?", (case_id,),
    )["is_deleted"])
    check("P0-批量-跨项目拒绝后用例未删", alive == 0, str(alive))
    own_case = api.data(
        "POST", f"{V1}/test-cases/batch-delete", {"projectId": a, "ids": [case_id]},
    )
    check("P0-批量-A 项目正常删除用例", case_id in own_case.get("deleted", []), str(own_case))

    req = api.data("POST", f"{V1}/requirements", {"projectId": a, "title": "批量需求"})
    req_id = int(req["id"])
    missing_req = api.code("POST", f"{V1}/requirements/batch-delete", {"ids": [req_id]})
    check("P0-批量-需求缺 projectId 被拒",
          missing_req == ErrorCode.PARAM_ERROR, f"code={missing_req}")
    missing_update = api.code(
        "POST", f"{V1}/requirements/batch-update", {"ids": [req_id], "priority": "P0"},
    )
    check("P0-批量-需求批量修改缺 projectId 被拒",
          missing_update == ErrorCode.PARAM_ERROR, f"code={missing_update}")
    cross_update = api.data("POST", f"{V1}/requirements/batch-update", {
        "projectId": b, "ids": [req_id], "priority": "P0",
    })
    priority = str(row_of(
        conn, "SELECT priority FROM biz_requirement WHERE id = ?", (req_id,),
    )["priority"])
    check("P0-批量-B 项目不能改 A 的需求",
          req_id not in cross_update.get("updated", []) and priority != "P0",
          f"{cross_update} priority={priority}")
    own_update = api.data("POST", f"{V1}/requirements/batch-update", {
        "projectId": a, "ids": [req_id], "priority": "P0",
    })
    check("P0-批量-A 项目正常批量修改需求", req_id in own_update.get("updated", []),
          str(own_update))

    bug = api.data("POST", f"{V1}/bugs", {"projectId": a, "title": "批量缺陷", "severity": "P2"})
    bug_id = int(bug["id"])
    missing_bug = api.code("POST", f"{V1}/bugs/batch-delete", {"ids": [bug_id]})
    check("P0-批量-缺陷缺 projectId 被拒",
          missing_bug == ErrorCode.PARAM_ERROR, f"code={missing_bug}")
    cross_bug = api.data(
        "POST", f"{V1}/bugs/batch-delete", {"projectId": b, "ids": [bug_id]},
    )
    check("P0-批量-B 项目不能删 A 的缺陷", bug_id not in cross_bug.get("deleted", []),
          str(cross_bug))


# ---------------------------------------------------------------- 模块

def section_module(api: Api, conn: sqlite3.Connection, a: int, b: int) -> None:
    module = api.data("POST", f"{V1}/modules", {"projectId": a, "name": "A 功能点"})
    module_id = int(module["id"])

    missing = api.code("PUT", f"{V1}/modules/{module_id}", {"name": "改名"})
    check("P0-模块-缺少 projectId 被拒", missing == ErrorCode.PARAM_ERROR, f"code={missing}")
    denied = api.code("PUT", f"{V1}/modules/{module_id}", {"projectId": b, "name": "改名"})
    check("P0-模块-B 项目不能改 A 的功能点",
          denied == ErrorCode.RESOURCE_NOT_FOUND, f"code={denied}")
    name = str(row_of(
        conn, "SELECT name FROM biz_module WHERE id = ?", (module_id,),
    )["name"])
    check("P0-模块-跨项目拒绝后名称不变", name == "A 功能点", name)
    api.data("PUT", f"{V1}/modules/{module_id}", {"projectId": a, "name": "A 功能点-改"})
    name = str(row_of(
        conn, "SELECT name FROM biz_module WHERE id = ?", (module_id,),
    )["name"])
    check("P0-模块-A 项目正常改名", name == "A 功能点-改", name)

    missing_del = api.code("DELETE", f"{V1}/modules/{module_id}")
    check("P0-模块-删除缺少 projectId 被拒",
          missing_del == ErrorCode.PARAM_ERROR, f"code={missing_del}")
    denied_del = api.code("DELETE", f"{V1}/modules/{module_id}?projectId={b}")
    check("P0-模块-B 项目不能删 A 的功能点",
          denied_del == ErrorCode.RESOURCE_NOT_FOUND, f"code={denied_del}")
    alive = int(row_of(
        conn, "SELECT is_deleted FROM biz_module WHERE id = ?", (module_id,),
    )["is_deleted"])
    check("P0-模块-跨项目拒绝后仍存在", alive == 0, str(alive))


# ---------------------------------------------------------------- 知识

def section_knowledge(api: Api, conn: sqlite3.Connection, a: int, b: int) -> None:
    draft = api.data("POST", f"{V1}/knowledge/drafts", {
        "projectId": a, "title": "A 的知识", "content": "正文内容",
    })
    draft_id = int(draft["id"])

    missing = api.code("PUT", f"{V1}/knowledge/drafts/{draft_id}", {"title": "改名"})
    check("P0-知识-草稿更新缺少 projectId 被拒",
          missing == ErrorCode.PARAM_ERROR, f"code={missing}")
    denied = api.code(
        "PUT", f"{V1}/knowledge/drafts/{draft_id}", {"projectId": b, "title": "改名"},
    )
    check("P0-知识-B 项目不能改 A 的知识草稿",
          denied == ErrorCode.RESOURCE_NOT_FOUND, f"code={denied}")

    missing_review = api.code(
        "POST", f"{V1}/knowledge/drafts/{draft_id}/review", {"action": "approve"},
    )
    check("P0-知识-草稿审核缺少 projectId 被拒",
          missing_review == ErrorCode.PARAM_ERROR, f"code={missing_review}")
    denied_review = api.code(
        "POST", f"{V1}/knowledge/drafts/{draft_id}/review",
        {"projectId": b, "action": "approve"},
    )
    check("P0-知识-B 项目不能审核 A 的知识草稿",
          denied_review == ErrorCode.RESOURCE_NOT_FOUND, f"code={denied_review}")
    review_state = str(row_of(
        conn, "SELECT review_status FROM biz_knowledge_draft WHERE id = ?", (draft_id,),
    )["review_status"])
    check("P0-知识-跨项目拒绝后草稿仍待审", review_state == "pending", review_state)

    approved = api.data(
        "POST", f"{V1}/knowledge/drafts/{draft_id}/review",
        {"projectId": a, "action": "approve"},
    )
    article_id = int(approved["articleId"])
    missing_article = api.code(
        "PUT", f"{V1}/knowledge/articles/{article_id}", {"title": "改名", "content": "新正文"},
    )
    check("P0-知识-文章更新缺少 projectId 被拒",
          missing_article == ErrorCode.PARAM_ERROR, f"code={missing_article}")
    denied_article = api.code(
        "PUT", f"{V1}/knowledge/articles/{article_id}",
        {"projectId": b, "title": "改名", "content": "新正文"},
    )
    check("P0-知识-B 项目不能改 A 的知识文章",
          denied_article == ErrorCode.RESOURCE_NOT_FOUND, f"code={denied_article}")
    missing_del = api.code("DELETE", f"{V1}/knowledge/articles/{article_id}")
    check("P0-知识-文章删除缺少 projectId 被拒",
          missing_del == ErrorCode.PARAM_ERROR, f"code={missing_del}")
    denied_del = api.code(
        "DELETE", f"{V1}/knowledge/articles/{article_id}?projectId={b}",
    )
    check("P0-知识-B 项目不能删 A 的知识文章",
          denied_del == ErrorCode.RESOURCE_NOT_FOUND, f"code={denied_del}")


# ---------------------------------------------------------------- 回归清单

def section_regression(api: Api, conn: sqlite3.Connection, a: int, b: int) -> None:
    regression = api.data("POST", f"{V1}/regressions", {
        "projectId": a, "title": "A 的回归清单",
    })
    regression_id = int(regression["id"])

    missing = api.code("PUT", f"{V1}/regressions/{regression_id}", {"title": "改名"})
    check("P0-回归-更新缺少 projectId 被拒",
          missing == ErrorCode.PARAM_ERROR, f"code={missing}")
    denied = api.code(
        "PUT", f"{V1}/regressions/{regression_id}", {"projectId": b, "title": "改名"},
    )
    check("P0-回归-B 项目不能改 A 的回归清单",
          denied == ErrorCode.RESOURCE_NOT_FOUND, f"code={denied}")
    title = str(row_of(
        conn, "SELECT title FROM biz_regression WHERE id = ?", (regression_id,),
    )["title"])
    check("P0-回归-跨项目拒绝后标题不变", title == "A 的回归清单", title)
    api.data("PUT", f"{V1}/regressions/{regression_id}", {"projectId": a, "title": "A 回归-改"})
    title = str(row_of(
        conn, "SELECT title FROM biz_regression WHERE id = ?", (regression_id,),
    )["title"])
    check("P0-回归-A 项目正常更新", title == "A 回归-改", title)


# ---------------------------------------------------------------- 项目版本

def section_project_version(api: Api, conn: sqlite3.Connection, a: int, b: int) -> None:
    version = api.data("POST", f"{V1}/project-versions", {
        "projectId": a, "versionCode": "PS-V1", "name": "版本一",
    })
    version_id = int(version["id"])

    missing = api.code("PUT", f"{V1}/project-versions/{version_id}", {"name": "版本一改"})
    check("P0-版本-更新缺少 projectId 被拒",
          missing == ErrorCode.PARAM_ERROR, f"code={missing}")
    denied = api.code(
        "PUT", f"{V1}/project-versions/{version_id}",
        {"projectId": b, "name": "版本一改"},
    )
    check("P0-版本-B 项目不能改 A 的版本",
          denied == ErrorCode.RESOURCE_NOT_FOUND, f"code={denied}")
    name = str(row_of(
        conn, "SELECT name FROM biz_project_version WHERE id = ?", (version_id,),
    )["name"])
    check("P0-版本-跨项目拒绝后名称不变", name == "版本一", name)
    api.data("PUT", f"{V1}/project-versions/{version_id}",
             {"projectId": a, "name": "版本一改"})
    name = str(row_of(
        conn, "SELECT name FROM biz_project_version WHERE id = ?", (version_id,),
    )["name"])
    check("P0-版本-A 项目正常更新", name == "版本一改", name)

    missing_del = api.code("DELETE", f"{V1}/project-versions/{version_id}")
    check("P0-版本-删除缺少 projectId 被拒",
          missing_del == ErrorCode.PARAM_ERROR, f"code={missing_del}")
    denied_del = api.code(
        "DELETE", f"{V1}/project-versions/{version_id}?projectId={b}",
    )
    check("P0-版本-B 项目不能删 A 的版本",
          denied_del == ErrorCode.RESOURCE_NOT_FOUND, f"code={denied_del}")
    alive = int(row_of(
        conn, "SELECT is_deleted FROM biz_project_version WHERE id = ?", (version_id,),
    )["is_deleted"])
    check("P0-版本-跨项目拒绝后仍存在", alive == 0, str(alive))


# ---------------------------------------------------------------- 第二批 P0

def section_more_p0(api: Api, conn: sqlite3.Connection, a: int, b: int) -> None:
    """缺陷流转、自动化/ SQL 脚本删除、调度写、回归条目、知识撤回。"""
    bug = api.data("POST", f"{V1}/bugs", {
        "projectId": a, "title": "流转缺陷", "severity": "P2",
    })
    bug_id = int(bug["id"])
    path = f"{V1}/bugs/{bug_id}/transition"
    check("P0-缺陷流转缺少 projectId 被拒",
          api.code("POST", path, {"toStatus": "fixed"}) == ErrorCode.PARAM_ERROR)
    check("P0-缺陷-B 项目不能流转 A 的缺陷",
          api.code("POST", path, {"projectId": b, "toStatus": "fixed"})
          == ErrorCode.RESOURCE_NOT_FOUND)
    status = str(row_of(
        conn, "SELECT status FROM biz_bug WHERE id = ?", (bug_id,),
    )["status"])
    check("P0-缺陷-跨项目拒绝后状态不变", status == "open", status)
    api.data("POST", path, {"projectId": a, "toStatus": "fixed"})
    status = str(row_of(
        conn, "SELECT status FROM biz_bug WHERE id = ?", (bug_id,),
    )["status"])
    check("P0-缺陷-A 项目正常流转", status == "fixed", status)

    script = api.data("POST", f"{V1}/automation/scripts", {
        "projectId": a, "name": "A 自动化脚本", "category": "web",
    })
    script_id = int(script["id"])
    script_path = f"{V1}/automation/scripts/{script_id}"
    check("P0-自动化删除缺少 projectId 被拒",
          api.code("DELETE", script_path) == ErrorCode.PARAM_ERROR)
    check("P0-自动化-B 项目不能删 A 的脚本",
          api.code("DELETE", f"{script_path}?projectId={b}")
          == ErrorCode.RESOURCE_NOT_FOUND)
    alive = int(row_of(
        conn, "SELECT is_deleted FROM biz_automation_script WHERE id = ?", (script_id,),
    )["is_deleted"])
    check("P0-自动化-跨项目拒绝后脚本仍存在", alive == 0, str(alive))

    sql_script = api.data("POST", f"{V1}/sql-scripts", {
        "projectId": a, "name": "A SQL 脚本",
    })
    sql_id = int(sql_script["id"])
    sql_path = f"{V1}/sql-scripts/{sql_id}"
    check("P0-SQL脚本删除缺少 projectId 被拒",
          api.code("DELETE", sql_path) == ErrorCode.PARAM_ERROR)
    check("P0-SQL脚本-B 项目不能删 A 的脚本",
          api.code("DELETE", f"{sql_path}?projectId={b}")
          == ErrorCode.RESOURCE_NOT_FOUND)
    sql_alive = int(row_of(
        conn, "SELECT is_deleted FROM biz_sql_script WHERE id = ?", (sql_id,),
    )["is_deleted"])
    check("P0-SQL脚本-跨项目拒绝后仍存在", sql_alive == 0, str(sql_alive))

    schedule = api.data("POST", f"{V1}/schedules", {
        "projectId": a, "name": "A 调度", "targetType": "script", "targetId": script_id,
    })
    schedule_id = int(schedule["id"])
    schedule_path = f"{V1}/schedules/{schedule_id}"
    check("P0-调度更新缺少 projectId 被拒",
          api.code("PUT", schedule_path, {"name": "改名"}) == ErrorCode.PARAM_ERROR)
    check("P0-调度-B 项目不能改 A 的调度",
          api.code("PUT", schedule_path, {"projectId": b, "name": "改名"})
          == ErrorCode.RESOURCE_NOT_FOUND)
    name = str(row_of(
        conn, "SELECT name FROM biz_test_schedule WHERE id = ?", (schedule_id,),
    )["name"])
    check("P0-调度-跨项目拒绝后名称不变", name == "A 调度", name)
    check("P0-调度删除缺少 projectId 被拒",
          api.code("DELETE", schedule_path) == ErrorCode.PARAM_ERROR)
    check("P0-调度-B 项目不能删 A 的调度",
          api.code("DELETE", f"{schedule_path}?projectId={b}")
          == ErrorCode.RESOURCE_NOT_FOUND)

    regression = api.data("POST", f"{V1}/regressions", {
        "projectId": a, "title": "条目回归清单",
    })
    regression_id = int(regression["id"])
    item_path = f"{V1}/regressions/{regression_id}/items"
    check("P0-回归条目缺少 projectId 被拒",
          api.code("POST", item_path, {"title": "条目"}) == ErrorCode.PARAM_ERROR)
    check("P0-回归条目-B 项目不能加 A 的条目",
          api.code("POST", item_path, {"projectId": b, "title": "条目"})
          == ErrorCode.RESOURCE_NOT_FOUND)
    count = int(row_of(
        conn, "SELECT COUNT(*) AS n FROM biz_regression_item WHERE regression_id = ?",
        (regression_id,),
    )["n"])
    check("P0-回归条目-跨项目拒绝后未新增", count == 0, str(count))

    draft = api.data("POST", f"{V1}/knowledge/drafts", {
        "projectId": a, "title": "撤回知识", "content": "正文内容",
    })
    approved = api.data("POST", f"{V1}/knowledge/drafts/{int(draft['id'])}/review", {
        "projectId": a, "action": "approve",
    })
    article_id = int(approved["articleId"])
    revoke_path = f"{V1}/knowledge/articles/{article_id}/revoke"
    check("P0-知识撤回缺少 projectId 被拒",
          api.code("POST", revoke_path, {"operator": "local"}) == ErrorCode.PARAM_ERROR)
    check("P0-知识-B 项目不能撤回 A 的文章",
          api.code("POST", revoke_path, {"projectId": b, "operator": "local"})
          == ErrorCode.RESOURCE_NOT_FOUND)


# ---------------------------------------------------------------- 第三批 P0

def section_more_p0_2(api: Api, conn: sqlite3.Connection, a: int, b: int) -> None:
    """缺陷待审、元素库、报告片段、发布门禁、知识整理。"""
    now = now_text()
    draft_id = int(conn.execute(
        "INSERT INTO biz_bug_draft (project_id, source, title, status, created_at, updated_at)"
        " VALUES (?, 'automation', '待审缺陷', 'pending', ?, ?)", (a, now, now),
    ).lastrowid or 0)
    conn.commit()
    confirm_path = f"{V1}/bugs/drafts/{draft_id}/confirm"
    check("P0-待审缺陷确认缺少 projectId 被拒",
          api.code("POST", confirm_path, {}) == ErrorCode.PARAM_ERROR)
    check("P0-待审缺陷-B 项目不能确认 A 的待审",
          api.code("POST", confirm_path, {"projectId": b})
          == ErrorCode.RESOURCE_NOT_FOUND)
    ignore_path = f"{V1}/bugs/drafts/{draft_id}/ignore"
    check("P0-待审缺陷忽略缺少 projectId 被拒",
          api.code("POST", ignore_path, {"note": "x"}) == ErrorCode.PARAM_ERROR)
    check("P0-待审缺陷-B 项目不能忽略 A 的待审",
          api.code("POST", ignore_path, {"projectId": b, "note": "x"})
          == ErrorCode.RESOURCE_NOT_FOUND)
    draft_status = str(row_of(
        conn, "SELECT status FROM biz_bug_draft WHERE id = ?", (draft_id,),
    )["status"])
    check("P0-待审缺陷-跨项目拒绝后仍待审", draft_status == "pending", draft_status)

    element = api.data("POST", f"{V1}/automation/ui-elements", {
        "projectId": a, "name": "登录按钮", "selector": "#login",
    })
    element_id = int(element["id"])
    element_path = f"{V1}/automation/ui-elements/{element_id}"
    check("P0-元素更新缺少 projectId 被拒",
          api.code("PUT", element_path, {"name": "改名"}) == ErrorCode.PARAM_ERROR)
    check("P0-元素-B 项目不能改 A 的元素",
          api.code("PUT", element_path, {"projectId": b, "name": "改名"})
          == ErrorCode.RESOURCE_NOT_FOUND)
    element_name = str(row_of(
        conn, "SELECT name FROM biz_ui_element WHERE id = ?", (element_id,),
    )["name"])
    check("P0-元素-跨项目拒绝后名称不变", element_name == "登录按钮", element_name)
    check("P0-元素删除缺少 projectId 被拒",
          api.code("DELETE", element_path) == ErrorCode.PARAM_ERROR)
    check("P0-元素-B 项目不能删 A 的元素",
          api.code("DELETE", f"{element_path}?projectId={b}")
          == ErrorCode.RESOURCE_NOT_FOUND)

    report = api.data("POST", f"{V1}/reports", {"projectId": a, "title": "A 报告"})
    report_id = int(report["id"])
    fragment_path = f"{V1}/reports/{report_id}/fragments/999999"
    check("P0-报告片段删除缺少 projectId 被拒",
          api.code("DELETE", fragment_path) == ErrorCode.PARAM_ERROR)
    check("P0-报告片段-B 项目不能改 A 的报告",
          api.code("DELETE", f"{fragment_path}?projectId={b}")
          == ErrorCode.RESOURCE_NOT_FOUND)

    gate_id = int(conn.execute(
        "INSERT INTO biz_release_gate (project_id, name, status, created_at, updated_at)"
        " VALUES (?, 'A 发布门禁', 'blocked', ?, ?)", (a, now, now),
    ).lastrowid or 0)
    conn.commit()
    gate_path = f"{V1}/release-gates/{gate_id}"
    check("P0-发布门禁删除缺少 projectId 被拒",
          api.code("DELETE", gate_path) == ErrorCode.PARAM_ERROR)
    check("P0-发布门禁-B 项目不能删 A 的门禁",
          api.code("DELETE", f"{gate_path}?projectId={b}")
          == ErrorCode.RESOURCE_NOT_FOUND)
    gate_alive = int(row_of(
        conn, "SELECT is_deleted FROM biz_release_gate WHERE id = ?", (gate_id,),
    )["is_deleted"])
    check("P0-发布门禁-跨项目拒绝后仍存在", gate_alive == 0, str(gate_alive))

    draft = api.data("POST", f"{V1}/knowledge/drafts", {
        "projectId": a, "title": "整理知识", "content": "正文",
    })
    approved = api.data("POST", f"{V1}/knowledge/drafts/{int(draft['id'])}/review", {
        "projectId": a, "action": "approve",
    })
    organize_path = f"{V1}/knowledge/articles/{int(approved['articleId'])}/organize"
    check("P0-知识整理缺少 projectId 被拒",
          api.code("POST", organize_path, {"desensitized": True}) == ErrorCode.PARAM_ERROR)
    check("P0-知识-B 项目不能整理 A 的文章",
          api.code("POST", organize_path, {"projectId": b, "desensitized": True})
          == ErrorCode.RESOURCE_NOT_FOUND)

    sql_exec = api.data("POST", f"{V1}/sql-scripts", {
        "projectId": a, "name": "执行 SQL", "status": "ready",
    })
    sql_exec_path = f"{V1}/sql-scripts/{int(sql_exec['id'])}/execute"
    check("P0-SQL执行缺少 projectId 被拒",
          api.code("POST", sql_exec_path, {}) == ErrorCode.PARAM_ERROR)
    check("P0-SQL执行-B 项目不能执行 A 的脚本",
          api.code("POST", f"{sql_exec_path}?projectId={b}", {})
          == ErrorCode.RESOURCE_NOT_FOUND)

    auto = api.data("POST", f"{V1}/automation/scripts", {
        "projectId": a, "name": "执行脚本", "category": "web",
    })
    auto_path = f"{V1}/automation/scripts/{int(auto['id'])}/run"
    check("P0-自动化执行缺少 projectId 被拒",
          api.code("POST", auto_path, {}) == ErrorCode.PARAM_ERROR)
    check("P0-自动化执行-B 项目不能执行 A 的脚本",
          api.code("POST", auto_path, {"projectId": b})
          == ErrorCode.RESOURCE_NOT_FOUND)

    schedule = api.data("POST", f"{V1}/schedules", {
        "projectId": a, "name": "触发调度", "targetType": "script",
        "targetId": int(auto["id"]),
    })
    trigger_path = f"{V1}/schedules/{int(schedule['id'])}/trigger"
    check("P0-调度触发缺少 projectId 被拒",
          api.code("POST", trigger_path, {}) == ErrorCode.PARAM_ERROR)
    check("P0-调度触发-B 项目不能触发 A 的调度",
          api.code("POST", trigger_path, {"projectId": b})
          == ErrorCode.RESOURCE_NOT_FOUND)

    iface_case = api.data("POST", f"{V1}/test-cases", {
        "projectId": a, "title": "接口执行用例",
    })
    iface_path = f"{V1}/test-cases/{int(iface_case['id'])}/interface-run"
    check("P0-接口用例执行缺少 projectId 被拒",
          api.code("POST", iface_path, {}) == ErrorCode.PARAM_ERROR)
    check("P0-接口用例-B 项目不能执行 A 的用例",
          api.code("POST", iface_path, {"projectId": b})
          == ErrorCode.RESOURCE_NOT_FOUND)


# ---------------------------------------------------------------- SQL 脚本候选作用域

def section_sql_candidate_scope(api: Api, conn: sqlite3.Connection, a: int, b: int) -> None:
    """R36：SQL 脚本候选列表必须显式声明作用域，漏传 projectId 不能回退成全库。"""
    api.data("POST", f"{V1}/sql-scripts", {"projectId": a, "name": "A 的 SQL 候选"})
    api.data("POST", f"{V1}/sql-scripts", {"projectId": b, "name": "B 的 SQL 候选"})
    missing = api.code("GET", f"{V1}/sql-scripts")
    check("R36-SQL候选-缺 projectId 被拒",
          missing == ErrorCode.PARAM_ERROR, f"code={missing}")
    scoped = api.data("GET", f"{V1}/sql-scripts?projectId={a}&pageSize=100")
    names = {str(item.get("name")) for item in scoped.get("list") or []}
    check("R36-SQL候选-只返回本项目脚本",
          "A 的 SQL 候选" in names and "B 的 SQL 候选" not in names, str(sorted(names)))
    everyone = api.data("GET", f"{V1}/sql-scripts?scope=all&pageSize=100")
    all_names = {str(item.get("name")) for item in everyone.get("list") or []}
    check("R36-SQL候选-显式 scope=all 才跨项目",
          {"A 的 SQL 候选", "B 的 SQL 候选"} <= all_names, str(sorted(all_names)))


def main() -> int:
    workdir = pathlib.Path(tempfile.mkdtemp(prefix="aitp-scope-"))
    try:
        app, db_path = build_app(workdir)
        api = Api(app)
        project_a = api.data("POST", f"{V1}/projects", {"code": "SCOPE-A", "name": "作用域 A"})
        project_b = api.data("POST", f"{V1}/projects", {"code": "SCOPE-B", "name": "作用域 B"})
        a, b = int(project_a["id"]), int(project_b["id"])
        conn = sqlite3.connect(str(db_path))
        conn.row_factory = sqlite3.Row

        for fn in (
            section_ai_review,
            section_case_execute,
            section_batch_write,
            section_module,
            section_knowledge,
            section_regression,
            section_project_version,
            section_more_p0,
            section_more_p0_2,
            section_sql_candidate_scope,
        ):
            try:
                fn(api, conn, a, b)
            except Exception as exc:  # noqa: BLE001 - 单节崩溃不掩其它节结果
                check(f"{fn.__name__} 执行完整", False, f"{type(exc).__name__}: {exc}")
        conn.close()

        print(f"\n合计 PASS={_passed} FAIL={_failed}")
        if _failures:
            print("失败项：")
            for name in _failures:
                print(f"  - {name}")
        return 0 if _failed == 0 else 1
    finally:
        import shutil

        shutil.rmtree(workdir, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
