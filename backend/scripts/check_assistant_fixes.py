"""问答助手全量评测问题的修复回归门禁。

覆盖评测报告 BUG-01/02/03/05/07/08/09/10/11/13 的确定性断言：
- BUG-01 流式「知识库直答」不再偷偷调模型
- BUG-02 域外问题不再返回无关条目
- BUG-03 回答里的「【需人工复核】」同步到 reviewRequired
- BUG-05 入池正文只存回答，历史包装在检索侧被剥离
- BUG-07/08 回放成本按 token 估算、时延缺失回退实测
- BUG-09 同名同内容条目只引用一次（检索侧指纹去重）
- BUG-10 queued 长期滞留的跑批被回收
- BUG-11 纯大模型模式不再要求「未引用知识库」前缀
- BUG-13 导出 json 带完整回答正文，md 带逐条回答

    python backend/scripts/check_assistant_fixes.py

输出逐条 [PASS]/[FAIL]，FAIL>0 时退出码 1。
"""

from __future__ import annotations

import json
import pathlib
import sqlite3
import sys
import tempfile
import time
from typing import Any, cast
from unittest import mock

cast(Any, sys.stdout).reconfigure(encoding="utf-8", errors="replace")

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from aitp.ai.safety import needs_human_review  # noqa: E402
from aitp.app import create_app  # noqa: E402
from aitp.common.constants import EGRESS_NONE  # noqa: E402
from aitp.common.time_utils import utcnow_iso  # noqa: E402
from aitp.config import AppConfig  # noqa: E402
from aitp.db.migrator import init_db  # noqa: E402
from aitp.errors import ErrorCode  # noqa: E402
from aitp.repositories.sys_config_repo import SysConfigRepository  # noqa: E402
from aitp.services import eval_runner, eval_service, knowledge_assistant_service as kas  # noqa: E402
from aitp.services import lab_service  # noqa: E402
from aitp.services.knowledge_storage import CONFIG_PATH  # noqa: E402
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

    def call(self, method: str, path: str, payload: JsonDict | None = None) -> tuple[TestResponse, JsonDict]:
        resp = self.client.open(path, method=method, json=payload)
        body = resp.get_json(silent=True)
        if body is None:
            body = {"code": -1, "message": "非 JSON", "data": None}
        return resp, cast(JsonDict, body)

    def data(self, method: str, path: str, payload: JsonDict | None = None) -> Any:
        _, body = self.call(method, path, payload)
        if body.get("code") != ErrorCode.SUCCESS:
            raise AssertionError(f"{method} {path} code={body.get('code')} msg={body.get('message')}")
        return body.get("data")


def build_app(workdir: pathlib.Path) -> Flask:
    db_path = workdir / "check_fixes.db"
    init_db(db_path)
    # 知识库落盘目录指向临时目录，避免污染项目默认 knowledge/
    conn = sqlite3.connect(db_path)
    SysConfigRepository(conn).set_value(CONFIG_PATH, str(workdir / "knowledge"), "string", "回归门禁临时目录")
    conn.commit()
    conn.close()
    cfg = AppConfig(
        host="127.0.0.1", port=8760, debug=False, db_path=db_path,
        log_path=workdir / "check.log", deploy_log_path=workdir / "deploy.log",
        secret_key_path=workdir / ".secret_key",
        prompts_dir=ROOT / "backend" / "prompts",
        static_dir=ROOT / "backend" / "aitp" / "static",
    )
    return create_app(cfg)


def seed_article(api: Api, project_id: int, title: str, content: str) -> int:
    """走「待审 → 审核通过」落正式库，确保 FTS 与落盘链路都真实执行。"""
    draft = cast(JsonDict, api.data("POST", "/api/v1/knowledge/drafts", {
        "projectId": project_id, "title": title, "content": content,
        "category": "测试方法", "tags": "回归", "sourceType": "manual",
        "producer": "", "moduleId": None,
    }))
    approved = cast(JsonDict, api.data(
        "POST", f"/api/v1/knowledge/drafts/{int(draft['id'])}/review?projectId={project_id}",
        {"action": "approve", "reviewer": "gate", "comment": "回归门禁"},
    ))
    return int(approved["articleId"])


def sse_events(text: str) -> dict[str, list[JsonDict]]:
    """把 SSE 文本拆成 {事件名: [数据...]}。"""
    events: dict[str, list[JsonDict]] = {}
    name = ""
    for line in text.splitlines():
        if line.startswith("event: "):
            name = line[len("event: "):].strip()
        elif line.startswith("data: ") and name:
            events.setdefault(name, []).append(json.loads(line[len("data: "):]))
    return events


def check_safety() -> None:
    check("【需人工复核】被识别为需要复核", needs_human_review("结论：先查后写。\n【需人工复核】涉及资金口径"),
          "BUG-03")
    check("普通回答不误报复核", not needs_human_review("这是一段普通的解释，不含风险标记"), "BUG-03")


def check_stream_kb(api: Api) -> None:
    resp = api.client.open("/api/v1/knowledge/assistant/ask-stream", method="POST",
                           json={"question": "知识库里有没有关于量子纠缠的条目？", "mode": "kb"})
    text = resp.get_data(as_text=True)
    events = sse_events(text)
    check("流式直答返回 SSE 且不报错",
          resp.mimetype == "text/event-stream" and "error" not in events, str(resp.mimetype))
    deltas = events.get("delta") or []
    done = (events.get("done") or [{}])[-1]
    check("流式直答以一个 delta 返回知识库原文",
          bool(deltas) and "知识库中没有检索到" in str(deltas[0].get("content")), str(deltas)[:160])
    check("流式直答不调模型（model 为空、usage 为空）",
          done.get("model") == "" and done.get("usage") == {}, str(done)[:200])
    check("流式直答不出现「未引用知识库」前缀",
          "未引用知识库" not in "".join(str(d.get("content")) for d in deltas), str(deltas)[:160])
    sid = done.get("sessionId")
    hist = cast(JsonDict, api.data("GET", f"/api/v1/knowledge/assistant/history?sessionId={sid}"))
    assistant = [m for m in hist.get("messages") or [] if m.get("role") == "assistant"]
    check("流式直答照常落会话历史",
          bool(assistant) and assistant[-1].get("mode") == "kb", str(assistant)[:200])


def check_kb_latency(api: Api) -> None:
    """BUG-08：kb 直答回真实耗时，不写死 0。"""

    def slow_retrieve(*_args: Any, **_kwargs: Any) -> tuple[str, list[Any], str, str]:
        time.sleep(0.03)
        return "K1 支付回调幂等：先查后写", [{"marker": "K1", "title": "支付回调幂等"}], "", ""

    with mock.patch("aitp.services.lab_service.retrieve_knowledge_context", slow_retrieve):
        data = cast(JsonDict, api.data("POST", "/api/v1/knowledge/ask",
                                       {"question": "支付回调幂等怎么排查？", "mode": "kb"}))
    latency = int(data.get("latencyMs") or 0)
    check("kb 直答回真实服务端耗时（>=30ms）", latency >= 25, f"latencyMs={latency}")


def check_retrieval(api: Api, conn: sqlite3.Connection, project_id: int) -> None:
    """BUG-02 / BUG-05 / BUG-09：相关性门槛、包装剥离、指纹去重。"""
    seed_content = "先查后写 + 订单号唯一索引 + 状态机三重校验，缺一不可。"
    seed_article(api, project_id, "支付回调幂等排查结论", seed_content)

    context, refs, error, _pool = lab_service.retrieve_knowledge_context(
        conn, "支付回调幂等排查结论是什么样子？", project_id=project_id, mode="kb",
        egress=EGRESS_NONE)
    check("域内问题仍能召回知识条目", bool(refs) and not error, f"refs={len(refs)} error={error}")
    check("域内问题把正文带进上下文", "先查后写" in context, context[:120])

    context, refs, error, _pool = lab_service.retrieve_knowledge_context(
        conn, "量子纠缠通信在测试环境怎么部署？", project_id=project_id, mode="kb",
        egress=EGRESS_NONE)
    check("域外问题不再返回无关条目（BUG-02）", not refs and not context, f"refs={len(refs)} ctx={context[:80]}")

    context, refs, _error, _pool = lab_service.retrieve_knowledge_context(
        conn, "zxqv plorb 9199 qqzz", project_id=project_id, mode="kb", egress=EGRESS_NONE)
    check("无意义串不再返回无关条目（BUG-02）", not refs and not context, f"refs={len(refs)}")


def check_wrapper_and_dedupe(api: Api, conn: sqlite3.Connection, project_id: int) -> None:
    wrapper = (
        "## 提问\n\n历史包装条目里的真实结论是什么？\n\n"
        "## 回答\n\n真实答案要点：开关默认关闭，灰度按项目放量。\n\n"
        "> 来源：知识库问答助手 · 回答模式：知识库 + 大模型"
    )
    seed_article(api, project_id, "历史包装条目", wrapper)
    context, refs, _error, _pool = lab_service.retrieve_knowledge_context(
        conn, "历史包装条目里的真实结论是什么？", project_id=project_id, mode="kb",
        egress=EGRESS_NONE)
    check("历史对话包装在检索时被剥离（BUG-05）",
          "## 提问" not in context and "来源：知识库问答助手" not in context, context[:200])
    check("剥离后仍保留真实答案", "真实答案要点" in context, context[:200])

    content = kas.build_content(question="问题", answer="答案正文", mode="kb",
                                model="", answered_at="", refs=[])
    check("入池正文只存回答本身（BUG-05）",
          content == "答案正文", content[:120])

    same_title = "重复条目标题"
    same_content = "重复条目的正文：会话超时 30 分钟自动过期。"
    seed_article(api, project_id, same_title, same_content)
    seed_article(api, project_id, same_title, same_content)
    _context, refs, _error, _pool = lab_service.retrieve_knowledge_context(
        conn, "重复条目标题里的会话超时是多少？", project_id=project_id, mode="kb",
        egress=EGRESS_NONE, limit=5)
    deduped = [ref for ref in refs if str(ref.get("title")) == same_title]
    check("同名同内容条目只引用一次（BUG-09）", len(deduped) == 1, str(refs)[:240])


def check_prompt_note(app: Flask) -> None:
    """BUG-11：纯大模型模式不再下发「未引用知识库」的通用要求。"""
    from aitp.api.knowledge import MODE_PROMPT_NOTES
    from aitp.prompts.registry import get_registry

    with app.app_context():
        llm_prompt = get_registry().render("knowledge-assistant", {
            "question": "什么是幂等？", "context": "（未提供）",
            "mode_note": MODE_PROMPT_NOTES["llm"],
        })
        hybrid_prompt = get_registry().render("knowledge-assistant", {
            "question": "什么是幂等？", "context": "（未提供）", "mode_note": "",
        })
    check("纯大模型提示词带模式说明（BUG-11）",
          "纯大模型" in llm_prompt and "没有做知识库检索" in llm_prompt, llm_prompt[-220:])
    check("混合模式不带纯大模型说明",
          "没有做知识库检索" not in hybrid_prompt, hybrid_prompt[-160:])


def check_eval_replay(conn: sqlite3.Connection) -> None:
    """BUG-07 / BUG-08 / BUG-10 / BUG-13：成本估算、时延回退、僵死回收、导出。"""
    now = utcnow_iso()
    conn.execute("INSERT INTO biz_project (code, name, created_at, updated_at) VALUES (?, ?, ?, ?)",
                 ("FIX", "修复回归项目", now, now))
    conn.commit()
    project_id = int(conn.execute("SELECT id FROM biz_project LIMIT 1").fetchone()["id"])
    suite_id = eval_service.create_suite(conn, {
        "projectId": project_id, "name": "修复回归集", "visibility": "private", "targetType": "llm"})
    eval_service.add_case(conn, {
        "suiteId": suite_id, "projectId": project_id, "title": "成本与时延回放",
        "severity": "S1", "assertions": {"must_contain": ["回答"]},
    })
    run = eval_service.create_run(conn, {
        "projectId": project_id, "suiteId": suite_id, "config": {"temperature": 0},
        "purpose": "fix-regression"})
    run_id = int(run["runId"])
    eval_runner.execute_run(conn, run_id, {
        "EC-001": {
            "output": "回答正文：支付回调要先查后写。",
            "latencyMs": 0,
            "measuredLatencyMs": 42,
            "tokensIn": 1000,
            "tokensOut": 500,
            "model": "gate-unit-model",
        }
    })
    row = conn.execute("SELECT * FROM biz_eval_result WHERE run_id = ?", (run_id,)).fetchone()
    check("时延为 0 时回退到实测墙钟（BUG-08）", int(row["latency_ms"]) == 42, str(row["latency_ms"]))
    expect_cost = 2000 + 3000
    check("缺金额时按 token 估算成本并标注 estimated（BUG-07）",
          int(row["cost_micros"]) == expect_cost and row["cost_source"] == "estimated",
          f"cost={row['cost_micros']} source={row['cost_source']}")
    zero_cost, zero_source = eval_runner._cost_of_entry(
        conn, {"costMicros": 0, "costSource": "provider", "tokensIn": 10, "tokensOut": 10})
    check("显式标注 provider 的 0 成本不被改写",
          zero_cost == 0 and zero_source == "provider", f"{zero_cost}/{zero_source}")
    metrics = eval_service.run_detail(conn, run_id)["metrics"]
    cost_item = metrics.get("cost_per_1k") or {}
    raw_detail = cost_item.get("detail_json")
    cost_detail = json.loads(raw_detail) if raw_detail else {}
    check("成本指标标出估算口径（BUG-07）",
          cost_detail.get("providerCost") is False
          and int((cost_detail.get("costSources") or {}).get("estimated") or 0) == 1,
          str(cost_detail))

    queued_at = "2000-01-01T00:00:00Z"
    stale_run = eval_service.create_run(conn, {
        "projectId": project_id, "suiteId": suite_id, "config": {"temperature": 0},
        "purpose": "stale-queued"})
    stale_id = int(stale_run["runId"])
    conn.execute(
        "UPDATE biz_eval_run SET status = 'queued', created_at = ?, updated_at = ? WHERE id = ?",
        (queued_at, queued_at, stale_id),
    )
    conn.commit()
    reaped = eval_runner.reap_stale_runs(conn)
    stale = conn.execute("SELECT status, last_error FROM biz_eval_run WHERE id = ?", (stale_id,)).fetchone()
    check("queued 长期滞留的跑批被回收（BUG-10）",
          stale_id in reaped and stale["status"] == "failed" and stale["last_error"] == "infra.stale_run",
          str(dict(stale)))

    exported = eval_service.export_run(conn, run_id, "json")
    payload = json.loads(cast(bytes, exported["content"]).decode("utf-8"))
    check("导出 json 带逐条回答正文（BUG-13）",
          bool(payload.get("results")) and "支付回调" in str(payload["results"][0].get("output_text")),
          str(payload.get("results"))[:160])
    report = cast(bytes, eval_service.export_run(conn, run_id, "md")["content"]).decode("utf-8")
    check("导出 md 带逐条回答正文（BUG-13）",
          "逐条原始回答" in report and "支付回调" in report, report[-160:])


def main() -> int:
    workdir = pathlib.Path(tempfile.mkdtemp(prefix="aitp_fixes_"))
    try:
        app = build_app(workdir)
        api = Api(app)
        db_path = workdir / "check_fixes.db"
        conn = sqlite3.connect(db_path)
        conn.row_factory = sqlite3.Row

        project = cast(JsonDict, api.data("POST", "/api/v1/projects", {
            "code": "ASSIST-FIX", "name": "问答助手修复回归项目", "owner": "gate",
        }))
        project_id = int(project["id"])
        check_safety()
        check_stream_kb(api)
        check_kb_latency(api)
        check_retrieval(api, conn, project_id)
        check_wrapper_and_dedupe(api, conn, project_id)
        check_prompt_note(app)
        check_eval_replay(conn)

        conn.close()
    finally:
        import shutil

        shutil.rmtree(workdir, ignore_errors=True)
    print(f"\n{_passed} passed, {_failed} failed")
    if _failed:
        print("FAILED:", ", ".join(_failures))
    return 0 if _failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
