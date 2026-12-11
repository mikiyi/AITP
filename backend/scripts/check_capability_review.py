"""能力卡产出审核收口门禁（迁移 101 + P0-1/P0-2/P0-6/P1-7）。

全程临时库 + Flask 测试客户端，不碰正式服务、不烧模型额度。
覆盖审计报告「能力卡产出物审核体验复核」的审核收口约束：

1. 判型口径：后端导出器对裸数组 / {cases|list|data} 包装 / ```json 围栏
   三种输入解析出同一份用例（P0-4 的服务端锚点）；
2. 采纳幂等：带 recordId 重复调 /test-cases/adopt 两次只落一份资产，
   第二次直接回传首次结果（P0-2）；
3. 采纳回写：采纳成功后记录翻成 approved，审核轨迹留痕（P0-1）；
4. 状态机：rejected → approved 被拒、同状态重复提交幂等不覆盖意见（P0-6）；
5. 驳回即终态：已驳回记录再走采纳直接被拒（P0-6 / 审计 §7）；
6. 回落帧：流缓冲过期后 done 帧把库里 review_required 原样带回，
   不再硬编码 False（P0-3 / P1-7）；
7. 徽标：badges 的 review 分区 = 需复核且 pending 的记录数，
   采纳后随之减少（P1-9）。

    python backend/scripts/check_capability_review.py

输出逐条 [PASS]/[FAIL]，FAIL>0 时退出码 1。
"""

from __future__ import annotations

import json
import pathlib
import shutil
import sys
import tempfile
from typing import Any, cast

cast(Any, sys.stdout).reconfigure(encoding="utf-8", errors="replace")

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from aitp.app import create_app  # noqa: E402
from aitp.common.time_utils import utcnow_iso  # noqa: E402
from aitp.config import AppConfig  # noqa: E402
from aitp.db.migrator import init_db  # noqa: E402
from aitp.errors import ErrorCode  # noqa: E402
from aitp.services import output_exporter  # noqa: E402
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


class Api:
    def __init__(self, app: Flask) -> None:
        self.client = app.test_client()

    def call(self, method: str, path: str, payload: JsonDict | None = None,
             **kwargs: Any) -> tuple[TestResponse, JsonDict]:
        resp = self.client.open(path, method=method, json=payload, **kwargs)
        body = resp.get_json(silent=True)
        if body is None:
            body = {"code": -1, "message": "非 JSON 响应", "data": None}
        return resp, cast(JsonDict, body)

    def data(self, method: str, path: str, payload: JsonDict | None = None, **kwargs: Any) -> Any:
        _, body = self.call(method, path, payload, **kwargs)
        if body.get("code") != ErrorCode.SUCCESS:
            raise AssertionError(
                f"{method} {path} 期望成功，实际 code={body.get('code')} msg={body.get('message')}")
        return body.get("data")

    def code(self, method: str, path: str, payload: JsonDict | None = None) -> int:
        _, body = self.call(method, path, payload)
        return int(body.get("code") or -1)


def build_app(workdir: pathlib.Path) -> tuple[Flask, pathlib.Path]:
    db_path = workdir / "check_review.db"
    init_db(db_path)
    cfg = AppConfig(
        host="127.0.0.1", port=8760, debug=False,
        db_path=db_path, log_path=workdir / "capability_review.log",
        deploy_log_path=workdir / "deploy.log",
        secret_key_path=workdir / ".secret_key",
        prompts_dir=ROOT / "backend" / "prompts",
        static_dir=ROOT / "backend" / "aitp" / "static",
    )
    return create_app(cfg), db_path


def insert_record(
    conn: Any,
    *,
    task_id: int | None,
    output: str,
    review_required: bool,
    review_status: str = "pending",
    capability: str = "case_generation",
) -> int:
    now = utcnow_iso()
    cursor = conn.execute(
        "INSERT INTO biz_ai_record (task_id, capability, capability_label, model, summary,"
        " output_text, review_required, review_status, created_at, updated_at)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (task_id, capability, "用例生成", "mock-model", output[:60], output,
         1 if review_required else 0, review_status, now, now),
    )
    return int(cursor.lastrowid)


def insert_success_task(
    conn: Any, output: str, project_id: int | None = None,
) -> int:
    now = utcnow_iso()
    cursor = conn.execute(
        "INSERT INTO biz_ai_task (task_type, status, result_json, project_id, started_at,"
        " finished_at, created_at, updated_at) VALUES (?, 'success', ?, ?, ?, ?, ?, ?)",
        ("case_generation", json.dumps({"output": output, "model": "mock-model"}, ensure_ascii=False),
         project_id, now, now, now, now),
    )
    return int(cursor.lastrowid)


# ---------------- 1. 判型口径 ----------------

def check_payload_parsing() -> None:
    """三种输入必须解析出同一份用例：前端 casePayload 与后端导出器共用同一口径。"""
    case = {"title": "验证码错误提示", "caseType": "functional", "priority": "P2",
            "steps": [{"action": "输入错误验证码", "expected": "提示错误"}]}
    bare = json.dumps([case], ensure_ascii=False)
    wrapped = json.dumps({"cases": [case]}, ensure_ascii=False)
    fenced = f"```json\n{wrapped}\n```"
    results = [output_exporter._try_parse_case_json(text) for text in (bare, wrapped, fenced)]
    check("判型-裸数组/包装/围栏三种输入解析一致",
          all(r == results[0] for r in results) and len(results[0]) == 1
          and results[0][0]["title"] == case["title"],
          str(results)[:200])
    check("判型-没有用例数组时返回空列表交 Markdown 兜底",
          output_exporter._try_parse_case_json("普通 markdown 文本，没有任何 JSON") == [],
          "")
    check("判型-条目缺标题被过滤",
          output_exporter._try_parse_case_json(json.dumps([{"title": ""}, case])) == results[0],
          "")


# ---------------- 2-5. 采纳幂等 / 回写 / 状态机 ----------------

def run_adopt_and_state_checks(
    api: Api, conn: Any, project_id: int, record_id: int, rejected_id: int,
) -> None:
    cases = [{
        "title": "登录成功跳转首页", "caseType": "functional", "priority": "P2",
        "steps": [{"action": "输入正确账号密码", "expected": "跳转首页"}],
    }]
    payload = {"projectId": project_id, "cases": cases, "recordId": record_id}
    first = api.data("POST", "/api/v1/test-cases/adopt", payload)
    check("采纳-首次成功且带用例编号",
          int(first.get("count") or 0) == 1 and bool(first.get("created")),
          str(first)[:200])
    second = api.data("POST", "/api/v1/test-cases/adopt", payload)
    check("采纳-重复调用回传首次结果不再建资产",
          second == first and int(second.get("count") or 0) == 1,
          str(second)[:200])
    total = conn.execute(
        "SELECT COUNT(*) FROM biz_test_case WHERE project_id = ? AND is_deleted = 0",
        (project_id,)).fetchone()[0]
    check("采纳-库里只有一份资产", int(total) == 1, f"count={total}")

    row = conn.execute(
        "SELECT review_status, review_note FROM biz_ai_record WHERE id = ?", (record_id,)).fetchone()
    check("采纳-记录翻成 approved", str(row["review_status"]) == "approved",
          str(dict(row)))
    check("采纳-审核意见指向用例", "采纳为用例" in str(row["review_note"] or ""),
          str(row["review_note"]))
    log = conn.execute(
        "SELECT action, from_status, to_status FROM biz_ai_record_review_log"
        " WHERE record_id = ? ORDER BY id", (record_id,)).fetchall()
    check("采纳-审核轨迹留痕 adopt pending→approved",
          len(log) >= 1 and str(log[0]["action"]) == "adopt"
          and str(log[0]["from_status"]) == "pending"
          and str(log[0]["to_status"]) == "approved",
          str([dict(item) for item in log]))

    # 深链/刷新还原已采纳态：详情接口必须回传已完成的采纳目标
    detail = api.data("GET", f"/api/v1/ai-records/{record_id}")
    adopted_targets = [str(item.get("target")) for item in detail.get("adoptions") or []]
    check("详情-回传已采纳目标供深链还原", "case" in adopted_targets, str(adopted_targets))

    # 幂等重复提交：同状态不覆盖首次意见
    repeat = api.data("POST", f"/api/v1/ai-records/{record_id}/review",
                      {"projectId": project_id, "status": "approved",
                       "note": "第二次提交的意见"})
    check("状态机-同状态重复提交按幂等处理",
          bool(repeat.get("idempotent")) and repeat.get("reviewNote") != "第二次提交的意见",
          str(repeat)[:200])
    kept = conn.execute(
        "SELECT review_note FROM biz_ai_record WHERE id = ?", (record_id,)).fetchone()
    check("状态机-首次意见未被覆盖",
          "采纳为用例" in str(kept["review_note"] or ""), str(dict(kept)))

    # 驳回即终态：rejected → approved 被拒
    api.data("POST", f"/api/v1/ai-records/{rejected_id}/review",
             {"projectId": project_id, "status": "rejected", "note": "结论与需求不符"})
    check("状态机-驳回提交成功",
          api.code("POST", f"/api/v1/ai-records/{rejected_id}/review",
                   {"projectId": project_id, "status": "rejected",
                    "note": "再驳回一次"}) == ErrorCode.SUCCESS)
    check("状态机-rejected→approved 被拒（终态不翻案）",
          api.code("POST", f"/api/v1/ai-records/{rejected_id}/review",
                   {"projectId": project_id, "status": "approved",
                    "note": "想翻案"}) == ErrorCode.ILLEGAL_OPERATION)
    check("采纳-已驳回记录不能采纳",
          api.code("POST", "/api/v1/test-cases/adopt",
                   {"projectId": project_id, "cases": cases, "recordId": rejected_id})
          == ErrorCode.ILLEGAL_OPERATION)
    check("采纳-非法状态值被拒",
          api.code("POST", f"/api/v1/ai-records/{rejected_id}/review",
                   {"projectId": project_id, "status": "maybe"}) == ErrorCode.PARAM_ERROR)


# ---------------- 跨项目采纳 ----------------

def check_adoption_project_scope(
    api: Api, conn: Any, project_id: int, other_project_id: int,
) -> None:
    """recordId 的归属校验先于资产创建与幂等结果返回。"""
    task_id = insert_success_task(conn, "属于项目 A 的用例", project_id)
    pending_id = insert_record(
        conn, task_id=task_id, output="属于项目 A 的用例", review_required=True,
    )
    conn.commit()
    cases = [{"title": "跨项目不应创建", "caseType": "functional", "priority": "P2"}]
    denied = api.code("POST", "/api/v1/test-cases/adopt", {
        "projectId": other_project_id, "cases": cases, "recordId": pending_id,
    })
    check("隔离-B 项目不能采纳 A 项目的待审记录",
          denied == ErrorCode.RESOURCE_NOT_FOUND, f"code={denied}")
    b_count = conn.execute(
        "SELECT COUNT(*) FROM biz_test_case WHERE project_id = ? AND is_deleted = 0",
        (other_project_id,),
    ).fetchone()[0]
    status = conn.execute(
        "SELECT review_status FROM biz_ai_record WHERE id = ?", (pending_id,),
    ).fetchone()["review_status"]
    adoption = conn.execute(
        "SELECT COUNT(*) FROM biz_ai_record_adoption WHERE record_id = ? AND target = 'case'",
        (pending_id,),
    ).fetchone()[0]
    check("隔离-跨项目拒绝后不建资产、不改审核状态、不写采纳占位",
          int(b_count) == 0 and str(status) == "pending" and int(adoption) == 0,
          f"cases={b_count} status={status} adoption={adoption}")

    missing = api.code("POST", "/api/v1/sql-scripts", {
        "name": "缺少项目的绕过尝试", "recordId": pending_id,
    })
    check("隔离-可省略 projectId 的入口也不能绕过归属校验",
          missing == ErrorCode.RESOURCE_NOT_FOUND, f"code={missing}")

    done_task = insert_success_task(conn, "A 已采纳的产出", project_id)
    done_id = insert_record(
        conn, task_id=done_task, output="A 已采纳的产出", review_required=True,
    )
    conn.commit()
    done_cases = [{"title": "A 项目正常采纳", "caseType": "functional", "priority": "P2"}]
    first = api.data("POST", "/api/v1/test-cases/adopt", {
        "projectId": project_id, "cases": done_cases, "recordId": done_id,
    })
    old_payload = conn.execute(
        "SELECT payload_json FROM biz_ai_record_adoption"
        " WHERE record_id = ? AND target = 'case'", (done_id,),
    ).fetchone()["payload_json"]
    replay = api.code("POST", "/api/v1/test-cases/adopt", {
        "projectId": other_project_id, "cases": cases, "recordId": done_id,
    })
    new_payload = conn.execute(
        "SELECT payload_json FROM biz_ai_record_adoption"
        " WHERE record_id = ? AND target = 'case'", (done_id,),
    ).fetchone()["payload_json"]
    check("隔离-A 完成后 B 重放 recordId 仍被拒绝",
          replay == ErrorCode.RESOURCE_NOT_FOUND, f"code={replay}")
    check("隔离-跨项目重放不返回或改写 A 的幂等结果",
          old_payload == new_payload and int(first.get("count") or 0) == 1,
          f"old={old_payload[:120]} new={new_payload[:120]}")
    leaked = conn.execute(
        "SELECT COUNT(*) FROM biz_test_case WHERE project_id = ? AND title = ?"
        " AND is_deleted = 0", (other_project_id, "跨项目不应创建"),
    ).fetchone()[0]
    check("隔离-跨项目重放未在 B 建资产", int(leaked) == 0, f"count={leaked}")


# ---------------- 6. 回落帧 ----------------

def check_expired_frames(api: Api, conn: Any) -> None:
    task_required = insert_success_task(conn, "需要人工复核的产出")
    record_required = insert_record(conn, task_id=task_required, output="需要人工复核的产出",
                                    review_required=True)
    task_plain = insert_success_task(conn, "无需复核的产出")
    insert_record(conn, task_id=task_plain, output="无需复核的产出", review_required=False)
    conn.commit()

    _, body = api.call("GET", f"/api/v1/lab/stream/{task_required}/frames?after=0")
    frames = cast(list[Any], ((body.get("data") or {}).get("frames")) or [])
    done = cast(JsonDict, next((f for f in frames if f.get("type") == "done"), {}))
    check("回落-缓冲过期仍返回 done 终局帧", bool(done), str(body)[:200])
    check("回落-需复核记录带 reviewRequired=true 与 recordId",
          bool(done) and done.get("reviewRequired") is True
          and int(done.get("recordId") or 0) == record_required,
          str(done)[:200])
    check("回落-需复核记录带去重与脱敏结论字段",
          bool(done) and "dedup" in done and "mask" in done,
          str(done)[:200])

    _, body = api.call("GET", f"/api/v1/lab/stream/{task_plain}/frames?after=0")
    frames = cast(list[Any], ((body.get("data") or {}).get("frames")) or [])
    done = cast(JsonDict, next((f for f in frames if f.get("type") == "done"), {}))
    check("回落-无需复核记录 reviewRequired=false",
          bool(done) and done.get("reviewRequired") is False, str(done)[:200])


# ---------------- 7. 徽标 ----------------

def check_badges(api: Api, expect: int) -> None:
    items = (api.data("GET", "/api/v1/badges").get("items")) or {}
    check("徽标-review 分区出现在响应里", "review" in items, str(items)[:200])
    check("徽标-待复核计数与库一致", int(items.get("review") or 0) == expect,
          f"expected={expect} actual={items.get('review')}")


def main() -> int:
    workdir = pathlib.Path(tempfile.mkdtemp(prefix="aitp_cap_review_"))
    try:
        app, db_path = build_app(workdir)
        api = Api(app)
        project = api.data("POST", "/api/v1/projects", {"code": "CAP-REVIEW", "name": "审核收口门禁"})
        project_id = int(project["id"])
        other_project = api.data(
            "POST", "/api/v1/projects", {"code": "CAP-REVIEW-B", "name": "跨项目对照项目"},
        )
        other_project_id = int(other_project["id"])

        import sqlite3
        conn = sqlite3.connect(db_path)
        conn.row_factory = sqlite3.Row
        # r1：需复核待处理（走采纳）；r2：无需复核；r3：即将驳回
        r1 = insert_record(conn, task_id=None, output="[]", review_required=True)
        insert_record(conn, task_id=None, output="无需复核", review_required=False)
        r3 = insert_record(conn, task_id=None, output="结论存疑", review_required=True)
        conn.commit()

        check_payload_parsing()
        check_badges(api, expect=2)
        run_adopt_and_state_checks(api, conn, project_id, r1, r3)
        check_adoption_project_scope(api, conn, project_id, other_project_id)
        # r1 已采纳、r3 已驳回；跨项目用例的 pending_id 仍待 A 处理，故剩 1 条。
        check_badges(api, expect=1)
        check_expired_frames(api, conn)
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
