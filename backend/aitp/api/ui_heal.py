"""V2.9.0 UI 自愈 API：模式开关 + 事件查询 + 人工确认写回。

自愈动作本身发生在场景执行里，这里只做「看得见、能决策」的部分：
事件列表/详情、写回或驳回、模式配置。写回元素库是唯一的持久化改动入口，
必须显式人工调用。
"""

from __future__ import annotations

from typing import Any

from flask import Blueprint, Response, request

from ..common.validators import check_choice, optional_int
from ..envelope import ok
from ..errors import AppError, ErrorCode
from ..services import ui_heal_service
from .helpers import body, commit, db, keyword_of, page_args, path_int, require_project

bp = Blueprint("ui_heal", __name__)


def _project_id(required: bool = True) -> int | None:
    raw = request.args.get("projectId")
    if raw in (None, ""):
        if required:
            raise AppError(ErrorCode.PARAM_ERROR, "缺少 projectId，无法校验自愈事件归属")
        return None
    return optional_int(raw, "projectId")


@bp.get("/mode")
def get_mode() -> Response:
    conn = db()
    return ok({
        "mode": ui_heal_service.mode(conn),
        "modes": [{"value": item, "label": ui_heal_service.MODE_LABELS[item]}
                  for item in ui_heal_service.MODES],
        "writeback": "manual",
        "healableActions": list(ui_heal_service.HEALABLE_ACTIONS),
    })


@bp.put("/mode")
def set_mode() -> Response:
    conn = db()
    data = body()
    mode = ui_heal_service.set_mode(conn, str(data.get("mode") or ""), actor="local")
    commit(conn)
    return ok({"mode": mode})


@bp.get("/stats")
def get_stats() -> Response:
    conn = db()
    project_id = _project_id(required=False)
    payload = ui_heal_service.stats(conn, project_id=project_id)
    payload["statusLabels"] = ui_heal_service.STATUS_LABELS
    return ok(payload)


@bp.get("")
def list_events() -> Response:
    conn = db()
    project_id = _project_id()
    assert project_id is not None
    require_project(conn, project_id)
    page_num, page_size = page_args()
    status = request.args.get("status") or None
    if status:
        status = check_choice(status, ui_heal_service.STATUSES, "status")
    source = request.args.get("source") or None
    if source:
        source = check_choice(source, (ui_heal_service.SOURCE_SCENARIO,
                                       ui_heal_service.SOURCE_SCRIPT), "source")
    payload = ui_heal_service.list_events(
        conn, project_id=project_id, keyword=keyword_of(), status=status,
        scenario_id=optional_int(request.args.get("scenarioId"), "scenarioId"),
        run_id=optional_int(request.args.get("runId"), "runId"),
        source=source,
        page_num=page_num, page_size=page_size,
    )
    payload["modes"] = [{"value": item, "label": ui_heal_service.MODE_LABELS[item]}
                        for item in ui_heal_service.MODES]
    payload["mode"] = ui_heal_service.mode(conn)
    return ok(payload)


@bp.get("/<pk>")
def get_event_api(pk: str) -> Response:
    conn = db()
    project_id = _project_id(required=False)
    return ok(ui_heal_service.get_event(conn, path_int(pk), project_id))


@bp.post("/<pk>/confirm")
def confirm_event(pk: str) -> Response:
    """人工确认写回元素库；不确认就永远停在「待确认」，元素库不动。"""
    conn = db()
    data = body()
    project_id = optional_int(data.get("projectId"), "projectId")
    if project_id is None:
        project_id = _project_id(required=False)
    result = ui_heal_service.confirm_writeback(
        conn, path_int(pk), project_id=project_id,
        element_id=optional_int(data.get("elementId"), "elementId"),
    )
    commit(conn)
    return ok(result)


@bp.post("/<pk>/reject")
def reject_event(pk: str) -> Response:
    conn = db()
    data = body()
    project_id = optional_int(data.get("projectId"), "projectId")
    if project_id is None:
        project_id = _project_id(required=False)
    result = ui_heal_service.reject(
        conn, path_int(pk), project_id=project_id,
        note=str(data.get("note") or ""),
    )
    commit(conn)
    return ok(result)


def _batch_ids(data: dict[str, Any]) -> list[int]:
    raw = data.get("ids")
    if not isinstance(raw, list) or not raw:
        raise AppError(ErrorCode.PARAM_ERROR, "ids 必须是非空数组")
    ids: list[int] = []
    for item in raw:
        value = optional_int(item, "ids")
        if value:
            ids.append(int(value))
    return ids


@bp.post("/batch-confirm")
def batch_confirm() -> Response:
    """批量确认写回：逐条校验，单条失败不影响其它条，返回逐条结果给前端复盘。"""
    conn = db()
    data = body()
    ids = _batch_ids(data)
    project_id = optional_int(data.get("projectId"), "projectId")
    if project_id is None:
        project_id = _project_id(required=False)
    result = ui_heal_service.batch_review(
        conn, ids, project_id=project_id, action="confirm",
        note=str(data.get("note") or ""),
    )
    commit(conn)
    return ok(result)


@bp.post("/batch-reject")
def batch_reject() -> Response:
    conn = db()
    data = body()
    ids = _batch_ids(data)
    project_id = optional_int(data.get("projectId"), "projectId")
    if project_id is None:
        project_id = _project_id(required=False)
    result = ui_heal_service.batch_review(
        conn, ids, project_id=project_id, action="reject",
        note=str(data.get("note") or ""),
    )
    commit(conn)
    return ok(result)
