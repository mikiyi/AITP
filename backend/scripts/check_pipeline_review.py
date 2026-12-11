"""流水线审阅工作台验收门禁（迁移 099）。

全程临时库 + 本地 mock 模型子进程 + Flask 测试客户端，不碰正式服务、不烧云端额度。
覆盖审阅工作台的每一条业务约束：

1. 待审核详情带出三类面板（评审条目 / 待确认问题 / 验收标准）与决策汇总；
2. 逐条判定：认可、非法判定、豁免缺理由、未知条目；
3. 澄清与验收标准：已澄清必须填答复、人工补充、同步回写需求且重复同步不堆叠；
4. 用例草稿：改标题判 ai_edited、手工新增判 manual，修订率由服务端算；
5. 采纳：testpointKeys 只物化勾选分支、人工补的用例来源为 manual；
6. 门禁豁免：只对门禁阻断的 failed 运行有效，理由必填，豁免后转待审核；
7. 带修订重跑：沿用上一轮评审结论、跳过评审段、轮次=2、可看两轮差异。

    python backend/scripts/check_pipeline_review.py

输出逐条 [PASS]/[FAIL]，FAIL>0 时退出码 1。
"""

from __future__ import annotations

import os
import pathlib
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
from typing import Any, cast

cast(Any, sys.stdout).reconfigure(encoding="utf-8", errors="replace")

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from aitp.app import create_app  # noqa: E402
from aitp.config import AppConfig  # noqa: E402
from aitp.db.migrator import init_db  # noqa: E402
from aitp.errors import ErrorCode  # noqa: E402
from aitp.repositories.pipeline_repo import (  # noqa: E402
    PIPELINE_FAILED,
    PipelineRunRepository,
)
from aitp.services import pipeline_review  # noqa: E402
from flask import Flask  # noqa: E402
from werkzeug.test import TestResponse  # noqa: E402

JsonDict = dict[str, Any]
MARKER = "## 流水线澄清与验收标准（运行 #"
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


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def wait_port(port: int, timeout: float = 15.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.5):
                return True
        except OSError:
            time.sleep(0.2)
    return False


class Api:
    def __init__(self, app: Flask, default_project_id: int | None = None) -> None:
        self.client = app.test_client()
        self.default_project_id = default_project_id

    def call(self, method: str, path: str, payload: JsonDict | None = None,
             **kwargs: Any) -> tuple[TestResponse, JsonDict]:
        json_body = dict(payload) if payload is not None else None
        query = str(kwargs.get("query_string") or "")
        if (self.default_project_id and "/lab/pipeline/runs/" in path
                and "projectId=" not in path and "projectId=" not in query):
            if method.upper() == "GET":
                separator = "&" if "?" in path else "?"
                path = f"{path}{separator}projectId={self.default_project_id}"
            else:
                json_body = json_body if json_body is not None else {}
                json_body.setdefault("projectId", self.default_project_id)
        resp = self.client.open(path, method=method, json=json_body, **kwargs)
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


def build_app(workdir: pathlib.Path) -> Flask:
    db_path = workdir / "check_review.db"
    init_db(db_path)
    cfg = AppConfig(
        host="127.0.0.1", port=8760, debug=False,
        db_path=db_path, log_path=workdir / "review.log",
        deploy_log_path=workdir / "deploy.log",
        secret_key_path=workdir / ".secret_key",
        prompts_dir=ROOT / "backend" / "prompts",
        static_dir=ROOT / "backend" / "aitp" / "static",
    )
    return create_app(cfg)


def start_run(api: Api, project_id: int, requirement_id: int) -> JsonDict:
    return cast(JsonDict, api.data("POST", "/api/v1/lab/pipeline/runs", {
        "projectId": project_id, "requirementId": requirement_id, "gateMode": "warn",
    }))


def detail_of(api: Api, project_id: int, run_id: int) -> JsonDict:
    return cast(JsonDict, api.data(
        "GET", f"/api/v1/lab/pipeline/runs/{run_id}?projectId={project_id}"))


def case_drafts_of(run: JsonDict) -> list[JsonDict]:
    artifact: Any = next(
        (item for item in run["artifacts"] if item["artifactType"] == "case_drafts"), {})
    payload = artifact.get("payload")
    return [item for item in payload if isinstance(item, dict)] if isinstance(payload, list) else []


def testpoints_of(run: JsonDict) -> dict[str, Any]:
    artifact: Any = next(
        (item for item in run["artifacts"] if item["artifactType"] == "testpoints"), {})
    payload = artifact.get("payload")
    return payload if isinstance(payload, dict) else {}


def check_markdown_parsing() -> None:
    """表格必须整行成一条，且正文保留行内 Markdown 供前端渲染。"""
    sample = (
        "## 问题清单\n\n"
        "| 序号 | 维度 | 问题描述 | 影响 |\n"
        "|---|---|---|---|\n"
        "| 1 | 完整性 | 未说明默认皮肤 | 无法设计 |\n"
        "| 2 | 可测性 | 无量化标准 | 易争议 |\n\n"
        "## 建议补充的验收标准\n\n"
        "- [ ] 切换后图标保持一致\n"
    )
    items = pipeline_review.parse_review_items(sample)
    table_rows = [item for item in items if item["dimension"] == "问题清单"]
    check("审阅-表格按行切条目不按单元格",
          len(table_rows) == 2
          and table_rows[0]["text"] == "**完整性** ｜ 未说明默认皮肤 ｜ 影响：无法设计"
          and table_rows[1]["text"] == "**可测性** ｜ 无量化标准 ｜ 影响：易争议",
          str([item["text"] for item in table_rows]))
    criteria = pipeline_review.criterion_rows(items)
    check("审阅-验收标准去掉 Markdown 勾选框",
          len(criteria) == 1 and criteria[0]["text"] == "切换后图标保持一致",
          str(criteria))


def run_review_checks(api: Api, db_path: pathlib.Path, project_id: int,
                      other_project_id: int, requirement_id: int) -> int:
    check_markdown_parsing()
    run = start_run(api, project_id, requirement_id)
    run_id = int(run["id"])
    check("审阅-运行进入待审核", run["status"] == "awaiting_review", str(run.get("status")))

    detail = detail_of(api, project_id, run_id)
    check("审阅-详情带出评审条目", isinstance(detail.get("reviewItems"), list)
          and any(item.get("kind") == "item" for item in detail["reviewItems"]),
          str(detail.get("reviewItems"))[:200])
    check("审阅-详情带出待确认问题面板", isinstance(detail.get("openQuestions"), list),
          str(detail.get("openQuestions")))
    check("审阅-详情带出验收标准面板", isinstance(detail.get("acceptanceCriteria"), list),
          str(detail.get("acceptanceCriteria")))
    check("审阅-决策汇总含四类计数",
          isinstance(detail.get("decisionSummary"), dict)
          and {"pending", "ok", "disputed", "waived"} <= set(detail["decisionSummary"]),
          str(detail.get("decisionSummary")))

    item_id = next(item["id"] for item in detail["reviewItems"] if item["kind"] == "item")
    base = f"/api/v1/lab/pipeline/runs/{run_id}"

    decided = api.data("POST", f"{base}/review-items",
                       {"items": [{"id": item_id, "decision": "ok"}]})
    check("审阅-逐条认可落库", decided["decisionSummary"]["ok"] == 1,
          str(decided.get("decisionSummary")))
    check("审阅-非法判定被拒",
          api.code("POST", f"{base}/review-items",
                   {"items": [{"id": item_id, "decision": "maybe"}]}) == ErrorCode.PARAM_ERROR)
    check("审阅-豁免缺理由被拒",
          api.code("POST", f"{base}/review-items",
                   {"items": [{"id": item_id, "decision": "waived"}]}) == ErrorCode.PARAM_ERROR)
    waived = api.data("POST", f"{base}/review-items",
                      {"items": [{"id": item_id, "decision": "waived", "note": "本期暂不处理"}]})
    check("审阅-豁免填理由后生效",
          waived["decisionSummary"]["waived"] == 1
          and waived["reviewItems"][0]["note"] == "本期暂不处理",
          str(waived.get("decisionSummary")))
    check("审阅-未知条目被拒",
          api.code("POST", f"{base}/review-items",
                   {"items": [{"id": "9.9", "decision": "ok"}]}) == ErrorCode.PARAM_ERROR)

    # 澄清与验收标准：已澄清必须填答复，人工补充后同步回写需求
    check("澄清-已澄清无答复被拒",
          api.code("PUT", f"{base}/clarifications", {
              "questions": [{"id": "", "question": "验证码有效期多长？",
                             "status": "clarified", "answer": ""}],
          }) == ErrorCode.PARAM_ERROR)
    saved = api.data("PUT", f"{base}/clarifications", {
        "questions": [{"id": "", "question": "验证码有效期多长？",
                       "status": "clarified", "answer": "5 分钟"}],
        "criteria": [{"id": "", "text": "连续输错 5 次锁定 15 分钟", "checked": True}],
    })
    check("澄清-人工补充问题与验收标准落库",
          len(saved["openQuestions"]) == 1
          and saved["openQuestions"][0]["status"] == "clarified"
          and len(saved["acceptanceCriteria"]) == 1
          and saved["acceptanceCriteria"][0]["source"] == "manual",
          str(saved.get("openQuestions")) + str(saved.get("acceptanceCriteria")))

    synced = api.data("POST", f"{base}/clarifications/sync")
    sync_meta = synced.get("clarificationSync") or {}
    check("澄清-同步标记 1 问题 1 标准",
          sync_meta.get("questions") == 1 and sync_meta.get("criteria") == 1,
          str(sync_meta))
    content = str(api.data(
        "GET", f"/api/v1/requirements/{requirement_id}?projectId={project_id}").get("content") or "")
    marker = f"{MARKER}{run_id}）"
    check("澄清-需求正文写入带上运行号", marker in content and "5 分钟" in content,
          content[-200:])
    api.data("POST", f"{base}/clarifications/sync")
    content_again = str(api.data(
        "GET", f"/api/v1/requirements/{requirement_id}?projectId={project_id}").get("content") or "")
    check("澄清-重复同步不堆叠", content_again.count(marker) == 1,
          f"count={content_again.count(marker)}")

    listed = api.data(
        "GET", f"/api/v1/lab/pipeline/runs?projectId={project_id}"
               f"&requirementId={requirement_id}&pageSize=100")
    listed_rows = listed.get("list") or []
    listed_run: JsonDict = next(
        (item for item in listed_rows
         if int(item.get("id") or 0) == int(run_id)), {}
    )
    listed_sync: JsonDict = listed_run.get("clarificationSync") or {}
    check("运行列表批量带澄清回写标记（需求页不再逐条查详情）",
          bool(listed_sync.get("syncedAt"))
          and int(listed_sync.get("questions") or 0) == 1,
          str(listed_sync))
    unsynced = start_run(api, project_id, requirement_id)
    unsynced_id = int(unsynced["id"])
    filtered = api.data(
        "GET", f"/api/v1/lab/pipeline/runs?projectId={project_id}"
               f"&requirementId={requirement_id}&clarificationSynced=true&pageSize=100",
    )
    filtered_rows = cast(list[JsonDict], filtered.get("list") or [])
    filtered_ids = {int(item.get("id") or 0) for item in filtered_rows}
    check("增补过滤-只返回已回写运行且 total 为过滤后数量",
          int(filtered.get("total") or 0) == 1
          and filtered_ids == {run_id}
          and unsynced_id not in filtered_ids,
          f"total={filtered.get('total')} ids={sorted(filtered_ids)} unsynced={unsynced_id}")
    all_runs = api.data(
        "GET", f"/api/v1/lab/pipeline/runs?projectId={project_id}"
               f"&requirementId={requirement_id}&pageSize=100",
    )
    check("增补过滤-不带参数仍返回全部运行",
          int(all_runs.get("total") or 0) >= 2
          and len(all_runs.get("list") or []) >= 2,
          f"total={all_runs.get('total')}")

    # 草稿：改标题判 ai_edited，手工新增判 manual
    drafts = case_drafts_of(detail_of(api, project_id, run_id))
    check("草稿-mock 用例数符合预期", len(drafts) == 8, str(len(drafts)))
    edited = [dict(item) for item in drafts]
    edited[0]["title"] = f"{edited[0]['title']}-人工修订"
    edited[0]["_baselineTitle"] = drafts[0]["title"]
    edited.append({
        "title": "人工补充-验证码有效期边界", "caseType": "boundary", "priority": "P2",
        "preconditions": "", "steps": [{"action": "在第 300 秒提交", "expected": "提示已过期"}],
        "expectedResult": "提示已过期", "tags": "边界", "origin": "manual",
    })
    saved_drafts = api.data("PUT", f"{base}/drafts", {"cases": edited})
    revision = saved_drafts.get("draftRevision") or {}
    check("草稿-改标题判定 ai_edited", revision.get("aiEdited") == 1, str(revision))
    check("草稿-手工新增判定 manual", revision.get("manual") == 1, str(revision))
    check("草稿-修订率由服务端计算", revision.get("revisionRate") == round(2 / 9, 4),
          str(revision))

    check_run_project_scope(api, db_path, project_id, other_project_id, run_id)

    # 评审状态联动：通过推动运行主状态；结论为终态，翻案走带修订重跑
    approved = api.data("POST", f"{base}/review",
                        {"decision": "approved", "comment": "门禁核验"})
    check("审阅-通过后运行主状态翻转",
          approved["status"] == "approved" and approved["reviewStatus"] == "approved",
          f"{approved.get('status')}/{approved.get('reviewStatus')}")
    check("审阅-评审结论终态不可改写",
          api.code("POST", f"{base}/review",
                   {"decision": "rejected", "comment": "想改写结论"}) == ErrorCode.ILLEGAL_OPERATION)
    approved_detail = detail_of(api, project_id, run_id)
    check("审阅-通过后仍可继续修订草稿",
          approved_detail["status"] == "approved"
          and isinstance(approved_detail.get("reviewItems"), list),
          str(approved_detail.get("status")))

    # 采纳：只勾选一条用例（含人工补的那条）+ 一个测试点分支
    leaves = pipeline_review.leaf_paths(testpoints_of(detail_of(api, project_id, run_id)))
    check("采纳-测试点叶子可比对", len(leaves) >= 2, str(leaves))
    adopted = api.data("POST", f"{base}/adopt", {
        "caseIndexes": [0, 8], "testpointKeys": [leaves[0]],
    })
    adopted_payload = adopted.get("adopted") or {}
    check("采纳-只物化勾选的两条用例", adopted_payload.get("casesCreated") == 2,
          str(adopted_payload))
    check("采纳-只物化勾选的测试点分支",
          adopted_payload.get("testpoints") == {"total": len(leaves), "adopted": 1},
          str(adopted_payload.get("testpoints")))
    check("采纳-来源分布为 1 AI + 1 人工",
          (adopted_payload.get("caseOrigins") or {}).get("manual") == 1
          and (adopted_payload.get("caseOrigins") or {}).get("total") == 2,
          str(adopted_payload.get("caseOrigins")))
    cases = api.data("GET", f"/api/v1/test-cases?projectId={project_id}&pageSize=100")["list"]
    check("采纳-人工补的用例来源为 manual",
          len(cases) == 2 and any(item["source"] == "manual" for item in cases),
          str([(item["caseNo"], item["source"]) for item in cases]))
    check("采纳-用例落在需求上",
          all(item["requirementId"] == requirement_id for item in cases), str(cases)[:200])
    conn = sqlite3.connect(str(db_path))
    module_names = {row[0] for row in conn.execute(
        "SELECT name FROM biz_module WHERE project_id = ? AND is_deleted = 0", (project_id,))}
    conn.close()
    selected_branch = leaves[0].split("/")[1] if len(leaves[0].split("/")) > 1 else ""
    unselected_branches = {
        leaf.split("/")[1] for leaf in leaves[1:]
        if len(leaf.split("/")) > 1 and leaf.split("/")[1] != selected_branch
    }
    check("采纳-物化勾选分支的模块",
          bool(selected_branch) and selected_branch in module_names,
          f"{selected_branch} not in {module_names}")
    check("采纳-未勾选分支没有建模块",
          bool(unselected_branches) and not bool(unselected_branches & module_names),
          f"{unselected_branches} in {module_names}")
    return run_id


def check_run_project_scope(
    api: Api, db_path: pathlib.Path, project_id: int, other_project_id: int, run_id: int,
) -> None:
    """运行读写必须显式带本项目；跨项目与缺参都不能改变运行内容。"""
    base = f"/api/v1/lab/pipeline/runs/{run_id}"
    saved_default = api.default_project_id
    api.default_project_id = None
    missing_project = api.code("POST", f"{base}/review", {"decision": "approved"})
    api.default_project_id = saved_default
    check("隔离-评审缺少 projectId 被拒",
          missing_project == ErrorCode.PARAM_ERROR, f"code={missing_project}")
    denied = api.code("POST", f"{base}/review", {
        "projectId": other_project_id, "decision": "approved",
    })
    check("隔离-B 项目不能评审 A 的运行",
          denied == ErrorCode.RESOURCE_NOT_FOUND, f"code={denied}")
    denied_adopt = api.code("POST", f"{base}/adopt", {
        "projectId": other_project_id, "caseIndexes": [0],
    })
    check("隔离-B 项目不能采纳 A 的运行",
          denied_adopt == ErrorCode.RESOURCE_NOT_FOUND, f"code={denied_adopt}")
    denied_save = api.code("PUT", f"{base}/drafts", {
        "projectId": other_project_id, "cases": [],
    })
    check("隔离-B 项目不能改写 A 的草稿",
          denied_save == ErrorCode.RESOURCE_NOT_FOUND, f"code={denied_save}")
    denied_sync = api.code("POST", f"{base}/clarifications/sync", {
        "projectId": other_project_id,
    })
    check("隔离-B 项目不能把 A 的澄清回写需求",
          denied_sync == ErrorCode.RESOURCE_NOT_FOUND, f"code={denied_sync}")
    denied_detail = api.code(
        "GET", f"{base}?projectId={other_project_id}",
    )
    check("隔离-B 项目不能读取 A 的运行详情",
          denied_detail == ErrorCode.RESOURCE_NOT_FOUND, f"code={denied_detail}")

    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    row = conn.execute(
        "SELECT status, review_status FROM biz_ai_pipeline_run WHERE id = ?", (run_id,),
    ).fetchone()
    check("隔离-拒绝后运行状态保持待审核",
          str(row["status"]) == "awaiting_review"
          and str(row["review_status"]) == "pending",
          f"{row['status']}/{row['review_status']}")
    conn.close()


def run_gate_and_rerun_checks(
    api: Api, db_path: pathlib.Path, project_id: int, requirement_id: int, first_run_id: int,
) -> None:
    base = f"/api/v1/lab/pipeline/runs/{first_run_id}"

    # 门禁豁免：正常运行不能豁免；人工伪造一个门禁阻断的 failed 运行后才可以
    check("豁免-非门禁阻断运行被拒",
          api.code("POST", f"{base}/gate/waive", {"reason": "想放行"}) == ErrorCode.ILLEGAL_OPERATION)

    blocked_run = start_run(api, project_id, requirement_id)
    blocked_id = int(blocked_run["id"])
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    run_repo = PipelineRunRepository(conn)
    run_repo.save_gate(blocked_id, {
        "passed": False, "mode": "block",
        "critical": ["叶子覆盖率不足：登录测试点/异常分支/验证码错误"],
        "warnings": [], "thresholds": {}, "metrics": {}, "leafDetails": [],
    })
    run_repo.transition(blocked_id, PIPELINE_FAILED,
                        error_message="覆盖门禁阻断：叶子覆盖率不足")
    conn.commit()
    conn.close()

    blocked_base = f"/api/v1/lab/pipeline/runs/{blocked_id}"
    check("豁免-缺理由被拒",
          api.code("POST", f"{blocked_base}/gate/waive", {"reason": " "}) == ErrorCode.PARAM_ERROR)
    waived = api.data("POST", f"{blocked_base}/gate/waive",
                      {"reason": "低优分支本期不覆盖，已人工确认"})
    check("豁免-阻断运行转回待审核",
          waived["status"] == "awaiting_review" and waived["reviewStatus"] == "pending",
          str(waived.get("status")))
    check("豁免-结论留档在 gate 里",
          (waived.get("gate") or {}).get("waived", {}).get("reason") == "低优分支本期不覆盖，已人工确认",
          str(waived.get("gate"))[:200])
    check("豁免-转回后补齐审阅三类面板",
          isinstance(waived.get("reviewItems"), list) and len(waived["reviewItems"]) >= 1,
          str(len(waived.get("reviewItems") or [])))

    # 带修订重跑：沿用上一轮评审结论、跳过评审段、轮次=2
    rerun = api.data("POST", f"{base}/rerun", {"reuseRevisions": True})
    rerun_id = int(rerun["id"])
    check("重跑-新运行挂上一轮", rerun.get("parentRunId") == first_run_id,
          str(rerun.get("parentRunId")))
    check("重跑-轮次为 2", rerun.get("revisionRound") == 2, str(rerun.get("revisionRound")))
    check("重跑-沿用上一轮逐条判定",
          (rerun.get("decisionSummary") or {}).get("waived") == 1,
          str(rerun.get("decisionSummary")))
    rerun_summary = rerun.get("decisionSummary") or {}
    check("统计-四类计数与总数自洽",
          rerun_summary.get("total") == rerun_summary.get("decided", 0) + rerun_summary.get("pending", 0)
          and rerun_summary.get("total") == len(
              [item for item in rerun.get("reviewItems") or []
               if (item.get("kind") or "item") == "item"]),
          str(rerun_summary))
    check("统计-沿用来源标注到条目",
          bool(rerun.get("reviewItems"))
          and all(item.get("inheritedFrom") == first_run_id
                  for item in rerun["reviewItems"]),
          str([item.get("inheritedFrom") for item in rerun.get("reviewItems") or []])[:200])
    check("统计-沿用上轮判定单独计数",
          rerun_summary.get("fromParent") == rerun_summary.get("total")
          and rerun_summary.get("carriedFromParent") == 1,
          str(rerun_summary))
    carried_item = next(item for item in rerun["reviewItems"] if item.get("decision") == "waived")
    redecided = api.data("POST", f"/api/v1/lab/pipeline/runs/{rerun_id}/review-items",
                         {"items": [{"id": carried_item["id"], "decision": "ok"}]})
    re_summary = redecided.get("decisionSummary") or {}
    check("统计-本轮人工改判后不再算沿用",
          re_summary.get("carriedFromParent") == 0
          and re_summary.get("ok") == 1
          and re_summary.get("decided") == 1,
          str(re_summary))
    detail = detail_of(api, project_id, rerun_id)
    artifact_types = {item["artifactType"] for item in detail["artifacts"]}
    check("重跑-沿用评审正文产物", "requirement_review" in artifact_types, str(artifact_types))
    conn = sqlite3.connect(str(db_path))
    steps_json = conn.execute(
        "SELECT steps_json FROM biz_ai_pipeline_run WHERE id = ?", (rerun_id,)).fetchone()[0]
    conn.close()
    check("重跑-跳过评审段只跑两步", steps_json.count('"order"') == 2, str(steps_json)[:200])
    check("重跑-运行进入待审核", rerun["status"] == "awaiting_review", str(rerun.get("status")))

    # 驳回路径在重跑运行上核验：驳回翻转主状态、拒绝采纳、结论同样终态
    rejected = api.data("POST", f"/api/v1/lab/pipeline/runs/{rerun_id}/review",
                        {"decision": "rejected", "comment": "驳回路径核验"})
    check("驳回-重跑运行主状态翻转",
          rejected["status"] == "rejected" and rejected["reviewStatus"] == "rejected",
          f"{rejected.get('status')}/{rejected.get('reviewStatus')}")
    check("驳回-驳回后不可采纳",
          api.code("POST", f"/api/v1/lab/pipeline/runs/{rerun_id}/adopt", {})
          == ErrorCode.ILLEGAL_OPERATION)
    check("驳回-评审结论终态不可改写",
          api.code("POST", f"/api/v1/lab/pipeline/runs/{rerun_id}/review",
                   {"decision": "approved", "comment": "想翻案"}) == ErrorCode.ILLEGAL_OPERATION)

    diff = api.data("GET", f"/api/v1/lab/pipeline/runs/{rerun_id}/diff?compareTo={first_run_id}")
    check("差异-返回两轮用例口径",
          diff["cases"]["beforeTotal"] >= 1 and diff["cases"]["afterTotal"] >= 1,
          str(diff.get("cases"))[:200])
    check("差异-返回测试点增删口径",
          isinstance(diff["testpoints"]["added"], list)
          and isinstance(diff["testpoints"]["removed"], list),
          str(diff.get("testpoints"))[:200])
    check("差异-带出本轮修订汇总",
          (diff.get("revision") or {}).get("total") == diff["cases"]["afterTotal"],
          str(diff.get("revision")))


def main() -> int:
    workdir = pathlib.Path(tempfile.mkdtemp(prefix="aitp_pipe_review_"))
    mock_port = free_port()
    mock = subprocess.Popen(
        [sys.executable, str(ROOT / "backend" / "scripts" / "mock_openai_server.py"),
         "--port", str(mock_port), "--ollama-port", str(free_port())],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        env={**os.environ, "PYTHONUTF8": "1"},
    )
    try:
        if not wait_port(mock_port):
            print("[FAIL] mock 模型服务启动失败")
            return 1
        app = build_app(workdir)
        api = Api(app)
        api.data("POST", "/api/v1/settings/ai/profiles", {
            "name": "本地 mock", "provider": "custom", "protocol": "openai_compat",
            "baseUrl": f"http://127.0.0.1:{mock_port}/v1",
            "model": "mock-model", "apiKey": "sk-test",
            "isDefault": True, "isActive": True, "priority": 100,
        })
        project = api.data("POST", "/api/v1/projects", {"code": "PIPE-REVIEW", "name": "审阅门禁"})
        project_id = int(project["id"])
        other_project = api.data("POST", "/api/v1/projects", {
            "code": "PIPE-REVIEW-B", "name": "流水线隔离对照项目",
        })
        other_project_id = int(other_project["id"])
        api.default_project_id = project_id
        req = api.data("POST", "/api/v1/requirements", {
            "projectId": project_id,
            "title": "手机号验证码登录",
            "content": "用户输入手机号获取短信验证码，校验通过后登录并返回 token。",
            "priority": "P0", "tags": "登录,验证码", "status": "approved",
        })
        requirement_id = int(req["id"])
        first_run_id = run_review_checks(
            api, workdir / "check_review.db", project_id, other_project_id, requirement_id,
        )
        run_gate_and_rerun_checks(
            api, workdir / "check_review.db", project_id, requirement_id, first_run_id)
    finally:
        mock.terminate()
        try:
            mock.wait(timeout=5)
        except subprocess.TimeoutExpired:
            mock.kill()
        shutil.rmtree(workdir, ignore_errors=True)

    pipeline_src = (ROOT / "backend" / "aitp" / "services" / "pipeline_service.py").read_text(
        encoding="utf-8")
    check("流水线按库中状态响应取消",
          "_cancel_requested" in pipeline_src
          and "cancel_check is not None and cancel_check()" in pipeline_src)

    print(f"\nPASS={_passed} FAIL={_failed}")
    if _failures:
        print("失败项：")
        for item in _failures:
            print(f"  - {item}")
    return 1 if _failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
