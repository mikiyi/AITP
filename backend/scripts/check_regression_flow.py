"""回归清单易用性改造（四态状态 / 列表进度 / 字段推导 / AI 两段式）的专项门禁。

    python backend/scripts/check_regression_flow.py

全程临时库 + 本地 mock 模型服务，不读写正式数据、不烧云端额度。覆盖：
- 状态四态 draft/ready/executing/done 都真实可达，列表带回归点进度；
- suggest-scope 按项目内事实推导「变更范围」，且全程不调模型；
- AI 两段式：generate-draft 只出草稿不落库，items/adopt 才写入，append / replace 两种；
- 单条 PUT「只补证据、不改结论」也要落 evidenceId，证据摘要能被列表接口读回；
- 前端 IA：详情页路由、列表页瘦身（无抽屉、删除有确认、无假「来源」单选）。
"""

from __future__ import annotations

import json
import pathlib
import shutil
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, cast

cast(Any, sys.stdout).reconfigure(encoding="utf-8", errors="replace")

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "backend" / "scripts"))

from aitp.app import create_app  # noqa: E402
from aitp.config import AppConfig  # noqa: E402
from aitp.db.migrator import init_db  # noqa: E402
from aitp.errors import ErrorCode  # noqa: E402
from flask import Flask  # noqa: E402

JsonDict = dict[str, Any]
V1 = "/api/v1"
SRC = ROOT / "frontend" / "src"
REGRESSION_DIR = SRC / "views" / "regressions"
_passed = 0
_failed = 0

#: mock 模型对「回归清单」能力的产出（两条，第二条故意缺标题，验证脏数据被丢弃）
DRAFT_REPLY: list[dict[str, str]] = [
    {"module": "支付回调", "title": "重复推送只入账一次", "priority": "P0",
     "reason": "幂等键改造", "verifyTarget": "并发回放同一报文"},
    {"module": "对账任务", "title": "重复推送后金额与流水一致", "priority": "P1",
     "reason": "累加逻辑改了", "verifyTarget": "跑一次日终对账"},
    {"module": "对账任务", "priority": "P2"},
]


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
        # 全局归属校验打开时，回归清单的读写都要带 projectId，否则一律 100100
        self.project_id: int | None = None

    def path_of(self, path: str) -> str:
        if not self.project_id or "projectId=" in path or not path.startswith(f"{V1}/regressions"):
            return path
        sep = "&" if "?" in path else "?"
        return f"{path}{sep}projectId={self.project_id}"

    def call(self, method: str, path: str, payload: JsonDict | None = None) -> tuple[int, JsonDict]:
        resp = self.client.open(self.path_of(path), method=method, json=payload)
        return resp.status_code, cast(JsonDict, resp.get_json(silent=True) or {})

    def data(self, method: str, path: str, payload: JsonDict | None = None) -> Any:
        _, result = self.call(method, path, payload)
        if result.get("code") != ErrorCode.SUCCESS:
            raise AssertionError(f"{method} {path} 失败: {result.get('code')} {result.get('message')}")
        return result.get("data")

    def expect(self, name: str, method: str, path: str, code: int,
               payload: JsonDict | None = None) -> JsonDict:
        _, result = self.call(method, path, payload)
        check(name, result.get("code") == code,
              f"code={result.get('code')} msg={str(result.get('message'))[:160]}")
        return result


class _MockHandler(BaseHTTPRequestHandler):
    """只服务回归清单能力：命中提示词里的「影响面判定」就回草稿，其余回空数组。"""

    protocol_version = "HTTP/1.1"

    def log_message(self, fmt: str, *args: object) -> None:  # noqa: D102 - 屏蔽 stderr 日志
        pass

    def do_POST(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler 约定
        length = int(self.headers.get("Content-Length") or 0)
        try:
            body = cast(JsonDict, json.loads(self.rfile.read(length).decode("utf-8"))) if length else {}
        except Exception:
            body = {}
        prompt = "\n".join(
            str(message.get("content") or "")
            for message in body.get("messages") or []
            if isinstance(message, dict)
        )
        reply = DRAFT_REPLY if "影响面判定" in prompt else []
        payload = json.dumps({
            "id": "chatcmpl-flow",
            "object": "chat.completion",
            "model": body.get("model") or "mock",
            "choices": [{
                "index": 0,
                "message": {"role": "assistant", "content": json.dumps(reply, ensure_ascii=False)},
                "finish_reason": "stop",
            }],
            "usage": {"prompt_tokens": 20, "completion_tokens": 30, "total_tokens": 50},
        }, ensure_ascii=False).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)


def start_mock() -> tuple[ThreadingHTTPServer, int]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), _MockHandler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, int(server.server_address[1])


def build_app(workdir: pathlib.Path) -> Flask:
    db_path = workdir / "flow.db"
    init_db(db_path)
    cfg = AppConfig(
        host="127.0.0.1", port=8779, debug=False, db_path=db_path,
        log_path=workdir / "flow.log", deploy_log_path=workdir / "deploy.log",
        secret_key_path=workdir / ".secret_key", prompts_dir=ROOT / "backend" / "prompts",
        static_dir=ROOT / "backend" / "aitp" / "static",
    )
    return create_app(cfg)


def seed(api: Api, title: str, code: str) -> JsonDict:
    """建一个干净项目，返回项目 / 版本 / 功能点 id。"""
    project = api.data("POST", f"{V1}/projects", {"code": code, "name": title})
    pid = int(project["id"])
    version = api.data("POST", f"{V1}/project-versions",
                       {"projectId": pid, "versionCode": "V2.0.0", "name": "2.0 迭代"})
    module = api.data("POST", f"{V1}/modules",
                      {"projectId": pid, "name": "支付回调", "nodeType": "module"})
    return {"project": pid, "version": int(version["id"]), "module": int(module["id"])}


def regression(api: Api, ctx: JsonDict, title: str, **extra: Any) -> JsonDict:
    payload: JsonDict = {"projectId": ctx["project"], "title": title, "versionId": ctx["version"]}
    payload.update(extra)
    # 之后这一串回归接口都归属这个项目，Api 会替请求补上 projectId
    api.project_id = int(ctx["project"])
    return cast(JsonDict, api.data("POST", f"{V1}/regressions", payload))


def row_of(api: Api, project_id: int, reg_id: int) -> JsonDict:
    """从列表接口取这一行（进度字段只在列表上，必须走列表口径验证）。"""
    page = api.data("GET", f"{V1}/regressions?projectId={project_id}&pageSize=100")
    return next(row for row in page["list"] if int(row["id"]) == reg_id)


def records_of(api: Api) -> int:
    return len(api.data("GET", f"{V1}/ai-records?pageSize=200").get("list") or [])


# --------------------------------------------------------------------- A. 状态与进度


def section_status(api: Api, ctx: JsonDict) -> None:
    reg = regression(api, ctx, "状态流转清单")
    reg_id = int(reg["id"])
    check("空清单状态是待补充（draft 真的可达）", reg.get("status") == "draft", str(reg)[:200])
    row = row_of(api, ctx["project"], reg_id)
    check("列表给出回归点进度字段",
          {"itemTotal", "itemPending", "itemPassed", "itemFailed"} <= set(row), str(sorted(row)))
    check("空清单进度全为 0", row["itemTotal"] == 0 and row["itemPending"] == 0, str(row)[:200])
    check("空清单查不到「待执行」",
          reg_id not in {int(r["id"]) for r in
                         api.data("GET", f"{V1}/regressions?status=ready&pageSize=100")["list"]},
          "筛选下拉里出现了永远选不到的状态")

    first = api.data("POST", f"{V1}/regressions/{reg_id}/items", {"title": "回调重放幂等"})
    second = api.data("POST", f"{V1}/regressions/{reg_id}/items", {"title": "对账单金额一致"})
    after_add = api.data("GET", f"{V1}/regressions/{reg_id}")
    check("加了回归点但一条没跑 → 待执行", after_add["status"] == "ready", str(after_add["status"]))
    row = row_of(api, ctx["project"], reg_id)
    check("列表进度跟着变：2 条待执行",
          row["itemTotal"] == 2 and row["itemPending"] == 2 and row["itemPassed"] == 0, str(row)[:200])

    api.data("PUT", f"{V1}/regressions/{reg_id}/items/{int(first['id'])}",
             {"result": "failed", "logSummary": "回调重放两次都入账，日志已截存"})
    half = api.data("GET", f"{V1}/regressions/{reg_id}")
    check("回填一条 → 执行中（executing 真的可达）", half["status"] == "executing", str(half["status"]))
    row = row_of(api, ctx["project"], reg_id)
    check("列表进度与详情同口径",
          (row["itemTotal"], row["itemPending"], row["itemFailed"]) == (2, 1, 1), str(row)[:200])
    check("执行中的清单能被「执行中」筛选查到",
          reg_id in {int(r["id"]) for r in
                     api.data("GET", f"{V1}/regressions?status=executing&pageSize=100")["list"]})

    api.data("PUT", f"{V1}/regressions/{reg_id}/items/{int(second['id'])}",
             {"result": "passed", "logSummary": "三方金额一致，截图已存"})
    done = api.data("GET", f"{V1}/regressions/{reg_id}")
    check("全部有结论 → 已完成", done["status"] == "done", str(done["status"]))
    check("完成后进度里已无待执行",
          row_of(api, ctx["project"], reg_id)["itemPending"] == 0)


# --------------------------------------------------------------------- B. 字段推导


def section_scope(api: Api, ctx: JsonDict) -> None:
    for index in range(2):
        api.data("POST", f"{V1}/requirements", {
            "projectId": ctx["project"], "versionId": ctx["version"],
            "title": f"支付回调增加重试机制（{index}）", "priority": "P0" if index == 0 else "P1",
            "moduleId": ctx["module"],
        })
    api.data("POST", f"{V1}/bugs", {
        "projectId": ctx["project"], "versionId": ctx["version"],
        "title": "回调重试后重复入账", "moduleId": ctx["module"],
    })
    api.data("POST", f"{V1}/test-cases", {
        "projectId": ctx["project"], "versionId": ctx["version"], "moduleId": ctx["module"],
        "title": "回调重试幂等", "caseType": "functional", "priority": "P1",
    })

    reg = regression(api, ctx, "字段推导清单")
    reg_id = int(reg["id"])
    before = records_of(api)
    draft = api.data("POST", f"{V1}/regressions/{reg_id}/suggest-scope", {})
    check("变更范围草稿按需求逐条列出",
          "支付回调增加重试机制" in str(draft.get("changeScope")), str(draft)[:220])
    check("影响模块草稿取用例挂的功能点",
          "支付回调" in str(draft.get("affectedModules")), str(draft)[:200])
    check("风险等级按未闭环缺陷与 P0 需求推导",
          draft.get("riskLevel") in ("medium", "high"), str(draft.get("riskLevel")))
    check("推导结果说明依据（用户看得懂为什么）",
          bool(draft.get("reasons")) and any("需求" in str(r) for r in draft["reasons"]),
          str(draft.get("reasons"))[:200])
    check("建议接口全程不调模型（AI 记录数不变）",
          records_of(api) == before, f"{before} -> {records_of(api)}")
    check("suggest-scope 只回草稿不落库",
          api.data("GET", f"{V1}/regressions/{reg_id}")["changeScope"] == "", str(draft)[:120])
    check("回给界面已填内容，避免冲掉手写的字段",
          set(draft.get("filled") or {}) == {"changeScope", "affectedModules", "riskLevel"},
          str(draft.get("filled")))

    # 正向对照：空项目里推导不出任何东西，说明上面的值是算出来的而不是模板
    bare = seed(api, "推导对照项目", "FLOWBARE")
    empty_reg = regression(api, bare, "对照清单")
    empty = api.data("POST", f"{V1}/regressions/{int(empty_reg['id'])}/suggest-scope", {})
    check("没有需求时变更范围为空（推导不是硬编码）",
          empty["changeScope"] == "" and empty["requirementCount"] == 0, str(empty)[:200])
    check("没有需求与缺陷时风险判为低", empty["riskLevel"] == "low", str(empty)[:160])
    check("没有事实时给出下一步指引而不是空话",
          "手工" in str(empty.get("reasons")), str(empty.get("reasons"))[:160])


# --------------------------------------------------------------------- C. AI 两段式


def section_two_stage(api: Api, ctx: JsonDict) -> None:
    reg = regression(api, ctx, "两段式清单")
    reg_id = int(reg["id"])
    api.data("POST", f"{V1}/regressions/{reg_id}/items", {"title": "手工先写的一条"})

    draft = api.data("POST", f"{V1}/regressions/{reg_id}/generate-draft", {})
    check("草稿条数与模型产出一致（缺标题的行被丢掉）", len(draft["items"]) == 2, str(draft)[:220])
    check("草稿阶段不落库",
          len(api.data("GET", f"{V1}/regressions/{reg_id}/items")["list"]) == 1, "生成即写入=旧行为")
    check("缺变更范围时按项目内事实自动补齐",
          "变更范围" in (draft.get("autoFilled") or []), str(draft.get("autoFilled")))
    check("补齐的变更范围落库可被用户改",
          "重试" in str(api.data("GET", f"{V1}/regressions/{reg_id}")["changeScope"]))
    check("草稿回显已有条目，界面据此提醒覆盖风险",
          draft["existing"]["total"] == 1, str(draft.get("existing")))

    adopted = api.data("POST", f"{V1}/regressions/{reg_id}/items/adopt",
                       {"items": draft["items"], "mode": "append", "output": draft["output"]})
    check("采纳 append 只追加不覆盖", adopted["created"] == 2, str(adopted)[:200])
    items = api.data("GET", f"{V1}/regressions/{reg_id}/items")["list"]
    check("原有手工条目仍在", any(i["title"] == "手工先写的一条" for i in items), str(items)[:220])
    check("采纳后条目数等于 1+2", len(items) == 3, str(len(items)))
    check("采纳后清单来源转 AI",
          api.data("GET", f"{V1}/regressions/{reg_id}")["source"] == "ai")
    check("采纳后状态回到待执行（新条目没结论）",
          api.data("GET", f"{V1}/regressions/{reg_id}")["status"] == "ready")
    check("采纳返回带 stats 与 coverage，界面不用再算",
          {"stats", "coverage"} <= set(adopted), str(sorted(adopted))[:200])

    api.expect("采纳方式只认 append / replace", "POST",
               f"{V1}/regressions/{reg_id}/items/adopt", ErrorCode.PARAM_ERROR,
               {"items": draft["items"], "mode": "prepend"})
    api.expect("空草稿不能采纳", "POST",
               f"{V1}/regressions/{reg_id}/items/adopt", ErrorCode.PARAM_ERROR, {"items": []})
    api.expect("草稿全是没有标题的行时报错", "POST",
               f"{V1}/regressions/{reg_id}/items/adopt", ErrorCode.PARAM_ERROR,
               {"items": [{"module": "支付"}, {"priority": "P9"}]})

    replaced = api.data("POST", f"{V1}/regressions/{reg_id}/items/adopt",
                        {"items": [draft["items"][0]], "mode": "replace"})
    after_replace = api.data("GET", f"{V1}/regressions/{reg_id}/items")["list"]
    check("采纳 replace 覆盖旧明细",
          replaced["created"] == 1 and len(after_replace) == 1, str(after_replace)[:200])
    check("replace 后序号从头开始", int(after_replace[0]["seq"]) == 1, str(after_replace[0])[:160])

    bare = seed(api, "两段式对照项目", "FLOWEMPTY")
    bare_reg = regression(api, bare, "无事实清单")
    refused = api.expect("没有任何变更范围时生成被拒绝", "POST",
                         f"{V1}/regressions/{int(bare_reg['id'])}/generate-draft",
                         ErrorCode.PARAM_ERROR, {})
    check("拒绝文案给出可执行的下一步",
          "变更范围" in str(refused.get("message")) and "需求" in str(refused.get("message")),
          str(refused.get("message"))[:200])


# --------------------------------------------------------------------- D. 单条证据


def section_evidence(api: Api, ctx: JsonDict) -> None:
    reg = regression(api, ctx, "证据回填清单")
    reg_id = int(reg["id"])
    item = api.data("POST", f"{V1}/regressions/{reg_id}/items", {"title": "人工核对账单"})
    item_id = int(item["id"])

    saved = api.data("PUT", f"{V1}/regressions/{reg_id}/items/{item_id}",
                     {"logSummary": "先看一眼日志，结论稍后给"})
    check("只补证据也会落证据号（早先这条会被静默丢掉）",
          isinstance(saved.get("evidenceId"), int), str(saved)[:200])
    check("只补证据不改结论", saved["result"] == "not_executed", str(saved)[:200])
    listed = next(row for row in
                  api.data("GET", f"{V1}/regressions/{reg_id}/items")["list"] if row["id"] == item_id)
    check("列表接口读得回证据摘要（不是界面自嗨）",
          "先看一眼日志" in str(listed.get("logSummary")), str(listed)[:220])

    api.data("PUT", f"{V1}/regressions/{reg_id}/items/{item_id}", {"result": "passed"})
    passed = api.data("GET", f"{V1}/regressions/{reg_id}/items")["list"][0]
    check("补完证据后标通过不再被拦", passed["result"] == "passed", str(passed)[:200])
    check("先填证据再标通过，状态回推已完成",
          api.data("GET", f"{V1}/regressions/{reg_id}")["status"] == "done")

    case = api.data("POST", f"{V1}/test-cases", {
        "projectId": ctx["project"], "versionId": ctx["version"], "moduleId": ctx["module"],
        "title": "自动项证据对照", "caseType": "interface", "priority": "P1",
        "interfaceConfig": {"method": "GET", "url": "/ok"},
    })
    auto_item = api.data("POST", f"{V1}/regressions/{reg_id}/items", {
        "title": "自动项不许手填证据", "execMode": "auto",
        "caseId": int(case["id"]), "envId": None,
    })
    api.expect("自动条目手工补证据被拒绝", "PUT",
               f"{V1}/regressions/{reg_id}/items/{int(auto_item['id'])}",
               ErrorCode.ILLEGAL_OPERATION, {"logSummary": "我替服务端写一份"})


# --------------------------------------------------------------------- E. 前端 IA


def section_frontend() -> None:
    list_view = REGRESSION_DIR / "RegressionListView.vue"
    detail_view = REGRESSION_DIR / "RegressionDetailView.vue"
    check("清单明细页文件存在", detail_view.is_file(), str(detail_view))
    if not (list_view.is_file() and detail_view.is_file()):
        return
    lst = list_view.read_text(encoding="utf-8")
    detail = detail_view.read_text(encoding="utf-8")
    router = (SRC / "router" / "index.ts").read_text(encoding="utf-8")
    api_client = (SRC / "api" / "index.ts").read_text(encoding="utf-8")

    check("详情页注册了可分享的路由 /regressions/:id",
          "path: '/regressions/:id'" in router and "RegressionDetailView.vue" in router,
          router[router.find("regressions"):router.find("regressions") + 300])
    check("列表页「明细」跳路由而不是开抽屉",
          "router.push(`/regressions/${Number(row.id)}`)" in lst and "<el-drawer" not in lst)
    check("列表页删除有二次确认", "ElMessageBox.confirm" in lst and "删除确认" in lst)
    check("列表页不再有手选「来源」的单选（假入口）",
          'v-model="form.source"' not in lst and "source: 'manual'" not in lst)
    check("列表页状态文案对齐四态",
          all(word in lst for word in ("待补充", "待执行", "执行中", "已完成")), lst[:200])
    check("列表页展示回归点进度",
          "itemTotal" in lst and "itemPending" in lst and "el-progress" in lst)
    check("列表页新建后直接跳清单页（不让人对着空列表发愣）",
          "router.push(`/regressions/${Number(saved.id)}`)" in lst)
    check("列表页空状态给下一步指引而不是「暂无数据」",
          "新建" in lst and "AI 生成" in lst)

    check("详情页分三个页签收敛信息",
          '<el-tab-pane label="基本信息"' in detail
          and "#label>回归点" in detail
          and '<el-tab-pane label="执行结论"' in detail)
    check("详情页回归点是改完即存", "updateItem" in detail and "已保存：" in detail)
    check("详情页 AI 走两段式（草稿 + 采纳）而不是一键覆盖",
          "generateDraft" in detail and "adopt" in detail and "regressionApi.generate(" not in detail)
    check("详情页采纳有追加 / 替换两档",
          "'append'" in detail and "'replace'" in detail)
    check("详情页有变更范围字段推导入口", "suggestScope" in detail)
    check("前端 API 客户端补齐三个新接口",
          all(key in api_client for key in ("suggest-scope", "generate-draft", "items/adopt")))


def main() -> int:
    workdir = pathlib.Path(tempfile.mkdtemp(prefix="aitp-regflow-"))
    server, mock_port = start_mock()
    try:
        app = build_app(workdir)
        api = Api(app)
        api.data("POST", f"{V1}/settings/ai/profiles", {
            "name": "回归流程 mock", "provider": "custom", "protocol": "openai_compat",
            "baseUrl": f"http://127.0.0.1:{mock_port}/v1", "model": "mock-regression",
            "isLocal": True, "isActive": True, "priority": 100, "timeout": 10,
        })
        ctx = seed(api, "回归流程项目", "FLOW")
        section_status(api, ctx)
        section_scope(api, ctx)
        section_two_stage(api, ctx)
        section_evidence(api, ctx)
        section_frontend()
    finally:
        server.shutdown()
        server.server_close()
        shutil.rmtree(workdir, ignore_errors=True)

    print("-" * 60)
    print(f"PASS={_passed} FAIL={_failed}")
    return 0 if _failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
