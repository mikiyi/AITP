"""需求测试流水线验收门禁（V2.9.0 主线 2）。

两条链路，全程临时库 + 本地 mock 模型，不碰正式服务、不烧云端额度：

  A. 纯领域层（不起服务、不打模型）：覆盖门禁指标、占位解析、步骤产物钩子、
     模块物化的层级收敛与同名复用、阻断模式判定；
  B. 全链路（真起 mock 模型子进程 + Flask 测试客户端）：
     需求 → 评审/测试点/用例 → 覆盖门禁 → 人工评审 → 采纳物化，
     以及未评审/驳回不得采纳、采纳幂等、跨项目隔离。

    python backend/scripts/check_pipeline_artifacts.py

输出逐条 [PASS]/[FAIL]，FAIL>0 时退出码 1。
"""

from __future__ import annotations

import os
import pathlib
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import socket
from types import SimpleNamespace
from typing import Any, cast

cast(Any, sys.stdout).reconfigure(encoding="utf-8", errors="replace")

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from aitp.app import create_app  # noqa: E402
from aitp.config import AppConfig  # noqa: E402
from aitp.db.migrator import init_db  # noqa: E402
from aitp.errors import ErrorCode  # noqa: E402
from aitp.repositories.module_repo import ModuleRepository, module_role_names  # noqa: E402
from aitp.repositories.pipeline_repo import (  # noqa: E402
    ARTIFACT_CASE_DRAFTS,
    ARTIFACT_REQUIREMENT_REVIEW,
    ARTIFACT_TESTPOINTS,
    PipelineArtifactRepository,
    PipelineRunRepository,
)
from aitp.repositories.sys_config_repo import SysConfigRepository  # noqa: E402
from aitp.services import pipeline_coverage, pipeline_service  # noqa: E402
from flask import Flask  # noqa: E402
from werkzeug.test import TestResponse  # noqa: E402

JsonDict = dict[str, Any]
#: mock_openai_server.MOCK_CASES 的实际条数（全链路打的是真实 mock 子进程）
MOCK_SERVER_CASE_COUNT = 8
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


def new_conn(path: pathlib.Path) -> sqlite3.Connection:
    init_db(path)
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=OFF")
    now = "2026-12-01T00:00:00Z"
    conn.execute(
        "INSERT INTO biz_project (id, code, name, status, created_at, updated_at, is_deleted)"
        " VALUES (1, 'GATE-PIPE', '流水线门禁', 'active', ?, ?, 0)", (now, now))
    conn.commit()
    return conn


# 与 mock_openai_server 的 MOCK_TESTPOINTS / MOCK_CASES 同形
MOCK_TREE: JsonDict = {
    "name": "登录测试点",
    "children": [
        {"name": "正常流程", "children": [
            {"name": "有效验证码登录成功", "priority": "P0", "desc": "", "children": []}]},
        {"name": "异常分支", "children": [
            {"name": "验证码超时", "priority": "P1", "desc": "", "children": []},
            {"name": "验证码错误", "priority": "P1", "desc": "", "children": []}]},
    ],
}
MOCK_CASES: list[JsonDict] = [
    {"title": "验证码登录-正常场景-输入有效验证码", "caseType": "functional", "priority": "P0",
     "preconditions": "手机号已注册",
     "steps": [{"action": "输入手机号与有效验证码", "expected": "登录成功并跳转首页"}],
     "expectedResult": "登录成功并跳转首页", "tags": "登录,验证码"},
    {"title": "验证码登录-异常场景-验证码已过期", "caseType": "exception", "priority": "P1",
     "preconditions": "无",
     "steps": [{"action": "输入手机号与过期验证码", "expected": "提示验证码已过期"}],
     "expectedResult": "提示验证码已过期", "tags": "登录,验证码,异常"},
    {"title": "验证码登录-边界-验证码 60 秒临界", "caseType": "boundary", "priority": "P1",
     "preconditions": "无",
     "steps": [{"action": "第 59 秒提交验证码", "expected": "校验通过"}],
     "expectedResult": "59 秒可通过，61 秒被拒", "tags": "登录,验证码,边界"},
    {"title": "验证码登录-安全-连续错误锁定", "caseType": "security", "priority": "P0",
     "preconditions": "账号未锁定",
     "steps": [{"action": "连续 5 次输入错误验证码", "expected": "账号锁定"}],
     "expectedResult": "第 5 次失败后账号被锁定", "tags": "登录,安全,锁定"},
]


# ---------------- A. 纯领域层 ----------------

def check_coverage_happy_path() -> None:
    audit = pipeline_coverage.audit_coverage(MOCK_TREE, MOCK_CASES)
    metrics = audit["metrics"]
    check("覆盖门禁-健康产出判定通过", audit["passed"], str(audit["critical"]))
    check("覆盖门禁-三个叶子全覆盖", metrics["coveredLeaves"] == 3 and metrics["totalLeaves"] == 3,
          str(metrics))
    check("覆盖门禁-叶子覆盖率 100%", metrics["leafCoverage"] == 1.0, str(metrics))
    check("覆盖门禁-用例完整度 100%", metrics["caseCompleteness"] == 1.0, str(metrics))
    check("覆盖门禁-异常/边界已覆盖", metrics["exceptionBoundaryCovered"] is True, str(metrics))
    check("覆盖门禁-无重复用例", metrics["duplicateRate"] == 0.0, str(metrics))
    check("覆盖门禁-P0 需求覆盖 100%", metrics["requirementCoverage"] == 1.0, str(metrics))


def check_coverage_negative_controls() -> None:
    empty = pipeline_coverage.audit_coverage({}, [])
    check("空树空用例-判阻断且给关键结论", (not empty["passed"]) and len(empty["critical"]) >= 2,
          str(empty["critical"]))

    unrelated = [{"title": "购物车加减商品", "caseType": "functional", "priority": "P2",
                  "steps": [{"action": "修改数量", "expected": "金额刷新"}],
                  "expectedResult": "金额正确", "tags": "购物车"}]
    weak = pipeline_coverage.audit_coverage(MOCK_TREE, unrelated)
    check("无关用例-叶子覆盖率低于门槛",
          weak["metrics"]["leafCoverage"] < pipeline_coverage.MIN_LEAF_COVERAGE,
          str(weak["metrics"]))
    check("无关用例-产生阻断结论", not weak["passed"], str(weak["critical"]))

    dup_cases = [dict(MOCK_CASES[0]), dict(MOCK_CASES[0])]
    dup = pipeline_coverage.audit_coverage(MOCK_TREE, dup_cases)
    check("重复标题-重复率超门槛判阻断",
          dup["metrics"]["duplicateRate"] > pipeline_coverage.MAX_DUPLICATE_RATE
          and not dup["passed"], str(dup["metrics"]))

    incomplete = [{"title": "验证码登录-缺步骤与预期", "caseType": "functional",
                   "steps": [], "expectedResult": "", "tags": "登录"}]
    inc = pipeline_coverage.audit_coverage(MOCK_TREE, incomplete)
    check("缺步骤/预期-完整度为 0 判阻断",
          inc["metrics"]["caseCompleteness"] == 0.0 and not inc["passed"], str(inc["critical"]))

    no_exception = [{"title": "有效验证码登录成功", "caseType": "functional",
                     "steps": [{"action": "输入有效验证码", "expected": "登录成功"}],
                     "expectedResult": "登录成功", "tags": "登录,验证码"}]
    warn_audit = pipeline_coverage.audit_coverage(MOCK_TREE, no_exception)
    check("缺异常/边界-给警告但不阻断",
          warn_audit["passed"] and any("异常" in w for w in warn_audit["warnings"]),
          str(warn_audit["warnings"]))


def check_tokenizer() -> None:
    tokens = pipeline_coverage.tokenize("验证码 Login 超时")
    check("分词-含中文 bigram 与 ASCII 词",
          "验证" in tokens and "证码" in tokens and "login" in tokens, str(sorted(tokens)))
    check("归一化-去标点并小写",
          pipeline_coverage.normalize_text(" 验证码-Login！") == "验证码 login",
          pipeline_coverage.normalize_text(" 验证码-Login！"))
    leaves = pipeline_coverage.collect_leaves(MOCK_TREE)
    check("叶子采集-识别 3 个叶子", len(leaves) == 3
          and {leaf["name"] for leaf in leaves} == {"有效验证码登录成功", "验证码超时", "验证码错误"},
          str(leaves))


def check_resolver_and_hook(conn: sqlite3.Connection) -> None:
    artifacts = {
        ARTIFACT_TESTPOINTS: MOCK_TREE,
        ARTIFACT_REQUIREMENT_REVIEW: {"markdown": "评审意见正文"},
    }
    resolver = pipeline_service._make_variable_resolver(artifacts)
    step = {"variables": {
        "requirement": "原文\nartifact:testpoints",
        "review": "{{steps.1.output}}",
    }}
    resolved = resolver(step, {1: "第一步原始输出"})
    check("解析器-artifact:testpoints 展开为大纲",
          "有效验证码登录成功" in resolved["requirement"] and "artifact:testpoints" not in resolved["requirement"],
          resolved["requirement"])
    check("解析器-{{steps.1.output}} 替换为真实输出",
          resolved["review"] == "第一步原始输出", resolved["review"])

    run_id = PipelineRunRepository(conn).create_run(
        project_id=1, title="钩子测试", requirement_title="需求",
        input_payload={}, steps=[])
    conn.commit()
    artifact_repo = PipelineArtifactRepository(conn)
    bucket: dict[str, Any] = {}
    hook = pipeline_service._make_step_hook(run_id, artifact_repo, bucket)
    hook({"capability": "testpoint_generation", "order": 2, "name": "测试点拆解"},
         SimpleNamespace(output="raw", model="mock-model", parsed=MOCK_TREE))
    hook({"capability": "case_generation", "order": 3, "name": "用例生成"},
         SimpleNamespace(output="raw", model="mock-model", parsed=MOCK_CASES))
    hook({"capability": "requirement_confirm", "order": 1, "name": "需求评审"},
         SimpleNamespace(output="评审正文", model="mock-model", parsed=None))
    conn.commit()
    check("钩子-三类产物写入闭包",
          ARTIFACT_TESTPOINTS in bucket and ARTIFACT_CASE_DRAFTS in bucket
          and ARTIFACT_REQUIREMENT_REVIEW in bucket, str(sorted(bucket)))
    persisted = {row["artifact_type"]: row for row in artifact_repo.list_by_run(run_id)}
    check("钩子-产物落库且用例草稿为 4 条",
          set(persisted) == {ARTIFACT_TESTPOINTS, ARTIFACT_CASE_DRAFTS, ARTIFACT_REQUIREMENT_REVIEW}
          and len(persisted[ARTIFACT_CASE_DRAFTS]["payload"]) == 4,
          str(sorted(persisted)))

    # 模型没吐出可解析 JSON 时回落 extract_json，仍坏则给空产物，不抛异常
    hook({"capability": "case_generation", "order": 3, "name": "用例生成"},
         SimpleNamespace(output="不是 JSON", model="mock-model", parsed=None))
    check("钩子-坏 JSON 安全回落空草稿", bucket[ARTIFACT_CASE_DRAFTS] == [], str(bucket[ARTIFACT_CASE_DRAFTS]))


def check_materialization(conn: sqlite3.Connection) -> None:
    repo = ModuleRepository(conn)
    roles = module_role_names(conn)
    deep_tree = {"name": "根模块", "children": [
        {"name": "二级", "children": [
            {"name": "三级", "children": [
                {"name": "四级超深", "children": [
                    {"name": "五级超深", "children": []}]}]}]}]}
    root_id, leaf_map, created = pipeline_service._materialize_modules(conn, 1, deep_tree, None)
    check("物化-超深树不报错并向最近层级收敛", root_id is not None and len(leaf_map) >= 1,
          f"roles={roles} leaves={leaf_map}")
    max_depth = max(repo.depth_of(mid) for mid in leaf_map.values())
    check("物化-不突破层级上限", max_depth <= len(roles) - 1, f"maxDepth={max_depth} roles={len(roles)}")
    check("物化-首跑新建节点数>0", created > 0, f"created={created}")

    # 同名复用：再跑一次不应新建
    _, leaf_map_2, created_2 = pipeline_service._materialize_modules(conn, 1, deep_tree, None)
    check("物化-同名节点复用不重复建", created_2 == 0 and leaf_map == leaf_map_2,
          f"created2={created_2}")

    target = pipeline_service._target_module(MOCK_CASES[0], leaf_map, root_id)
    check("物化-用例可映射到具体模块或回退根节点", target is not None, str(target))


def check_gate_mode_config(conn: sqlite3.Connection) -> None:
    cfg = SysConfigRepository(conn)
    cfg.set_value(pipeline_service.CONFIG_GATE_MODE_KEY, "block", "string", "门禁")
    conn.commit()
    check("门禁模式-读取 block 配置", pipeline_service._gate_mode(conn, "") == "block")
    check("门禁模式-单次 warn 覆盖优先于 block 配置",
          pipeline_service._gate_mode(conn, "warn") == "warn")
    cfg.set_value(pipeline_service.CONFIG_GATE_MODE_KEY, "warn", "string", "门禁")
    conn.commit()
    check("门禁模式-非法值回落 warn", pipeline_service._gate_mode(conn, "weird") == "warn")
    # 阻断判定谓词与服务收尾条件一致：block 且审计不通过才阻断
    failing = pipeline_coverage.audit_coverage({}, [])
    check("阻断谓词-空产出审计不通过", not failing["passed"])


# ---------------- B. 全链路（mock 模型 + Flask 客户端） ----------------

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


def build_app(workdir: pathlib.Path) -> Flask:
    db_path = workdir / "check_pipeline.db"
    init_db(db_path)
    cfg = AppConfig(
        host="127.0.0.1", port=8760, debug=False,
        db_path=db_path, log_path=workdir / "pipeline.log",
        deploy_log_path=workdir / "deploy.log",
        secret_key_path=workdir / ".secret_key",
        prompts_dir=ROOT / "backend" / "prompts",
        static_dir=ROOT / "backend" / "aitp" / "static",
    )
    return create_app(cfg)


def check_full_flow(api: Api, db_path: pathlib.Path) -> None:
    # 项目与需求（mock 模型档案已在 main 中按动态端口建好）
    project = api.data("POST", "/api/v1/projects", {"code": "PIPE-EC", "name": "流水线电商"})
    project_id = int(project["id"])
    other = api.data("POST", "/api/v1/projects", {"code": "PIPE-OTHER", "name": "别的项目"})
    other_id = int(other["id"])
    req = api.data("POST", "/api/v1/requirements", {
        "projectId": project_id,
        "title": "手机号验证码登录",
        "content": "用户输入手机号获取短信验证码，校验通过后登录并返回 token。",
        "priority": "P0", "tags": "登录,验证码", "status": "approved",
    })
    requirement_id = int(req["id"])

    run = api.data("POST", "/api/v1/lab/pipeline/runs", {
        "projectId": project_id, "requirementId": requirement_id, "gateMode": "warn",
    })
    run_id = int(run["id"])
    check("全链路-跑完进入待审核", run["status"] == "awaiting_review", str(run.get("status")))
    check("全链路-评审初始为待处理", run["reviewStatus"] == "pending", str(run.get("reviewStatus")))
    artifact_types = {a["artifactType"] for a in run["artifacts"]}
    check("全链路-四类产物齐全",
          {"requirement_review", "testpoints", "case_drafts", "coverage_audit"} <= artifact_types,
          str(artifact_types))
    gate = next(a["payload"] for a in run["artifacts"] if a["artifactType"] == "coverage_audit")
    check("全链路-覆盖门禁通过且用例数与 mock 一致",
          gate["passed"] and gate["metrics"]["totalCases"] == MOCK_SERVER_CASE_COUNT,
          str(gate.get("metrics")))
    check("全链路-关联了父 AI 任务", bool(run.get("parentTaskId")), str(run.get("parentTaskId")))

    # 列表与详情、跨项目隔离
    listing = api.data("GET", f"/api/v1/lab/pipeline/runs?projectId={project_id}")
    check("全链路-列表能查到该运行",
          listing["total"] >= 1 and any(int(item["id"]) == run_id for item in listing["list"]),
          str(listing.get("total")))
    detail = api.data("GET", f"/api/v1/lab/pipeline/runs/{run_id}?projectId={project_id}")
    check("全链路-详情回读产物", len(detail["artifacts"]) == 4, str(len(detail["artifacts"])))
    _, blocked = api.call("GET", f"/api/v1/lab/pipeline/runs/{run_id}?projectId={other_id}")
    check("全链路-跨项目详情按不存在处理", blocked.get("code") == ErrorCode.RESOURCE_NOT_FOUND,
          str(blocked.get("code")))

    # 未评审 / 驳回不得采纳
    _, err_pending = api.call("POST", f"/api/v1/lab/pipeline/runs/{run_id}/adopt", {})
    check("全链路-未评审采纳被拒", err_pending.get("code") == ErrorCode.ILLEGAL_OPERATION,
          str(err_pending.get("code")))
    rejected = api.data("POST", f"/api/v1/lab/pipeline/runs/{run_id}/review",
                        {"decision": "rejected", "comment": "用例不够"})
    check("全链路-驳回落库", rejected["reviewStatus"] == "rejected", str(rejected.get("reviewStatus")))
    _, err_reject = api.call("POST", f"/api/v1/lab/pipeline/runs/{run_id}/adopt", {})
    check("全链路-驳回后采纳被拒", err_reject.get("code") == ErrorCode.ILLEGAL_OPERATION,
          str(err_reject.get("code")))
    approved = api.data("POST", f"/api/v1/lab/pipeline/runs/{run_id}/review",
                        {"decision": "approved", "comment": "通过"})
    check("全链路-通过评审", approved["reviewStatus"] == "approved", str(approved.get("reviewStatus")))

    # 采纳物化
    adopted = api.data("POST", f"/api/v1/lab/pipeline/runs/{run_id}/adopt", {})
    adopted_payload = adopted["adopted"]
    check("全链路-采纳后状态 adopted", adopted["status"] == "adopted", str(adopted.get("status")))
    check("全链路-物化 mock 全部用例为正式用例",
          adopted_payload["casesCreated"] == MOCK_SERVER_CASE_COUNT,
          str(adopted_payload))
    check("全链路-物化测试点模块", adopted_payload["modulesCreated"] >= 1,
          str(adopted_payload.get("modulesCreated")))

    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    case_rows = conn.execute(
        "SELECT * FROM biz_test_case WHERE project_id=? AND is_deleted=0", (project_id,)
    ).fetchall()
    check("采纳-正式用例状态/来源口径正确",
          len(case_rows) == MOCK_SERVER_CASE_COUNT
          and all(r["status"] == "not_executed" for r in case_rows)
          and all(r["source"] == "ai_generated" and r["creator"] == "ai_pipeline" for r in case_rows),
          f"count={len(case_rows)}")
    check("采纳-用例都挂到了模块或根节点",
          all(r["module_id"] is not None for r in case_rows),
          str([r["module_id"] for r in case_rows]))
    module_count = conn.execute(
        "SELECT COUNT(*) AS c FROM biz_module WHERE project_id=? AND is_deleted=0", (project_id,)
    ).fetchone()["c"]
    check("采纳-模块树写入测试点", module_count >= 1, f"modules={module_count}")
    req_row = conn.execute(
        "SELECT module_id FROM biz_requirement WHERE id=?", (requirement_id,)
    ).fetchone()
    check("采纳-需求回链根模块", req_row["module_id"] is not None, str(req_row["module_id"]))
    nav = conn.execute(
        "SELECT unread FROM sys_nav_badge WHERE section='cases'"
    ).fetchone()
    check("采纳-用例角标累加", nav is not None and int(nav["unread"]) == MOCK_SERVER_CASE_COUNT,
          str(dict(nav) if nav else None))
    conn.close()

    # 幂等：再次采纳不新增
    again = api.data("POST", f"/api/v1/lab/pipeline/runs/{run_id}/adopt", {})
    check("全链路-重复采纳幂等不新增", again["adopted"]["casesCreated"] == MOCK_SERVER_CASE_COUNT,
          str(again["adopted"]))
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    second_count = conn.execute(
        "SELECT COUNT(*) AS c FROM biz_test_case WHERE project_id=? AND is_deleted=0", (project_id,)
    ).fetchone()["c"]
    conn.close()
    check("全链路-幂等后用例总数不变", second_count == MOCK_SERVER_CASE_COUNT, f"count={second_count}")

    # 已结束运行取消为安全 no-op
    cancelled = api.data("POST", f"/api/v1/lab/pipeline/runs/{run_id}/cancel", {})
    check("全链路-终态运行取消不改状态", cancelled["status"] == "adopted",
          str(cancelled.get("status")))


def main() -> int:
    # A. 纯领域层（独立临时库）
    pure_dir = pathlib.Path(tempfile.mkdtemp(prefix="aitp_pipe_pure_"))
    pure_conn = new_conn(pure_dir / "pure.db")
    try:
        check_tokenizer()
        check_coverage_happy_path()
        check_coverage_negative_controls()
        check_resolver_and_hook(pure_conn)
        check_materialization(pure_conn)
        check_gate_mode_config(pure_conn)
    finally:
        pure_conn.close()
        shutil.rmtree(pure_dir, ignore_errors=True)

    # B. 全链路（mock 模型）
    workdir = pathlib.Path(tempfile.mkdtemp(prefix="aitp_pipe_e2e_"))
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
        check_full_flow(api, workdir / "check_pipeline.db")
    finally:
        mock.terminate()
        try:
            mock.wait(timeout=5)
        except subprocess.TimeoutExpired:
            mock.kill()
        shutil.rmtree(workdir, ignore_errors=True)

    print(f"\nPASS={_passed} FAIL={_failed}")
    if _failures:
        print("失败项：")
        for item in _failures:
            print(f"  - {item}")
    return 1 if _failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
