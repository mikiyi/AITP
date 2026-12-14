"""全站易用性收口门禁：状态来源、保存语义、错误态、范围切换与假入口。

    python backend/scripts/check_usability_flow.py

使用临时 SQLite 与 Flask test_client，不访问正式服务、不调用模型。后端不变量
走真实接口；前端契约检查关键交互是否仍存在，防止后续重构把修复覆盖回去。
"""

from __future__ import annotations

import pathlib
import re
import shutil
import sqlite3
import sys
import tempfile
from typing import Any, cast

cast(Any, sys.stdout).reconfigure(encoding="utf-8", errors="replace")
ROOT = pathlib.Path(__file__).resolve().parents[2]
SRC = ROOT / "frontend" / "src"
sys.path.insert(0, str(ROOT / "backend"))

from aitp.app import create_app  # noqa: E402
from aitp.config import AppConfig  # noqa: E402
from aitp.db.migrator import init_db  # noqa: E402
from aitp.errors import ErrorCode  # noqa: E402
from flask import Flask  # noqa: E402

V1 = "/api/v1"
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

    def call(self, method: str, path: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        response = self.client.open(path, method=method, json=payload)
        return cast(dict[str, Any], response.get_json(silent=True) or {})

    def data(self, method: str, path: str, payload: dict[str, Any] | None = None) -> Any:
        result = self.call(method, path, payload)
        if result.get("code") != ErrorCode.SUCCESS:
            raise AssertionError(f"{method} {path}: {result.get('code')} {result.get('message')}")
        return result.get("data")

    def expect(self, name: str, method: str, path: str, code: int,
               payload: dict[str, Any] | None = None) -> dict[str, Any]:
        result = self.call(method, path, payload)
        check(name, result.get("code") == code,
              f"code={result.get('code')} msg={result.get('message')}")
        return result


def _menu_entry_groups(menu: str) -> dict[str, str]:
    """从 MENU_NODES 取「导航入口 path -> 所属分组 key」，一级直达项分组为空串。"""
    mapping: dict[str, str] = {}
    key = ""
    for line in menu.splitlines():
        group = re.match(r"\s*key: '([\w-]+)',", line)
        if group:
            key = group.group(1)
            continue
        item = re.match(r"\s*type: 'item', path: '([^']+)',", line)
        if item:
            key = ""
            mapping[item.group(1)] = key
            continue
        entry = re.match(r"\s*\{ path: '([^']+)', title:", line)
        if entry:
            mapping[entry.group(1)] = key
    return mapping


def _routed_paths(router: str) -> set[str]:
    return set(re.findall(r"\n    path: '([^']+)',", router))


def _settings_prefix_matches_menu(router: str, menu: str) -> bool:
    """「设置」分组的入口、导航入口、路由表三处的 /settings 前缀口径必须完全一致。"""
    routed = {path for path in _routed_paths(router) if path.startswith("/settings")}
    entries = _menu_entry_groups(menu)
    grouped = {path for path, group in entries.items() if group == "settings"}
    prefixed = {path for path in entries if path.startswith("/settings")}
    return routed == grouped == prefixed


def _segment_matches(entry: str, route: str) -> bool:
    if not route.startswith(":"):
        return entry == route
    options = route[route.index("(") + 1:route.index(")")] if "(" in route else ""
    return not options or entry in options.split("|")


def _menu_entries_resolve(router: str, menu: str) -> list[str]:
    """返回导航里指向不存在路由的入口，用于兜住改路径时只改一处的漏网。"""
    routed = [path.split("/") for path in _routed_paths(router)]
    return sorted(
        path for path in _menu_entry_groups(menu)
        if not any(
            len(path.split("/")) == len(pattern)
            and all(_segment_matches(entry, route) for entry, route in zip(path.split("/"), pattern))
            for pattern in routed
        )
    )


def build_app(workdir: pathlib.Path) -> Flask:
    db_path = workdir / "usability.db"
    init_db(db_path)
    config = AppConfig(
        host="127.0.0.1", port=8791, debug=False, db_path=db_path,
        log_path=workdir / "usability.log", deploy_log_path=workdir / "deploy.log",
        secret_key_path=workdir / ".secret_key", prompts_dir=ROOT / "backend" / "prompts",
        static_dir=ROOT / "backend" / "aitp" / "static",
    )
    return create_app(config)


def section_backend(api: Api, conn: sqlite3.Connection) -> None:
    project = api.data("POST", f"{V1}/projects", {"code": "USE", "name": "易用性门禁项目"})
    pid = int(project["id"])

    bug = api.data("POST", f"{V1}/bugs", {"projectId": pid, "title": "状态来源约束"})
    bug_id = int(bug["id"])
    api.expect("缺陷编辑不能绕过状态机直接改状态", "PUT", f"{V1}/bugs/{bug_id}",
               ErrorCode.PARAM_ERROR, {"status": "resolved"})
    renamed = api.data("PUT", f"{V1}/bugs/{bug_id}", {"title": "状态来源约束（普通编辑可用）"})
    check("拒绝状态字段不影响缺陷普通字段编辑",
          renamed["title"] == "状态来源约束（普通编辑可用）", f"title={renamed.get('title')!r}")

    case = api.data("POST", f"{V1}/test-cases", {
        "projectId": pid, "title": "执行状态由轮次决定", "caseType": "functional", "priority": "P1",
    })
    case_id = int(case["id"])
    second_case = api.data("POST", f"{V1}/test-cases", {
        "projectId": pid, "title": "保持轮次执行中的第二条用例", "caseType": "functional", "priority": "P2",
    })
    second_case_id = int(second_case["id"])
    api.expect("用例资产编辑不能伪造执行状态", "PUT", f"{V1}/test-cases/{case_id}",
               ErrorCode.PARAM_ERROR, {"status": "passed"})

    scenario = api.data("POST", f"{V1}/api-scenarios", {
        "projectId": pid, "name": "停用场景", "scenarioType": "api", "status": "disabled",
        # 场景保存要求至少一步；这里只验证「停用不能执行」，步骤不会跑到
        "steps": [{"name": "占位", "type": "interface",
                   "extra": {"请求方式": "GET", "接口URL": "/health"}}],
    })
    api.expect("停用场景不能绕过页面直接执行", "POST",
               f"{V1}/api-scenarios/{int(scenario['id'])}/run?projectId={pid}",
               ErrorCode.ILLEGAL_OPERATION, {})

    impact = api.data("GET", f"{V1}/projects/{pid}/impact")
    check("删除项目前能读到真实资产影响", impact["total"] >= 3
          and any(item["key"] == "test_case" and item["count"] >= 1 for item in impact["assets"]),
          str(impact)[:220])
    api.data("DELETE", f"{V1}/projects/{pid}")
    api.expect("软删项目按不存在处理", "GET", f"{V1}/projects/{pid}", ErrorCode.RESOURCE_NOT_FOUND)
    deleted = api.data("GET", f"{V1}/projects?status=deleted&keyword=易用性门禁项目&pageSize=50")
    check("已删除项目可在专门筛选中找回",
          any(int(row["id"]) == pid and row.get("deleted") is True for row in deleted["list"]),
          str(deleted)[:220])
    restored = api.data("POST", f"{V1}/projects/{pid}/restore")
    check("误删项目可恢复且原资产仍在", int(restored["id"]) == pid
          and int(conn.execute("SELECT COUNT(*) FROM biz_test_case WHERE id = ?", (case_id,)).fetchone()[0]) == 1,
          str(restored)[:160])

    inserted = conn.execute(
        "INSERT INTO biz_knowledge_article"
        " (title, content, category, source_type, project_id, review_status, created_at, updated_at)"
        " VALUES (?, ?, 'general', 'manual', ?, 'revoked', datetime('now'), datetime('now'))",
        ("被撤销的可恢复知识", "撤销后仍应能找回", pid),
    )
    if inserted.lastrowid is None:
        raise AssertionError("插入撤销知识失败")
    revoked_id = int(inserted.lastrowid)
    conn.commit()
    normal = api.data("GET", f"{V1}/knowledge/articles?projectId={pid}&pageSize=50")
    revoked = api.data("GET", f"{V1}/knowledge/articles?projectId={pid}&scope=revoked&pageSize=50")
    check("已撤销知识不出现在默认正式库", revoked_id not in {int(row["id"]) for row in normal["list"]},
          str(normal)[:180])
    check("已撤销知识有独立恢复入口", revoked_id in {int(row["id"]) for row in revoked["list"]},
          str(revoked)[:180])
    api.data("POST", f"{V1}/knowledge/articles/{revoked_id}/restore?projectId={pid}")
    after_restore = api.data("GET", f"{V1}/knowledge/articles?projectId={pid}&pageSize=50")
    check("恢复后知识重新进入正式库", revoked_id in {int(row["id"]) for row in after_restore["list"]},
          str(after_restore)[:180])

    run = api.data("POST", f"{V1}/test-runs", {
        "projectId": pid, "name": "重复保存不得重复记账", "caseIds": [case_id, second_case_id],
    })
    run_id = int(run["id"])
    rows = api.data("GET", f"{V1}/test-runs/{run_id}/cases?projectId={pid}")
    run_case_id = int((rows.get("list") or rows)[0]["id"])
    for _ in range(2):
        api.data("PUT", f"{V1}/test-runs/{run_id}/cases/{run_case_id}?projectId={pid}", {
            "result": "passed", "actualResult": "结果一致", "remark": "同一份结果", "executedBy": "gate",
        })
    execution_count = int(conn.execute(
        "SELECT COUNT(*) FROM biz_case_execution WHERE run_case_id = ?", (run_case_id,),
    ).fetchone()[0])
    check("重复保存同一结果只记一条执行历史", execution_count == 1, f"count={execution_count}")
    api.data("POST", f"{V1}/test-runs/{run_id}/complete?projectId={pid}", {})
    api.expect("已完成轮次结果保持冻结", "PUT", f"{V1}/test-runs/{run_id}/cases/{run_case_id}?projectId={pid}",
               ErrorCode.ILLEGAL_OPERATION, {"result": "failed"})

    # 接力执行口径：关掉时第二步按缺必填阻断，打开时该必填由上游产出填充
    pair = ["testpoint_generation", "case_generation"]
    plain = api.data("POST", f"{V1}/lab/preflight", {"capabilities": pair})
    chained = api.data("POST", f"{V1}/lab/preflight", {"capabilities": pair, "chain": True})
    check("未开接力时第二步按缺必填阻断",
          "requirement" in plain["tasks"][1]["missing"], str(plain["tasks"][1]["missing"]))
    second = chained["tasks"][1]
    check("开启接力后第二步由上游产出填充",
          "requirement" in second["fromUpstream"]
          and "requirement" not in second["missing"]
          and "projectName" in second["missing"],
          str(second))

    # 功能点路由必须跟着项目走：没选项目就不做匹配，也不替用户挑一个项目
    no_project = api.data("POST", f"{V1}/lab/route", {
        "text": "支付回调重复推送导致金额翻倍", "topK": 3,
    })
    check("未选项目时不做功能点路由", not no_project.get("moduleRoutes"),
          str(no_project.get("moduleRoutes"))[:200])
    check("能力与功能点路由来源分开回传",
          no_project.get("capabilitySource") == "fallback"
          and no_project.get("moduleSource") == "none",
          str({key: no_project.get(key) for key in ("capabilitySource", "moduleSource")}))

    # 跨项目归属：别的项目的功能点不能出现在当前项目的候选里，也不能被带进执行
    from aitp.repositories.module_repo import (  # noqa: PLC0415
        ModuleCapabilityRepository,
        ModuleRepository,
    )

    other_project = api.data("POST", f"{V1}/projects", {
        "code": "UF-FOREIGN", "name": "易用性门禁-另一个项目",
    })
    foreign_module = int(ModuleRepository(conn).create_node(
        int(other_project["id"]), "支付回调",
    ))
    conn.commit()
    routed = api.data("POST", f"{V1}/lab/route", {
        "text": "支付回调重复推送导致金额翻倍", "projectId": pid, "topK": 3,
    })
    check("功能点候选只来自当前项目",
          all(int(item["moduleId"]) != foreign_module for item in routed.get("moduleRoutes") or []),
          str(routed.get("moduleRoutes"))[:200])
    cross = api.data("POST", f"{V1}/lab/preflight", {
        "capabilities": ["bug_analysis"], "moduleId": foreign_module, "projectId": pid,
    })
    check("跨项目功能点在预检阶段被阻断",
          any("不属于当前项目" in item for item in cross.get("blockers") or []),
          str(cross.get("blockers"))[:220])
    api.expect("跨项目功能点不能带进顺序执行", "POST", f"{V1}/lab/composite/run",
               ErrorCode.ILLEGAL_OPERATION, {
                   "projectId": pid,
                   "moduleId": foreign_module,
                   "steps": [{
                       "capability": "bug_analysis",
                       "variables": {
                           "bugTitle": "支付回调重复推送", "bugDescription": "重复入账",
                           "reproSteps": "重复推送", "expectedResult": "只入账一次",
                           "actualResult": "入账两次",
                       },
                   }],
               })

    # 辅助任务不因功能点未启用被整条阻断：只降级成提示
    disabled_module = int(ModuleRepository(conn).create_node(pid, "未开能力的功能点"))
    ModuleCapabilityRepository(conn).set_binding(disabled_module, "case_generation", enabled=False)
    ModuleCapabilityRepository(conn).set_binding(disabled_module, "bug_analysis", enabled=False)
    conn.commit()
    aux = api.data("POST", f"{V1}/lab/preflight", {
        "capabilities": ["case_generation", "bug_analysis"],
        "variables": {
            "requirement": "支付回调重复推送要保证只入账一次",
            "projectName": "易用性门禁项目",
            "bugTitle": "支付回调重复推送导致金额翻倍",
            "bugDescription": "支付回调收到两次相同推送",
            "reproSteps": "1. 触发支付回调 2. 重复推送同一条报文",
            "expectedResult": "只入账一次",
            "actualResult": "入账两次",
        },
        "moduleId": disabled_module,
        "projectId": pid,
    })
    primary_task, aux_task = aux["tasks"][0], aux["tasks"][1]
    check("功能点未启用能力时主任务被阻断",
          any("未启用" in item or "已停用" in item for item in primary_task["blockers"]),
          str(primary_task)[:240])
    # 「没有可用模型」是全局前提，任何任务都会带，不算这条降级口径的一部分
    aux_blockers = [item for item in aux_task["blockers"] if "没有可用的 AI 模型" not in item]
    check("辅助任务只降级为提示不阻断整条计划",
          not aux_blockers
          and any("辅助任务仅提示" in item for item in aux_task["warnings"]),
          str(aux_task)[:240])


def section_frontend() -> None:
    def source(relative: str) -> str:
        path = SRC / relative
        check(f"前端文件存在：{relative}", path.is_file(), str(path))
        return path.read_text(encoding="utf-8") if path.is_file() else ""

    run = source("views/execution/TestRunDetailView.vue")
    check("轮次批量修改明确标记为本地草稿", "仅本地" in run and "dirtyIds" in run)
    check("轮次完成前先保存草稿", "if (dirtyCount && !(await saveAll())) return" in run
          and run.find("if (dirtyCount && !(await saveAll())) return") < run.find("testRunApi.complete"))
    check("轮次完成后结果控件锁定", run.count("run.status === 'completed'") >= 3, run[:2500])
    check("轮次摘要可筛选且有待处理组合", "'pending'" in run and "summary-item--filter" in run)

    bugs = source("views/bugs/BugListView.vue")
    check("缺陷编辑不再提供假状态下拉", 'v-model="form.status"' not in bugs)
    bug_detail = source("views/bugs/BugDetailView.vue")
    check("缺陷加载失败与不存在分开呈现", "loadError" in bug_detail and "加载失败不代表缺陷不存在" in bug_detail)
    cases = source("views/cases/CaseListView.vue")
    check("用例列表不再允许直接编辑执行状态", 'v-model="form.status"' not in cases)
    case_detail = source("views/cases/CaseDetailView.vue")
    check("用例详情支持刷新与参数切换", "watch(caseId" in case_detail and "async function load()" in case_detail)
    bug_detail = source("views/bugs/BugDetailView.vue")
    report_detail = source("views/reports/ReportDetailView.vue")
    check("缺陷详情支持路由参数切换", "watch(() => route.params.id" in bug_detail)
    check("报告详情支持路由参数切换", "watch(() => route.params.id" in report_detail)
    for relative, id_name in (
        ("views/cases/CaseDetailView.vue", "caseId"),
        ("views/bugs/BugDetailView.vue", "bugId"),
        ("views/reports/ReportDetailView.vue", "reportId"),
    ):
        text = source(relative)
        check(f"详情页拒绝无效路由 id：{relative}",
              "Number(route.params.id)" in text
              and "Number.isInteger(id) && id > 0 ? id : 0" in text
              and f"const {id_name} = computed" in text
              and (f"if (!{id_name}.value)" in text or "if (!id)" in text),
              "路由参数清空时不得把 undefined 转成 NaN 后继续请求详情接口")
    check("报告统计接口同样拒绝无效路由 id",
          "async function loadStats()" in report_detail
          and "reportApi.stats(id)" in report_detail
          and "if (!id)" in report_detail[report_detail.find("async function loadStats()"):],
          "报告详情与统计接口都必须在发请求前校验正整数 id")

    for relative in (
        "views/bugs/BugListView.vue", "views/sql/SqlAnalysisListView.vue",
        "views/knowledge/KnowledgeView.vue", "views/reports/ReportDetailView.vue",
        "views/lab/PromptLibraryView.vue", "views/eval/EvalView.vue",
    ):
        text = source(relative)
        check(f"未保存关闭保护已接入：{relative}", "useDirtyGuard" in text and "confirmDiscard" in text,
              text[-1800:])

    report = source("views/reports/ReportDetailView.vue")
    check("报告加载失败与不存在分开呈现", "loadError" in report and "加载失败不代表报告不存在" in report)
    scenario = source("views/automation/ApiScenarioView.vue")
    check("停用场景按钮禁用并解释原因", ':disabled="row.status === \'disabled\'"' in scenario
          and "场景已停用，请先启用后再执行" in scenario)
    scripts = source("views/automation/DbScriptView.vue")
    check("数据库脚本页说明非关系库语法而非假入口",
          "MongoDB" in scripts and "InfluxQL" in scripts and "Redis 每行一条命令" in scripts
          and 'value="nonrelational" disabled' not in scripts and "暂不支持脚本管理" not in scripts)
    check("只读 SQL 执行按钮如实标注", "只读" in scripts)

    # 第三批产品完整性：入口与口径必须与后端真实能力对应
    samples_panel = source("views/lab/TestDataSamplesPanel.vue")
    check("清理过期前先预览并二次确认",
          "cleanupPreview" in samples_panel and "确认清理" in samples_panel)
    retention_view = source("views/settings/RetentionSettingsView.vue")
    check("归档包裹提供还原入口", "restoreBundle" in retention_view and "还原" in retention_view)
    matrix_view = source("views/execution/ExecutionMatrixDetailView.vue")
    check("矩阵对比禁用给出原因",
          "compareTip" in matrix_view and "el-tooltip" in matrix_view)
    case_detail = source("views/cases/CaseDetailView.vue")
    check("用例详情提供执行证据入口",
          "EvidenceDrawer" in case_detail and "查看执行证据" in case_detail)
    report_list = source("views/reports/ReportListView.vue")
    check("报告生成可选章节模板", "章节模板" in report_list and "templateId" in report_list)
    trace_view = source("views/execution/TraceabilityView.vue")
    check("追溯页提供功能点覆盖入口",
          "功能点覆盖" in trace_view and "traceabilityApi.modules" in trace_view)
    env_view = source("views/settings/EnvironmentSettingsView.vue")
    check("环境 DB 类型标注检查点支持范围",
          "检查点查询支持" in env_view and "Elasticsearch、Cassandra、InfluxDB" in env_view
          and "MongoDB 与 Redis" in env_view)

    # 第四批体验：防丢输入、失败态、截断提示、时间格式与分页
    for view in ("views/projects/ProjectListView.vue",
                 "views/requirements/RequirementListView.vue",
                 "views/reports/ReportListView.vue",
                 "views/settings/AiSettingsView.vue"):
        src = source(view)
        check(f"弹窗关闭前有未保存确认：{view}",
              "before-close" in src and "confirmDiscard" in src)
    attachment = source("components/AttachmentManager.vue")
    check("附件加载失败保留旧列表并提供重试",
          "loadError" in attachment and "重试" in attachment)
    check("环境清单区分加载失败与空态",
          'v-loading="loading"' in env_view and "环境清单加载失败" in env_view)
    validation_view = source("views/workbench/ValidationView.vue")
    check("验证案例超量有截断提示", "仅展示最近 100 条案例" in validation_view)
    check("验证案例删除二次确认",
          "ElMessageBox.confirm" in validation_view and "删除后不可恢复" in validation_view)
    heal_view = source("views/automation/UiHealEventView.vue")
    check("自愈事件超量有截断提示", "仅展示最近 100 条事件" in heal_view)
    fix_view = source("views/fix-suggestions/FixSuggestionListView.vue")
    check("修复建议加载失败显式提示", "loadError" in fix_view and "加载失败：" in fix_view)
    app_store_src = source("stores/app.ts")
    switcher = source("components/ProjectSwitcher.vue")
    check("项目加载失败可重试且不误报空项目",
          "projectLoadFailed" in app_store_src and "项目加载失败，点击重试" in switcher)
    for view in ("views/bugs/BugListView.vue",
                 "views/automation/UiHealEventView.vue",
                 "views/settings/McpSettingsView.vue",
                 "views/fix-suggestions/FixSuggestionListView.vue"):
        check(f"时间展示走统一格式：{view}", "dateTimeText" in source(view))
    for view in ("views/execution/ExecutionMatrixListView.vue",
                 "views/exploratory/ExploratoryListView.vue",
                 "views/settings/DocTemplateSettingsView.vue"):
        check(f"列表分页支持每页条数：{view}", "page-sizes" in source(view))

    # 第五批 P0：Web 场景校验、看板回写主键、入池项目归属
    scenario_view = source("views/automation/ApiScenarioView.vue")
    check("Web 场景保存支持浏览器动作",
          "s.type === 'browser'" in scenario_view
          and "s.action !== 'type'" in scenario_view
          and "step.action === 'type'" in scenario_view)
    plan_overview = source("views/execution/PlanOverviewPanel.vue")
    check("计划看板拖拽按轮次用例 id 回写",
          "recordCase(kanbanRunId.value, item.id" in plan_overview)
    knowledge_view_src = source("views/knowledge/KnowledgeView.vue")
    add_dialog = source("components/AddToKnowledgeDialog.vue")
    check("手工录入与通用入池带当前项目",
          "projectId: appStore.currentProjectId" in knowledge_view_src
          and "projectId: appStore.currentProjectId" in add_dialog)

    eval_view = source("views/eval/EvalView.vue")
    eval_constants = source("constants/eval.ts")
    check("评测差值按指标方向着色", "deltaClass" in eval_view
          and ("direction" in eval_view or "lowerIsBetter" in eval_view or "metricDirection" in eval_view)
          and ("lower" in eval_constants or "direction" in eval_constants), eval_view[-4000:])
    check("评测详情关闭后恢复评测集与页签深链",
          "routeEval.query.suiteId" in eval_view
          and "function evalContextQuery" in eval_view
          and "runDetail.value?.run.suiteId" in eval_view
          and "await routerEval.replace({ path: '/evals', query: evalContextQuery() })" in eval_view
          and "runDetailVisible.value = false" in eval_view,
          "跑批详情关闭或刷新后必须保留所属评测集和原页签")
    eval_bar = source("components/EvalSuiteBar.vue")
    check("评测页签主操作与返回按钮同栏且有按钮底纹",
          'class="eval-context-actions"' in eval_bar
          and 'type="primary" plain @click="emit(\'back\')"' in eval_bar
          and '<slot name="actions" />' in eval_bar
          and eval_view.count('<template #actions>') == 3
          and all(label in eval_view for label in ("新增用例", "发起跑批", "新建门禁")),
          "用例/跑批/门禁主操作必须放在返回按钮右侧，返回按钮不能再用 link 文字")
    ai_settings = source("views/settings/AiSettingsView.vue")
    check("评测配置返回按钮文案准确且纯色填充",
          '<el-button type="primary" @click="backToEval">返回AI评测</el-button>' in ai_settings
          and "ArrowLeft" not in ai_settings,
          "返回按钮必须叫返回AI评测，不能有尖括号图标且必须使用纯色主按钮")
    pipeline = source("views/lab/PipelineView.vue")
    check("流水线重跑前清除旧成功结果", "result.value = null" in pipeline)
    confirm_at = pipeline.find("重新生成步骤")
    check("重新生成步骤前先确认覆盖", confirm_at >= 0
          and pipeline.find("steps.value = []", confirm_at) > confirm_at,
          "已有步骤时直接 steps=[] 会静默丢掉用户配置，必须先弹确认")
    smart = source("components/SmartEntry.vue")
    check("按计划执行禁用时就地说明原因", "smart-entry__plan-blocked" in smart
          and "blockedReason" in smart and "localizedNote(item)" in smart,
          "disabled 按钮不触发 click，原因必须挂在按钮旁并换成中文标签")
    check("功能点归属卡片只切换不跳转", "selectModule(item.moduleId)" in smart
          and '@click="openModule(item)"' not in smart
          and "query.moduleId = String(selectedModuleId.value)" in smart,
          "点归属卡片应改计划归属，跳转会让用户以为已选中")
    check("切换项目后清空旧计划与归属", "resetAnalysis()" in smart
          and "currentProjectId" in smart and "clearLabSnapshot" in smart,
          "切项目后旧功能点归属属于上一个项目，继续执行会落错项目")
    check("路由来源对用户可见", "模型判断" in smart and "关键词兜底" in smart
          and "sourceTag" in smart,
          "模型判断与关键词兜底的可信度不同，用户必须看得出来")
    check("未选项目时不谎称没匹配到", "moduleEmptyHint" in smart
          and "未选择项目，未做功能点匹配" in smart,
          "没做匹配和没匹配到是两件事，不能共用一句话")
    fix = source("views/fix-suggestions/FixSuggestionListView.vue")
    bug_editor = source("views/bugs/BugListView.vue")
    check("修复建议的采纳动作有真实异常处理", "fixSuggestionApi.adopt" in fix
          and "actionError" in fix and "suggestionId" in bug_editor and "sourceRef" in bug_editor)

    router = source("router/index.ts")
    check("SQL 分析详情可分享", "path: '/sql-analyses/:id'" in router)
    check("修复建议详情可分享", "path: '/fix-suggestions/:id'" in router)
    check("评测跑批详情可分享", "path: '/evals/runs/:id'" in router)
    check("操作日志路由不再挂 /settings 前缀", "path: '/audit-logs'" in router
          and "path: '/settings'," not in router
          and "meta: { title: '操作日志'" in router,
          "操作日志属数据治理域，不能再占用 /settings 根路径")
    settings_log = source("views/settings/SettingsView.vue")
    check("操作日志页面不再自称设置总览", "操作日志" in settings_log and "设置总览" not in settings_log)
    exec_tabs = source("router/subnav.ts")
    check("执行环境子页签指向真实路由", all(
        f"path: '{path}', label: '{label}'" in exec_tabs
        for path, label in (
            ("/environments", "测试环境"),
            ("/environments/automation", "自动化"),
            ("/environments/performance", "性能"),
            ("/environments/exploratory", "探索性"),
        )
    ), "测试环境、自动化、性能与探索性必须保持 /environments 下的各自真实路由")
    check("/settings 前缀与「设置」分组一一对应", _settings_prefix_matches_menu(router, source("router/menu.ts")),
          "挂在其他导航分组下的页面不得用 /settings 前缀，设置组内页面必须用 /settings 前缀")
    dangling = _menu_entries_resolve(router, source("router/menu.ts"))
    check("导航入口全部命中真实路由", not dangling,
          f"侧栏点了会 404 的入口：{dangling}")
    precheck = (ROOT / "backend/aitp/services/execution_precheck_service.py").read_text(encoding="utf-8")
    check("执行预检指向真实测试环境与登录态入口",
          "执行与探索 → 执行环境 → 测试环境" in precheck
          and "登录态档案" in precheck and "导入登录态" in precheck,
          "缺环境或缺登录态时必须给出可照做的真实导航与按钮名")
    for relative in (
        "views/settings/AutomationSettingsView.vue",
        "views/settings/BackupSettingsView.vue",
        "views/exploratory/ExploratorySettingsView.vue",
        "views/settings/AssertionRuleSettingsView.vue",
        "views/settings/CiNotificationView.vue",
        "views/settings/DocTemplateSettingsView.vue",
        "views/settings/EnvironmentSettingsView.vue",
        "views/settings/HomeCardSettingsView.vue",
        "views/settings/McpSettingsView.vue",
        "views/settings/PerformanceSettingsView.vue",
        "views/settings/RetentionSettingsView.vue",
    ):
        text = source(relative)
        check(f"设置子页返回使用浏览器历史：{relative}",
              '@click="router.back()">返回</el-button>' in text
              and "router.push('/audit-logs')" not in text,
              "返回按钮不能再去操作日志页")
    home = source("views/workbench/HomeView.vue")
    check("首页近期记录可下钻", "router.push" in home
          and ("report-detail" in home or "lab-session-detail" in home or "/test-runs/" in home))

    knowledge = source("views/knowledge/KnowledgeView.vue")
    check("知识库提供已撤销恢复范围", 'value="revoked"' in knowledge and "恢复" in knowledge)
    knowledge_versions = source("views/knowledge/KnowledgeVersionView.vue")
    check("知识版本审核有确认与驳回原因", "ElMessageBox.confirm" in knowledge_versions
          and "ElMessageBox.prompt" in knowledge_versions)
    validation = source("views/workbench/ValidationView.vue")
    check("全量验证能查看逐条失败证据", "failedRuns" in validation and "实际 / 差异" in validation)
    check("上次结果标签可回看完整比对数据",
          "last-result-tag" in validation and "showLastResult" in validation
          and "上次运行结果" in validation and "运行输出" in validation,
          "点通过/不通过要打开落库的上次结果，含输出与差异")
    exploratory = source("views/exploratory/ExploratoryDetailView.vue")
    check("探索证据图片可预览", "el-image" in exploratory and "preview-src-list" in exploratory)

    projects = source("views/projects/ProjectListView.vue")
    check("项目删除前展示资产影响", "/impact" in projects and "删除影响确认" in projects)
    check("已删除项目有可见恢复入口", 'value: \'deleted\'' in projects
          and "projectApi.restore" in projects and "已删除（可恢复）" in projects)
    badge_store = source("stores/badges.ts")
    layout = source("layouts/AppLayout.vue")
    # 持久分区集合会随业务扩（如 ui_heal 待确认事件），只断言 knowledge/todos 仍是
    # 「进入页面不清零」的成员，不再把整个 Set 字面量写死成精确匹配。
    persistent_match = re.search(r"PERSISTENT_SECTIONS\s*=\s*new Set\(\[([^\]]*)\]\)", badge_store)
    persistent_members = persistent_match.group(1) if persistent_match else ""
    check("任务角标使用全量实时计数且进入页面不清零",
          "'/todos': 'todos'" in badge_store
          and persistent_match is not None
          and "'knowledge'" in persistent_members
          and "'todos'" in persistent_members
          and "function isOverdue" in badge_store,
          "待办是实时状态，不能走进入页面清零的未读累加")
    check("任务中心同时覆盖折叠分组与展开子项角标",
          "!appStore.isSidebarExpanded && groupBadgeCount(node)" in layout
          and 'data-badge-section="todos"' in layout
          and "badgeStore.countOf(child.path)" in layout
          and "menu-badge--group" in layout,
          "折叠态显示在任务中心图标旁，展开态显示在我的待办右侧")
    check("任务角标按逾期切换深红与深蓝",
          "menu-badge--overdue" in layout and "menu-badge--active" in layout
          and "#b42318" in layout and "#175cd3" in layout,
          "有逾期用深红，无逾期仅有未完成任务用深蓝")
    todos = source("views/todos/TodoView.vue")
    check("待办变化后立即刷新导航角标",
          "useBadgeStore" in todos and "void badgeStore.load()" in todos,
          "新增、完成、取消或删除后不能等轮询才更新")
    check("删除父任务提示连带子任务", "childCount" in todos and "子任务" in todos)
    requirements = source("views/requirements/RequirementListView.vue")
    check("需求重新拆分前清空旧结果", "importResult.value = null" in requirements and "旧文档结果已清空" in requirements)
    insights = source("views/insights/InsightView.vue")
    check("项目切换时清空旧洞察选择", "currentProjectId" in insights and "watch" in insights)
    matrix = source("views/execution/ExecutionMatrixDetailView.vue")
    matrix_service = (ROOT / "backend/aitp/services/execution_matrix_service.py").read_text(encoding="utf-8")
    check("执行矩阵失败不再显示绿色完成", "failed" in matrix.lower()
          and '"quality": quality' in matrix_service
          and "MATRIX_QUALITY_LABELS[quality]" in matrix_service
          and 'quality === \'failed\'' in matrix)
    tasks = source("views/tasks/TaskCenterView.vue")
    check("任务队列统计不局限当前分页", "stats.value.queued" in tasks
          and "stats.value.running" in tasks and "hasActive.value" in tasks)
    check("任务队列支持 taskId 深链恢复", "route.query.taskId" in tasks
          and "taskApi.get(id)" in tasks and "detailVisible.value = true" in tasks)

    for relative, tokens in (
        ("views/settings/PerformanceSettingsView.vue",
         ("configLoadVersion", ':disabled="configLoading"', "if (activatedOnce)")),
        ("views/settings/AutomationSettingsView.vue",
         ("configLoadVersion", ':disabled="configLoading"', "if (activatedOnce)")),
        ("views/settings/HomeCardSettingsView.vue",
         ("loadVersion", "editingLocked", "if (activatedOnce)")),
        ("views/settings/AiSettingsView.vue",
         ("aiConfigLoadVersion", "costLoadVersion", ':disabled="aiConfigLoading"',
          ':disabled="costLoading"', "if (activatedOnce)")),
        ("views/settings/CiNotificationView.vue", ("if (activatedOnce)",)),
    ):
        text = source(relative)
        check(f"设置页避免重复或过期加载覆盖：{relative}", all(token in text for token in tokens),
              text[-1600:])


def main() -> int:
    workdir = pathlib.Path(tempfile.mkdtemp(prefix="aitp-usability-"))
    try:
        app = build_app(workdir)
        conn = sqlite3.connect(workdir / "usability.db")
        conn.row_factory = sqlite3.Row
        try:
            section_backend(Api(app), conn)
        finally:
            conn.close()
        section_frontend()
    finally:
        shutil.rmtree(workdir, ignore_errors=True)
    print("-" * 60)
    print(f"PASS={_passed} FAIL={_failed}")
    return 0 if _failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
