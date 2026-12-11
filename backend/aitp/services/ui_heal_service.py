"""V2.9.0 UI 自愈服务：元素改版后不推倒重来，先「找候选 → 验证 → 重试」。

口径（与产品决策一致）：
  - **默认 auto**：定位失败后自动找候选、自动验证、验证通过才重试本步，
    结果保留 `healed` 标记——重试成功不等于没改过东西；
  - **AI 只建议、人决策**：自愈只改「这一步」，元素库（biz_ui_element）
    的持久化写回必须是人工确认动作，程序永不自动改元素库；
  - **断言不救**：只自愈 click / type 这类定位动作。断言失败救回来就是把 Bug 改成
    通过，属于造假；
  - **降级不阻塞**：MCP 服务没有只读探针工具、没有可用模型时，不自愈也不误报失败，
    维持原「步骤失败」行为。
"""

from __future__ import annotations

import re
import sqlite3
from datetime import datetime, timedelta, timezone
from difflib import SequenceMatcher
from typing import Any, Callable

from ..common.time_utils import utcnow_iso
from ..errors import AppError, ErrorCode
from ..repositories.base import dumps, loads
from ..repositories.script_asset_repo import UiElementRepository
from ..repositories.sys_config_repo import SysConfigRepository
from ..repositories.ui_heal_repo import UiHealCacheRepository, UiHealEventRepository
from . import audit_service

CONFIG_MODE_KEY = "automation.ui_heal_mode"

MODE_OFF = "off"
MODE_SUGGEST = "suggest"
MODE_AUTO = "auto"
MODES: tuple[str, ...] = (MODE_OFF, MODE_SUGGEST, MODE_AUTO)
MODE_LABELS = {MODE_OFF: "关闭", MODE_SUGGEST: "仅给建议", MODE_AUTO: "自动验证后重试"}

STATUS_SUGGESTED = "suggested"
STATUS_HEALED = "healed"
STATUS_FAILED = "failed"
STATUS_ACCEPTED = "accepted"
STATUS_REJECTED = "rejected"
STATUSES: tuple[str, ...] = (
    STATUS_SUGGESTED, STATUS_HEALED, STATUS_FAILED, STATUS_ACCEPTED, STATUS_REJECTED,
)
STATUS_LABELS = {
    STATUS_SUGGESTED: "待确认建议",
    STATUS_HEALED: "已自愈",
    STATUS_FAILED: "自愈失败",
    STATUS_ACCEPTED: "已写回元素库",
    STATUS_REJECTED: "已驳回",
}

KIND_LOCATOR = "locator_invalid"
KIND_TIMEOUT = "timeout"
KIND_ENVIRONMENT = "environment"
KIND_UNKNOWN = "unknown"
KIND_LABELS = {
    KIND_LOCATOR: "定位器失效",
    KIND_TIMEOUT: "等待超时",
    KIND_ENVIRONMENT: "环境/浏览器问题",
    KIND_UNKNOWN: "未归类",
}
#: 只有这两类值得救：环境坏了换个定位器也点不动
HEALABLE_KINDS = (KIND_LOCATOR, KIND_TIMEOUT)

SOURCE_SCENARIO = "scenario"
SOURCE_SCRIPT = "script"
SOURCE_LABELS = {SOURCE_SCENARIO: "场景步骤", SOURCE_SCRIPT: "自动化脚本"}

#: 可自愈的动作：只有真正依赖元素定位的点击 / 输入
HEALABLE_ACTIONS = ("click", "type")

#: 单步最多试几个候选，避免一次失败把整条场景拖成几十次探针
MAX_CANDIDATES = 5
#: 候选低于这个可信度不采信（宁可不救，也不要误点后换错元素）
MIN_CONFIDENCE = 0.4

RESOURCE = "ui_heal_event"

#: 排序函数签名：注入点便于门禁替换为桩，生产链路默认用启发式
Ranker = Callable[[dict[str, Any], list[dict[str, Any]]], list[dict[str, Any]]]

_TIMEOUT_RE = re.compile(r"(?i)(timeout|timed out|exceeded|\u8d85\u65f6)")
_LOCATOR_RE = re.compile(
    r"(?i)(locator|selector|element|no node|not found|no such|strict mode|"
    r"\u5b9a\u4f4d|\u5143\u7d20|\u627e\u4e0d\u5230|\u4e0d\u5b58\u5728)"
)
_ENV_RE = re.compile(
    r"(?i)(net::err|err_connection|err_name|target closed|browser|navigat|"
    r"\u6d4f\u89c8\u5668|\u73af\u5883|unreachable|\u8fdb\u7a0b)"
)

#: 脚本失败日志里取「失效的那个定位器」：Playwright 的几种常见写法
_SCRIPT_SELECTOR_RES = (
    re.compile(r"waiting for (?:locator|selector)\(?[\"']([^\"']{1,200})[\"']\)?"),
    re.compile(r"locator\([\"']([^\"']{1,200})[\"']\)"),
    re.compile(r"page\.(?:click|fill|type|check|hover|select_option)\(\s*[\"']([^\"']{1,200})[\"']"),
    re.compile(r"(?:selector|locator)\s*=\s*[\"']([^\"']{1,200})[\"']"),
)
#: 同一脚本同一旧定位器的待确认建议，24 小时内不重复记，避免定时任务刷屏
SUGGEST_DEDUPE_HOURS = 24


def mode(conn: sqlite3.Connection) -> str:
    raw = str(SysConfigRepository(conn).get_value(CONFIG_MODE_KEY, MODE_AUTO) or "").strip().lower()
    return raw if raw in MODES else MODE_AUTO


def set_mode(conn: sqlite3.Connection, value: str, *, actor: str = "local") -> str:
    normalized = (value or "").strip().lower()
    if normalized not in MODES:
        raise AppError(ErrorCode.PARAM_ERROR, f"UI 自愈模式只支持 {' / '.join(MODES)}")
    SysConfigRepository(conn).set_value(
        CONFIG_MODE_KEY, normalized, "string",
        "UI 自愈模式：off=关闭 / suggest=只给建议 / auto=验证后自动重试；写回元素库始终需人工确认。",
    )
    audit_service.record(
        conn, audit_service.AUDIT_ACTION_CONFIG, RESOURCE,
        None, f"automation.ui_heal_mode={normalized}", {"mode": normalized}, actor=actor,
    )
    return normalized


def classify(error: str) -> str:
    """把 MCP / Playwright 报错归成 UI 口径的失败类型。

    注意与 failure_attribution_service 分开：那套是给接口执行用的，
    「Timeout」在它那侧会判成环境问题，而 UI 里元素改版最典型的表现就是点击超时。
    """
    text = str(error or "")
    if _ENV_RE.search(text) and not _LOCATOR_RE.search(text):
        return KIND_ENVIRONMENT
    if _LOCATOR_RE.search(text):
        return KIND_LOCATOR
    if _TIMEOUT_RE.search(text):
        return KIND_TIMEOUT
    return KIND_UNKNOWN


def page_key_of(url: str, page: str = "") -> str:
    """页面标识：优先用元素库登记的页面名，其次取 URL 的路径部分（去协议/域名/查询）。"""
    label = str(page or "").strip()
    if label:
        return label[:120]
    raw = str(url or "").strip()
    if not raw:
        return ""
    raw = re.sub(r"^[a-z]+://[^/]+", "", raw, flags=re.I)
    raw = raw.split("?", 1)[0].split("#", 1)[0]
    return (raw.strip("/") or "/")[:120]


def action_desc_of(action: str, step_name: str, selector: str) -> str:
    """动作语义：步骤名是这个动作的稳定身份，缺失时才退回原定位器。"""
    label = str(step_name or "").strip()
    base = label or str(selector or "").strip()
    return f"{action}:{base}"[:200]


def _tool_arguments(action: str, selector: str, value: str) -> dict[str, Any]:
    if action == "type":
        return {"selector": selector, "value": value}
    return {"selector": selector}


def _tool_name(action: str) -> str:
    return "browser_type" if action == "type" else "browser_click"


def _element_candidates(conn: sqlite3.Connection, project_id: int, page_key: str,
                        old_locator: str) -> list[dict[str, Any]]:
    """元素库里的候选：用户可能早就把改版后的元素登记好了。

    页面名和 URL 路径不一定对得上（有人写「订单列表」有人写 /orders），所以同名页面
    的元素优先，没有就退回全项目清单，而不是直接筛空。
    """
    rows = [dict(r) for r in UiElementRepository(conn).list_all({"project_id": project_id}, limit=200)]
    usable = [r for r in rows
              if str(r.get("selector") or "").strip() and str(r.get("selector") or "").strip() != old_locator]
    if page_key:
        same_page = [r for r in usable if str(r.get("page") or "").strip() == page_key]
        if same_page:
            usable = same_page
    return [{"selector": str(r["selector"]).strip(), "kind": "element", "score": 0.5,
             "source": "element_library", "name": str(r.get("name") or "")}
            for r in usable[:MAX_CANDIDATES]]


def _browser_candidates(client: Any, old_locator: str, text_hint: str) -> list[dict[str, Any]]:
    """让浏览器自己报候选（只读扫描，不点击）。没有探针工具就返回空。"""
    if not hasattr(client, "has_tool") or not client.has_tool("browser_find"):
        return []
    try:
        found = client.call_tool("browser_find",
                                 {"selector": old_locator, "text": text_hint})
    except Exception:  # noqa: BLE001 - 探针失败只是没得救，不是步骤本身的错
        return []
    out: list[dict[str, Any]] = []
    for item in (found or {}).get("candidates") or []:
        if not isinstance(item, dict):
            continue
        selector = str(item.get("selector") or "").strip()
        if not selector:
            continue
        out.append({"selector": selector, "kind": str(item.get("kind") or "dom"),
                    "score": float(item.get("score") or 0.5), "source": "browser_find",
                    "text": str(item.get("text") or "")})
    return out


def _dedupe(candidates: list[dict[str, Any]], old_locator: str) -> list[dict[str, Any]]:
    seen: set[str] = set()
    out: list[dict[str, Any]] = []
    for item in candidates:
        selector = str(item.get("selector") or "")
        if not selector or selector == old_locator or selector in seen:
            continue
        seen.add(selector)
        out.append(item)
    return out


def _rank(old: dict[str, Any], candidates: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """默认启发式：缓存与元素库优先，其余按来源可信度 + DOM 分数排。"""
    weight = {"cache": 0.35, "element_library": 0.2, "browser_find": 0.0}
    return sorted(
        candidates,
        key=lambda c: (weight.get(str(c.get("source") or ""), 0.0) + float(c.get("score") or 0.0)),
        reverse=True,
    )


def _probe(client: Any, selector: str) -> dict[str, Any]:
    """只读验证：命中且唯一可见才算「这个定位器真的指向那个东西」。"""
    if hasattr(client, "has_tool") and client.has_tool("browser_probe"):
        try:
            result = client.call_tool("browser_probe", {"selector": selector})
        except Exception as exc:  # noqa: BLE001 - 探针异常按不可用处理
            return {"ok": False, "error": str(exc)}
        return result if isinstance(result, dict) else {"ok": False}
    return {"ok": False, "skipped": True, "reason": "MCP 服务未提供 browser_probe，无法验证"}


def heal_step(
    conn: sqlite3.Connection,
    client: Any,
    *,
    project_id: int,
    action: str,
    selector: str,
    value: str = "",
    error: str = "",
    page_url: str = "",
    page: str = "",
    step_name: str = "",
    scenario_id: int | None = None,
    scenario_run_id: int | None = None,
    step_no: int | None = None,
    env_id: int = 0,
    ranker: Ranker | None = None,
) -> dict[str, Any]:
    """步骤定位失败后的一次自愈尝试；调用方负责在同一个浏览器会话内调用。

    返回 `attempted=False` 表示「按规则不该救」（关闭、非定位动作、环境问题、无候选），
    此时执行结果与原行为完全一致，不会多出任何标记。
    """
    result: dict[str, Any] = {
        "attempted": False, "healed": False, "status": "", "reason": "",
        "newLocator": "", "confidence": 0.0, "eventId": None, "attempts": [],
    }
    current = mode(conn)
    if current == MODE_OFF:
        result["reason"] = "UI 自愈已关闭"
        return result
    if action not in HEALABLE_ACTIONS:
        result["reason"] = "该动作不依赖元素定位，不自愈"
        return result
    kind = classify(error)
    if kind not in HEALABLE_KINDS:
        result["reason"] = f"失败类型判为「{KIND_LABELS.get(kind, kind)}」，换定位器无益"
        return result
    result["failureKind"] = kind

    page_key = page_key_of(page_url, page)
    desc = action_desc_of(action, step_name, selector)
    cache_repo = UiHealCacheRepository(conn)
    attempts: list[dict[str, Any]] = []

    def _attempt(candidate: dict[str, Any]) -> dict[str, Any] | None:
        """只读验证一个候选，通过就就地重试本步；成功返回该候选，失败返回 None。"""
        new_locator = str(candidate.get("selector") or "")
        confidence = float(candidate.get("score") or 0.5)
        verify = _probe(client, new_locator)
        record: dict[str, Any] = {"locator": new_locator, "source": candidate.get("source"),
                                  "confidence": confidence, "verify": verify}
        attempts.append(record)
        if not verify.get("ok"):
            return None
        if confidence < MIN_CONFIDENCE:
            record["reject"] = f"可信度 {confidence:.2f} 低于阈值"
            return None
        try:
            client.call_tool(_tool_name(action), _tool_arguments(action, new_locator, value))
        except Exception as exc:  # noqa: BLE001 - 验证通过仍失败，说明不是定位问题
            record["retry"] = {"ok": False, "error": str(exc)}
            return None
        record["retry"] = {"ok": True}
        return candidate

    def _suggest(candidates: list[dict[str, Any]]) -> dict[str, Any]:
        top = candidates[0]
        event_id = _record_event(
            conn, project_id=project_id, scenario_id=scenario_id,
            scenario_run_id=scenario_run_id, step_no=step_no, step_name=step_name,
            page_url=page_url, page_key=page_key, action=action, failure_kind=kind,
            error=error, old_locator=selector, new_locator=str(top.get("selector") or ""),
            confidence=float(top.get("score") or 0.5), candidates=candidates,
            verify={"mode": MODE_SUGGEST}, evidence={"attempts": []},
            status=STATUS_SUGGESTED, mode=current, model="",
        )
        result.update({"attempted": True, "status": STATUS_SUGGESTED, "eventId": event_id,
                       "newLocator": str(top.get("selector") or ""),
                       "confidence": float(top.get("score") or 0.5),
                       "reason": "当前为「仅给建议」模式，未自动重试"})
        return result

    def _finish(hit: dict[str, Any] | None, candidates: list[dict[str, Any]]) -> dict[str, Any]:
        new_locator = str(hit["selector"]) if hit else ""
        confidence = float(hit.get("score") or 0.0) if hit else 0.0
        if hit is not None:
            cache_repo.remember(int(project_id), int(env_id), page_key, desc,
                                new_locator, confidence)
            if hit.get("cacheId"):
                cache_repo.touch_hit(int(hit["cacheId"]))
        event_id = _record_event(
            conn, project_id=project_id, scenario_id=scenario_id,
            scenario_run_id=scenario_run_id, step_no=step_no, step_name=step_name,
            page_url=page_url, page_key=page_key, action=action, failure_kind=kind,
            error=error, old_locator=selector, new_locator=new_locator,
            confidence=confidence, candidates=candidates,
            verify=dict(attempts[-1].get("verify") or {}) if (hit and attempts) else {},
            evidence={"attempts": attempts},
            status=STATUS_HEALED if hit else STATUS_FAILED, mode=current, model="",
        )
        result.update({
            "attempted": True, "healed": hit is not None, "eventId": event_id,
            "attempts": attempts, "status": STATUS_HEALED if hit else STATUS_FAILED,
            "newLocator": new_locator, "confidence": confidence,
            "reason": ("验证通过后重试成功（元素库未改动，写回需人工确认）" if hit
                       else "候选均未通过验证或重试仍失败"),
        })
        return result

    cached = cache_repo.lookup(int(project_id), int(env_id), page_key, desc)
    cache_candidate: dict[str, Any] | None = None
    if cached:
        cache_candidate = {"selector": str(cached["locator"]), "kind": "cache",
                           "score": float(cached.get("confidence") or 0.6),
                           "source": "cache", "cacheId": int(cached["id"])}
    tried: set[str] = set()

    # 缓存命中就免掉一次全页扫描：同页面同动作的定位器通常还是它
    if cache_candidate is not None:
        if current == MODE_SUGGEST:
            return _suggest([cache_candidate])
        tried.add(str(cache_candidate["selector"]))
        hit = _attempt(cache_candidate)
        if hit is not None:
            return _finish(hit, [cache_candidate])

    others = _dedupe(_element_candidates(conn, int(project_id), page_key, selector)
                     + _browser_candidates(client, selector, step_name), selector)
    pool = ([cache_candidate] if cache_candidate else []) + others
    if not pool:
        result["reason"] = "没有找到可用候选定位器"
        return result
    ordered = (ranker or _rank)(
        {"oldLocator": selector, "error": error, "pageKey": page_key}, pool)[:MAX_CANDIDATES]
    if current == MODE_SUGGEST:
        return _suggest(ordered)
    for candidate in ordered:
        if str(candidate.get("selector") or "") in tried:
            continue
        hit = _attempt(candidate)
        if hit is not None:
            return _finish(hit, ordered)
    return _finish(None, ordered)


def _record_event(conn: sqlite3.Connection, **kwargs: Any) -> int:
    repo = UiHealEventRepository(conn)
    return repo.insert({
        "project_id": int(kwargs["project_id"]),
        "scenario_id": kwargs.get("scenario_id"),
        "scenario_run_id": kwargs.get("scenario_run_id"),
        "step_no": kwargs.get("step_no"),
        "step_name": str(kwargs.get("step_name") or "")[:200],
        "source_type": str(kwargs.get("source_type") or SOURCE_SCENARIO),
        "source_ref": str(kwargs.get("source_ref") or "")[:300],
        "page_url": str(kwargs.get("page_url") or "")[:500],
        "page_key": str(kwargs.get("page_key") or "")[:120],
        "action": str(kwargs.get("action") or ""),
        "failure_kind": str(kwargs.get("failure_kind") or ""),
        "error_message": str(kwargs.get("error") or "")[:2000],
        "old_locator": str(kwargs.get("old_locator") or "")[:500],
        "new_locator": str(kwargs.get("new_locator") or "")[:500],
        "candidates_json": dumps([
            {"selector": c.get("selector"), "kind": c.get("kind"),
             "score": c.get("score"), "source": c.get("source")}
            for c in (kwargs.get("candidates") or [])
        ]),
        "confidence": float(kwargs.get("confidence") or 0.0),
        "verify_json": dumps(kwargs.get("verify") or {}),
        "evidence_json": dumps(kwargs.get("evidence") or {}),
        "status": str(kwargs.get("status") or STATUS_SUGGESTED),
        "mode": str(kwargs.get("mode") or MODE_AUTO),
        "model": str(kwargs.get("model") or ""),
        "tokens_json": dumps(kwargs.get("tokens") or {}),
        "review_note": str(kwargs.get("review_note") or "")[:500],
    })


def event_public(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": row.get("id"),
        "projectId": row.get("project_id"),
        "scenarioId": row.get("scenario_id"),
        "scenarioRunId": row.get("scenario_run_id"),
        "stepNo": row.get("step_no"),
        "stepName": row.get("step_name"),
        "sourceType": row.get("source_type"),
        "sourceTypeLabel": SOURCE_LABELS.get(str(row.get("source_type")), row.get("source_type")),
        "sourceRef": row.get("source_ref"),
        "pageUrl": row.get("page_url"),
        "pageKey": row.get("page_key"),
        "action": row.get("action"),
        "failureKind": row.get("failure_kind"),
        "failureKindLabel": KIND_LABELS.get(str(row.get("failure_kind")), row.get("failure_kind")),
        "errorMessage": row.get("error_message"),
        "oldLocator": row.get("old_locator"),
        "newLocator": row.get("new_locator"),
        "candidates": loads(row.get("candidates_json"), []) or [],
        "confidence": row.get("confidence"),
        "verify": loads(row.get("verify_json"), {}) or {},
        "evidence": loads(row.get("evidence_json"), {}) or {},
        "status": row.get("status"),
        "statusLabel": STATUS_LABELS.get(str(row.get("status")), row.get("status")),
        "mode": row.get("mode"),
        "modeLabel": MODE_LABELS.get(str(row.get("mode")), row.get("mode")),
        "model": row.get("model"),
        "tokens": loads(row.get("tokens_json"), {}) or {},
        "reviewer": row.get("reviewer"),
        "reviewedAt": row.get("reviewed_at"),
        "reviewNote": row.get("review_note"),
        "createdAt": row.get("created_at"),
        "updatedAt": row.get("updated_at"),
    }


def list_events(conn: sqlite3.Connection, *, project_id: int | None = None,
                keyword: str | None = None, status: str | None = None,
                scenario_id: int | None = None, run_id: int | None = None,
                source: str | None = None,
                page_num: int = 1, page_size: int = 20) -> dict[str, Any]:
    filters: dict[str, Any] = {}
    if project_id:
        filters["project_id"] = int(project_id)
    if status:
        filters["status"] = status
    if source:
        filters["source_type"] = source
    if scenario_id:
        filters["scenario_id"] = int(scenario_id)
    if run_id:
        filters["scenario_run_id"] = int(run_id)
    page = UiHealEventRepository(conn).list(filters, keyword or None,
                                            page_num=page_num, page_size=page_size)
    return {
        "list": [event_public(dict(r)) for r in page.list],
        "total": page.total,
        "pageNum": page.pageNum,
        "pageSize": page.pageSize,
        "statusOptions": [{"value": s, "label": STATUS_LABELS[s]} for s in STATUSES],
        "sourceOptions": [{"value": s, "label": SOURCE_LABELS[s]} for s in (SOURCE_SCENARIO, SOURCE_SCRIPT)],
        "counts": UiHealEventRepository(conn).status_counts(project_id),
    }


def _writeback_elements(conn: sqlite3.Connection, event: dict[str, Any]) -> list[dict[str, Any]]:
    """原定位器在元素库里的所有匹配项，供人工确认写回时选择具体元素。"""
    old_locator = str(event.get("old_locator") or "")
    project_id = int(event.get("project_id") or 0)
    if not old_locator or not project_id:
        return []
    rows = UiElementRepository(conn).list_all(
        {"project_id": project_id, "selector": old_locator}, limit=50,
    )
    return [
        {
            "id": int(row["id"]),
            "name": str(row.get("name") or ""),
            "page": str(row.get("page") or ""),
            "selector": str(row.get("selector") or ""),
        }
        for row in rows
        if str(row.get("selector") or "") == old_locator
    ]


def get_event(conn: sqlite3.Connection, event_id: int,
              project_id: int | None = None) -> dict[str, Any]:
    row = UiHealEventRepository(conn).get(int(event_id))
    if row is None or (project_id is not None and int(row.get("project_id") or 0) != int(project_id)):
        raise AppError(ErrorCode.RESOURCE_NOT_FOUND, "自愈事件不存在")
    payload = event_public(row)
    # 列表接口不返回候选元素（避免 N+1）；详情/确认前按原定位器查一次
    payload["elementCandidates"] = _writeback_elements(conn, dict(row))
    return payload


def _open_event(conn: sqlite3.Connection, event_id: int, project_id: int | None) -> dict[str, Any]:
    payload = get_event(conn, event_id, project_id)
    if payload["status"] in (STATUS_ACCEPTED, STATUS_REJECTED):
        raise AppError(
            ErrorCode.ILLEGAL_OPERATION,
            f"该事件已是「{payload['statusLabel']}」终态，不能再次处理",
        )
    return payload


def confirm_writeback(conn: sqlite3.Connection, event_id: int, *,
                      project_id: int | None = None, element_id: int | None = None,
                      note: str = "", actor: str = "local") -> dict[str, Any]:
    """人工确认：把新定位器写回元素库。这是唯一会改 biz_ui_element 的自愈入口。"""
    payload = _open_event(conn, event_id, project_id)
    new_locator = str(payload["newLocator"] or "")
    if not new_locator:
        raise AppError(ErrorCode.ILLEGAL_OPERATION, "该事件没有可写回的新定位器")
    event_project = int(payload["projectId"] or 0)
    repo = UiElementRepository(conn)
    element: dict[str, Any] | None = None
    if element_id:
        element = repo.get(int(element_id))
        if element is None or int(element.get("project_id") or 0) != event_project:
            raise AppError(ErrorCode.RESOURCE_NOT_FOUND, "目标元素不存在或不属于该项目")
    else:
        rows = repo.list_all({"project_id": event_project, "selector": payload["oldLocator"]},
                             limit=50)
        candidates = [dict(r) for r in rows if str(r.get("selector") or "") == str(payload["oldLocator"])]
        if len(candidates) != 1:
            raise AppError(
                ErrorCode.PARAM_ERROR,
                "未在该项目的元素库里唯一匹配到原定位器，请指定要写回的元素"
                if candidates else "元素库里没有这条定位器，请先在元素库登记后再确认写回",
            )
        element = candidates[0]

    before = str(element.get("selector") or "")
    now = utcnow_iso()
    repo.update(int(element["id"]), {"selector": new_locator})
    conn.execute(
        "UPDATE biz_ui_element SET last_healed_at = ?, heal_count = heal_count + 1 WHERE id = ?",
        (now, int(element["id"])),
    )
    UiHealCacheRepository(conn).invalidate(event_project, new_locator)
    UiHealCacheRepository(conn).remember(
        event_project, 0, str(payload["pageKey"] or ""),
        action_desc_of(str(payload["action"] or ""), str(payload["stepName"] or ""), before),
        new_locator, float(payload["confidence"] or 0.6),
    )
    conn.execute(
        "UPDATE biz_ui_heal_event SET status = ?, reviewer = ?, reviewed_at = ?,"
        " review_note = ?, updated_at = ? WHERE id = ?",
        (STATUS_ACCEPTED, actor, now, str(note or "")[:500], now, int(event_id)),
    )
    audit_service.record(
        conn, audit_service.AUDIT_ACTION_UPDATE, RESOURCE, int(event_id),
        f"元素 {element.get('name') or element['id']}",
        {"elementId": int(element["id"]), "before": before[:1000], "after": new_locator[:1000]},
        actor=actor,
    )
    return {"written": True, "event": get_event(conn, event_id, project_id),
            "elementId": int(element["id"])}


def reject(conn: sqlite3.Connection, event_id: int, *, project_id: int | None = None,
           note: str = "", actor: str = "local") -> dict[str, Any]:
    payload = _open_event(conn, event_id, project_id)
    now = utcnow_iso()
    conn.execute(
        "UPDATE biz_ui_heal_event SET status = ?, reviewer = ?, reviewed_at = ?,"
        " review_note = ?, updated_at = ? WHERE id = ?",
        (STATUS_REJECTED, actor, now, str(note or "")[:500], now, int(event_id)),
    )
    audit_service.record(
        conn, audit_service.AUDIT_ACTION_REVIEW, RESOURCE, int(event_id),
        str(payload["stepName"] or event_id),
        {"status": STATUS_REJECTED, "note": str(note or "")[:200]}, actor=actor,
    )
    return {"rejected": True, "event": get_event(conn, event_id, project_id)}


def batch_review(conn: sqlite3.Connection, event_ids: list[int], *, project_id: int | None,
                 action: str, note: str = "", actor: str = "local",
                 limit: int = 100) -> dict[str, Any]:
    """批量确认/驳回：逐条走同一套单条逻辑（终态、越权、元素唯一匹配都不放宽）。"""
    if action not in ("confirm", "reject"):
        raise AppError(ErrorCode.PARAM_ERROR, "批量处理只支持 confirm / reject")
    ids = [int(i) for i in (event_ids or []) if int(i or 0) > 0][:limit]
    if not ids:
        raise AppError(ErrorCode.PARAM_ERROR, "请选择至少一条自愈事件")
    results: list[dict[str, Any]] = []
    for event_id in ids:
        try:
            if action == "confirm":
                confirm_writeback(conn, event_id, project_id=project_id, note=note, actor=actor)
            else:
                reject(conn, event_id, project_id=project_id, note=note, actor=actor)
            results.append({"id": event_id, "ok": True, "message": "已处理"})
        except AppError as exc:
            results.append({"id": event_id, "ok": False, "message": exc.message})
    done = sum(1 for r in results if r["ok"])
    audit_service.record(
        conn, audit_service.AUDIT_ACTION_REVIEW, RESOURCE, None,
        f"批量{'确认写回' if action == 'confirm' else '驳回'} {done}/{len(results)}",
        {"ids": ids, "action": action, "note": str(note or "")[:200]}, actor=actor,
    )
    return {"requested": len(ids), "done": done, "skipped": len(results) - done,
            "results": results}


def bind_run(conn: sqlite3.Connection, *, run_id: int, event_ids: list[int]) -> int:
    """把自愈事件挂到具体那次场景执行上（事件先于执行记录产生）。"""
    ids = [int(i) for i in event_ids if i]
    if not ids or not run_id:
        return 0
    placeholders = ", ".join("?" for _ in ids)
    cursor = conn.execute(
        f"UPDATE biz_ui_heal_event SET scenario_run_id = ?, updated_at = ?"
        f" WHERE id IN ({placeholders})",
        [int(run_id), utcnow_iso(), *ids],
    )
    return int(cursor.rowcount)


def stats(conn: sqlite3.Connection, *, project_id: int | None = None,
          days: int = 14) -> dict[str, Any]:
    """自愈效果口径：救回多少、成功率、待人工确认多少，以及分布与趋势。"""
    clauses = ["1=1"]
    params: list[Any] = []
    if project_id:
        clauses.append("project_id = ?")
        params.append(int(project_id))
    where = " AND ".join(clauses)
    healed_expr = f"status IN ('{STATUS_HEALED}','{STATUS_ACCEPTED}')"
    row = conn.execute(
        f"SELECT COUNT(*) AS total,"
        f" SUM(CASE WHEN {healed_expr} THEN 1 ELSE 0 END) AS healed,"
        f" SUM(CASE WHEN status = '{STATUS_FAILED}' THEN 1 ELSE 0 END) AS failed,"
        f" SUM(CASE WHEN status = '{STATUS_SUGGESTED}' THEN 1 ELSE 0 END) AS pending"
        f" FROM biz_ui_heal_event WHERE {where}",
        params,
    ).fetchone()
    total = int(row["total"] or 0)
    healed = int(row["healed"] or 0)

    def grouped(column: str, limit: int = 0) -> list[Any]:
        extra = f" ORDER BY total DESC LIMIT {int(limit)}" if limit else ""
        return conn.execute(
            f"SELECT {column} AS key, COUNT(*) AS total,"
            f" SUM(CASE WHEN {healed_expr} THEN 1 ELSE 0 END) AS healed"
            f" FROM biz_ui_heal_event WHERE {where} AND {column} != ''"
            f" GROUP BY {column}{extra}",
            params,
        ).fetchall()

    by_source = [
        {"source": str(r["key"]), "label": SOURCE_LABELS.get(str(r["key"]), str(r["key"])),
         "total": int(r["total"]), "healed": int(r["healed"])}
        for r in grouped("source_type")
    ]
    by_kind = [
        {"kind": str(r["key"]), "label": KIND_LABELS.get(str(r["key"]), str(r["key"])),
         "total": int(r["total"]), "healed": int(r["healed"])}
        for r in grouped("failure_kind")
    ]
    top_pages = [
        {"pageKey": str(r["key"]), "total": int(r["total"]), "healed": int(r["healed"])}
        for r in grouped("page_key", limit=5)
    ]

    span = max(1, min(int(days or 14), 90))
    today = datetime.now(timezone.utc).date()
    dates = [(today - timedelta(days=offset)).isoformat() for offset in range(span - 1, -1, -1)]
    daily = {
        str(r["day"]): {"total": int(r["total"]), "healed": int(r["healed"]),
                        "failed": int(r["failed"])}
        for r in conn.execute(
            f"SELECT substr(created_at, 1, 10) AS day, COUNT(*) AS total,"
            f" SUM(CASE WHEN {healed_expr} THEN 1 ELSE 0 END) AS healed,"
            f" SUM(CASE WHEN status = '{STATUS_FAILED}' THEN 1 ELSE 0 END) AS failed"
            f" FROM biz_ui_heal_event WHERE {where} AND substr(created_at, 1, 10) >= ?"
            f" GROUP BY day",
            [*params, dates[0]],
        ).fetchall()
    }
    trend = [
        {"date": day,
         "total": daily.get(day, {}).get("total", 0),
         "healed": daily.get(day, {}).get("healed", 0),
         "failed": daily.get(day, {}).get("failed", 0)}
        for day in dates
    ]

    return {
        "mode": mode(conn),
        "total": total,
        "healed": healed,
        "failed": int(row["failed"] or 0),
        "pendingReview": int(row["pending"] or 0),
        "healRate": round(healed / total, 4) if total else 0.0,
        "cacheSize": UiHealCacheRepository(conn).count({"project_id": project_id} if project_id else None),
        "bySource": by_source,
        "byKind": by_kind,
        "topPages": top_pages,
        "trend": trend,
    }


def _extract_script_selector(text: str) -> str:
    for pattern in _SCRIPT_SELECTOR_RES:
        match = pattern.search(text)
        if match:
            value = match.group(1).strip()
            if value:
                return value[:200]
    return ""


def _script_candidates(conn: sqlite3.Connection, project_id: int, element: dict[str, Any],
                       old_locator: str) -> list[dict[str, Any]]:
    """脚本没有活体会话，候选只能来自元素库：同页面、名字最接近的其它元素。"""
    rows = [dict(r) for r in UiElementRepository(conn).list_all(
        {"project_id": project_id}, limit=500)]
    page = str(element.get("page") or "").strip()
    name = str(element.get("name") or "")
    out: list[dict[str, Any]] = []
    for r in rows:
        selector = str(r.get("selector") or "").strip()
        if not selector or selector == old_locator:
            continue
        if page and str(r.get("page") or "").strip() != page:
            continue
        ratio = SequenceMatcher(None, name, str(r.get("name") or "")).ratio()
        out.append({"selector": selector, "kind": "element", "source": "element_library",
                    "name": str(r.get("name") or ""), "score": round(ratio, 2)})
    out.sort(key=lambda c: float(c.get("score") or 0), reverse=True)
    return out[:MAX_CANDIDATES]


def suggest_from_script(conn: sqlite3.Connection, script: dict[str, Any],
                        run_row: dict[str, Any]) -> dict[str, Any]:
    """脚本（非 MCP 链路）执行失败后的自愈建议：只留建议，不自动重试、不改任何东西。

    脚本跑完会话就关了，没有 page 可以做只读探针验证，所以这里绝不假装 healed：
    按失败日志找到失效定位器 → 在元素库定位到同一条目 → 同页面相近元素作为候选 →
    落一条 suggested/failed 事件，等人确认写回元素库（写回后脚本下次自然生效）。
    """
    result: dict[str, Any] = {"attempted": False, "reason": ""}
    current = mode(conn)
    if current == MODE_OFF:
        result["reason"] = "UI 自愈已关闭"
        return result
    if str(script.get("category") or "web") not in ("web", "app"):
        result["reason"] = "只有 Web/App 脚本依赖元素定位"
        return result
    if str(run_row.get("status") or "") not in ("failed", "timeout", "error"):
        result["reason"] = "本次执行不是失败状态"
        return result
    text = "\n".join([
        str(run_row.get("stderr") or ""),
        str(run_row.get("error_message") or ""),
    ]).strip()
    if not text:
        result["reason"] = "失败日志为空，无法判断定位器"
        return result
    kind = classify(text)
    if kind not in HEALABLE_KINDS:
        result["reason"] = f"失败类型判为「{KIND_LABELS.get(kind, kind)}」，换定位器无益"
        return result
    old_locator = _extract_script_selector(text)
    if not old_locator:
        result["reason"] = "失败日志里没识别出定位器"
        return result

    project_id = int(script.get("project_id") or 0)
    element: dict[str, Any] | None = None
    for raw in UiElementRepository(conn).list_all({"project_id": project_id}, limit=500):
        row = dict(raw)
        if str(row.get("selector") or "").strip() == old_locator:
            element = row
            break
    if element is None:
        result["reason"] = "失效定位器不在元素库里，脚本可能写死了选择器，无法给出写回建议"
        return result

    source_ref = (
        f"script:{script.get('script_no') or script.get('id') or ''}"
        f"/run:{run_row.get('run_no') or ''}"
    )[:300]
    since = (datetime.now(timezone.utc) - timedelta(hours=SUGGEST_DEDUPE_HOURS))
    since_text = since.strftime("%Y-%m-%dT%H:%M:%S.000Z")
    recent = conn.execute(
        "SELECT COUNT(*) FROM biz_ui_heal_event WHERE project_id = ? AND source_type = ?"
        " AND old_locator = ? AND status = ? AND created_at >= ?",
        (project_id, SOURCE_SCRIPT, old_locator, STATUS_SUGGESTED, since_text),
    ).fetchone()
    if recent and int(recent[0] or 0) > 0:
        result["reason"] = "同一元素已有待确认建议，24 小时内不重复记录"
        return result

    candidates = _script_candidates(conn, project_id, element, old_locator)
    top_score = float(candidates[0]["score"]) if candidates else 0.0
    suggestion = candidates[0] if candidates and top_score >= 0.3 else None
    event_id = _record_event(
        conn,
        project_id=project_id,
        step_name=f"脚本：{script.get('name') or script.get('script_no') or ''}",
        source_type=SOURCE_SCRIPT, source_ref=source_ref,
        page_url="", page_key=str(element.get("page") or ""),
        action="", failure_kind=kind, error=text,
        old_locator=old_locator,
        new_locator=str(suggestion.get("selector") or "") if suggestion else "",
        confidence=top_score if suggestion else 0.0,
        candidates=candidates,
        verify={"skipped": True, "reason": "脚本执行没有活体会话，只给建议不自动重试"},
        evidence={"attempts": [], "elementId": int(element.get("id") or 0)},
        status=STATUS_SUGGESTED if suggestion else STATUS_FAILED,
        mode=current, model="",
        review_note="" if suggestion else "元素库里没有足够相近的替代候选，请手工维护元素库",
    )
    result.update({
        "attempted": True,
        "status": STATUS_SUGGESTED if suggestion else STATUS_FAILED,
        "eventId": event_id,
        "oldLocator": old_locator,
        "newLocator": str(suggestion.get("selector") or "") if suggestion else "",
        "confidence": top_score if suggestion else 0.0,
        "reason": "已生成待确认建议" if suggestion else "没有足够相近的替代候选",
    })
    return result
