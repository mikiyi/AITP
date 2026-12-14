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

import base64
import io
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
from aitp.repositories.module_repo import (  # noqa: E402
    ModuleCapabilityRepository,
    ModuleRepository,
    module_role_names,
)
from aitp.repositories.pipeline_repo import (  # noqa: E402
    ARTIFACT_CASE_DRAFTS,
    ARTIFACT_DEDUP_REPORT,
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
#: 1x1 PNG，与 E2E 业务附件用例同源
PNG_BYTES = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)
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


def check_session_module_label() -> None:
    """需求流水线会话的中文标签：后端伪能力表 + 三处前端展示映射都不能缺。

    GAP-37：会话/记录页不得直接露出 ``requirement_pipeline`` 这类英文编号。
    """
    from aitp.ai import capability_codes

    label = capability_codes.label_of(pipeline_service.PIPELINE_SESSION_MODULE)
    check("流水线会话 module 有中文标签", label == "需求流水线", label)
    targets = {
        "会话列表": ROOT / "frontend" / "src" / "views" / "lab" / "SessionListView.vue",
        "执行记录列表": ROOT / "frontend" / "src" / "views" / "lab" / "RecordListView.vue",
        "AI 记录 store": ROOT / "frontend" / "src" / "stores" / "lab.ts",
    }
    for name, path in targets.items():
        text = path.read_text(encoding="utf-8")
        check(f"{name}把 requirement_pipeline 映射成中文",
              "requirement_pipeline" in text and "需求流水线" in text, str(path))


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


def check_module_binding(conn: sqlite3.Connection) -> None:
    """需求/流水线拿悬挂节点当绑定时应收敛为「无绑定」。"""
    repo = ModuleRepository(conn)
    node_id = repo.create_node(1, "存活测试节点", node_type=module_role_names(conn)[0])
    conn.commit()
    check("绑定-存活节点可解析", repo.active_id(node_id, 1) == node_id, str(node_id))
    check("绑定-跨项目节点视为无绑定", repo.active_id(node_id, 2) is None, str(node_id))
    check("绑定-空值与非法值视为无绑定",
          repo.active_id(None, 1) is None and repo.active_id("x", 1) is None)
    conn.execute("UPDATE biz_module SET is_deleted = 1 WHERE id = ?", (node_id,))
    conn.commit()
    check("绑定-已删节点视为无绑定", repo.active_id(node_id, 1) is None, str(node_id))


def check_purge_module_refs(conn: sqlite3.Connection) -> None:
    """删节点时所有 module_id 引用都要解绑，执行快照保留冻结的模块名文本。"""
    repo = ModuleRepository(conn)
    node_id = repo.create_node(1, "待清理节点", node_type=module_role_names(conn)[0])
    conn.commit()
    now = "2026-12-01T00:00:00Z"
    inserts: dict[str, tuple[str, tuple[Any, ...]]] = {
        "biz_requirement": (
            "INSERT INTO biz_requirement (project_id, req_no, title, module_id, status, priority,"
            " created_at, updated_at) VALUES (1, 'REQ-CLEAN', '清理需求', ?, 'draft', 'P2', ?, ?)",
            (node_id, now, now),
        ),
        "biz_ai_task": (
            "INSERT INTO biz_ai_task (task_type, module_id, created_at, updated_at)"
            " VALUES ('single', ?, ?, ?)",
            (node_id, now, now),
        ),
        "biz_automation_script": (
            "INSERT INTO biz_automation_script (script_no, name, file_name, module_id,"
            " created_at, updated_at) VALUES ('AUTO-CLEAN', '清理脚本', 'clean.py', ?, ?, ?)",
            (node_id, now, now),
        ),
        "biz_test_data_batch": (
            "INSERT INTO biz_test_data_batch (project_id, batch_no, ext, module_id,"
            " created_at, updated_at) VALUES (1, 'BATCH-CLEAN', 'json', ?, ?, ?)",
            (node_id, now, now),
        ),
        "biz_todo": (
            "INSERT INTO biz_todo (todo_no, title, module_id, created_at, updated_at)"
            " VALUES ('TODO-CLEAN', '清理待办', ?, ?, ?)",
            (node_id, now, now),
        ),
        "biz_sql_analysis": (
            "INSERT INTO biz_sql_analysis (project_id, sql_no, title, module_id,"
            " created_at, updated_at) VALUES (1, 'SQL-CLEAN', '清理分析', ?, ?, ?)",
            (node_id, now, now),
        ),
        "biz_knowledge_article": (
            "INSERT INTO biz_knowledge_article (title, content, module_id, created_at, updated_at)"
            " VALUES ('清理知识', '正文', ?, ?, ?)",
            (node_id, now, now),
        ),
        "biz_knowledge_draft": (
            "INSERT INTO biz_knowledge_draft (title, content, module_id, created_at, updated_at)"
            " VALUES ('清理草稿', '正文', ?, ?, ?)",
            (node_id, now, now),
        ),
        "biz_test_run_case": (
            "INSERT INTO biz_test_run_case (run_id, case_id, module_id, module,"
            " created_at, updated_at) VALUES (1, 1, ?, '冻结模块名', ?, ?)",
            (node_id, now, now),
        ),
    }
    row_ids: dict[str, int] = {}
    for table, (sql, params) in inserts.items():
        row_ids[table] = int(conn.execute(sql, params).lastrowid or 0)
    conn.execute(
        "INSERT INTO biz_assertion_rule (project_id, rule_no, name, rule, module_id,"
        " created_at, updated_at) VALUES (1, 'AR-CLEAN', '清理规则', 'true', ?, ?, ?)",
        (node_id, now, now),
    )
    rule_id = int(conn.execute("SELECT MAX(id) FROM biz_assertion_rule").fetchone()[0])
    ModuleCapabilityRepository(conn).set_binding(node_id, "log_analysis", enabled=True)
    conn.commit()

    repo.purge_subtrees([node_id])
    conn.commit()

    check("删节点-节点本身已软删", repo.get_node(node_id) is None, str(node_id))
    for table, row_id in row_ids.items():
        row = conn.execute(
            f"SELECT module_id FROM {table} WHERE id = ?", (row_id,)  # noqa: S608
        ).fetchone()
        check(f"删节点-{table} 已解绑", row is not None and row["module_id"] is None,
              str(row["module_id"] if row else None))
    rule = conn.execute(
        "SELECT is_deleted, module_id FROM biz_assertion_rule WHERE id = ?", (rule_id,)
    ).fetchone()
    check("删节点-节点级断言规则随节点软删",
          rule is not None and int(rule["is_deleted"]) == 1, str(dict(rule) if rule else None))
    binding = ModuleCapabilityRepository(conn).get_binding(node_id, "log_analysis")
    check("删节点-能力绑定一并删除", binding is None, str(binding))
    frozen = conn.execute(
        "SELECT module FROM biz_test_run_case WHERE id = ?", (row_ids["biz_test_run_case"],)
    ).fetchone()
    check("删节点-执行快照保留冻结模块名文本",
          frozen is not None and frozen["module"] == "冻结模块名", str(dict(frozen) if frozen else None))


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


def check_cancel_channel(conn: sqlite3.Connection, db_path: pathlib.Path) -> None:
    """取消信号必须进到流水线内部：首步之前生效，并能从任务队列取消透传。"""
    from aitp.services import pipeline_jobs, task_control

    now = "2026-12-01T00:00:00Z"
    cur = conn.execute(
        "INSERT INTO biz_requirement (project_id, req_no, title, status, priority,"
        " content, created_at, updated_at, is_deleted)"
        " VALUES (1, 'REQ-CANCEL', '取消门禁需求', 'approved', 'P0', '登录后可退出', ?, ?, 0)",
        (now, now),
    )
    requirement_id = int(cur.lastrowid or 0)
    conn.commit()

    # 步骤模板校验要读提示词目录；纯领域段没有服务，给一个最小应用上下文
    prompt_app = Flask("cancel-gate")
    prompt_app.config["AITP_PROMPTS_DIR"] = str(ROOT / "backend" / "prompts")
    with prompt_app.app_context():
        run = pipeline_service.start_requirement_pipeline(
            conn, project_id=1, requirement_id=requirement_id, cancel_check=lambda: True,
        )
    check("取消-check 在首步模型调用前生效",
          run.get("status") == "cancelled", str(run.get("status")))
    children = conn.execute(
        "SELECT COUNT(*) FROM biz_ai_task WHERE parent_id = ?", (run.get("parentTaskId"),)
    ).fetchone()[0]
    check("取消-未创建任何步骤子任务", int(children) == 0, f"children={children}")

    task_id = 900001
    key = f"task:{task_id}"
    task_control.register(key)
    task_control.cancel(key)
    try:
        with prompt_app.app_context():
            result = pipeline_jobs.run_pipeline_job(
                conn, {"id": task_id}, {"projectId": 1, "requirementId": requirement_id},
                db_path,
            )
    finally:
        task_control.release(key)
    check("取消-任务队列取消透传到流水线",
          result.get("status") == "cancelled", str(result))

    # 顺序执行同样按任务号取消：队列信号在第一/每步边界生效，不再走全局取消
    from aitp.services import composite_jobs

    task_control.register(key)
    task_control.cancel(key)
    try:
        with prompt_app.app_context():
            composite_result = composite_jobs.run_composite_job(
                conn, {"id": task_id},
                {"steps": [{
                    "order": 1,
                    "capability": "requirement_confirm",
                    "name": "需求评审",
                    "variables": {"requirement": "取消门禁需求", "projectName": "门禁项目"},
                }]},
                db_path,
            )
    finally:
        task_control.release(key)
    check("取消-任务队列取消透传到顺序执行",
          composite_result.get("status") == "cancelled", str(composite_result))
    check("取消-顺序执行未跑步骤标为跳过",
          bool(composite_result.get("steps"))
          and composite_result["steps"][0].get("status") == "skipped",
          str(composite_result.get("steps"))[:200])


def check_attachment_builder(conn: sqlite3.Connection) -> None:
    """需求附件 → 提示词文本：文档抽文本、图片降级留痕、不支持格式跳过。"""
    from aitp.services import business_attachment_service

    now = "2026-12-01T00:00:00Z"
    cur = conn.execute(
        "INSERT INTO biz_requirement (project_id, req_no, title, status, priority,"
        " created_at, updated_at) VALUES (1, 'REQ-GATE-ATT', '附件门禁需求', 'approved', 'P0', ?, ?)",
        (now, now),
    )
    req_id = int(cur.lastrowid or 0)
    folder = business_attachment_service.owner_dir(conn, "requirement", req_id)
    doc_name, img_name, zip_name = "门禁需求规格.txt", "界面截图.png", "资料包.zip"
    (folder / "doc.txt").write_text("附件专属标记-门禁核验：支付回调必须幂等", encoding="utf-8")
    (folder / "img.png").write_bytes(PNG_BYTES)
    (folder / "pack.zip").write_bytes(b"PK\x03\x04 binary")
    for stored, original, mime, kind in (
        ("doc.txt", doc_name, "text/plain", "file"),
        ("img.png", img_name, "image/png", "image"),
        ("pack.zip", zip_name, "application/zip", "file"),
    ):
        conn.execute(
            "INSERT INTO biz_attachment (project_id, owner_type, owner_id, file_name, original_name,"
            " mime, size_bytes, sha256, kind, stored_name, created_at, is_deleted)"
            " VALUES (1, 'requirement', ?, ?, ?, ?, 0, '', ?, ?, ?, 0)",
            (req_id, original, original, mime, kind, stored, now),
        )
    conn.commit()

    text, summary = pipeline_service._requirement_attachment_input(conn, req_id, profile_id=None)
    check("附件-文档文本与文件名拼入提示词",
          "附件专属标记-门禁核验" in text and doc_name in text, text[:200])
    check("附件-摘要分别登记文件与图片",
          len(summary["files"]) == 1 and len(summary["images"]) == 1
          and summary["images"][0]["fileName"] == img_name, str(summary))
    check("附件-无模型上下文图片转写降级不抛异常且留痕",
          any("跳过" in note for note in summary["notes"]), str(summary["notes"]))
    check("附件-不支持解析的格式跳过留痕",
          any(zip_name in note for note in summary["notes"]), str(summary["notes"]))

    cur2 = conn.execute(
        "INSERT INTO biz_requirement (project_id, req_no, title, status, priority,"
        " created_at, updated_at) VALUES (1, 'REQ-GATE-NOATT', '无附件需求', 'draft', 'P2', ?, ?)",
        (now, now),
    )
    empty_text, empty_summary = pipeline_service._requirement_attachment_input(
        conn, int(cur2.lastrowid or 0), profile_id=None
    )
    check("附件-无附件时返回空文本与空摘要",
          empty_text == "" and empty_summary == {"files": [], "images": [], "notes": []},
          str(empty_summary))


# ---------------- B. 全链路（mock 模型 + Flask 客户端） ----------------

class Api:
    def __init__(self, app: Flask, default_project_id: int | None = None) -> None:
        self.client = app.test_client()
        self.default_project_id = default_project_id

    def call(self, method: str, path: str, payload: JsonDict | None = None,
             **kwargs: Any) -> tuple[TestResponse, JsonDict]:
        json_body = dict(payload) if payload is not None else None
        if (self.default_project_id and "/lab/pipeline/runs/" in path
                and "projectId=" not in path):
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


def check_full_flow(api: Api, db_path: pathlib.Path) -> int:
    # 项目与需求（mock 模型档案已在 main 中按动态端口建好）
    project = api.data("POST", "/api/v1/projects", {"code": "PIPE-EC", "name": "流水线电商"})
    project_id = int(project["id"])
    other = api.data("POST", "/api/v1/projects", {"code": "PIPE-OTHER", "name": "别的项目"})
    other_id = int(other["id"])
    api.default_project_id = project_id
    req = api.data("POST", "/api/v1/requirements", {
        "projectId": project_id,
        "title": "手机号验证码登录",
        "content": "用户输入手机号获取短信验证码，校验通过后登录并返回 token。",
        "priority": "P0", "tags": "登录,验证码", "status": "approved",
    })
    requirement_id = int(req["id"])

    # 目标版本：本项目一个、别的项目一个（用于跨项目守门负控）
    version = api.data("POST", "/api/v1/project-versions",
                       {"projectId": project_id, "versionCode": "v2.9-gate", "name": "门禁版本"})
    version_id = int(version["id"])
    other_version = api.data("POST", "/api/v1/project-versions",
                             {"projectId": other_id, "versionCode": "v-other", "name": "别的项目版本"})
    _, bad_version = api.call("POST", "/api/v1/lab/pipeline/runs", {
        "projectId": project_id, "requirementId": requirement_id,
        "versionId": int(other_version["id"]),
    })
    check("全链路-跨项目版本被拒", bad_version.get("code") == ErrorCode.ILLEGAL_OPERATION,
          str(bad_version.get("code")))
    _, missing_version = api.call("POST", "/api/v1/lab/pipeline/runs", {
        "projectId": project_id, "requirementId": requirement_id, "versionId": 999999,
    })
    check("全链路-不存在版本按未找到处理",
          missing_version.get("code") == ErrorCode.RESOURCE_NOT_FOUND,
          str(missing_version.get("code")))

    # 需求持久附件：一个文本文档 + 一张图片，走与业务界面同一个上传接口
    upload_resp = api.client.post(
        f"/api/v1/attachments?ownerType=requirement&ownerId={requirement_id}&projectId={project_id}",
        data={"files": [
            (io.BytesIO("附件专属标记-全链路核验：退款必须原路退回".encode("utf-8")), "全链路需求规格.txt"),
            (io.BytesIO(PNG_BYTES), "全链路界面.png"),
        ]},
        content_type="multipart/form-data",
    )
    upload_body = cast(JsonDict, upload_resp.get_json(silent=True) or {})
    check("全链路-需求附件上传成功",
          upload_body.get("code") == ErrorCode.SUCCESS
          and len((upload_body.get("data") or {}).get("list") or []) == 2,
          str(upload_body)[:200])

    run = api.data("POST", "/api/v1/lab/pipeline/runs", {
        "projectId": project_id, "requirementId": requirement_id, "gateMode": "warn",
        "versionId": version_id,
    })
    run_id = int(run["id"])
    check("全链路-跑完进入待审核", run["status"] == "awaiting_review", str(run.get("status")))
    check("全链路-评审初始为待处理", run["reviewStatus"] == "pending", str(run.get("reviewStatus")))
    artifact_types = {a["artifactType"] for a in run["artifacts"]}
    check("全链路-五类产物齐全（含生成去重报告）",
          {"requirement_review", "testpoints", "case_drafts", "coverage_audit",
           ARTIFACT_DEDUP_REPORT} <= artifact_types,
          str(artifact_types))
    gate = next(a["payload"] for a in run["artifacts"] if a["artifactType"] == "coverage_audit")
    check("全链路-覆盖门禁通过且用例数与 mock 一致",
          gate["passed"] and gate["metrics"]["totalCases"] == MOCK_SERVER_CASE_COUNT,
          str(gate.get("metrics")))
    check("全链路-关联了父 AI 任务", bool(run.get("parentTaskId")), str(run.get("parentTaskId")))

    # 版本：运行快照带 versionId，列表/详情补 versionCode
    check("全链路-运行快照目标版本", int(run.get("versionId") or 0) == version_id,
          str(run.get("versionId")))
    check("全链路-运行详情带出版本号", run.get("versionCode") == "v2.9-gate",
          str(run.get("versionCode")))
    attachment_summary = (run.get("input") or {}).get("attachments") or {}
    check("全链路-附件摘要随运行留档",
          len(attachment_summary.get("files") or []) == 1
          and len(attachment_summary.get("images") or []) == 1,
          str(attachment_summary))
    # 附件内容必须真的进了第一步模型输入，而不只是登记在摘要里
    task_rows = sqlite3.connect(str(db_path)).execute(
        "SELECT request_json FROM biz_ai_task WHERE parent_id = ? AND capability = 'requirement_confirm'",
        (run.get("parentTaskId"),),
    ).fetchall()
    first_request = str(task_rows[0][0] if task_rows else "")
    check("全链路-文档附件文本进入模型输入", "附件专属标记-全链路核验" in first_request,
          first_request[:200])
    check("全链路-图片附件转写块进入模型输入", "【图片附件：全链路界面.png】" in first_request,
          first_request[:200])
    log_text = (db_path.parent / "pipeline.log").read_text(encoding="utf-8")
    check("全链路-日志记录文件/图片附件一并处理",
          "pipeline_attachments_included" in log_text
          and "fileCount=1" in log_text and "imageCount=1" in log_text,
          "日志未找到附件处理事件")

    # 列表与详情、跨项目隔离
    listing = api.data("GET", f"/api/v1/lab/pipeline/runs?projectId={project_id}")
    check("全链路-列表能查到该运行",
          listing["total"] >= 1 and any(int(item["id"]) == run_id for item in listing["list"]),
          str(listing.get("total")))
    listed_run: JsonDict = next(
        (item for item in listing["list"] if int(item["id"]) == run_id), {}
    )
    check("全链路-列表带出版本号", listed_run.get("versionCode") == "v2.9-gate",
          str(listed_run.get("versionCode")))
    detail = api.data("GET", f"/api/v1/lab/pipeline/runs/{run_id}?projectId={project_id}")
    detail_types = [item["artifactType"] for item in detail["artifacts"]]
    check("全链路-详情回读产物",
          len(detail_types) >= 5 and len(detail_types) == len(set(detail_types)),
          str(detail_types))
    _, blocked = api.call("GET", f"/api/v1/lab/pipeline/runs/{run_id}?projectId={other_id}")
    check("全链路-跨项目详情按不存在处理", blocked.get("code") == ErrorCode.RESOURCE_NOT_FOUND,
          str(blocked.get("code")))

    # 未评审不得采纳；评审通过翻转主状态；结论为终态（驳回翻转语义由 check_pipeline_review 覆盖）
    _, err_pending = api.call("POST", f"/api/v1/lab/pipeline/runs/{run_id}/adopt", {})
    check("全链路-未评审采纳被拒", err_pending.get("code") == ErrorCode.ILLEGAL_OPERATION,
          str(err_pending.get("code")))
    approved = api.data("POST", f"/api/v1/lab/pipeline/runs/{run_id}/review",
                        {"decision": "approved", "comment": "通过"})
    check("全链路-通过评审", approved["reviewStatus"] == "approved", str(approved.get("reviewStatus")))
    check("全链路-通过后运行主状态翻转", approved["status"] == "approved",
          str(approved.get("status")))
    _, err_replay = api.call("POST", f"/api/v1/lab/pipeline/runs/{run_id}/review",
                             {"decision": "rejected", "comment": "想改写结论"})
    check("全链路-评审结论终态不可改写", err_replay.get("code") == ErrorCode.ILLEGAL_OPERATION,
          str(err_replay.get("code")))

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
    check("采纳-用例继承运行快照的目标版本",
          all(r["version_id"] == version_id for r in case_rows),
          str([r["version_id"] for r in case_rows]))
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

    # 终态保护：重复采纳与终态取消都必须被明确拒绝，且不新增资产
    _, again = api.call("POST", f"/api/v1/lab/pipeline/runs/{run_id}/adopt", {})
    check("全链路-重复采纳被拒", again.get("code") == ErrorCode.ILLEGAL_OPERATION,
          str(again.get("code")))
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    second_count = conn.execute(
        "SELECT COUNT(*) AS c FROM biz_test_case WHERE project_id=? AND is_deleted=0", (project_id,)
    ).fetchone()["c"]
    conn.close()
    check("全链路-重复采纳后用例总数不变", second_count == MOCK_SERVER_CASE_COUNT, f"count={second_count}")

    # 已结束运行取消同样拒绝，不再静默返回 200
    _, cancelled = api.call("POST", f"/api/v1/lab/pipeline/runs/{run_id}/cancel", {})
    check("全链路-终态运行取消被拒", cancelled.get("code") == ErrorCode.ILLEGAL_OPERATION,
          str(cancelled.get("code")))

    # 0 条可采纳草稿：禁止只物化测试点（门禁失败/模型没产出用例时的兜底）
    empty_req = api.data("POST", "/api/v1/requirements", {
        "projectId": project_id, "title": "零用例采纳守门", "status": "approved",
    })
    empty_run = api.data("POST", "/api/v1/lab/pipeline/runs", {
        "projectId": project_id, "requirementId": int(empty_req["id"]), "gateMode": "warn",
    })
    empty_rid = int(empty_run["id"])
    conn = sqlite3.connect(str(db_path))
    conn.execute(
        "UPDATE biz_ai_pipeline_artifact SET payload_json='[]'"
        " WHERE run_id=? AND artifact_type=?",
        (empty_rid, ARTIFACT_CASE_DRAFTS),
    )
    conn.commit()
    conn.close()
    api.data("POST", f"/api/v1/lab/pipeline/runs/{empty_rid}/review",
             {"decision": "approved", "comment": "无草稿也通过评审"})
    _, no_case = api.call("POST", f"/api/v1/lab/pipeline/runs/{empty_rid}/adopt", {})
    check("全链路-零用例采纳被拒", no_case.get("code") == ErrorCode.ILLEGAL_OPERATION,
          str(no_case.get("code")))
    conn = sqlite3.connect(str(db_path))
    empty_modules = conn.execute(
        "SELECT COUNT(*) FROM biz_module WHERE project_id=? AND is_deleted=0", (project_id,)
    ).fetchone()[0]
    conn.close()
    check("全链路-零用例采纳不新增模块", empty_modules == module_count,
          f"before={module_count} after={empty_modules}")

    def review_and_adopt(target_run: JsonDict) -> JsonDict:
        rid = int(target_run["id"])
        api.data("POST", f"/api/v1/lab/pipeline/runs/{rid}/review",
                 {"decision": "approved", "comment": "门禁自动通过"})
        return cast(JsonDict, api.data("POST", f"/api/v1/lab/pipeline/runs/{rid}/adopt", {}))

    # 版本语义：不传 versionId 时跟随需求自身版本
    follow_req = api.data("POST", "/api/v1/requirements", {
        "projectId": project_id, "title": "跟随版本需求", "versionId": version_id,
        "status": "approved",
    })
    follow_run = api.data("POST", "/api/v1/lab/pipeline/runs", {
        "projectId": project_id, "requirementId": int(follow_req["id"]), "gateMode": "warn",
    })
    check("全链路-未传 versionId 时跟随需求版本",
          int(follow_run.get("versionId") or 0) == version_id, str(follow_run.get("versionId")))
    review_and_adopt(follow_run)
    follow_cases = sqlite3.connect(str(db_path)).execute(
        "SELECT DISTINCT version_id FROM biz_test_case WHERE requirement_id = ? AND is_deleted = 0",
        (int(follow_req["id"]),),
    ).fetchall()
    check("全链路-跟随版本落到正式用例",
          len(follow_cases) == 1 and follow_cases[0][0] == version_id, str(follow_cases))

    # 显式 versionId=null：需求挂着版本也能明确落到「未分配」
    null_req = api.data("POST", "/api/v1/requirements", {
        "projectId": project_id, "title": "显式未分配需求", "versionId": version_id,
        "status": "approved",
    })
    null_run = api.data("POST", "/api/v1/lab/pipeline/runs", {
        "projectId": project_id, "requirementId": int(null_req["id"]), "versionId": None,
    })
    check("全链路-显式 null 版本落未分配", null_run.get("versionId") is None,
          str(null_run.get("versionId")))
    review_and_adopt(null_run)
    null_cases = sqlite3.connect(str(db_path)).execute(
        "SELECT DISTINCT version_id FROM biz_test_case WHERE requirement_id = ? AND is_deleted = 0",
        (int(null_req["id"]),),
    ).fetchall()
    check("全链路-未分配用例 version_id 为空",
          len(null_cases) == 1 and null_cases[0][0] is None, str(null_cases))

    return project_id


#: 与 mock_openai_server.MOCK_CASES 第一条同标题：增量模式下应被精确摘除
SEED_DUP_TITLE = "验证码登录-正常场景-输入有效验证码"
MARK_ONLY_NOTE = "只标记不摘除"


def seed_baseline_case(
    db_path: pathlib.Path, project_id: int, requirement_id: int, case_no: str, title: str
) -> None:
    """直接往临时库插一条正式用例，作为去重比对的库内基线。"""
    now = "2026-12-01T00:00:00Z"
    conn = sqlite3.connect(str(db_path))
    try:
        conn.execute(
            "INSERT INTO biz_test_case (project_id, requirement_id, case_no, title, case_type,"
            " priority, status, preconditions, steps_json, expected_result, tags, source, creator,"
            " created_at, updated_at, is_deleted)"
            " VALUES (?, ?, ?, ?, 'functional', 'P0', 'not_executed', '手机号已注册',"
            " '[]', '登录成功并跳转首页', '登录,验证码', 'manual', 'gate', ?, ?, 0)",
            (project_id, requirement_id, case_no, title, now, now),
        )
        conn.commit()
    finally:
        conn.close()


def _artifact(run: JsonDict, artifact_type: str) -> JsonDict:
    return cast(
        JsonDict,
        next(a["payload"] for a in run["artifacts"] if a["artifactType"] == artifact_type),
    )


def check_dedup_flow(api: Api, db_path: pathlib.Path, project_id: int) -> None:
    """生成去重全链路：mark 只标不摘 + 勾选子集采纳；increment 精确摘除 + 非法下标守门。"""
    # ---- 运行 A：mark 模式，疑似/精确重复都只标注，草稿一条不少 ----
    req_a = api.data("POST", "/api/v1/requirements", {
        "projectId": project_id, "title": "去重标记需求", "status": "approved",
    })
    req_a_id = int(req_a["id"])
    seed_baseline_case(db_path, project_id, req_a_id, "TC-DUP-A1", SEED_DUP_TITLE)

    run_a = api.data("POST", "/api/v1/lab/pipeline/runs", {
        "projectId": project_id, "requirementId": req_a_id,
        "gateMode": "warn", "dedupMode": "mark",
    })
    rid_a = int(run_a["id"])
    check("去重-mark-运行快照记录去重口径",
          (run_a.get("input") or {}).get("dedupMode") == "mark",
          str(run_a.get("input")))
    check("去重-mark-产出 dedup_report 产物",
          {a["artifactType"] for a in run_a["artifacts"]} >= {ARTIFACT_DEDUP_REPORT},
          str({a["artifactType"] for a in run_a["artifacts"]}))
    report_a = _artifact(run_a, ARTIFACT_DEDUP_REPORT)
    cases_a, testpoints_a = report_a["cases"], report_a["testpoints"]
    check("去重-mark-用例子报告口径与计数单位",
          cases_a["mode"] == "mark" and cases_a["unit"] == "用例"
          and cases_a["compared"] == MOCK_SERVER_CASE_COUNT
          and int(cases_a["existingTotal"]) >= 1,
          str(cases_a)[:300])
    check("去重-mark-库内基线命中且只标记不摘除",
          int(cases_a["hitCount"]) >= 1 and int(cases_a["droppedCount"]) == 0
          and any(item.get("source") == "existing" for item in cases_a.get("items", []))
          and all(not item.get("dropped") for item in cases_a.get("items", [])),
          str(cases_a)[:300])
    check("去重-mark-草稿一条不摘",
          len(_artifact(run_a, ARTIFACT_CASE_DRAFTS)) == MOCK_SERVER_CASE_COUNT,
          "草稿数与 mock 不一致")
    check("去重-mark-测试点子报告树形只标记不摘除",
          testpoints_a["unit"] == "测试点" and testpoints_a["mode"] == "mark"
          and int(testpoints_a["droppedCount"]) == 0
          and len(_artifact(run_a, ARTIFACT_TESTPOINTS).get("children", [])) == 2,
          str(testpoints_a)[:300])
    log_text = (db_path.parent / "pipeline.log").read_text(encoding="utf-8")
    check("去重-mark-日志留痕 pipeline_dedup_applied",
          "pipeline_dedup_applied" in log_text and "caseMode=mark" in log_text,
          "日志未找到去重事件")

    api.data("POST", f"/api/v1/lab/pipeline/runs/{rid_a}/review",
             {"decision": "approved", "comment": "去重门禁通过"})
    # 采纳守门：空数组 / 越界 / 非整数都被拒
    _, empty_resp = api.call("POST", f"/api/v1/lab/pipeline/runs/{rid_a}/adopt",
                             {"caseIndexes": []})
    check("去重-采纳-空勾选被拒", empty_resp.get("code") == ErrorCode.PARAM_ERROR,
          str(empty_resp.get("code")))
    _, range_resp = api.call("POST", f"/api/v1/lab/pipeline/runs/{rid_a}/adopt",
                             {"caseIndexes": [MOCK_SERVER_CASE_COUNT + 10]})
    check("去重-采纳-越界下标被拒", range_resp.get("code") == ErrorCode.PARAM_ERROR,
          str(range_resp.get("code")))
    _, type_resp = api.call("POST", f"/api/v1/lab/pipeline/runs/{rid_a}/adopt",
                            {"caseIndexes": ["0", "2"]})
    check("去重-采纳-非整数下标被拒", type_resp.get("code") == ErrorCode.PARAM_ERROR,
          str(type_resp.get("code")))
    # 只勾选第 1、3 条（下标 0、2），只物化这两条
    adopted_a = api.data("POST", f"/api/v1/lab/pipeline/runs/{rid_a}/adopt",
                         {"caseIndexes": [0, 2]})
    check("去重-采纳-只物化勾选的 2 条草稿",
          adopted_a["adopted"]["casesCreated"] == 2, str(adopted_a["adopted"]))
    conn = sqlite3.connect(str(db_path))
    req_a_rows = conn.execute(
        "SELECT COUNT(*) AS c FROM biz_test_case WHERE requirement_id=? AND is_deleted=0",
        (req_a_id,),
    ).fetchone()[0]
    conn.close()
    check("去重-采纳-基线保留且勾选草稿落正式用例", req_a_rows == 3, f"count={req_a_rows}")

    # ---- 运行 B：increment 模式，与库内完全重复的草稿被精确摘除 ----
    req_b = api.data("POST", "/api/v1/requirements", {
        "projectId": project_id, "title": "去重增量需求", "status": "approved",
    })
    req_b_id = int(req_b["id"])
    seed_baseline_case(db_path, project_id, req_b_id, "TC-DUP-B1", SEED_DUP_TITLE)

    run_b = api.data("POST", "/api/v1/lab/pipeline/runs", {
        "projectId": project_id, "requirementId": req_b_id,
        "gateMode": "warn", "dedupMode": "increment",
    })
    rid_b = int(run_b["id"])
    report_b = _artifact(run_b, ARTIFACT_DEDUP_REPORT)
    cases_b = report_b["cases"]
    check("去重-increment-完全重复被精确摘除",
          cases_b["mode"] == "increment" and int(cases_b["droppedCount"]) >= 1
          and any(item.get("dropped") for item in cases_b.get("items", [])),
          str(cases_b)[:300])
    check("去重-increment-草稿数组同步少一条",
          len(_artifact(run_b, ARTIFACT_CASE_DRAFTS)) == MOCK_SERVER_CASE_COUNT - 1,
          "摘除后草稿数应为 7")
    check("去重-increment-测试点树仍只标记不摘除",
          any(MARK_ONLY_NOTE in note for note in report_b["testpoints"].get("notes", [])),
          str(report_b["testpoints"])[:300])
    log_text = (db_path.parent / "pipeline.log").read_text(encoding="utf-8")
    check("去重-increment-日志记录摘除事件",
          "caseMode=increment" in log_text and "caseDropped=" in log_text,
          "日志未找到增量摘除事件")

    api.data("POST", f"/api/v1/lab/pipeline/runs/{rid_b}/review",
             {"decision": "approved", "comment": "增量去重通过"})
    adopted_b = api.data("POST", f"/api/v1/lab/pipeline/runs/{rid_b}/adopt", {})
    check("去重-increment-全量采纳只剩摘除后的 7 条",
          adopted_b["adopted"]["casesCreated"] == MOCK_SERVER_CASE_COUNT - 1,
          str(adopted_b["adopted"]))


def check_legacy_dangling_requirement(api: Api, db_path: pathlib.Path, project_id: int) -> None:
    """历史脏数据：需求挂着已软删节点时，流水线仍能跑通并在采纳时重新回链。"""
    module = api.data("POST", "/api/v1/modules", {
        "projectId": project_id, "name": "历史遗留测试节点",
    })
    module_id = int(module["id"])
    req = api.data("POST", "/api/v1/requirements", {
        "projectId": project_id, "title": "悬挂功能点需求", "status": "approved",
        "moduleId": module_id,
    })
    req_id = int(req["id"])
    # 模拟 v2.8.1 之前的删除路径：节点软删、需求引用没被清掉
    conn = sqlite3.connect(str(db_path))
    try:
        conn.execute("PRAGMA foreign_keys=OFF")
        conn.execute("UPDATE biz_module SET is_deleted = 1 WHERE id = ?", (module_id,))
        conn.commit()
    finally:
        conn.close()

    run = api.data("POST", "/api/v1/lab/pipeline/runs", {
        "projectId": project_id, "requirementId": req_id, "gateMode": "warn",
    })
    check("悬挂引用-流水线不再因功能点缺失失败",
          run["status"] == "awaiting_review" and not run.get("errorMessage"),
          f"status={run.get('status')} err={run.get('errorMessage')}")
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    try:
        bound = conn.execute(
            "SELECT module_id FROM biz_requirement WHERE id = ?", (req_id,)
        ).fetchone()
    finally:
        conn.close()
    check("悬挂引用-启动时自动解绑", bound is not None and bound["module_id"] is None,
          str(bound["module_id"] if bound else None))

    api.data("POST", f"/api/v1/lab/pipeline/runs/{int(run['id'])}/review",
             {"decision": "approved", "comment": "悬挂引用门禁"})
    adopted = api.data("POST", f"/api/v1/lab/pipeline/runs/{int(run['id'])}/adopt", {})
    check("悬挂引用-采纳正常物化",
          adopted["status"] == "adopted"
          and adopted["adopted"]["casesCreated"] == MOCK_SERVER_CASE_COUNT,
          str(adopted.get("adopted")))
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    try:
        relinked = conn.execute(
            "SELECT module_id FROM biz_requirement WHERE id = ?", (req_id,)
        ).fetchone()
        root_module = adopted["adopted"].get("rootModuleId")
        live = (
            conn.execute("SELECT is_deleted FROM biz_module WHERE id = ?",
                         (relinked["module_id"],)).fetchone()
            if relinked is not None and relinked["module_id"] is not None else None
        )
    finally:
        conn.close()
    check("悬挂引用-采纳后回链到可用模块",
          relinked is not None and relinked["module_id"] is not None
          and int(relinked["module_id"]) == int(root_module or 0)
          and live is not None and int(live["is_deleted"]) == 0,
          f"module={relinked['module_id'] if relinked else None} root={root_module}")

    # 顺序执行（自由编排/工作台入口）保存的旧节点 id 同样不应把整条流水线跑挂
    composite = api.data("POST", "/api/v1/lab/composite/run", {
        "moduleId": module_id,
        "title": "悬挂节点顺序执行",
        "steps": [{
            "capability": "requirement_confirm", "name": "需求评审",
            "moduleId": module_id,
            "variables": {"projectName": "流水线电商", "requirement": "验证码登录"},
        }],
    })
    check("悬挂引用-顺序执行忽略失效节点绑定",
          composite["status"] == "success"
          and composite["steps"][0]["status"] == "success",
          str(composite.get("steps")))


def main() -> int:
    # A. 纯领域层（独立临时库）
    pure_dir = pathlib.Path(tempfile.mkdtemp(prefix="aitp_pipe_pure_"))
    pure_conn = new_conn(pure_dir / "pure.db")
    try:
        check_tokenizer()
        check_session_module_label()
        check_coverage_happy_path()
        check_coverage_negative_controls()
        check_resolver_and_hook(pure_conn)
        check_materialization(pure_conn)
        check_module_binding(pure_conn)
        check_purge_module_refs(pure_conn)
        check_gate_mode_config(pure_conn)
        check_cancel_channel(pure_conn, pure_dir / "pure.db")
        check_attachment_builder(pure_conn)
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
        project_id = check_full_flow(api, workdir / "check_pipeline.db")
        db_file = workdir / "check_pipeline.db"
        check_dedup_flow(api, db_file, project_id)
        check_legacy_dangling_requirement(api, db_file, project_id)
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
