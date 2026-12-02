"""需求测试流水线（V2.9.0 主线 2）。

不另造第二套执行引擎：三个领域步骤（需求评审 → 测试点拆解 → 用例生成）仍交给
``composite_service.run_composite`` 顺序跑真实模型，本服务只负责领域编排：

- 组装模板步骤，并用两个回调接上数据流：执行前把 ``{{steps.N.output}}`` /
  ``artifact:testpoints`` 解析成真实输入，模型成功后立即把结构化产物落到
  ``biz_ai_pipeline_artifact``；
- 跑完做纯本地的覆盖门禁（不烧额度），结论决定进人工审核还是判失败；
- 人工评审通过后才把测试点物化进 ``biz_module``、用例草稿物化成正式用例，
  草稿阶段绝不写正式资产。

运行状态独立于 AI 任务队列：running → awaiting_review → adopted，
失败 / 取消各有独立状态；模型跑完等审核时不记 success。
"""

from __future__ import annotations

import logging
import re
import sqlite3
from collections.abc import Callable
from typing import Any

from ..ai.capability_codes import (
    CAP_CASE_GENERATION,
    CAP_REQUIREMENT_CONFIRM,
    CAP_TESTPOINT_GENERATION,
)
from ..common.enums import CASE_PRIORITY, CASE_TYPE
from ..common.time_utils import utcnow_iso
from ..errors import AppError, ErrorCode
from ..logging_setup import log_event
from ..repositories.ai_session_repo import AISessionRepository, AITaskRepository
from ..repositories.base import dumps
from ..repositories.module_repo import ModuleRepository, module_role_names
from ..repositories.pipeline_repo import (
    ARTIFACT_CASE_DRAFTS,
    ARTIFACT_COVERAGE_AUDIT,
    ARTIFACT_DEDUP_REPORT,
    ARTIFACT_REQUIREMENT_REVIEW,
    ARTIFACT_REVIEW_RESULT,
    ARTIFACT_TESTPOINTS,
    PIPELINE_AWAITING_REVIEW,
    PIPELINE_CANCELLED,
    PIPELINE_FAILED,
    PIPELINE_RUNNING,
    REVIEW_APPROVED,
    REVIEW_PENDING,
    REVIEW_REJECTED,
    PipelineArtifactRepository,
    PipelineRunRepository,
)
from ..repositories.project_repo import ProjectRepository
from ..repositories.requirement_repo import RequirementRepository
from ..repositories.sys_config_repo import SysConfigRepository
from ..repositories.test_case_repo import TestCaseRepository
from . import (
    ai_input_service,
    attachment_service,
    business_attachment_service,
    composite_service,
    dedup_service,
    lab_service,
    nav_badge_service,
    prompt_guard_service,
)
from .pipeline_coverage import (
    LEAF_MATCH_THRESHOLD,
    audit_coverage,
    normalize_text,
    tokenize,
)

logger = logging.getLogger(__name__)

TEMPLATE_CODE = "requirement_to_cases"
CONFIG_GATE_MODE_KEY = "ai.pipeline.coverage_gate_mode"
GATE_WARN = "warn"
GATE_BLOCK = "block"

#: 版本参数哨兵：未显式传 versionId 时跟随需求自身版本
FOLLOW_REQUIREMENT_VERSION = object()

_DEFAULT_CASE_TYPES = ("functional", "exception", "boundary", "interface", "security", "ui")
_DEFAULT_CASE_COUNT = 10

_STEP_OUTPUT_RE = re.compile(r"\{\{steps\.(\d+)\.output\}\}")
_ARTIFACT_RE = re.compile(r"artifact:([a-z_]+)")


# ---------------- 输入与模板 ----------------

def _requirement_text(req: dict[str, Any]) -> str:
    parts = [f"需求标题：{req.get('title') or ''}"]
    if req.get("content"):
        parts.append(f"需求描述：{req['content']}")
    if req.get("tags"):
        parts.append(f"标签：{req['tags']}")
    if req.get("priority"):
        parts.append(f"优先级：{req['priority']}")
    return "\n".join(part for part in parts if part.strip())


def _requirement_attachment_input(
    conn: sqlite3.Connection,
    requirement_id: int,
    *,
    profile_id: int | None,
) -> tuple[str, dict[str, Any]]:
    """把需求的持久附件收敛成可拼进提示词的文本与留档摘要。

    文档复用 ``attachment_service`` 抽文本，图片复用 ``ai_input_service`` 的
    转写链路（视觉不可用 / 转写失败只留说明，不阻塞流水线）；两类内容都过同一套
    提示词注入守卫，与 AI 入口的口径保持一致。
    """
    rows = conn.execute(
        "SELECT * FROM biz_attachment"
        " WHERE owner_type = 'requirement' AND owner_id = ? AND is_deleted = 0"
        " ORDER BY id LIMIT ?",
        (int(requirement_id), ai_input_service.MAX_ATTACHMENTS),
    ).fetchall()
    summary: dict[str, Any] = {"files": [], "images": [], "notes": []}
    if not rows:
        return "", summary

    blocks: list[str] = []
    image_urls: list[str] = []
    image_names: list[str] = []
    for row in rows:
        item = dict(row)
        name = str(item.get("original_name") or item.get("file_name") or "附件")
        try:
            raw = business_attachment_service.file_path(conn, item).read_bytes()
        except OSError:
            summary["notes"].append(f"《{name}》文件已丢失，已跳过")
            continue
        kind = str(item.get("kind") or "")
        if kind == "image" or attachment_service.is_image(name):
            if len(image_urls) >= ai_input_service.MAX_IMAGES:
                summary["notes"].append(
                    f"图片最多 {ai_input_service.MAX_IMAGES} 张，《{name}》已忽略"
                )
                continue
            media_type = str(item.get("mime") or "").lower()
            if media_type not in attachment_service.VISION_IMAGE_TYPES:
                summary["notes"].append(
                    f"《{name}》的 {media_type or '未知格式'} 暂不支持多模态输入，已跳过图片"
                )
                continue
            image_urls.append(attachment_service.to_data_url(media_type, raw))
            image_names.append(name)
            summary["images"].append({"fileName": name})
            continue
        if not attachment_service.is_document(name):
            summary["notes"].append(f"《{name}》不是可解析的文档格式，已跳过")
            continue
        extracted = attachment_service.extract_document(name, raw)
        if extracted.note:
            summary["notes"].append(f"《{name}》{extracted.note}")
        text = extracted.text.strip()
        if not text:
            summary["notes"].append(f"《{name}》没有抽取到文本，已跳过")
            continue
        guarded = prompt_guard_service.sanitize(text, source=name)
        note = guarded.note(name)
        if note:
            summary["notes"].append(note)
        body = guarded.text[: ai_input_service.MAX_DOC_CHARS]
        blocks.append(
            f"{ai_input_service.DOC_PREFIX}{name}】\n（{ai_input_service.ATTACHMENT_GUARD}）\n{body}"
        )
        summary["files"].append({"fileName": name, "chars": len(body)})

    if image_urls:
        try:
            transcribed, image_note = ai_input_service.describe_images(
                conn, image_urls, profile_id=profile_id
            )
        except Exception as exc:  # noqa: BLE001 - 图片预处理是附加项，失败不得阻断主流水线
            transcribed, image_note = "", f"图片转写失败，已跳过：{exc.__class__.__name__}"
        if image_note:
            summary["notes"].append(image_note)
        transcribed = transcribed.strip()
        if transcribed:
            guarded = prompt_guard_service.sanitize(transcribed, source="图片转写")
            note = guarded.note("图片转写")
            if note:
                summary["notes"].append(note)
            blocks.append(
                f"【图片附件：{'、'.join(image_names)}】\n"
                f"（{ai_input_service.IMAGE_GUARD_NOTE}）\n{guarded.text}"
            )
    return "\n\n".join(blocks), summary


def build_template_steps(
    requirement_text: str,
    project_name: str,
    case_types: tuple[str, ...] | list[str],
    count: int,
) -> list[dict[str, Any]]:
    """构造需求→用例的固定三步；第三步通过 artifact 占位接上测试点产物。"""
    case_requirement = (
        requirement_text
        + "\n\n# 已拆解测试点（生成的用例必须逐项覆盖以下测试点）\nartifact:testpoints"
    )
    return [
        {
            "capability": CAP_REQUIREMENT_CONFIRM,
            "name": "需求评审",
            "variables": {"requirement": requirement_text, "projectName": project_name},
        },
        {
            "capability": CAP_TESTPOINT_GENERATION,
            "name": "测试点拆解",
            "variables": {
                "requirement": requirement_text,
                "projectName": project_name,
                "moduleCount": "",
                "outputTemplate": "",
            },
        },
        {
            "capability": CAP_CASE_GENERATION,
            "name": "用例生成",
            "variables": {
                "requirement": case_requirement,
                "projectName": project_name,
                "caseTypes": "、".join(case_types),
                "count": str(count),
                "outputTemplate": "",
            },
        },
    ]


def _render_testpoint_outline(tree: dict[str, Any]) -> str:
    lines: list[str] = []

    def walk(node: dict[str, Any], depth: int) -> None:
        name = str(node.get("name") or "").strip()
        if not name:
            return
        priority = str(node.get("priority") or "").strip()
        lines.append("  " * depth + "- " + name + (f"（{priority}）" if priority else ""))
        for child in node.get("children") or []:
            if isinstance(child, dict):
                walk(child, depth + 1)

    walk(tree, 0)
    return "\n".join(lines)


def _render_artifact(artifact_type: str, payload: Any) -> str:
    if payload is None:
        return ""
    if artifact_type == ARTIFACT_TESTPOINTS and isinstance(payload, dict):
        return _render_testpoint_outline(payload)
    if isinstance(payload, str):
        return payload
    return dumps(payload)


def _make_variable_resolver(
    artifacts: dict[str, Any],
) -> Callable[[dict[str, Any], dict[int, str]], dict[str, Any]]:
    """执行前解析步骤变量里的步骤输出 / 产物占位。"""

    def resolve(step: dict[str, Any], step_outputs: dict[int, str]) -> dict[str, Any]:
        variables = dict(step.get("variables") or {})
        for key, value in list(variables.items()):
            if not isinstance(value, str):
                continue
            value = _STEP_OUTPUT_RE.sub(
                lambda match: step_outputs.get(int(match.group(1)), ""), value
            )
            value = _ARTIFACT_RE.sub(
                lambda match: _render_artifact(match.group(1), artifacts.get(match.group(1))),
                value,
            )
            variables[key] = value
        return variables

    return resolve


def _make_step_hook(
    run_id: int,
    artifact_repo: PipelineArtifactRepository,
    artifacts: dict[str, Any],
) -> Callable[[dict[str, Any], Any], None]:
    """模型成功返回后立即落结构化产物，并缓存进闭包供后续步骤解析。"""

    def hook(step: dict[str, Any], result: Any) -> None:
        capability = str(step.get("capability") or "")
        order = int(step.get("order") or 0)
        name = str(step.get("name") or "")
        if capability == CAP_REQUIREMENT_CONFIRM:
            artifact_type = ARTIFACT_REQUIREMENT_REVIEW
            payload: Any = {"markdown": result.output, "model": result.model}
        elif capability == CAP_TESTPOINT_GENERATION:
            artifact_type = ARTIFACT_TESTPOINTS
            tree = result.parsed if isinstance(result.parsed, dict) else lab_service.extract_json(result.output)
            payload = tree if isinstance(tree, dict) else {}
        elif capability == CAP_CASE_GENERATION:
            artifact_type = ARTIFACT_CASE_DRAFTS
            cases = result.parsed if isinstance(result.parsed, list) else lab_service.extract_json(result.output)
            payload = cases if isinstance(cases, list) else []
        else:
            return
        artifacts[artifact_type] = payload
        artifact_repo.upsert(run_id, artifact_type, payload, step_order=order, step_name=name)

    return hook


# ---------------- 启动与收尾 ----------------

def _gate_mode(conn: sqlite3.Connection, override: str) -> str:
    if override in (GATE_WARN, GATE_BLOCK):
        return override
    configured = str(SysConfigRepository(conn).get_value(CONFIG_GATE_MODE_KEY, GATE_WARN) or GATE_WARN)
    return GATE_BLOCK if configured == GATE_BLOCK else GATE_WARN


def start_requirement_pipeline(
    conn: sqlite3.Connection,
    *,
    project_id: int,
    requirement_id: int,
    gate_mode: str = GATE_WARN,
    profile_id: int | None = None,
    session_id: int | None = None,
    case_types: list[str] | None = None,
    count: int | None = None,
    version_id: Any = FOLLOW_REQUIREMENT_VERSION,
    dedup_mode: str | None = None,
    cancel_check: Callable[[], bool] | None = None,
) -> dict[str, Any]:
    project = ProjectRepository(conn).get(project_id)
    if project is None:
        raise AppError(ErrorCode.RESOURCE_NOT_FOUND, "项目不存在")
    req = RequirementRepository(conn).get(requirement_id)
    if req is None:
        raise AppError(ErrorCode.RESOURCE_NOT_FOUND, "需求不存在")
    if int(req["project_id"]) != int(project_id):
        raise AppError(ErrorCode.PARAM_ERROR, "需求不属于该项目")

    module_repo = ModuleRepository(conn)
    bound_module_id = module_repo.active_id(req.get("module_id"), project_id)
    if req.get("module_id") and bound_module_id is None:
        # 需求挂的测试节点已被删除/跨项目：解绑后再跑，否则能力绑定解析会直接报「功能点不存在」
        conn.execute(
            "UPDATE biz_requirement SET module_id = NULL, updated_at = ? WHERE id = ?",
            (utcnow_iso(), requirement_id),
        )
        conn.commit()
        logger.info(
            "需求 %s 指向的测试节点 %s 已不存在，已解绑并继续执行流水线",
            requirement_id, req.get("module_id"),
        )

    project_name = str(project.get("name") or "")
    types = tuple(t for t in (case_types or _DEFAULT_CASE_TYPES) if t in CASE_TYPE) or _DEFAULT_CASE_TYPES
    case_count = max(1, min(int(count or _DEFAULT_CASE_COUNT), 50))
    if version_id is FOLLOW_REQUIREMENT_VERSION:
        target_version_id = req.get("version_id")
    else:
        target_version_id = version_id
    resolved_dedup_mode = dedup_service.resolve_mode(
        conn, CAP_CASE_GENERATION, requested=dedup_mode,
    )
    requirement_text = _requirement_text(dict(req))
    attachment_text, attachment_summary = _requirement_attachment_input(
        conn, requirement_id, profile_id=profile_id
    )
    if attachment_text:
        requirement_text = f"{requirement_text}\n\n{attachment_text}"

    raw_steps = build_template_steps(requirement_text, project_name, types, case_count)
    steps = composite_service.normalize_steps(raw_steps)

    run_repo = PipelineRunRepository(conn)
    artifact_repo = PipelineArtifactRepository(conn)
    run_id = run_repo.create_run(
        project_id=project_id,
        requirement_id=requirement_id,
        version_id=target_version_id,
        session_id=session_id,
        title=f"需求→用例：{req.get('title') or ''}"[:200],
        requirement_title=str(req.get("title") or ""),
        input_payload={
            "requirementId": requirement_id,
            "caseTypes": list(types),
            "count": case_count,
            "gateMode": _gate_mode(conn, gate_mode),
            "versionId": target_version_id,
            "dedupMode": resolved_dedup_mode,
            "attachments": attachment_summary,
        },
        steps=[{"order": s["order"], "capability": s["capability"], "stepName": s["name"]}
               for s in steps],
    )
    conn.commit()

    file_count = len(attachment_summary["files"])
    image_count = len(attachment_summary["images"])
    if file_count or image_count:
        log_event(
            logger,
            "pipeline_attachments_included",
            runId=run_id,
            requirementId=requirement_id,
            fileCount=file_count,
            imageCount=image_count,
            fileNames="；".join(str(item.get("fileName") or "") for item in attachment_summary["files"]),
            imageNames="；".join(str(item.get("fileName") or "") for item in attachment_summary["images"]),
            skipped=len(attachment_summary["notes"]),
        )

    session_repo = AISessionRepository(conn)
    if session_id is None or session_repo.get(session_id) is None:
        session_id = session_repo.insert({"title": f"需求流水线-{req.get('title') or run_id}",
                                          "module": "requirement_pipeline"})
        conn.commit()

    artifacts: dict[str, Any] = {}
    mode = _gate_mode(conn, gate_mode)
    composite = composite_service.run_composite(
        conn,
        steps=steps,
        session_id=session_id,
        profile_id=profile_id,
        module_id=bound_module_id,
        project_id=project_id,
        title=f"需求→用例：{req.get('title') or ''}",
        variable_resolver=_make_variable_resolver(artifacts),
        step_success_hook=_make_step_hook(run_id, artifact_repo, artifacts),
        cancel_check=cancel_check,
    )
    run_repo.attach_task(run_id, int(composite["parentTaskId"]), int(session_id))
    conn.commit()

    status = str(composite.get("status") or "")
    if status == "cancelled":
        run_repo.transition(run_id, PIPELINE_CANCELLED, error_message="用户取消")
        conn.commit()
        return get_run_detail(conn, run_id)
    if status == "failed":
        run_repo.transition(run_id, PIPELINE_FAILED,
                            error_message=str(composite.get("errorMessage") or "流水线执行失败"))
        conn.commit()
        return get_run_detail(conn, run_id)

    tree_raw = artifacts.get(ARTIFACT_TESTPOINTS)
    tree: dict[str, Any] = tree_raw if isinstance(tree_raw, dict) else {}
    cases_raw = artifacts.get(ARTIFACT_CASE_DRAFTS)
    cases: list[dict[str, Any]] = (
        [item for item in cases_raw if isinstance(item, dict)]
        if isinstance(cases_raw, list) else []
    )

    # 生成去重（纯本地确定性计算，不烧额度）：用例草稿逐条判重，测试点树拍平叶子判重。
    # 读库失败只留痕、不判死流水线——草稿按原样进入人工审核。
    try:
        kept_cases, case_dedup = dedup_service.dedup_output(
            conn, CAP_CASE_GENERATION, cases,
            project_id=project_id, module_id=bound_module_id,
            requirement_id=requirement_id, mode=resolved_dedup_mode,
        )
        if len(kept_cases) != len(cases):
            cases = [item for item in kept_cases if isinstance(item, dict)]
            artifacts[ARTIFACT_CASE_DRAFTS] = cases
            artifact_repo.upsert(run_id, ARTIFACT_CASE_DRAFTS, cases,
                                 step_order=len(steps), step_name="用例生成")
        _, testpoint_dedup = dedup_service.dedup_output(
            conn, CAP_TESTPOINT_GENERATION, tree,
            project_id=project_id, mode=resolved_dedup_mode,
        )
    except (sqlite3.Error, OSError, ValueError) as exc:
        logger.warning("流水线生成去重失败（runId=%s）: %s", run_id, exc)
        case_dedup = dedup_service.DedupReport(
            capability=CAP_CASE_GENERATION, unit="用例", mode=resolved_dedup_mode)
        case_dedup.notes.append(f"去重比对失败（{exc.__class__.__name__}），草稿按原样进入审核")
        testpoint_dedup = dedup_service.DedupReport(
            capability=CAP_TESTPOINT_GENERATION, unit="测试点", mode=resolved_dedup_mode)
        testpoint_dedup.notes.append("测试点去重未能执行，按原样进入审核")
    dedup_payload = {
        "cases": case_dedup.as_dict(),
        "testpoints": testpoint_dedup.as_dict(),
    }
    artifact_repo.upsert(run_id, ARTIFACT_DEDUP_REPORT, dedup_payload,
                         step_order=len(steps) + 1, step_name="生成去重")
    conn.commit()
    log_event(
        logger, "pipeline_dedup_applied", runId=run_id, requirementId=requirement_id,
        caseMode=case_dedup.mode, caseCompared=case_dedup.compared,
        caseSuspect=len(case_dedup.suspected), caseDropped=case_dedup.dropped_count,
        testpointCompared=testpoint_dedup.compared, testpointHits=len(testpoint_dedup.hits),
    )

    audit = audit_coverage(tree, cases)
    audit["mode"] = mode
    run_repo.save_gate(run_id, audit)
    artifact_repo.upsert(run_id, ARTIFACT_COVERAGE_AUDIT, audit,
                         step_order=len(steps) + 2, step_name="覆盖门禁")
    conn.commit()

    if mode == GATE_BLOCK and not audit["passed"]:
        run_repo.transition(
            run_id, PIPELINE_FAILED,
            error_message="覆盖门禁阻断：" + "；".join(audit["critical"]),
        )
    else:
        run_repo.transition(run_id, PIPELINE_AWAITING_REVIEW, review_status=REVIEW_PENDING)
    conn.commit()
    return get_run_detail(conn, run_id)


# ---------------- 读取 ----------------

def _present_artifact(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": row.get("id"),
        "artifactType": row.get("artifact_type"),
        "stepOrder": row.get("step_order"),
        "stepName": row.get("step_name"),
        "status": row.get("status"),
        "payload": row.get("payload"),
        "createdAt": row.get("created_at"),
    }


def get_run_detail(conn: sqlite3.Connection, run_id: int) -> dict[str, Any]:
    run = PipelineRunRepository(conn).get_detail(run_id)
    if run is None:
        raise AppError(ErrorCode.RESOURCE_NOT_FOUND, "流水线运行不存在")
    artifacts = PipelineArtifactRepository(conn).list_by_run(run_id)
    run["artifacts"] = [_present_artifact(row) for row in artifacts]
    return run


def list_runs(
    conn: sqlite3.Connection,
    project_id: int,
    *,
    status: str = "",
    page_num: int = 1,
    page_size: int = 20,
) -> dict[str, Any]:
    items, total = PipelineRunRepository(conn).list_scoped(
        project_id, status=status, page_num=page_num, page_size=page_size
    )
    return {"list": items, "total": total, "pageNum": page_num,
            "pageSize": max(1, min(int(page_size or 20), 100))}


# ---------------- 人工评审 ----------------

def review_run(
    conn: sqlite3.Connection,
    run_id: int,
    decision: str,
    comment: str = "",
) -> dict[str, Any]:
    run_repo = PipelineRunRepository(conn)
    run = run_repo.get_detail(run_id)
    if run is None:
        raise AppError(ErrorCode.RESOURCE_NOT_FOUND, "流水线运行不存在")
    if run["status"] != PIPELINE_AWAITING_REVIEW:
        raise AppError(ErrorCode.ILLEGAL_OPERATION, "只有待审核的运行才能评审")
    if decision not in (REVIEW_APPROVED, REVIEW_REJECTED):
        raise AppError(ErrorCode.PARAM_ERROR, "评审结论只能是 approved / rejected")
    review = {
        "decision": decision,
        "comment": str(comment or "")[:1000],
        "reviewedAt": utcnow_iso(),
    }
    run_repo.save_review(run_id, decision, review)
    PipelineArtifactRepository(conn).upsert(
        run_id, ARTIFACT_REVIEW_RESULT, review, step_order=0, step_name="人工评审"
    )
    conn.commit()
    return get_run_detail(conn, run_id)


# ---------------- 采纳物化 ----------------

def _materialize_modules(
    conn: sqlite3.Connection,
    project_id: int,
    tree: dict[str, Any],
    base_parent_id: int | None,
) -> tuple[int | None, dict[str, int], int]:
    """把测试点树物化进模块树，返回 (根模块 id, 叶子路径→模块 id, 新建数)。

    同 parent + 同名（忽略大小写）复用，不重复建；超出层级上限时向最近可建节点收敛，
    绝不触发 create_node 的深度异常。
    """
    repo = ModuleRepository(conn)
    roles = module_role_names(conn)
    max_levels = len(roles)
    start_index = 0 if base_parent_id is None else repo.depth_of(base_parent_id) + 1
    leaf_map: dict[str, int] = {}
    created = 0

    def role_for(level_index: int) -> str:
        return roles[min(level_index, max_levels - 1)]

    def find_child(parent_id: int | None, name: str) -> int | None:
        for row in repo.list_children(project_id, parent_id):
            if str(row["name"]).strip().lower() == name.strip().lower():
                return int(row["id"])
        return None

    def walk(node: dict[str, Any], parent_id: int | None, level_index: int,
             path_parts: list[str]) -> int | None:
        nonlocal created
        name = str(node.get("name") or "").strip()
        if not name:
            return parent_id
        if level_index >= max_levels:
            current_id = parent_id  # 超层级：收敛，不再新建
        else:
            existing = find_child(parent_id, name)
            if existing is not None:
                current_id = existing
            else:
                current_id = repo.create_node(
                    project_id, name,
                    node_type=role_for(level_index), parent_id=parent_id,
                )
                created += 1
        path = "/".join(path_parts + [name])
        children = [child for child in (node.get("children") or []) if isinstance(child, dict)]
        if not children:
            if current_id is not None:
                leaf_map[path] = current_id
        else:
            next_index = level_index + 1 if level_index < max_levels else level_index
            for child in children:
                walk(child, current_id, next_index, path_parts + [name])
        return current_id

    root_id = walk(tree, base_parent_id, start_index, [])
    return root_id, leaf_map, created


def _case_text(case: dict[str, Any]) -> str:
    parts = [case.get("title"), case.get("tags"), case.get("preconditions"),
             case.get("expectedResult")]
    for step in case.get("steps") or []:
        if isinstance(step, dict):
            parts.append(step.get("action"))
            parts.append(step.get("expected"))
    return normalize_text(" ".join(str(part or "") for part in parts))


def _target_module(case: dict[str, Any], leaf_map: dict[str, int],
                   root_id: int | None) -> int | None:
    if not leaf_map:
        return root_id
    case_tokens = tokenize(_case_text(case))
    case_text = _case_text(case)
    best_path = ""
    best_score = 0.0
    for path in leaf_map:
        leaf_name = path.split("/")[-1]
        leaf_tokens = tokenize(leaf_name)
        normalized_leaf = normalize_text(leaf_name)
        if normalized_leaf and normalized_leaf in case_text:
            best_path, best_score = path, 1.0
            break
        if not leaf_tokens:
            continue
        score = len(leaf_tokens & case_tokens) / len(leaf_tokens)
        if score > best_score:
            best_path, best_score = path, score
    if best_path and best_score >= LEAF_MATCH_THRESHOLD:
        return leaf_map[best_path]
    return root_id


def _coerce_steps(raw_steps: Any) -> list[dict[str, str]]:
    if not isinstance(raw_steps, list):
        return []
    steps: list[dict[str, str]] = []
    for item in raw_steps:
        if not isinstance(item, dict):
            continue
        action = str(item.get("action") or "").strip()
        expected = str(item.get("expected") or "").strip()
        if action or expected:
            steps.append({"action": action, "expected": expected})
    return steps


def adopt_run(
    conn: sqlite3.Connection,
    run_id: int,
    selected_indexes: list[int] | None = None,
) -> dict[str, Any]:
    run_repo = PipelineRunRepository(conn)
    artifact_repo = PipelineArtifactRepository(conn)
    run = run_repo.get_detail(run_id)
    if run is None:
        raise AppError(ErrorCode.RESOURCE_NOT_FOUND, "流水线运行不存在")
    if run["status"] == "adopted":
        return run  # 幂等：已采纳直接回传既有结论，不重复建资产

    if run["status"] != PIPELINE_AWAITING_REVIEW:
        raise AppError(ErrorCode.ILLEGAL_OPERATION, "只有待审核的运行才能采纳")
    if run["reviewStatus"] != REVIEW_APPROVED:
        raise AppError(ErrorCode.ILLEGAL_OPERATION, "评审通过后才能采纳为正式资产")

    project_id = int(run["projectId"])
    requirement_id = run.get("requirementId")
    version_id = run.get("versionId")

    tree_artifact = artifact_repo.get_by_type(run_id, ARTIFACT_TESTPOINTS)
    cases_artifact = artifact_repo.get_by_type(run_id, ARTIFACT_CASE_DRAFTS)
    tree = (tree_artifact or {}).get("payload") or {}
    cases = (cases_artifact or {}).get("payload") or []
    if not isinstance(tree, dict):
        tree = {}
    if not isinstance(cases, list):
        cases = []
    if selected_indexes is not None:
        # 前端逐条勾选后提交下标集（对齐去重后的草稿数组）；显式传了就只物化勾选的
        normalized = [int(index) for index in selected_indexes]
        if any(not 0 <= index < len(cases) for index in normalized):
            raise AppError(ErrorCode.PARAM_ERROR, "勾选的用例下标越界，请刷新后重试")
        if not normalized:
            raise AppError(ErrorCode.PARAM_ERROR, "至少勾选一条用例草稿再采纳")
        cases = [cases[index] for index in dict.fromkeys(normalized)]

    requirement = RequirementRepository(conn).get(requirement_id) if requirement_id else None
    base_parent_id = (
        ModuleRepository(conn).active_id(requirement.get("module_id"), project_id)
        if requirement else None
    )
    root_id, leaf_map, modules_created = _materialize_modules(
        conn, project_id, tree, base_parent_id
    )

    if requirement is not None and base_parent_id is None and root_id is not None:
        conn.execute(
            "UPDATE biz_requirement SET module_id = ?, updated_at = ? WHERE id = ?",
            (root_id, utcnow_iso(), requirement_id),
        )

    case_repo = TestCaseRepository(conn)
    created_cases: list[dict[str, Any]] = []
    for item in cases:
        if not isinstance(item, dict):
            continue
        title = str(item.get("title") or "").strip()
        if not title:
            continue
        case_type = str(item.get("caseType") or "functional")
        if case_type not in CASE_TYPE:
            case_type = "functional"
        priority = str(item.get("priority") or "P2")
        if priority not in CASE_PRIORITY:
            priority = "P2"
        module_id = _target_module(item, leaf_map, root_id)
        case_no = case_repo.next_case_no(project_id, case_type)
        new_id = case_repo.insert({
            "project_id": project_id,
            "requirement_id": requirement_id,
            "module_id": module_id,
            "version_id": version_id,
            "case_no": case_no,
            "title": title[:200],
            "case_type": case_type,
            "priority": priority,
            "status": "not_executed",
            "preconditions": str(item.get("preconditions") or ""),
            "steps_json": dumps(_coerce_steps(item.get("steps"))),
            "expected_result": str(item.get("expectedResult") or ""),
            "actual_result": "",
            "tags": str(item.get("tags") or ""),
            "extra_json": dumps({}),
            "source": "ai_generated",
            "creator": "ai_pipeline",
        })
        created_cases.append({"id": new_id, "caseNo": case_no, "moduleId": module_id})

    nav_badge_service.increase_for(conn, "cases", len(created_cases))
    adopted = {
        "rootModuleId": root_id,
        "modulesCreated": modules_created,
        "casesCreated": len(created_cases),
        "cases": created_cases,
        "adoptedAt": utcnow_iso(),
    }
    run_repo.save_adopted(run_id, adopted)
    conn.commit()
    return get_run_detail(conn, run_id)


# ---------------- 取消 ----------------

def cancel_run(conn: sqlite3.Connection, run_id: int) -> dict[str, Any]:
    run_repo = PipelineRunRepository(conn)
    run = run_repo.get_detail(run_id)
    if run is None:
        raise AppError(ErrorCode.RESOURCE_NOT_FOUND, "流水线运行不存在")
    if run["status"] != PIPELINE_RUNNING:
        return get_run_detail(conn, run_id)
    parent_task_id = run.get("parentTaskId")
    if parent_task_id:
        AITaskRepository(conn).finish(int(parent_task_id), "cancelled", None, None, "用户取消")
    run_repo.transition(run_id, PIPELINE_CANCELLED, error_message="用户取消")
    conn.commit()
    return get_run_detail(conn, run_id)
