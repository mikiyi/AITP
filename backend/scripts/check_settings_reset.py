"""设置页「恢复默认」验收脚本（P0 六个整页/分组点位）。

覆盖：
- MCP 服务：四个开关 + 调用限流一顿改乱后，恢复默认回到「全部关闭 + 120 次/分」；
- 性能测试管理：JMeter 根目录/参数/负载模型/并发上限/失败转缺陷档位删键后回落默认；
- 自动化管理：解释器组与 App 框架组各自独立恢复，互不牵连；
- 数据备份：自动备份计划（is_system=1 行）也能恢复成每天 02:00 / 保留 7 份；
- 数据留存：九类天数/动作 + 启动自动清理回到内置默认（天数 0、动作 archive）；
- AI 成本预算：日/月软阈值、告警比例、单次 token 上限回到 0/0/80/0；
- 未知范围被拒、重复恢复返回空列表、恢复动作写审计。

    python backend/scripts/check_settings_reset.py

输出逐条 [PASS]/[FAIL]，FAIL>0 时退出码为 1。
"""

from __future__ import annotations

import json
import pathlib
import shutil
import sqlite3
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

    def data(self, method: str, path: str, payload: JsonDict | None = None,
             **kwargs: Any) -> Any:
        _, body = self.call(method, path, payload, **kwargs)
        if body.get("code") != ErrorCode.SUCCESS:
            raise AssertionError(
                f"{method} {path} 期望成功，实际 code={body.get('code')} msg={body.get('message')}"
            )
        return body.get("data")

    def code(self, method: str, path: str, payload: JsonDict | None = None) -> Any:
        _, body = self.call(method, path, payload)
        return body.get("code")


def build_app(workdir: pathlib.Path) -> Flask:
    db_path = workdir / "check_reset.db"
    init_db(db_path)
    cfg = AppConfig(
        host="127.0.0.1",
        port=8760,
        debug=False,
        db_path=db_path,
        log_path=workdir / "check_reset.log",
        deploy_log_path=workdir / "deploy.log",
        secret_key_path=workdir / ".secret_key",
        prompts_dir=ROOT / "backend" / "prompts",
        static_dir=ROOT / "backend" / "aitp" / "static",
    )
    return create_app(cfg)


def config_map(api: Api) -> dict[str, str]:
    return {str(row["key"]): str(row.get("value") or "")
            for row in api.data("GET", "/api/v1/settings/config")}


def last_config_audit(db_path: pathlib.Path) -> JsonDict:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        row = conn.execute(
            "SELECT action, resource_type, detail_json FROM sys_audit_log "
            "WHERE action = 'config' ORDER BY id DESC LIMIT 1"
        ).fetchone()
        return dict(row) if row else {}
    finally:
        conn.close()


def test_unknown_scope(api: Api) -> None:
    """未知范围必须被拒，不能变成「删任意配置」的通用入口。"""
    code = api.code("POST", "/api/v1/settings/reset/not-a-scope")
    check("未知恢复范围被拒绝", code == ErrorCode.PARAM_ERROR, f"code={code}")


def test_mcp(api: Api, db_path: pathlib.Path) -> None:
    api.data("PUT", "/api/v1/settings/mcp", {
        "enabled": True,
        "allowWrite": True,
        "allowExecute": True,
        "allowProductionExecute": True,
        "rateLimitPerMin": 6,
    })
    before = api.data("GET", "/api/v1/settings/mcp")
    check("MCP 改乱后生效", before["enabled"] and before["rateLimitPerMin"] == 6,
          f"enabled={before.get('enabled')} rate={before.get('rateLimitPerMin')}")

    result = api.data("POST", "/api/v1/settings/reset/mcp", {})
    check("MCP 恢复默认返回被删键", "mcp.enabled" in result["removed"], str(result["removed"]))

    after = api.data("GET", "/api/v1/settings/mcp")
    check("MCP 开放服务回落到关闭", after["enabled"] is False, str(after.get("enabled")))
    check("MCP 写入/执行/生产执行一并收回",
          not after["allowWrite"] and not after["allowExecute"]
          and not after["allowProductionExecute"], str(after))
    check("MCP 限流回落到 120", after["rateLimitPerMin"] == 120, str(after["rateLimitPerMin"]))

    again = api.data("POST", "/api/v1/settings/reset/mcp", {})
    check("重复恢复默认返回空列表", again["removed"] == [], str(again["removed"]))
    audit_row = last_config_audit(db_path)
    detail = json.loads(audit_row.get("detail_json") or "{}")
    check("恢复默认写审计且带范围", detail.get("scope") == "mcp", str(detail))


def test_performance(api: Api) -> None:
    api.data("PUT", "/api/v1/settings/config", {"items": [
        {"key": "performance.jmeter.home", "value": "D:/tools/jmeter", "valueType": "string"},
        {"key": "performance.jmeter.args", "value": "-Jx=1", "valueType": "string"},
        {"key": "performance.load_model", "value": '{"threads":9}', "valueType": "json"},
        {"key": "task.queue.concurrency", "value": "5", "valueType": "number"},
        {"key": "automation.auto_bug_mode", "value": "off", "valueType": "string"},
        {"key": "automation.auto_bug", "value": "false", "valueType": "boolean"},
    ]})
    result = api.data("POST", "/api/v1/settings/reset/performance", {})
    check("性能页恢复默认删掉 6 个键", len(result["removed"]) == 6, str(result["removed"]))
    left = config_map(api)
    missing = [key for key in (
        "performance.jmeter.home", "performance.jmeter.args", "performance.load_model",
        "task.queue.concurrency", "automation.auto_bug",
    ) if key in left]
    check("性能页配置键全部回落默认", missing == [], str(missing))
    check("失败转缺陷写回「待审」默认档而不是关闭",
          left.get("automation.auto_bug_mode") == "review", str(left.get("automation.auto_bug_mode")))


def test_automation_groups(api: Api) -> None:
    api.data("PUT", "/api/v1/settings/config", {"items": [
        {"key": "automation.python.interpreter", "value": "/opt/py3", "valueType": "string"},
        {"key": "automation.python.timeout", "value": "42", "valueType": "number"},
        {"key": "automation.appium.command", "value": "/opt/appium", "valueType": "string"},
        {"key": "automation.appium.server", "value": "http://10.0.0.2:4723", "valueType": "string"},
        {"key": "automation.adb.command", "value": "/opt/adb", "valueType": "string"},
        {"key": "automation.hdc.command", "value": "/opt/hdc", "valueType": "string"},
    ]})
    result = api.data("POST", "/api/v1/settings/reset/automation-python", {})
    check("解释器组只删自己的 2 个键", len(result["removed"]) == 2, str(result["removed"]))
    left = config_map(api)
    check("解释器组恢复后 App 框架配置不受影响",
          "automation.appium.command" in left and "automation.python.interpreter" not in left,
          str(sorted(left)))

    result = api.data("POST", "/api/v1/settings/reset/automation-app", {})
    check("App 框架组恢复删掉 4 个键", len(result["removed"]) == 4, str(result["removed"]))
    left = config_map(api)
    check("App 框架组恢复后无残留",
          not any(key.startswith("automation.appium") or key in (
              "automation.adb.command", "automation.hdc.command") for key in left),
          str(sorted(left)))


def test_backup_auto(api: Api, db_path: pathlib.Path) -> None:
    api.data("PUT", "/api/v1/settings/backups/auto", {
        "enabled": False,
        "frequency": "weekly",
        "time": "03:30",
        "weekday": 5,
        "retention": 30,
        "minFreeMb": 1024,
    })
    plan = api.data("GET", "/api/v1/settings/backups")["auto"]
    check("自动备份计划改乱后生效",
          plan["frequency"] == "weekly" and plan["retention"] == 30, str(plan))

    result = api.data("POST", "/api/v1/settings/reset/backup-auto", {})
    check("自动备份恢复默认删掉 is_system 计划键",
          "backup.auto.enabled" in result["removed"], str(result["removed"]))
    after = api.data("GET", "/api/v1/settings/backups")["auto"]
    check("自动备份回到每天 02:00",
          after["enabled"] is True and after["frequency"] == "daily" and after["time"] == "02:00",
          str(after))
    check("自动备份保留份数回到 7",
          after["retention"] == 7 and after["minFreeMb"] == 512 and after["weekday"] == 1,
          str(after))

    conn = sqlite3.connect(db_path)
    try:
        row = conn.execute(
            "SELECT COUNT(*) FROM sys_config WHERE config_key = 'backup.auto.enabled'"
        ).fetchone()
    finally:
        conn.close()
    check("计划键确实从库里删除（不是写回默认值）", int(row[0]) == 0, str(row))


def test_retention(api: Api) -> None:
    api.data("PUT", "/api/v1/retention/settings", {
        "autoCleanup": False,
        "items": [
            {"dataType": "test_run", "days": 30, "action": "delete"},
            {"dataType": "eval_result", "days": 5, "action": "summary"},
        ],
    })
    result = api.data("POST", "/api/v1/settings/reset/retention", {})
    removed = result["removed"]
    check("留存恢复默认覆盖改过的天数/动作/自动清理",
          {"retention.test_run.days", "retention.test_run.action",
           "retention.eval_result.days", "retention.eval_result.action",
           "retention.cleanup.auto"} <= set(removed), str(removed))
    after = api.data("GET", "/api/v1/retention/settings")
    items = {item["dataType"]: item for item in after["items"]}
    check("留存天数回落到 0（评测结果 90）",
          items["test_run"]["days"] == 0 and items["eval_result"]["days"] == 90,
          f"test_run={items['test_run']['days']} eval={items['eval_result']['days']}")
    check("留存动作回落到归档",
          items["test_run"]["action"] == "archive"
          and items["eval_result"]["action"] == "archive",
          f"test_run={items['test_run']['action']} eval={items['eval_result']['action']}")
    check("启动自动清理回落到开启", after["autoCleanup"] is True, str(after["autoCleanup"]))


def test_ai_budget(api: Api) -> None:
    api.data("PUT", "/api/v1/lab/cost/budget", {
        "dailyMicros": 5_000_000,
        "monthlyMicros": 50_000_000,
        "warnRatio": 95,
        "callTokens": 4096,
    })
    before = api.data("GET", "/api/v1/lab/cost/budget")["budget"]
    check("预算改乱后生效", before["warnRatio"] == 95, str(before))

    result = api.data("POST", "/api/v1/settings/reset/ai-budget", {})
    check("预算恢复默认删掉 4 个键", len(result["removed"]) == 4, str(result["removed"]))
    after = api.data("GET", "/api/v1/lab/cost/budget")["budget"]
    check("预算软阈值回落到 0",
          after["dailyYuan"] == 0 and after["monthlyYuan"] == 0, str(after))
    check("告警比例回落到 80", after["warnRatio"] == 80, str(after["warnRatio"]))
    check("单次 token 上限回落到 0", after["callTokens"] == 0, str(after["callTokens"]))


def test_ai_call_params(api: Api, db_path: pathlib.Path) -> None:
    """P1 A2：自动降级 + 默认超时整组恢复。"""
    api.data("PUT", "/api/v1/settings/config", {"items": [
        {"key": "ai.degrade.enabled", "value": "false", "valueType": "bool"},
        {"key": "ai.timeout.default", "value": "120", "valueType": "int"},
    ]})
    result = api.data("POST", "/api/v1/settings/reset/ai-call-params", {})
    check("AI 调用参数恢复默认删掉 2 个键", len(result["removed"]) == 2, str(result["removed"]))
    left = config_map(api)
    check("自动降级与默认超时均回落后端默认",
          "ai.degrade.enabled" not in left and "ai.timeout.default" not in left,
          str(sorted(left)))
    detail = json.loads(last_config_audit(db_path).get("detail_json") or "{}")
    check("调用参数恢复默认写审计且带范围与键名",
          detail.get("scope") == "ai-call-params"
          and set(detail.get("keys") or []) == {"ai.degrade.enabled", "ai.timeout.default"},
          str(detail))


def test_ai_mask(api: Api, db_path: pathlib.Path) -> None:
    """P0 A6：外发脱敏总开关单项恢复（规则集不动）。"""
    api.data("PUT", "/api/v1/settings/config", {"items": [
        {"key": "ai.mask.enabled", "value": "false", "valueType": "bool"},
    ]})
    check("脱敏总开关改乱后生效",
          api.data("GET", "/api/v1/settings/mask-rules")["enabled"] is False)
    result = api.data("POST", "/api/v1/settings/reset/ai-mask", {})
    check("外发脱敏总开关恢复默认删掉 1 个键",
          result["removed"] == ["ai.mask.enabled"], str(result["removed"]))
    check("脱敏总开关回落到开启",
          api.data("GET", "/api/v1/settings/mask-rules")["enabled"] is True)
    detail = json.loads(last_config_audit(db_path).get("detail_json") or "{}")
    check("脱敏总开关恢复默认写审计且带范围", detail.get("scope") == "ai-mask", str(detail))


def test_ai_embedding(api: Api) -> None:
    """P1 A1：嵌入模型四项整组恢复，状态接口随后回落「未启用」。"""
    api.data("PUT", "/api/v1/settings/config", {"items": [
        {"key": "ai.embedding.protocol", "value": "openai_compat", "valueType": "string"},
        {"key": "ai.embedding.baseUrl", "value": "http://10.0.0.9:11434", "valueType": "string"},
        {"key": "ai.embedding.model", "value": "nomic-embed-text", "valueType": "string"},
        {"key": "ai.embedding.enabled", "value": "1", "valueType": "bool"},
    ]})
    result = api.data("POST", "/api/v1/settings/reset/ai-embedding", {})
    check("嵌入模型恢复默认删掉 4 个键", len(result["removed"]) == 4, str(result["removed"]))
    status = api.data("GET", "/api/v1/knowledge/embedding/status")["embedding"]
    check("嵌入协议回落到 ollama_native 且未启用",
          status["protocol"] == "ollama_native" and status["enabled"] is False,
          str(status))
    check("嵌入模型与地址回落到空", not status["model"] and not status["baseUrl"], str(status))
    # 回归：地址被删空后，前端要靠这个建议值回填表单，否则「拉取模型列表」直接报未配置地址
    check("恢复默认后带出本机默认地址建议值",
          status.get("defaultBaseUrl") == "http://127.0.0.1:11434", str(status))

    # 能力矩阵：三类能力由后端统一汇总，向量能力必须与嵌入状态同源
    caps = api.data("GET", "/api/v1/settings/ai/status")["capabilities"]
    check("能力矩阵下发对话/图片理解/向量三类",
          set(caps) == {"chat", "vision", "embedding"}, str(sorted(caps)))
    check("向量能力与嵌入状态同源",
          caps["embedding"]["model"] == "" and caps["embedding"]["available"] is False,
          str(caps["embedding"]))
    check("图片理解带本地视觉通道与候选数",
          "localChannel" in caps["vision"] and "candidateCount" in caps["vision"],
          str(caps["vision"]))
    check("对话能力带候选数与首选摘要字段",
          "candidateCount" in caps["chat"] and "primary" in caps["chat"],
          str(caps["chat"]))

    # 回归：只传 protocol 拉取模型列表时，必须用当前档案补地址，
    # 不能把草稿当成完整配置去报「未配置 AI 接口地址」。
    created = api.data("POST", "/api/v1/settings/ai/profiles", {
        "name": f"CHECK复位后拉取-{int(time.time())}",
        "provider": "ollama",
        "baseUrl": "http://127.0.0.1:59999",
        "model": "check-model",
        "isLocal": True,
    })
    try:
        code = api.code("POST", "/api/v1/settings/ai/models",
                        {"protocol": "ollama_native", "baseUrl": ""})
        check("草稿只传协议时用档案地址（不再报未配置接口地址）",
              code == ErrorCode.AI_UNREACHABLE, f"code={code}")
    finally:
        api.data("DELETE", f"/api/v1/settings/ai/profiles/{created['id']}")


def test_knowledge(api: Api, workdir: pathlib.Path) -> None:
    """P1 A9：知识库四项整页恢复（目录回默认，文件不搬动）。"""
    custom = workdir / "kb-custom"
    api.data("PUT", "/api/v1/knowledge/storage", {
        "storagePath": str(custom),
        "fileMode": "db_only",
        "autoReindex": True,
        "assistantDefaultMode": "kb",
    })
    before = api.data("GET", "/api/v1/knowledge/storage")
    check("知识库设置改乱后生效",
          before["fileMode"] == "db_only" and before["assistantDefaultMode"] == "kb",
          str(before))
    result = api.data("POST", "/api/v1/settings/reset/knowledge", {})
    check("知识库恢复默认删掉 4 个键", len(result["removed"]) == 4, str(result["removed"]))
    after = api.data("GET", "/api/v1/knowledge/storage")
    check("文件模式/重建索引/助手模式回落默认",
          after["fileMode"] == "mirror" and after["autoReindex"] is False
          and after["assistantDefaultMode"] == "hybrid", str(after))
    check("存放目录回落到默认目录而不是自定义目录",
          str(custom) not in after["storagePath"], after["storagePath"])


def test_node_capability(api: Api, db_path: pathlib.Path) -> None:
    """P1 A8：角色×能力矩阵恢复默认后，每个角色回到「全部可绑定能力开启」。"""
    roles = api.data("GET", "/api/v1/modules/role-capabilities")["roles"]
    api.data("PUT", "/api/v1/modules/role-capabilities", {
        "bindings": {role["role"]: [] for role in roles},
    })
    cleared = api.data("GET", "/api/v1/modules/role-capabilities")["bindings"]
    check("角色能力被清空后确实全关",
          all(not values for values in cleared.values()), str(cleared))

    result = api.data("POST", "/api/v1/settings/reset/node-capability", {})
    check("角色能力矩阵恢复默认删掉配置键",
          "module.role_capabilities" in result["removed"], str(result["removed"]))
    restored = api.data("GET", "/api/v1/modules/role-capabilities")["bindings"]
    check("恢复后每个角色回到默认全开",
          bool(restored) and all(bool(values) for values in restored.values()), str(restored))
    detail = json.loads(last_config_audit(db_path).get("detail_json") or "{}")
    check("角色能力恢复默认写审计且带范围",
          detail.get("scope") == "node-capability"
          and "module.role_capabilities" in (detail.get("keys") or []), str(detail))


def test_backup_screenshots(api: Api) -> None:
    """P1 A19：备份包含缺陷截图单项恢复（默认不包含）。"""
    api.data("PUT", "/api/v1/settings/config", {"items": [
        {"key": "backup.include_bug_screenshots", "value": "true", "valueType": "boolean"},
    ]})
    result = api.data("POST", "/api/v1/settings/reset/backup-screenshots", {})
    check("缺陷截图开关恢复默认删键",
          "backup.include_bug_screenshots" in result["removed"], str(result["removed"]))
    left = config_map(api)
    check("缺陷截图开关回落到未配置（默认不包含）",
          "backup.include_bug_screenshots" not in left, str(sorted(left)))


def test_profile_prices(api: Api, db_path: pathlib.Path) -> None:
    """P1 A4：模型档案单价恢复默认（清零 + 币种 CNY），走专用接口。"""
    created = api.data("POST", "/api/v1/settings/ai/profiles", {
        "name": "价格复位档案",
        "provider": "ollama",
        "baseUrl": "http://127.0.0.1:11434",
        "isLocal": False,
        "priceInputMicros": 100,
        "priceOutputMicros": 200,
        "priceCurrency": "USD",
    })
    profile_id = int(created["id"])
    check("档案单价改乱后生效",
          created["priceInputMicros"] == 100 and created["priceCurrency"] == "USD",
          str(created))

    result = api.data("POST", "/api/v1/settings/ai/profiles/reset-prices", {})
    check("单价恢复默认返回更新数量", int(result["updated"]) >= 1, str(result))
    profiles = api.data("GET", "/api/v1/settings/ai/profiles")
    row = next((item for item in profiles if int(item["id"]) == profile_id), None)
    check("单价回落到 0 / CNY",
          row is not None and row["priceInputMicros"] == 0
          and row["priceOutputMicros"] == 0 and row["priceCurrency"] == "CNY",
          str(row))
    detail = json.loads(last_config_audit(db_path).get("detail_json") or "{}")
    check("单价恢复默认写审计且带范围",
          detail.get("scope") == "ai-profile-price", str(detail))


def main() -> int:
    workdir = pathlib.Path(tempfile.mkdtemp(prefix="aitp_check_reset_"))
    try:
        db_path = workdir / "check_reset.db"
        api = Api(build_app(workdir))
        test_unknown_scope(api)
        test_mcp(api, db_path)
        test_performance(api)
        test_automation_groups(api)
        test_backup_auto(api, db_path)
        test_retention(api)
        test_ai_budget(api)
        test_ai_call_params(api, db_path)
        test_ai_mask(api, db_path)
        test_ai_embedding(api)
        test_knowledge(api, workdir)
        test_node_capability(api, db_path)
        test_backup_screenshots(api)
        test_profile_prices(api, db_path)
    finally:
        shutil.rmtree(workdir, ignore_errors=True)

    print(f"\n恢复默认校验: PASS={_passed} FAIL={_failed}")
    if _failed:
        print("失败项：" + "；".join(_failures))
    return 0 if _failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
