"""需求测试流水线（V2.9.0 主线 2）。

不另造第二套执行引擎：三个领域步骤（需求评审 → 测试点拆解 → 用例生成）仍交给
``composite_service.run_composite`` 顺序跑真实模型，本服务只负责领域编排：

- 组装模板步骤，并用两个回调接上数据流：执行前把 ``{{steps.N.output}}`` /
  ``artifact:testpoints`` 解析成真实输入，模型成功后立即把结构化产物落到
  ``biz_ai_pipeline_artifact``；
- 跑完做纯本地的覆盖门禁（不烧额度），结论决定进人工审核还是判失败；
- 人工评审通过后才把测试点物化进 ``biz_module``、用例草稿物化成正式用例，
  草稿阶段绝不写正式资产。

运行状态独立于 AI 任务队列：running → awaiting_review → approved → adopted，
评审驳回落到 rejected，失败 / 取消各有独立状态；模型跑完等审核时不记 success。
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
    ARTIFACT_ACCEPTANCE_CRITERIA,
    ARTIFACT_CASE_DRAFTS,
    ARTIFACT_CASE_DRAFTS_BASELINE,
    ARTIFACT_CLARIFICATION_SYNC,
    ARTIFACT_COVERAGE_AUDIT,
    ARTIFACT_DEDUP_REPORT,
    ARTIFACT_OPEN_QUESTIONS,
    ARTIFACT_REQUIREMENT_REVIEW,
    ARTIFACT_REVIEW_ITEMS,
    ARTIFACT_REVIEW_RESULT,
    ARTIFACT_TESTPOINTS,
    PIPELINE_ADOPTED,
    PIPELINE_APPROVED,
    PIPELINE_AWAITING_REVIEW,
    PIPELINE_CANCELLED,
    PIPELINE_FAILED,
    PIPELINE_REJECTED,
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
    pipeline_review,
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
#: 需求流水线会话的 module 落库值；中文名由 capability_codes.PSEUDO_CAPABILITY_LABELS 兜底
PIPELINE_SESSION_MODULE = "requirement_pipeline"
CONFIG_GATE_MODE_KEY = "ai.pipeline.coverage_gate_mode"
GATE_WARN = "warn"
GATE_BLOCK = "block"

#: 评审条目逐条判定：豁免必须写理由；口径仍是 warn/block，只是给出「不同意但放行」的出口。
ITEM_DECISIONS = ("pending", "ok", "disputed", "waived")
#: 待确认问题处理状态：followup 表示还需追问，不回写需求正文。
QUESTION_STATUSES = ("pending", "clarified", "ignored", "followup")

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
    parent_run_id: int | None = None,
    reuse_revisions: bool = False,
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
    if reuse_revisions and parent_run_id:
        # 带修订重跑：需求评审段直接沿用上一轮结论，省一次模型调用也保住人工逐条判定
        steps = _renumber_steps([step for step in steps
                                 if str(step.get("capability")) != CAP_REQUIREMENT_CONFIRM])
        if not steps:
            raise AppError(ErrorCode.PARAM_ERROR, "没有可重跑的流水线步骤")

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
        parent_run_id=parent_run_id,
    )
    conn.commit()

    # 未显式传入取消检查时，默认按库里的运行状态判断：取消接口改状态后，下一步即停
    if cancel_check is None:
        cancel_check = lambda: _cancel_requested(conn, run_id)  # noqa: E731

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
                                          "module": PIPELINE_SESSION_MODULE})
        conn.commit()

    artifacts: dict[str, Any] = {}
    if reuse_revisions and parent_run_id:
        artifacts[ARTIFACT_REQUIREMENT_REVIEW] = _inherit_review_artifacts(
            artifact_repo, run_id, int(parent_run_id))
        conn.commit()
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

    if cancel_check is not None and cancel_check():
        run_repo.transition(run_id, PIPELINE_CANCELLED, error_message="用户取消")
    elif mode == GATE_BLOCK and not audit["passed"]:
        run_repo.transition(
            run_id, PIPELINE_FAILED,
            error_message="覆盖门禁阻断：" + "；".join(audit["critical"]),
        )
    else:
        _seed_review_blocks(
            artifact_repo, run_id, artifacts,
            requirement_content=str(req.get("content") or ""),
            step_order=int(steps[0]["order"]) if steps else 1,
            step_name=str(steps[0].get("name") or "需求评审") if steps else "需求评审",
        )
        run_repo.transition(run_id, PIPELINE_AWAITING_REVIEW, review_status=REVIEW_PENDING)
    conn.commit()
    return get_run_detail(conn, run_id)


def _cancel_requested(conn: sqlite3.Connection, run_id: int) -> bool:
    """运行是否已被取消：取消接口写库后，流水线在步骤间按此提前收尾。"""
    row = conn.execute(
        "SELECT status FROM biz_ai_pipeline_run WHERE id = ?", (run_id,),
    ).fetchone()
    return bool(row and str(row[0]) == PIPELINE_CANCELLED)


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
    run_repo = PipelineRunRepository(conn)
    run = run_repo.get_detail(run_id)
    if run is None:
        raise AppError(ErrorCode.RESOURCE_NOT_FOUND, "流水线运行不存在")
    artifact_repo = PipelineArtifactRepository(conn)
    rows = artifact_repo.list_by_run(run_id)
    run["artifacts"] = [_present_artifact(row) for row in rows]
    rows_by_type = {str(row.get("artifact_type") or ""): row for row in rows}
    requirement_content = ""
    if run.get("requirementId"):
        req_row = RequirementRepository(conn).get(int(run["requirementId"]))
        requirement_content = str((req_row or {}).get("content") or "")
    run.update(_review_workbench(artifact_repo, run_id, rows_by_type, requirement_content))
    run["revisionRound"] = run_repo.revision_round(run_id)
    run["revisions"] = [
        {"id": item.get("id"), "status": item.get("status"),
         "round": int(run["revisionRound"]) + 1, "createdAt": item.get("createdAt")}
        for item in run_repo.list_revisions(run_id)
    ]
    return run


def list_runs(
    conn: sqlite3.Connection,
    project_id: int,
    *,
    status: str = "",
    requirement_id: int | None = None,
    clarification_synced: bool = False,
    page_num: int = 1,
    page_size: int = 20,
) -> dict[str, Any]:
    items, total = PipelineRunRepository(conn).list_scoped(
        project_id, status=status, requirement_id=requirement_id,
        clarification_synced=clarification_synced,
        page_num=page_num, page_size=page_size
    )
    # 列表也带回写标记：需求页「流水线增补」不必再对每条运行发详情请求
    sync_map = PipelineArtifactRepository(conn).clarification_sync_map(
        [int(item["id"]) for item in items if item.get("id") is not None]
    )
    for item in items:
        sync = sync_map.get(int(item["id"])) if item.get("id") is not None else None
        item["clarificationSync"] = sync or {}
    return {"list": items, "total": total, "pageNum": page_num,
            "pageSize": max(1, min(int(page_size or 20), 100))}


# ---------------- 审阅工作台（条目 / 澄清 / 验收标准） ----------------

#: 单次回传的草稿上限，与评审条目解析上限同量级，防住异常大 body
_MAX_DRAFT_ITEMS = 200


def _as_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _rows_from(payload: Any) -> list[dict[str, Any]]:
    values = payload.get("rows") if isinstance(payload, dict) else None
    if not isinstance(values, list):
        return []
    return [item for item in values if isinstance(item, dict)]


def _drafts_from(payload: Any) -> list[dict[str, Any]]:
    if not isinstance(payload, list):
        return []
    return [item for item in payload if isinstance(item, dict)]


def _artifact_rows(
    artifact_repo: PipelineArtifactRepository,
    run_id: int,
    artifact_type: str,
) -> list[dict[str, Any]]:
    return _rows_from((artifact_repo.get_by_type(run_id, artifact_type) or {}).get("payload"))


def _store_artifact_rows(
    artifact_repo: PipelineArtifactRepository,
    run_id: int,
    artifact_type: str,
    rows: list[dict[str, Any]],
    *,
    step_order: int | None = None,
    step_name: str | None = None,
) -> None:
    """``upsert`` 会连带覆盖 step_order/step_name，更新既有产物时必须回填原值。"""
    row = artifact_repo.get_by_type(run_id, artifact_type) or {}
    artifact_repo.upsert(
        run_id, artifact_type, {"rows": rows, "total": len(rows)},
        step_order=int(row.get("step_order") or 0) if step_order is None else int(step_order),
        step_name=str(row.get("step_name") or "") if step_name is None else str(step_name),
    )


def _review_step_of(
    artifact_repo: PipelineArtifactRepository,
    run_id: int,
) -> tuple[int, str]:
    row = artifact_repo.get_by_type(run_id, ARTIFACT_REQUIREMENT_REVIEW) or {}
    return int(row.get("step_order") or 1), str(row.get("step_name") or "需求评审")


def _parsed_items(
    artifact_repo: PipelineArtifactRepository,
    run_id: int,
) -> list[dict[str, Any]]:
    """历史运行没落条目产物时按评审正文现算，读的时候不落库、写的时候才落盘。"""
    payload = (artifact_repo.get_by_type(run_id, ARTIFACT_REQUIREMENT_REVIEW) or {}).get("payload")
    markdown = str(payload.get("markdown") or "") if isinstance(payload, dict) else ""
    return pipeline_review.parse_review_items(markdown)


def _workbench_items(
    artifact_repo: PipelineArtifactRepository,
    run_id: int,
) -> list[dict[str, Any]]:
    return _artifact_rows(artifact_repo, run_id, ARTIFACT_REVIEW_ITEMS) or _parsed_items(
        artifact_repo, run_id)


def _seed_review_blocks(
    artifact_repo: PipelineArtifactRepository,
    run_id: int,
    artifacts: dict[str, Any],
    *,
    requirement_content: str,
    step_order: int,
    step_name: str,
) -> None:
    """进人工审核前把评审正文切成条目，并派生「待确认问题 / 验收标准」两张面板。

    纯本地解析、不再调模型：切出来的只是给人逐条判定的载体，模型换措辞最多少一个条目，
    不会把没写的问题编出来。带修订重跑时条目已从上一轮继承，不覆盖人工判定。
    """
    if _artifact_rows(artifact_repo, run_id, ARTIFACT_REVIEW_ITEMS):
        return
    review = artifacts.get(ARTIFACT_REQUIREMENT_REVIEW)
    markdown = str(review.get("markdown") or "") if isinstance(review, dict) else ""
    items = pipeline_review.parse_review_items(markdown)
    _store_artifact_rows(artifact_repo, run_id, ARTIFACT_REVIEW_ITEMS, items,
                         step_order=step_order, step_name=step_name)
    _store_artifact_rows(artifact_repo, run_id, ARTIFACT_OPEN_QUESTIONS,
                         pipeline_review.question_rows(items),
                         step_order=step_order, step_name=step_name)
    _store_artifact_rows(artifact_repo, run_id, ARTIFACT_ACCEPTANCE_CRITERIA,
                         pipeline_review.criterion_rows(items, requirement_content),
                         step_order=step_order, step_name=step_name)


def _review_workbench(
    artifact_repo: PipelineArtifactRepository,
    run_id: int,
    rows_by_type: dict[str, dict[str, Any]],
    requirement_content: str,
) -> dict[str, Any]:
    """组装审核页要的三块面板 + 汇总，历史运行缺产物时按评审正文现算。"""
    items = _rows_from((rows_by_type.get(ARTIFACT_REVIEW_ITEMS) or {}).get("payload"))
    if not items:
        items = _parsed_items(artifact_repo, run_id)
    questions = _rows_from((rows_by_type.get(ARTIFACT_OPEN_QUESTIONS) or {}).get("payload"))
    if not questions:
        questions = pipeline_review.question_rows(items)
    criteria = _rows_from((rows_by_type.get(ARTIFACT_ACCEPTANCE_CRITERIA) or {}).get("payload"))
    if not criteria:
        criteria = pipeline_review.criterion_rows(items, requirement_content)
    drafts = _drafts_from((rows_by_type.get(ARTIFACT_CASE_DRAFTS) or {}).get("payload"))
    sync = (rows_by_type.get(ARTIFACT_CLARIFICATION_SYNC) or {}).get("payload")
    decisions = {name: 0 for name in ITEM_DECISIONS}
    total = 0
    from_parent = 0
    carried = 0
    for item in items:
        # 问题与验收标准走各自面板的状态/勾选，逐条判定汇总只统计普通评审意见
        if str(item.get("kind") or "item") != "item":
            continue
        total += 1
        key = str(item.get("decision") or "pending")
        key = key if key in decisions else "pending"
        decisions[key] += 1
        # 重跑沿用的条目单独计数：让前端能区分「本轮人工判定」与「上一轮带过来的判定」
        if item.get("inheritedFrom"):
            from_parent += 1
            if item.get("decidedInherited") and key != "pending":
                carried += 1
    decisions["total"] = total
    decisions["decided"] = total - decisions["pending"]
    decisions["fromParent"] = from_parent
    decisions["carriedFromParent"] = carried
    return {
        "reviewItems": items,
        "openQuestions": questions,
        "acceptanceCriteria": criteria,
        "decisionSummary": decisions,
        "clarificationSync": sync if isinstance(sync, dict) else {},
        "draftRevision": pipeline_review.revision_summary(drafts),
    }


def _require_editable(run: dict[str, Any]) -> None:
    # 评审通过但尚未采纳时仍允许继续改条目/草稿，直到采纳落库
    if run["status"] not in (PIPELINE_AWAITING_REVIEW, PIPELINE_APPROVED):
        raise AppError(ErrorCode.ILLEGAL_OPERATION, "只有待审核或待采纳的运行才能修改审阅结论")


def save_review_items(
    conn: sqlite3.Connection,
    run_id: int,
    decisions: list[dict[str, Any]],
) -> dict[str, Any]:
    """逐条判定评审意见：认可 / 有异议 / 豁免，豁免必须写理由。"""
    run_repo = PipelineRunRepository(conn)
    artifact_repo = PipelineArtifactRepository(conn)
    run = run_repo.get_detail(run_id)
    if run is None:
        raise AppError(ErrorCode.RESOURCE_NOT_FOUND, "流水线运行不存在")
    _require_editable(run)

    items = _workbench_items(artifact_repo, run_id)
    index = {str(item.get("id") or ""): item for item in items}
    changed = 0
    for entry in decisions[:pipeline_review.MAX_ITEMS]:
        item_id = str(entry.get("id") or "")
        item = index.get(item_id)
        if item is None:
            raise AppError(ErrorCode.PARAM_ERROR, f"评审条目 {item_id} 不存在，请刷新后重试")
        decision = str(entry.get("decision") or "pending")
        if decision not in ITEM_DECISIONS:
            raise AppError(ErrorCode.PARAM_ERROR, "评审判定只能是 pending / ok / disputed / waived")
        note = str(entry.get("note") or "")[:500]
        if decision == "waived" and not note.strip():
            raise AppError(ErrorCode.PARAM_ERROR, "豁免必须写明理由，否则无法追溯是谁放行了哪一条")
        human_changed = (str(item.get("decision")), str(item.get("note"))) != (decision, note)
        if human_changed:
            changed += 1
        item["decision"] = decision
        item["note"] = note
        item["decidedAt"] = utcnow_iso()
        if human_changed:
            # 本轮人工动过的条目不再算「沿用上轮判定」，含重置回待判定
            item["decidedInherited"] = False

    step_order, step_name = _review_step_of(artifact_repo, run_id)
    _store_artifact_rows(artifact_repo, run_id, ARTIFACT_REVIEW_ITEMS, items,
                         step_order=step_order, step_name=step_name)
    conn.commit()
    log_event(
        logger, "pipeline_review_items_saved", runId=run_id, changed=changed,
        waived=sum(1 for item in items if item.get("decision") == "waived"),
        disputed=sum(1 for item in items if item.get("decision") == "disputed"),
    )
    return get_run_detail(conn, run_id)


def _merge_panel_rows(
    existing: list[dict[str, Any]],
    incoming: list[dict[str, Any]],
    *,
    text_field: str,
) -> list[dict[str, Any]]:
    """面板按「全量回传」保存：同 id 就地改，没配得上 id 的算人工新增，未回传的视为删除。"""
    index = {str(row.get("id") or ""): row for row in existing}
    merged: list[dict[str, Any]] = []
    manual_no = sum(1 for row in existing if str(row.get("id") or "").startswith("manual."))
    for entry in incoming[:pipeline_review.MAX_ITEMS]:
        row_id = str(entry.get("id") or "")
        row = index.get(row_id)
        if row is None:
            text = str(entry.get(text_field) or "").strip()
            if not text:
                raise AppError(ErrorCode.PARAM_ERROR, "人工补充的条目必须填写内容")
            manual_no += 1
            row = {"id": row_id or f"manual.{manual_no}", "dimension": "人工补充",
                   "source": "manual", "synced": False}
            row[text_field] = text[:pipeline_review.MAX_TEXT]
        else:
            row[text_field] = str(entry.get(text_field) or row.get(text_field) or "")[
                :pipeline_review.MAX_TEXT]
            row["synced"] = bool(row.get("synced"))
        for field in ("status", "answer", "checked"):
            if field in entry:
                row[field] = entry[field]
        merged.append(row)
    return merged


def save_clarifications(
    conn: sqlite3.Connection,
    run_id: int,
    *,
    questions: list[dict[str, Any]] | None = None,
    criteria: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """保存待确认问题的处理状态与验收标准的勾选/编辑（含人工补充）。"""
    run_repo = PipelineRunRepository(conn)
    artifact_repo = PipelineArtifactRepository(conn)
    run = run_repo.get_detail(run_id)
    if run is None:
        raise AppError(ErrorCode.RESOURCE_NOT_FOUND, "流水线运行不存在")
    _require_editable(run)
    if questions is None and criteria is None:
        raise AppError(ErrorCode.PARAM_ERROR, "没有要保存的澄清或验收标准")

    step_order, step_name = _review_step_of(artifact_repo, run_id)
    if questions is not None:
        existing = _artifact_rows(artifact_repo, run_id, ARTIFACT_OPEN_QUESTIONS)
        if not existing:
            existing = pipeline_review.question_rows(_workbench_items(artifact_repo, run_id))
        rows = _merge_panel_rows(existing, questions, text_field="question")
        for row in rows:
            status = str(row.get("status") or "pending")
            if status not in QUESTION_STATUSES:
                raise AppError(ErrorCode.PARAM_ERROR,
                               "问题处理只能是 pending / clarified / ignored / followup")
            row["status"] = status
            row["answer"] = str(row.get("answer") or "")[:1000]
            if status == "clarified" and not str(row.get("answer") or "").strip():
                raise AppError(ErrorCode.PARAM_ERROR,
                               "标记已澄清要填答复，否则回写进需求的是空内容")
        _store_artifact_rows(artifact_repo, run_id, ARTIFACT_OPEN_QUESTIONS, rows,
                             step_order=step_order, step_name=step_name)
    if criteria is not None:
        existing = _artifact_rows(artifact_repo, run_id, ARTIFACT_ACCEPTANCE_CRITERIA)
        if not existing:
            existing = pipeline_review.criterion_rows(
                _workbench_items(artifact_repo, run_id), "")
        rows = _merge_panel_rows(existing, criteria, text_field="text")
        for row in rows:
            row["checked"] = bool(row.get("checked"))
            row.setdefault("alreadyCovered", False)
            if not str(row.get("text") or "").strip():
                raise AppError(ErrorCode.PARAM_ERROR, "验收标准不能为空")
        _store_artifact_rows(artifact_repo, run_id, ARTIFACT_ACCEPTANCE_CRITERIA, rows,
                             step_order=step_order, step_name=step_name)
    conn.commit()
    return get_run_detail(conn, run_id)


def sync_clarifications(conn: sqlite3.Connection, run_id: int) -> dict[str, Any]:
    """把已澄清的问题与已勾选的验收标准回写需求正文，并记下增补来自哪次运行。

    同一运行重复同步先摘掉上次写的小节，改答复后再点不会堆叠。
    """
    run_repo = PipelineRunRepository(conn)
    artifact_repo = PipelineArtifactRepository(conn)
    run = run_repo.get_detail(run_id)
    if run is None:
        raise AppError(ErrorCode.RESOURCE_NOT_FOUND, "流水线运行不存在")
    if run["status"] not in (
        PIPELINE_AWAITING_REVIEW, PIPELINE_APPROVED, PIPELINE_ADOPTED,
    ):
        raise AppError(ErrorCode.ILLEGAL_OPERATION, "运行已驳回、失败或取消，不能再回写澄清")
    requirement_id = run.get("requirementId")
    if not requirement_id:
        raise AppError(ErrorCode.ILLEGAL_OPERATION, "该运行未关联需求，无法回写澄清")
    requirement = RequirementRepository(conn).get(int(requirement_id))
    if requirement is None:
        raise AppError(ErrorCode.RESOURCE_NOT_FOUND, "需求已不存在，无法回写澄清")

    questions = _artifact_rows(artifact_repo, run_id, ARTIFACT_OPEN_QUESTIONS)
    if not questions:
        questions = pipeline_review.question_rows(_workbench_items(artifact_repo, run_id))
    criteria = _artifact_rows(artifact_repo, run_id, ARTIFACT_ACCEPTANCE_CRITERIA)
    if not criteria:
        criteria = pipeline_review.criterion_rows(
            _workbench_items(artifact_repo, run_id), str(requirement.get("content") or ""))
    block = pipeline_review.clarification_block(run_id, questions, criteria)
    if not block:
        raise AppError(ErrorCode.PARAM_ERROR,
                       "没有已澄清的问题或已勾选的验收标准，先处理再同步")

    base = pipeline_review.strip_previous_block(str(requirement.get("content") or ""), run_id)
    content = (f"{base.rstrip()}\n{block}" if base.strip() else block.lstrip())
    now = utcnow_iso()
    conn.execute(
        "UPDATE biz_requirement SET content = ?, updated_at = ? WHERE id = ?",
        (content, now, int(requirement_id)),
    )

    for row in questions:
        row["synced"] = str(row.get("status")) == "clarified" and bool(str(row.get("answer") or "").strip())
    for row in criteria:
        row["synced"] = bool(row.get("checked")) and bool(str(row.get("text") or "").strip())
    step_order, step_name = _review_step_of(artifact_repo, run_id)
    _store_artifact_rows(artifact_repo, run_id, ARTIFACT_OPEN_QUESTIONS, questions,
                         step_order=step_order, step_name=step_name)
    _store_artifact_rows(artifact_repo, run_id, ARTIFACT_ACCEPTANCE_CRITERIA, criteria,
                         step_order=step_order, step_name=step_name)
    artifact_repo.upsert(
        run_id, ARTIFACT_CLARIFICATION_SYNC,
        {
            "requirementId": int(requirement_id),
            "requirementTitle": str(requirement.get("title") or ""),
            "syncedAt": now,
            "questions": sum(1 for row in questions if row.get("synced")),
            "criteria": sum(1 for row in criteria if row.get("synced")),
            "contentChars": len(content),
        },
        step_order=step_order, step_name="澄清回写",
    )
    conn.commit()
    log_event(
        logger, "pipeline_clarification_synced", runId=run_id, requirementId=requirement_id,
        questions=sum(1 for row in questions if row.get("synced")),
        criteria=sum(1 for row in criteria if row.get("synced")),
    )
    return get_run_detail(conn, run_id)


def save_drafts(
    conn: sqlite3.Connection,
    run_id: int,
    cases: list[dict[str, Any]],
) -> dict[str, Any]:
    """用例草稿行内编辑与人工补一条。

    首次编辑时把 AI 原始输出快照下来，之后按内容指纹判 ``ai / ai_edited / manual``，
    修订率因此是服务端算的，不依赖前端自报。
    """
    run_repo = PipelineRunRepository(conn)
    artifact_repo = PipelineArtifactRepository(conn)
    run = run_repo.get_detail(run_id)
    if run is None:
        raise AppError(ErrorCode.RESOURCE_NOT_FOUND, "流水线运行不存在")
    _require_editable(run)

    row = artifact_repo.get_by_type(run_id, ARTIFACT_CASE_DRAFTS) or {}
    current = _drafts_from(row.get("payload"))
    baseline = _artifact_rows(artifact_repo, run_id, ARTIFACT_CASE_DRAFTS_BASELINE)
    if not baseline:
        baseline = [dict(item) for item in current]
        artifact_repo.upsert(
            run_id, ARTIFACT_CASE_DRAFTS_BASELINE,
            {"rows": baseline, "total": len(baseline)},
            step_order=int(row.get("step_order") or 3), step_name="用例草稿（AI 原始）",
        )

    cleaned: list[dict[str, Any]] = []
    for item in cases[:_MAX_DRAFT_ITEMS]:
        title = str(item.get("title") or "").strip()
        if not title:
            continue
        case_type = str(item.get("caseType") or "functional")
        priority = str(item.get("priority") or "P2")
        draft = {
            "title": title[:200],
            "caseType": case_type if case_type in CASE_TYPE else "functional",
            "priority": priority if priority in CASE_PRIORITY else "P2",
            "preconditions": str(item.get("preconditions") or ""),
            "expectedResult": str(item.get("expectedResult") or ""),
            "tags": str(item.get("tags") or ""),
            "steps": _coerce_steps(item.get("steps")),
            "origin": str(item.get("origin") or "ai"),
        }
        if item.get("_baselineTitle"):
            draft["_baselineTitle"] = str(item.get("_baselineTitle"))[:200]
        cleaned.append(draft)
    if not cleaned:
        raise AppError(ErrorCode.PARAM_ERROR,
                       "用例草稿不能全清空；不要的用例请在采纳时不勾选，或直接取消运行")

    annotated = pipeline_review.annotate_origins(baseline, cleaned)
    # 草稿产物与步骤钩子保持一致：payload 就是草稿数组，不能包成 {rows:...}，
    # 否则采纳与读侧都按「空数组」处理
    artifact_repo.upsert(
        run_id, ARTIFACT_CASE_DRAFTS, annotated,
        step_order=int(row.get("step_order") or 3),
        step_name=str(row.get("step_name") or "用例生成"),
    )
    conn.commit()
    summary = pipeline_review.revision_summary(annotated)
    log_event(
        logger, "pipeline_drafts_edited", runId=run_id, total=summary["total"],
        aiEdited=summary["aiEdited"], manual=summary["manual"], revisionRate=summary["revisionRate"],
    )
    return get_run_detail(conn, run_id)


def waive_gate(conn: sqlite3.Connection, run_id: int, reason: str) -> dict[str, Any]:
    """覆盖门禁的放行入口：只针对门禁阻断，理由必填，结论与时间留档在 gate 里。"""
    run_repo = PipelineRunRepository(conn)
    artifact_repo = PipelineArtifactRepository(conn)
    run = run_repo.get_detail(run_id)
    if run is None:
        raise AppError(ErrorCode.RESOURCE_NOT_FOUND, "流水线运行不存在")
    if run["status"] != PIPELINE_FAILED:
        raise AppError(ErrorCode.ILLEGAL_OPERATION, "只有被覆盖门禁阻断的运行才能豁免")
    gate = _as_dict(run.get("gate"))
    if gate.get("passed"):
        raise AppError(ErrorCode.ILLEGAL_OPERATION, "该运行的覆盖门禁已通过，无需豁免")
    note = str(reason or "").strip()[:500]
    if not note:
        raise AppError(ErrorCode.PARAM_ERROR, "豁免必须填写理由，说明为什么接受当前覆盖")

    gate["waived"] = {"reason": note, "waivedAt": utcnow_iso()}
    run_repo.save_gate(run_id, gate)
    audit_row = artifact_repo.get_by_type(run_id, ARTIFACT_COVERAGE_AUDIT) or {}
    artifact_repo.upsert(
        run_id, ARTIFACT_COVERAGE_AUDIT, gate,
        step_order=int(audit_row.get("step_order") or 0),
        step_name=str(audit_row.get("step_name") or "覆盖门禁"),
    )
    if not _artifact_rows(artifact_repo, run_id, ARTIFACT_REVIEW_ITEMS):
        requirement = (RequirementRepository(conn).get(int(run["requirementId"]))
                       if run.get("requirementId") else None)
        review_row = artifact_repo.get_by_type(run_id, ARTIFACT_REQUIREMENT_REVIEW) or {}
        steps = run.get("steps") if isinstance(run.get("steps"), list) else []
        first = steps[0] if steps and isinstance(steps[0], dict) else {}
        _seed_review_blocks(
            artifact_repo, run_id,
            {ARTIFACT_REQUIREMENT_REVIEW: review_row.get("payload") or {}},
            requirement_content=str((requirement or {}).get("content") or ""),
            step_order=int(first.get("order") or 1),
            step_name=str(first.get("stepName") or "需求评审"),
        )
    if run_repo.transition_checked(
        run_id, PIPELINE_AWAITING_REVIEW,
        expected_status=PIPELINE_FAILED,
        review_status=REVIEW_PENDING,
    ) == 0:
        raise AppError(ErrorCode.ILLEGAL_OPERATION, "该运行状态已变化，请刷新后再试")
    conn.commit()
    log_event(logger, "pipeline_gate_waived", runId=run_id, reasonChars=len(note))
    return get_run_detail(conn, run_id)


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
    if decision not in (REVIEW_APPROVED, REVIEW_REJECTED):
        raise AppError(ErrorCode.PARAM_ERROR, "评审结论只能是 approved / rejected")
    current = str(run.get("reviewStatus") or "")
    # 终态幂等：同一结论重复提交直接回传；改判（通过↔驳回）禁止，翻案走带修订重跑
    if run["status"] in (PIPELINE_APPROVED, PIPELINE_REJECTED, PIPELINE_ADOPTED):
        if current == decision:
            return run
        raise AppError(
            ErrorCode.ILLEGAL_OPERATION,
            "该运行已评审结束（当前结论不可改写）；如需翻案请带修订重跑生成新一轮",
        )
    if run["status"] != PIPELINE_AWAITING_REVIEW or current != REVIEW_PENDING:
        raise AppError(ErrorCode.ILLEGAL_OPERATION, "只有待审核的运行才能评审")
    review = {
        "decision": decision,
        "comment": str(comment or "")[:1000],
        "reviewedAt": utcnow_iso(),
    }
    # 主状态跟随评审结论翻转：运行历史/详情页不再停在「待审核」
    status = PIPELINE_APPROVED if decision == REVIEW_APPROVED else PIPELINE_REJECTED
    changed = run_repo.save_review_checked(
        run_id, decision, review,
        expected_status=PIPELINE_AWAITING_REVIEW,
        expected_review_status=REVIEW_PENDING,
        status=status,
    )
    if changed == 0:
        latest = run_repo.get_detail(run_id)
        if latest is not None and latest.get("reviewStatus") == decision:
            return latest
        raise AppError(ErrorCode.ILLEGAL_OPERATION, "该运行已被其他操作处理，请刷新后再试")
    artifact_repo = PipelineArtifactRepository(conn)
    artifact_repo.upsert(
        run_id, ARTIFACT_REVIEW_RESULT, review, step_order=0, step_name="人工评审"
    )
    artifact_repo.set_status(
        run_id, "approved" if decision == REVIEW_APPROVED else "rejected",
    )
    conn.commit()
    log_event(logger, "pipeline_run_reviewed", runId=run_id, decision=decision, status=status)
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
    testpoint_keys: list[str] | None = None,
) -> dict[str, Any]:
    run_repo = PipelineRunRepository(conn)
    artifact_repo = PipelineArtifactRepository(conn)
    run = run_repo.get_detail(run_id)
    if run is None:
        raise AppError(ErrorCode.RESOURCE_NOT_FOUND, "流水线运行不存在")
    if run["status"] == "adopted":
        # 终态不再幂等回 200：重复采纳会让调用方误以为又建了一批资产
        raise AppError(ErrorCode.ILLEGAL_OPERATION, "该运行已采纳为正式资产，请勿重复采纳")

    if run["status"] not in (PIPELINE_APPROVED, PIPELINE_AWAITING_REVIEW):
        raise AppError(ErrorCode.ILLEGAL_OPERATION, "只有评审通过待采纳的运行才能采纳")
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
    all_leaf_paths = pipeline_review.leaf_paths(tree)
    if testpoint_keys:
        # 勾选口径与 _materialize_modules 的叶子路径一致（父/子/叶），只物化勾选分支
        keep = {str(key).strip() for key in testpoint_keys if str(key).strip()}
        if keep - set(all_leaf_paths):
            raise AppError(ErrorCode.PARAM_ERROR, "勾选的测试点不属于本次运行，请刷新后重试")
        pruned = pipeline_review.prune_tree(tree, keep)
        if not str(pruned.get("name") or ""):
            raise AppError(ErrorCode.PARAM_ERROR, "至少勾选一个测试点再采纳")
        tree = pruned
    if selected_indexes is not None:
        # 前端逐条勾选后提交下标集（对齐去重后的草稿数组）；显式传了就只物化勾选的
        normalized = [int(index) for index in selected_indexes]
        if any(not 0 <= index < len(cases) for index in normalized):
            raise AppError(ErrorCode.PARAM_ERROR, "勾选的用例下标越界，请刷新后重试")
        if not normalized:
            raise AppError(ErrorCode.PARAM_ERROR, "至少勾选一条用例草稿再采纳")
        cases = [cases[index] for index in dict.fromkeys(normalized)]

    # 只剩测试点、没有一条可落库的用例草稿时禁止采纳：否则会物化出一棵树却 0 条用例
    adoptable = [
        item for item in cases
        if isinstance(item, dict) and str(item.get("title") or "").strip()
    ]
    if not adoptable:
        raise AppError(
            ErrorCode.ILLEGAL_OPERATION,
            "本次运行没有可采纳的用例草稿，已阻止只物化测试点；请先生成或补充用例后再采纳",
        )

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
    for item in adoptable:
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
            # 人工补的条目按 manual 落库，改过的仍算 AI 产出（来源看 draftRevision）
            "source": "manual" if str(item.get("origin") or "ai") == "manual" else "ai_generated",
            "creator": "ai_pipeline",
        })
        created_cases.append({"id": new_id, "caseNo": case_no, "moduleId": module_id})

    nav_badge_service.increase_for(conn, "cases", len(created_cases))
    adopted = {
        "rootModuleId": root_id,
        "modulesCreated": modules_created,
        "casesCreated": len(created_cases),
        "cases": created_cases,
        "testpoints": {
            "total": len(all_leaf_paths),
            "adopted": len(pipeline_review.leaf_paths(tree)),
        },
        "caseOrigins": pipeline_review.revision_summary(adoptable),
        "adoptedAt": utcnow_iso(),
    }
    if run_repo.save_adopted_checked(run_id, adopted) == 0:
        latest = run_repo.get_detail(run_id)
        if latest is not None and latest.get("status") == PIPELINE_ADOPTED:
            return latest
        raise AppError(ErrorCode.ILLEGAL_OPERATION, "该运行已被其他操作处理，请刷新后再试")
    artifact_repo.set_status(run_id, "adopted")
    conn.commit()
    return get_run_detail(conn, run_id)


# ---------------- 带修订重跑与两轮差异 ----------------

def _renumber_steps(steps: list[dict[str, Any]]) -> list[dict[str, Any]]:
    for index, step in enumerate(steps, start=1):
        step["order"] = index
    return steps


def _inherit_review_artifacts(
    artifact_repo: PipelineArtifactRepository,
    run_id: int,
    parent_run_id: int,
) -> dict[str, Any]:
    """把上一轮的评审正文与人工判定搬到新运行：重跑不重复评审，也不重复人工劳动。

    澄清与验收标准的回写标记重置为未同步——新运行要写自己的小节，不能冒领上一轮的同步。
    """
    review_row = artifact_repo.get_by_type(parent_run_id, ARTIFACT_REQUIREMENT_REVIEW) or {}
    payload = review_row.get("payload")
    markdown = str(payload.get("markdown") or "") if isinstance(payload, dict) else ""
    artifact_repo.upsert(
        run_id, ARTIFACT_REQUIREMENT_REVIEW,
        (payload if isinstance(payload, dict) else {}) | {"reusedFrom": parent_run_id},
        step_order=1, step_name="需求评审（沿用上一轮）",
    )
    items = _artifact_rows(artifact_repo, parent_run_id, ARTIFACT_REVIEW_ITEMS) or (
        pipeline_review.parse_review_items(markdown))
    inherited_items: list[dict[str, Any]] = []
    for item in items:
        cloned = dict(item)
        # 记下来源轮次；上轮已判定的先标记为「沿用」，本轮人工改判时由保存接口摘掉
        cloned["inheritedFrom"] = int(parent_run_id)
        cloned["decidedInherited"] = str(cloned.get("decision") or "pending") != "pending"
        inherited_items.append(cloned)
    _store_artifact_rows(artifact_repo, run_id, ARTIFACT_REVIEW_ITEMS,
                         inherited_items,
                         step_order=1, step_name="需求评审（沿用上一轮）")
    questions = _artifact_rows(artifact_repo, parent_run_id, ARTIFACT_OPEN_QUESTIONS) or (
        pipeline_review.question_rows(items))
    _store_artifact_rows(artifact_repo, run_id, ARTIFACT_OPEN_QUESTIONS,
                         [{**row, "synced": False} for row in questions],
                         step_order=1, step_name="需求评审（沿用上一轮）")
    criteria = _artifact_rows(artifact_repo, parent_run_id, ARTIFACT_ACCEPTANCE_CRITERIA) or (
        pipeline_review.criterion_rows(items, ""))
    _store_artifact_rows(artifact_repo, run_id, ARTIFACT_ACCEPTANCE_CRITERIA,
                         [{**row, "synced": False} for row in criteria],
                         step_order=1, step_name="需求评审（沿用上一轮）")
    return {"markdown": markdown, "model": ""}


def rerun_run(
    conn: sqlite3.Connection,
    run_id: int,
    *,
    gate_mode: str = "",
    profile_id: int | None = None,
    reuse_revisions: bool = True,
    dedup_mode: str | None = None,
    cancel_check: Callable[[], bool] | None = None,
) -> dict[str, Any]:
    """基于同一需求再跑一轮，新运行挂在原运行下面形成轮次谱系。

    ``reuse_revisions`` 默认开启：跳过需求评审段（省一次模型调用）、沿用人工逐条判定，
    测试点与用例重新生成。澄清只要已同步进需求正文，这一轮生成就会带上补充内容。
    """
    run_repo = PipelineRunRepository(conn)
    parent = run_repo.get_detail(run_id)
    if parent is None:
        raise AppError(ErrorCode.RESOURCE_NOT_FOUND, "流水线运行不存在")
    if parent["status"] == PIPELINE_RUNNING:
        raise AppError(ErrorCode.ILLEGAL_OPERATION, "运行中的流水线不能重跑，请先取消或等它结束")
    if parent["status"] == PIPELINE_CANCELLED:
        raise AppError(ErrorCode.ILLEGAL_OPERATION, "已取消的运行请直接从需求页重新发起")
    if not parent.get("requirementId"):
        raise AppError(ErrorCode.ILLEGAL_OPERATION, "该运行未关联需求，无法重跑")
    requirement = RequirementRepository(conn).get(int(parent["requirementId"]))
    if requirement is None:
        raise AppError(ErrorCode.RESOURCE_NOT_FOUND, "原需求已删除，请从需求页重新发起流水线")

    payload = _as_dict(parent.get("input"))
    case_types = [str(item) for item in (payload.get("caseTypes") or []) if item]
    count = int(payload.get("count") or 0) or None
    detail = start_requirement_pipeline(
        conn,
        project_id=int(parent["projectId"]),
        requirement_id=int(parent["requirementId"]),
        gate_mode=gate_mode or str(payload.get("gateMode") or GATE_WARN),
        profile_id=profile_id,
        session_id=parent.get("sessionId"),
        case_types=case_types or None,
        count=count,
        version_id=payload["versionId"] if "versionId" in payload else FOLLOW_REQUIREMENT_VERSION,
        dedup_mode=dedup_mode or str(payload.get("dedupMode") or "") or None,
        parent_run_id=run_id,
        reuse_revisions=reuse_revisions,
        cancel_check=cancel_check,
    )
    log_event(
        logger, "pipeline_rerun_started", runId=detail.get("id"), parentRunId=run_id,
        reused=reuse_revisions,
    )
    return detail


def diff_runs(
    conn: sqlite3.Connection,
    run_id: int,
    compare_to: int,
) -> dict[str, Any]:
    """两轮运行的差异：用例草稿按标题配对，测试点按叶子路径配对，附人工介入程度。"""
    artifact_repo = PipelineArtifactRepository(conn)
    if PipelineRunRepository(conn).get(run_id) is None or (
        PipelineRunRepository(conn).get(compare_to) is None
    ):
        raise AppError(ErrorCode.RESOURCE_NOT_FOUND, "对比的流水线运行不存在")

    before_cases = _drafts_from((artifact_repo.get_by_type(
        compare_to, ARTIFACT_CASE_DRAFTS) or {}).get("payload"))
    after_cases = _drafts_from((artifact_repo.get_by_type(
        run_id, ARTIFACT_CASE_DRAFTS) or {}).get("payload"))
    before_row = artifact_repo.get_by_type(compare_to, ARTIFACT_TESTPOINTS) or {}
    after_row = artifact_repo.get_by_type(run_id, ARTIFACT_TESTPOINTS) or {}
    before_tree = _as_dict(before_row.get("payload"))
    after_tree = _as_dict(after_row.get("payload"))
    before_leaves = set(pipeline_review.leaf_paths(before_tree))
    after_leaves = set(pipeline_review.leaf_paths(after_tree))
    return {
        "fromRunId": int(compare_to),
        "toRunId": int(run_id),
        "cases": pipeline_review.diff_draft_lists(before_cases, after_cases),
        "testpoints": {
            "beforeTotal": len(before_leaves),
            "afterTotal": len(after_leaves),
            "added": sorted(after_leaves - before_leaves),
            "removed": sorted(before_leaves - after_leaves),
        },
        "revision": pipeline_review.revision_summary(after_cases),
    }

# ---------------- 取消 ----------------

def cancel_run(conn: sqlite3.Connection, run_id: int) -> dict[str, Any]:
    run_repo = PipelineRunRepository(conn)
    run = run_repo.get_detail(run_id)
    if run is None:
        raise AppError(ErrorCode.RESOURCE_NOT_FOUND, "流水线运行不存在")
    if run["status"] != PIPELINE_RUNNING:
        # 终态（已采纳 / 已取消 / 已完成）不再回 200 空转，明确告诉调用方无法取消
        raise AppError(
            ErrorCode.ILLEGAL_OPERATION,
            f"该运行已结束（{run['status']}），只有运行中的流水线才能取消",
        )
    parent_task_id = run.get("parentTaskId")
    if parent_task_id:
        AITaskRepository(conn).finish(int(parent_task_id), "cancelled", None, None, "用户取消")
    run_repo.transition(run_id, PIPELINE_CANCELLED, error_message="用户取消")
    conn.commit()
    return get_run_detail(conn, run_id)
