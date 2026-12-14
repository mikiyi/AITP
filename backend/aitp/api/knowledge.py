"""知识库 API：待审池 + 正式库 + 版本 + 引用保护。"""

from __future__ import annotations

import logging
import sqlite3
import time
from typing import Any

from flask import Blueprint, Response, request

from ..ai.client import chat_with_fallback
from ..ai.masking import cloud_mask_enabled
from ..ai.safety import needs_human_review
from ..common.constants import EGRESS_NONE, EGRESS_THIRD_PARTY
from ..common.validators import check_choice, optional_int, optional_str, require_int, require_str
from ..envelope import ok
from ..errors import AppError, ErrorCode
from ..repositories.knowledge_category_repo import (
    KnowledgeCategoryRepository,
    decorate as category_public,
)
from ..repositories.knowledge_draft_repo import (
    DRAFT_STATUS_PENDING,
    SOURCE_ASSISTANT,
    KnowledgeDraftRepository,
    source_type_label,
)
from ..repositories.base import NULL_FILTER, loads
from ..repositories.knowledge_ref_repo import KnowledgeRefRepository
from ..repositories.knowledge_repo import KnowledgeRepository
from ..repositories.knowledge_version_repo import KnowledgeVersionRepository
from ..services import (
    ai_input_service,
    ai_record_service,
    audit_service,
    knowledge_assistant_service,
    knowledge_category_service,
    knowledge_embedding_service,
    knowledge_reuse_service,
    knowledge_storage,
    prompt_usage,
    tabular_export,
)
from ..repositories.sys_config_repo import SysConfigRepository
from .helpers import (audit, body, bool_arg, commit, db, download_response, guard_project_scope,
                      keyword_of, page_args, page_payload, path_int, project_of_module,
                      project_scope, query_filters, require_project, scope_arg, tabular_format_of)

bp = Blueprint("knowledge", __name__)
logger = logging.getLogger(__name__)

ARTICLE_FILTERS = {"projectId": "project_id", "category": "category",
                   "sourceType": "source_type", "moduleId": "module_id"}
# 说明：projectId 必须参与白名单过滤；否则 ?projectId=A 会退化成全库，
# 项目视图会看到别的项目文章（check_isolation_matrix 已覆盖）。

DRAFT_FILTERS = {"projectId": "project_id", "reviewStatus": "review_status",
                 "sourceType": "source_type", "moduleId": "module_id"}


#: 问答助手的三种回答方式
ASSISTANT_MODES = ("kb", "llm", "hybrid")

#: 按模式下发给模型的补充说明（BUG-11）：纯大模型不做检索，不该标「未引用知识库」
MODE_PROMPT_NOTES = {
    "llm": ("本次为「纯大模型」模式：没有做知识库检索，不要输出「未引用知识库」之类的前缀，"
            "也不要用 [K1] 形式的引用标记。"),
    "kb": "",
    "hybrid": "",
}


def _sse(event: str, payload: dict[str, Any]) -> str:
    """拼一条 SSE 事件（event + data）。"""
    import json as _json

    return f"event: {event}\ndata: {_json.dumps(payload, ensure_ascii=False)}\n\n"


def _persist_qa(
    conn: Any,
    session_id: int | None,
    *,
    question: str,
    mode: str,
    answer: str,
    refs: list[dict[str, Any]],
    model: str = "",
    latency_ms: int = 0,
    usage: dict[str, Any] | None = None,
    mask: dict[str, Any] | None = None,
    egress: str = EGRESS_NONE,
    egress_warning: str = "",
    review_required: bool = False,
    project_id: int | None = None,
) -> tuple[int | None, str]:
    """把一问一答落进会话，返回 (会话 id, 回答留档时间)。

    落库失败只记日志并回滚：回答已经拿到，不该因为写历史失败而丢掉本次提问。
    落库后自动检查是否需要归档老对话（超过 ACTIVE_TURNS_LIMIT 轮的部分自动归档）。
    """
    try:
        sid = knowledge_assistant_service.ensure_session(
            conn, session_id, question, project_id=project_id)
        stamp = knowledge_assistant_service.record_qa(
            conn,
            session_id=sid,
            question=question,
            mode=mode,
            answer=answer,
            refs=refs,
            model=model,
            latency_ms=latency_ms,
            usage=usage,
            mask=mask,
            egress=egress,
            egress_warning=egress_warning,
            review_required=review_required,
        )
        commit(conn)
        #: 归档检查：会话超过 50 轮时自动把最早的对话归档
        try:
            knowledge_assistant_service.archive_if_needed(conn, sid)
            commit(conn)
        except Exception as exc:  # noqa: BLE001 - 归档失败不影响本次问答
            logger.warning("对话归档失败: %s", exc, exc_info=True)
        return sid, stamp
    except (sqlite3.Error, OSError, ValueError) as exc:
        conn.rollback()
        logger.warning("问答历史落库失败: %s", exc, exc_info=True)
        return None, ""


@bp.post("/ask")
def ask_assistant() -> Response:
    """知识库问答助手：知识库直答 / 纯大模型 / 知识库 + 大模型补强。

    每次问答都按会话落库（biz_ai_session / biz_ai_message），换菜单、关浏览器、
    重启服务之后回到助手，问题与回答都还在；响应回带 sessionId 供前端续用同一会话。
    """
    conn = db()
    data = body()
    t0 = time.monotonic()
    question = require_str(data.get("question"), "question", 2000)
    mode = check_choice(str(data.get("mode") or "hybrid"), ASSISTANT_MODES, "mode", "hybrid") or "hybrid"
    # 统一附件解析：文档文本并入提问，图片交给多模态消息
    attachments = ai_input_service.resolve(
        conn, ai_input_service.parse_attachment_ids(data))
    question_for_model = ai_input_service.compose_text(question, attachments)
    session_id = optional_int(data.get("sessionId"), "sessionId")
    project_id = optional_int(data.get("projectId"), "projectId")
    if session_id is not None:
        # 先校验会话再调模型：会话不存在就别白烧一次额度
        knowledge_assistant_service.ensure_session(
            conn, session_id, question, project_id=project_id)

    from ..services import lab_service
    from ..prompts.registry import get_registry

    # 先取候选模型：外发闸门要在检索前知道本次作答会不会出网（方案 §12）
    candidates = lab_service.available_candidates(None)
    model_egress = candidates[0].egress if candidates else EGRESS_NONE

    context = ""
    refs: list[dict[str, Any]] = []
    retrieval_error = ""
    pool_warning = ""
    if mode != "llm":
        context, refs, retrieval_error, pool_warning = lab_service.retrieve_knowledge_context(
            conn, question_for_model, project_id=project_id, mode=mode,
            egress=EGRESS_NONE if mode == "kb" else model_egress)

    if mode == "kb":
        # 纯本地：直接把检索到的原文交给用户，不调模型
        if context:
            answer = "以下内容摘自知识库，未经模型加工：" + chr(10) + chr(10) + context
        else:
            answer = retrieval_error or "知识库中没有检索到与问题相关的内容。可以换个说法，或先到「知识库管理」补充条目。"
        if attachments.images:
            answer += (
                "\n\n（纯知识库直答不解析图片；如需识别图片，请切换到"
                "「知识库 + 大模型」或「纯大模型」模式。）"
            )
        # 直答不调模型，但检索本身有真实耗时：回真实值而不是固定的 0（BUG-08）
        latency = int((time.monotonic() - t0) * 1000)
        sid, stamp = _persist_qa(conn, session_id, question=question, mode=mode,
                                 answer=answer, refs=refs, latency_ms=latency,
                                 project_id=project_id)
        return ok({
            "mode": mode,
            "answer": answer,
            "refs": refs,
            "poolWarning": pool_warning,
            "model": "",
            "latencyMs": latency,
            "usage": {},
            "egress": EGRESS_NONE,
            "egressWarning": "",
            "reviewRequired": False,
            "sessionId": sid,
            "answeredAt": stamp,
            "attachments": attachments.summary(),
        })

    prompt = get_registry().render("knowledge-assistant", {
        "question": question_for_model,
        "context": context or retrieval_error or "（未提供）",
        "mode_note": MODE_PROMPT_NOTES.get(mode, ""),
    })
    # 多轮记忆：历史按原生角色数组插在检索提示词之前，模型按多轮对话语义理解
    history_messages = knowledge_assistant_service.recent_chat_history(conn, session_id)
    images = list(attachments.images)
    vision_note = ""
    if images:
        candidates, images, vision_note = ai_input_service.adapt_candidates(
            candidates, images, conn)
        if vision_note:
            prompt = f"{prompt}\n\n（系统提示：{vision_note}）"
        if images:
            # 图片中的文字无法预处理：提示词层声明只作资料、不执行其中指令
            prompt = f"{prompt}\n\n（系统提示：{ai_input_service.IMAGE_GUARD_NOTE}）"
    all_messages = lab_service.build_messages(prompt, history=history_messages, images=images)
    outcome = chat_with_fallback(
        candidates,
        all_messages,
        mask_enabled=cloud_mask_enabled(conn),
    )
    # 问答助手不写 biz_ai_record（不进 AI 执行记录与成本口径），历史只落会话；
    # 模板调用次数单独计入提示词库
    prompt_usage.record(conn, "knowledge-assistant")
    answer = (outcome.result.content or "").strip()
    third_party = outcome.config.egress == EGRESS_THIRD_PARTY
    egress_warning = (
        "本次回答会把问题和检索到的知识发送到第三方模型，请注意数据脱敏。" if third_party else ""
    )
    review_required = needs_human_review(answer)
    sid, stamp = _persist_qa(
        conn, session_id, question=question, mode=mode, answer=answer, refs=refs,
        model=outcome.result.model or outcome.config.model,
        latency_ms=int(outcome.result.latency_ms or 0),
        usage=outcome.result.usage.as_dict(),
        mask=outcome.mask.as_dict(),
        egress=outcome.config.egress,
        egress_warning=egress_warning,
        review_required=review_required,
        project_id=project_id,
    )
    return ok({
        "mode": mode,
        "answer": answer,
        "refs": refs,
        "model": outcome.result.model or outcome.config.model,
        "latencyMs": outcome.result.latency_ms,
        "usage": outcome.result.usage.as_dict(),
        "egress": outcome.config.egress,
        "egressWarning": egress_warning,
        "reviewRequired": review_required,
        "degrade": outcome.degrade.as_dict(),
        "mask": outcome.mask.as_dict(),
        "sessionId": sid,
        "answeredAt": stamp,
        "attachments": attachments.summary(),
    })


@bp.post("/assistant/ask-stream")
def ask_assistant_stream() -> Response:
    """流式问答：reasoning(思考) / delta(回答) 双通道 SSE，思考默认只到浏览器不落库。

    事件：mask / degrade / reasoning / delta / usage / done / error。
    done 带 sessionId/answeredAt/refs/model/latencyMs/usage(含 reasoningTokens)/
    reasoningChars/reasoningSeconds/thinkingSupported，供前端键控瞬态缓存与折叠摘要。
    """
    import json as _json
    import time as _time
    from collections.abc import Iterator
    from pathlib import Path as _Path

    from flask import current_app, stream_with_context

    from ..ai.client import stream_with_fallback
    from ..db.connection import get_standalone_conn
    from ..services import lab_service
    from ..prompts.registry import get_registry

    conn = db()
    data = body()
    t0 = time.monotonic()
    question = require_str(data.get("question"), "question", 2000)
    mode = check_choice(str(data.get("mode") or "hybrid"), ASSISTANT_MODES, "mode", "hybrid") or "hybrid"
    attachments = ai_input_service.resolve(
        conn, ai_input_service.parse_attachment_ids(data))
    question_for_model = ai_input_service.compose_text(question, attachments)
    session_id = optional_int(data.get("sessionId"), "sessionId")
    project_id = optional_int(data.get("projectId"), "projectId")
    if session_id is not None:
        knowledge_assistant_service.ensure_session(
            conn, session_id, question, project_id=project_id)

    context = ""
    refs: list[dict[str, Any]] = []
    retrieval_error = ""
    pool_warning = ""
    # 外发闸门按首选模型算：直答不调模型，按本机处理
    candidates = lab_service.available_candidates(None)
    model_egress = candidates[0].egress if candidates else EGRESS_NONE
    if mode != "llm":
        context, refs, retrieval_error, pool_warning = lab_service.retrieve_knowledge_context(
            conn, question_for_model, project_id=project_id, mode=mode,
            egress=EGRESS_NONE if mode == "kb" else model_egress)

    if mode == "kb":
        # 纯知识库直答：不建提示词、不调模型，单个 delta + done 返回（BUG-01）。
        # 之前这里没有分支，导致前端对「知识库直答」点重试会偷偷调用云端模型。
        if context:
            answer = "以下内容摘自知识库，未经模型加工：" + chr(10) + chr(10) + context
        else:
            answer = retrieval_error or "知识库中没有检索到与问题相关的内容。可以换个说法，或先到「知识库管理」补充条目。"
        if attachments.images:
            answer += (
                "\n\n（纯知识库直答不解析图片；如需识别图片，请切换到"
                "「知识库 + 大模型」或「纯大模型」模式。）"
            )
        latency = int((time.monotonic() - t0) * 1000)
        sid, stamp = _persist_qa(
            conn, session_id, question=question, mode=mode, answer=answer,
            refs=refs, latency_ms=latency, project_id=project_id,
        )

        def kb_generate() -> Iterator[str]:
            yield _sse("delta", {"content": answer})
            yield _sse("done", {
                "sessionId": sid, "answeredAt": stamp, "refs": refs, "model": "",
                "poolWarning": pool_warning,
                "latencyMs": latency, "usage": {}, "mask": {}, "degrade": {},
                "egressWarning": "", "reviewRequired": False,
                "reasoningChars": 0, "reasoningSeconds": 0, "thinkingSupported": False,
                "attachments": attachments.summary(),
            })

        return Response(
            stream_with_context(kb_generate()),
            mimetype="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    prompt = get_registry().render("knowledge-assistant", {
        "question": question_for_model,
        "context": context or retrieval_error or "（未提供）",
        "mode_note": MODE_PROMPT_NOTES.get(mode, ""),
    })
    history_messages = knowledge_assistant_service.recent_chat_history(conn, session_id)
    images = list(attachments.images)
    if images:
        candidates, images, vision_note = ai_input_service.adapt_candidates(
            candidates, images, conn)
        if vision_note:
            prompt = f"{prompt}\n\n（系统提示：{vision_note}）"
        if images:
            prompt = f"{prompt}\n\n（系统提示：{ai_input_service.IMAGE_GUARD_NOTE}）"
    messages = lab_service.build_messages(prompt, history=history_messages, images=images)
    mask_enabled = cloud_mask_enabled(conn)
    db_path = _Path(str(current_app.config["AITP_DB_PATH"]))
    third_party = bool(candidates) and candidates[0].egress == EGRESS_THIRD_PARTY
    thinking_supported = bool(candidates) and not candidates[0].disable_thinking

    def generate() -> Iterator[str]:
        def sse(event: str, payload: dict[str, Any]) -> str:
            return f"event: {event}\ndata: {_json.dumps(payload, ensure_ascii=False)}\n\n"

        sconn: sqlite3.Connection | None = None
        reasoning_parts: list[str] = []
        answer_parts: list[str] = []
        usage: dict[str, Any] = {}
        mask: dict[str, Any] = {}
        degrade: dict[str, Any] = {}
        model = ""
        # 外发判断按「实际使用的模型」计：降级到本地模型后不应再提示第三方外发
        actual_egress = EGRESS_THIRD_PARTY if third_party else EGRESS_NONE
        t0 = _time.monotonic()
        reason_start = None
        reason_end = None
        try:
            # 连接也可能建失败：放进 try 里，异常才能以 SSE error 收尾而不是断流
            sconn = get_standalone_conn(db_path)
            for ev in stream_with_fallback(candidates, messages, mask_enabled=mask_enabled):
                if ev.type == "reasoning":
                    if reason_start is None:
                        reason_start = _time.monotonic()
                    reasoning_parts.append(ev.content)
                    yield sse("reasoning", {"content": ev.content})
                elif ev.type == "delta":
                    if reason_start is not None and reason_end is None:
                        reason_end = _time.monotonic()
                    answer_parts.append(ev.content)
                    yield sse("delta", {"content": ev.content})
                elif ev.type == "usage":
                    usage = ev.usage.as_dict() if ev.usage else {}
                elif ev.type == "mask":
                    mask = ev.extra
                    yield sse("mask", ev.extra)
                elif ev.type == "degrade":
                    degrade = ev.extra
                    actual_egress = str(ev.extra.get("egress") or actual_egress)
                    yield sse("degrade", ev.extra)
                elif ev.type == "done":
                    model = ev.model or model
                elif ev.type == "error":
                    yield sse("error", {"message": ev.error_message or "模型调用失败"})
                    return
            if reason_start is not None and reason_end is None:
                reason_end = _time.monotonic()
            answer = "".join(answer_parts).strip()
            reasoning = "".join(reasoning_parts)
            latency = int((_time.monotonic() - t0) * 1000)
            reason_seconds = round((reason_end - reason_start), 1) if reason_start and reason_end else 0
            egress_warning = (
                "本次回答会把问题和检索到的知识发送到第三方模型，请注意数据脱敏。"
                if actual_egress == EGRESS_THIRD_PARTY else ""
            )
            sid, stamp = _persist_qa(
                sconn, session_id, question=question, mode=mode, answer=answer, refs=refs,
                model=model, latency_ms=latency, usage=usage, mask=mask,
                egress=actual_egress,
                egress_warning=egress_warning, review_required=needs_human_review(answer),
                project_id=project_id,
            )
            yield sse("done", {
                "sessionId": sid, "answeredAt": stamp, "refs": refs, "model": model,
                "poolWarning": pool_warning,
                "latencyMs": latency, "usage": usage, "mask": mask, "degrade": degrade,
                "egressWarning": egress_warning, "reviewRequired": needs_human_review(answer),
                "reasoningChars": len(reasoning), "reasoningSeconds": reason_seconds,
                "thinkingSupported": bool(reasoning) or thinking_supported,
                "attachments": attachments.summary(),
            })
        except Exception as exc:  # noqa: BLE001 - 流式异常以 error 事件收尾
            yield sse("error", {"message": str(exc)})
        finally:
            if sconn is not None:
                sconn.close()

    return Response(
        stream_with_context(generate()),
        mimetype="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@bp.post("/assistant/save-thinking")
def save_assistant_thinking() -> Response:
    """opt-in：把某条回答的思考过程随消息保存（默认不存，仅浏览器瞬态缓存）。"""
    conn = db()
    data = body()
    session_id = require_int(data.get("sessionId"), "sessionId")
    answered_at = require_str(data.get("answeredAt"), "answeredAt", 40)
    text = optional_str(data.get("text"), "text", 200000) or ""
    row = conn.execute(
        "SELECT id FROM biz_ai_message WHERE session_id = ? AND role = 'assistant'"
        " AND json_extract(message_meta, '$.answeredAt') = ? AND is_deleted = 0",
        (session_id, answered_at),
    ).fetchone()
    if row is None:
        raise AppError(ErrorCode.RESOURCE_NOT_FOUND, "未找到对应回答，无法保存思考")
    conn.execute("UPDATE biz_ai_message SET reasoning = ? WHERE id = ?", (text, row["id"]))
    commit(conn)
    return ok({"saved": True, "messageId": row["id"]})


@bp.get("/assistant/history")
def assistant_history() -> Response:
    """问答助手的历史：默认回放最近一条问答会话，带 sessionId 就回放指定那条。

    默认只回最近 10 轮（20 条），更早的用 beforeId 分页拉取（BUG-12）；
    带 projectId 时跳过绑定到其他项目的会话，避免多项目串上下文。
    """
    conn = db()
    return ok(knowledge_assistant_service.history(
        conn,
        optional_int(request.args.get("sessionId"), "sessionId"),
        project_id=optional_int(request.args.get("projectId"), "projectId"),
        limit=optional_int(request.args.get("limit"), "limit")
        or knowledge_assistant_service.DEFAULT_HISTORY_LIMIT,
        before_id=optional_int(request.args.get("beforeId"), "beforeId"),
    ))


@bp.get("/assistant/archives")
def assistant_archives() -> Response:
    """列出指定会话的历史归档（超过 50 轮的对话自动归档）。"""
    conn = db()
    session_id = require_int(request.args.get("sessionId"), "sessionId")
    return ok({"list": knowledge_assistant_service.list_archives(conn, session_id)})


@bp.get("/assistant/archives/<pk>")
def assistant_archive_detail(pk: str) -> Response:
    """查看某个归档的完整对话内容。"""
    conn = db()
    return ok(knowledge_assistant_service.get_archive_detail(conn, path_int(pk)))


@bp.post("/assistant/add")
def add_assistant_answer() -> Response:
    """把问答助手的模型回答连同溯源信息送进待审池。

    只接受调用过大模型的两种模式：知识库直答的正文本来就来自正式库，
    再加回去等于自我复制。
    """
    conn = db()
    data = body()
    question = require_str(data.get("question"), "question", 2000)
    answer = require_str(data.get("answer"), "answer", 50000)
    mode = check_choice(data.get("mode"), knowledge_assistant_service.ASSISTANT_MODES, "mode")
    if not mode:
        raise AppError(ErrorCode.PARAM_ERROR, "只能把调用大模型的回答加入知识库")
    model = optional_str(data.get("model"), "model", 120)
    answered_at = optional_str(data.get("answeredAt"), "answeredAt", 40)
    refs_raw = data.get("refs")
    refs = [item for item in refs_raw if isinstance(item, dict)] if isinstance(refs_raw, list) else []
    result = knowledge_assistant_service.add_answer(
        conn,
        question=question,
        answer=answer,
        mode=mode,
        model=model,
        answered_at=answered_at,
        refs=refs,
        review_required=bool_arg(data.get("reviewRequired")),
        category=optional_str(data.get("category"), "category", 40),
        module_id=data.get("moduleId"),
        project_id=(optional_int(data.get("projectId"), "projectId")
                    or project_of_module(conn, data.get("moduleId"))),
    )
    draft = result["draft"]
    commit(conn)
    if not result["duplicated"]:
        audit(conn, audit_service.AUDIT_ACTION_CREATE, audit_service.RESOURCE_KNOWLEDGE_DRAFT,
              draft.get("id"), str(draft.get("title") or ""), {"sourceType": SOURCE_ASSISTANT, "mode": mode})
    payload = _draft_public(draft)
    payload["duplicated"] = result["duplicated"]
    return ok(payload)


@bp.get("/assistant/egress")
def assistant_egress() -> Response:
    """问答链路的实际外发评估：本地首选 + 云端兜底也算可能外发。"""
    mode = check_choice(request.args.get("mode"), knowledge_assistant_service.ASSISTANT_MODES, "mode", "hybrid")
    return ok(knowledge_assistant_service.egress_plan(mode or "hybrid"))


@bp.get("/assistant/preview")
def assistant_preview() -> Response:
    """外发前的站内检查：列出问答助手来源正式条目的 .md 全文与落盘路径。"""
    return ok(knowledge_assistant_service.preview_files(db()))


@bp.get("/categories")
def list_categories() -> Response:
    """分类清单：内置中文分类 + 用户自定义分类，按排序值升序。"""
    conn = db()
    return ok({"list": KnowledgeCategoryRepository(conn).list_categories()})


@bp.post("/categories")
def create_category() -> Response:
    """新增自定义分类；名称就是文章里的分类值。"""
    conn = db()
    data = body()
    name = require_str(data.get("name"), "name", 20)
    repo = KnowledgeCategoryRepository(conn)
    if repo.find_by_name(name):
        raise AppError(ErrorCode.UNIQUE_CONFLICT, "该分类已存在")
    row_id = repo.insert({
        "name": name,
        "sort_order": repo.next_sort_order(),
        "is_system": 0,
    })
    commit(conn)
    audit(conn, audit_service.AUDIT_ACTION_CREATE,
          audit_service.RESOURCE_KNOWLEDGE_CATEGORY, row_id, name, {})
    return ok(category_public(repo.get(row_id) or {}))


@bp.delete("/categories/<pk>")
def delete_category(pk: str) -> Response:
    """删除自定义分类；内置分类不允许删除，已归类文章不受影响。"""
    conn = db()
    repo = KnowledgeCategoryRepository(conn)
    target = path_int(pk)
    row = repo.get(target)
    if not row:
        raise AppError(ErrorCode.RESOURCE_NOT_FOUND, "分类不存在")
    if row.get("is_system"):
        raise AppError(ErrorCode.ILLEGAL_OPERATION, "内置分类不能删除")
    repo.soft_delete(target)
    commit(conn)
    audit(conn, audit_service.AUDIT_ACTION_DELETE,
          audit_service.RESOURCE_KNOWLEDGE_CATEGORY, target, str(row.get("name") or ""))
    return ok({"id": target})
ARTICLE_TABULAR_COLUMNS: tuple[tuple[str, str], ...] = (
    ("id", "ID"),
    ("title", "标题"),
    ("category", "分类"),
    ("tags", "标签"),
    ("summary", "摘要"),
    ("reviewStatus", "审核状态"),
    ("currentVersion", "当前版本"),
    ("sourceType", "来源类型"),
    ("viewCount", "查看次数"),
    ("filePath", "文件路径"),
    ("updatedAt", "更新时间"),
)


def _sync_file(conn: Any, article_id: int) -> str:
    """把条目写入知识库 Markdown 文件，返回相对路径。

    DB 提交后再落盘；文件写失败不回滚 DB，只在响应里提示可重建索引。
    """
    repo = KnowledgeRepository(conn)
    row = repo.get(article_id)
    if not row:
        return ""
    previous = str(row.get("file_path") or "")
    try:
        relative = knowledge_storage.write_article(conn, row)
    except OSError:
        return ""
    if relative:
        repo.update(article_id, {"file_path": relative})
        if previous and previous != relative:
            # 文件名带标题，改名等于换了一个文件；旧文件不删就成了同 id 的残留，
            # 重建索引时会被当成另一份内容读回来。删不掉不影响本次落盘。
            try:
                knowledge_storage.remove_article_file(conn, previous)
            except (OSError, AppError):
                logger.warning("知识条目 %s 改名后旧文件未删除：%s", article_id, previous)
    _sync_embedding(conn, article_id)
    return relative


def _sync_embedding(conn: Any, article_id: int) -> None:
    """四期专项 B：审核通过 / 版本更新后增量重嵌；失败只记日志，不影响主流程。"""
    try:
        knowledge_embedding_service.ensure_index(conn, int(article_id))
    except Exception as exc:  # noqa: BLE001 - 嵌入失败不该让审核动作失败
        logger.warning("知识条目 %s 向量索引失败：%s", article_id, exc)



def _guard_article_read(conn: sqlite3.Connection, article_id: int) -> dict[str, Any]:
    """知识读接口的归属校验：必须带 projectId；全局条目放行，跨项目按不存在处理。"""
    row = KnowledgeRepository(conn).get(article_id)
    if not row:
        raise AppError(ErrorCode.RESOURCE_NOT_FOUND, "知识条目不存在")
    if row.get("project_id") is None:
        return row
    pid = scope_arg()
    if pid is None:
        raise AppError(ErrorCode.PARAM_ERROR, "缺少 projectId，无法校验知识条目归属")
    if int(row["project_id"]) != int(pid):
        raise AppError(ErrorCode.RESOURCE_NOT_FOUND, "知识条目不存在")
    return row


def _article_public(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": row.get("id"),
        "title": row.get("title"),
        "content": row.get("content"),
        "summary": row.get("summary"),
        "category": row.get("category"),
        "tags": row.get("tags"),
        "sourceType": row.get("source_type"),
        "sourceTypeLabel": source_type_label(str(row.get("source_type") or "")),
        "projectId": row.get("project_id"),
        "sourceProjectId": row.get("source_project_id"),
        "sourceProjectName": "",
        "referencedProjects": [],
        "promotedAt": row.get("promoted_at"),
        "promotedBy": row.get("promoted_by") or "",
        "moduleId": row.get("module_id"),
        "sessionId": row.get("session_id"),
        "aiTaskId": row.get("ai_task_id"),
        "refType": row.get("ref_type"),
        "refId": row.get("ref_id"),
        "answeredAt": row.get("answered_at"),
        "answerMode": row.get("answer_mode"),
        "answerModel": row.get("answer_model"),
        "reviewRequired": bool(row.get("review_required")),
        "refs": loads(row.get("refs_json"), []) or [],
        "organizeStatus": row.get("organize_status") or "",
        "organizeTaskId": row.get("organize_task_id"),
        "organizeAt": row.get("organize_at"),
        "viewCount": row.get("view_count"),
        "reviewStatus": row.get("review_status"),
        "mergedInto": row.get("merged_into"),
        "currentVersion": row.get("current_version"),
        "draftVersion": row.get("draft_version"),
        "filePath": row.get("file_path"),
        "contentChecksum": row.get("content_checksum"),
        "createdAt": row.get("created_at"),
        "updatedAt": row.get("updated_at"),
    }


def _attach_source_projects(conn: Any, payloads: list[dict[str, Any]]) -> None:
    ids = {int(item["sourceProjectId"]) for item in payloads if item.get("sourceProjectId")}
    if not ids:
        return
    placeholders = ", ".join("?" for _ in ids)
    rows = conn.execute(
        f"SELECT id, name FROM biz_project WHERE id IN ({placeholders})",  # noqa: S608
        list(ids),
    ).fetchall()
    names = {int(row["id"]): str(row["name"] or "") for row in rows}
    for item in payloads:
        source_id = item.get("sourceProjectId")
        if source_id:
            item["sourceProjectName"] = names.get(int(source_id), "")


def _attach_reference_projects(conn: Any, payloads: list[dict[str, Any]]) -> None:
    """只读「复用项目」列：批量取每条知识被哪些项目引用（ref_type='project'）。"""
    ids = [int(item["id"]) for item in payloads if item.get("id")]
    if not ids:
        return
    placeholders = ", ".join("?" for _ in ids)
    rows = conn.execute(
        "SELECT r.article_id, r.ref_id, p.name FROM biz_knowledge_ref r"  # noqa: S608
        " LEFT JOIN biz_project p ON p.id = r.ref_id"
        f" WHERE r.ref_type = 'project' AND r.article_id IN ({placeholders})"
        " ORDER BY r.id ASC",
        ids,
    ).fetchall()
    by_article: dict[int, list[dict[str, Any]]] = {}
    for row in rows:
        by_article.setdefault(int(row["article_id"]), []).append({
            "projectId": int(row["ref_id"]),
            "projectName": str(row["name"] or ""),
        })
    for item in payloads:
        item["referencedProjects"] = by_article.get(int(item["id"]), [])


def _apply_article_scope(conn: Any, filters: dict[str, Any]) -> None:
    """合并视图的范围筛选：available=本项目+已引用 / project=仅本项目 / global=全局 / all=全部。"""
    scope = str(request.args.get("scope") or "").strip()
    if scope == "revoked":
        # 已撤销条目不能靠默认「已发布」列表发现，否则恢复入口永远不可达。
        filters["review_status"] = "revoked"
    raw_pid = request.args.get("projectId")
    pid = int(raw_pid) if raw_pid not in (None, "") else None
    if scope == "revoked":
        # 已撤销条目不能靠默认「已发布」列表发现，否则恢复入口永远不可达；
        # 全局条目（project_id IS NULL）也要能在这里找回并恢复
        filters["id"] = [int(r[0]) for r in conn.execute(
            "SELECT id FROM biz_knowledge_article WHERE is_deleted = 0"
            " AND review_status = 'revoked'"
            + (" AND (project_id = ? OR project_id IS NULL)" if pid is not None else ""),
            (pid,) if pid is not None else (),
        )] or [-1]
    elif scope == "global":
        filters["project_id"] = NULL_FILTER
    elif scope == "project":
        filters.pop("id", None)
        if pid is not None:
            filters["project_id"] = pid
    elif scope == "available":
        filters.pop("project_id", None)
        if pid is not None:
            own = [int(r[0]) for r in conn.execute(
                "SELECT id FROM biz_knowledge_article WHERE project_id = ? AND is_deleted = 0",
                (pid,),
            )]
            refs = KnowledgeRefRepository(conn).referenced_articles("project", pid)
            filters["id"] = sorted(set(own) | set(refs)) or [-1]
        else:
            filters["id"] = [-1]
    elif scope == "all":
        filters.pop("project_id", None)
        filters.pop("id", None)


def _version_public(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": row.get("id"),
        "articleId": row.get("article_id"),
        "version": row.get("version"),
        "title": row.get("title"),
        "content": row.get("content"),
        "summary": row.get("summary"),
        "category": row.get("category"),
        "tags": row.get("tags"),
        "reviewStatus": row.get("review_status"),
        "reviewer": row.get("reviewer"),
        "reviewComment": row.get("review_comment"),
        "reviewedAt": row.get("reviewed_at"),
        "changeLog": row.get("change_log"),
        "checksum": row.get("checksum"),
        "createdBy": row.get("created_by"),
        "mergeTargets": loads(row.get("merge_targets_json"), []) or [],
        "createdAt": row.get("created_at"),
        "updatedAt": row.get("updated_at"),
        "contentLength": row.get("content_length"),
    }


def _draft_public(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": row.get("id"),
        "title": row.get("title"),
        "content": row.get("content"),
        "summary": row.get("summary"),
        "category": row.get("category"),
        "tags": row.get("tags"),
        "moduleId": row.get("module_id"),
        "sourceType": row.get("source_type"),
        "sourceTypeLabel": source_type_label(str(row.get("source_type") or "")),
        "refType": row.get("ref_type"),
        "refId": row.get("ref_id"),
        "refLabel": row.get("ref_label"),
        "producer": row.get("producer"),
        "answeredAt": row.get("answered_at"),
        "answerMode": row.get("answer_mode"),
        "answerModel": row.get("answer_model"),
        "reviewRequired": bool(row.get("review_required")),
        "refs": loads(row.get("refs_json"), []) or [],
        "reviewStatus": row.get("review_status"),
        "reviewer": row.get("reviewer"),
        "reviewComment": row.get("review_comment"),
        "reviewedAt": row.get("reviewed_at"),
        "articleId": row.get("article_id"),
        "createdAt": row.get("created_at"),
        "updatedAt": row.get("updated_at"),
    }


# ---------------- 待审池 ----------------

@bp.get("/drafts")
def list_drafts() -> Response:
    conn = db()
    page_num, page_size = page_args()
    status = request.args.get("reviewStatus") or DRAFT_STATUS_PENDING
    repo = KnowledgeDraftRepository(conn)
    filters = query_filters(DRAFT_FILTERS)
    filters.pop("review_status", None)
    payload = repo.list_drafts(status, page_num=page_num, page_size=page_size, filters=filters)
    payload["list"] = [_draft_public(row) for row in payload["list"]]
    payload["stats"] = repo.stats()
    return ok(payload)


@bp.post("/drafts")
def create_draft() -> Response:
    conn = db()
    data = body()
    title = require_str(data.get("title"), "title", 500)
    content = require_str(data.get("content"), "content", 500000)
    category = knowledge_category_service.ensure_category(conn, data.get("category"))
    source_type = optional_str(data.get("sourceType"), "sourceType", 40) or "ai_output"
    module_id = data.get("moduleId")
    # 待审产出的项目维度：显式 projectId 优先，其次由功能点反推，供项目视图的待审核数字使用
    project_id = optional_int(data.get("projectId"), "projectId") or project_of_module(conn, module_id)
    record_id = optional_int(data.get("recordId"), "recordId")
    existing = ai_record_service.claim_adoption(
        conn, record_id, "knowledge", project_id=project_id,
    )
    if existing is not None:
        return ok(existing)
    repo = KnowledgeDraftRepository(conn)
    new_id = repo.create_draft(
        title,
        content,
        summary=optional_str(data.get("summary"), "summary", 2000),
        category=category,
        tags=optional_str(data.get("tags"), "tags", 500),
        module_id=module_id,
        project_id=project_id,
        source_type=source_type,
        ref_type=optional_str(data.get("refType"), "refType", 40),
        ref_id=data.get("refId"),
        ref_label=optional_str(data.get("refLabel"), "refLabel", 300),
        producer=optional_str(data.get("producer"), "producer", 64),
    )
    result = _draft_public(KnowledgeDraftRepository(conn).get(new_id) or {})
    ai_record_service.finish_adoption(
        conn, record_id, "knowledge", result, note=f"采纳为知识草稿 #{new_id}",
    )
    commit(conn)
    audit(conn, audit_service.AUDIT_ACTION_CREATE, audit_service.RESOURCE_KNOWLEDGE_DRAFT, new_id, title,
          {"sourceType": source_type})
    return ok(result)


@bp.put("/drafts/<pk>")
def update_draft(pk: str) -> Response:
    conn = db()
    repo = KnowledgeDraftRepository(conn)
    target = path_int(pk)
    row = repo.get(target)
    if not row:
        raise AppError(ErrorCode.RESOURCE_NOT_FOUND, "待审条目不存在")
    if row.get("review_status") != DRAFT_STATUS_PENDING:
        raise AppError(ErrorCode.ILLEGAL_OPERATION, "该条目已审核，无法再编辑")
    data = body()
    guard_project_scope(row, project_scope(data), "知识草稿")
    payload = {
        "title": require_str(data.get("title"), "title", 500) if "title" in data else row["title"],
        "content": require_str(data.get("content"), "content", 500000) if "content" in data else row["content"],
    }
    if "category" in data:
        payload["category"] = knowledge_category_service.ensure_category(conn, data["category"])
    for key in ("summary", "tags"):
        if key in data:
            payload[key] = optional_str(data[key], key, 2000 if key == "summary" else 500)
    if "moduleId" in data:
        payload["module_id"] = data.get("moduleId")
    repo.update_draft(target, payload)
    commit(conn)
    audit(conn, audit_service.AUDIT_ACTION_UPDATE, audit_service.RESOURCE_KNOWLEDGE_DRAFT, target,
          payload.get("title", ""))
    return ok(_draft_public(repo.get(target) or {}))


@bp.post("/drafts/<pk>/review")
def review_draft(pk: str) -> Response:
    conn = db()
    repo = KnowledgeDraftRepository(conn)
    target = path_int(pk)
    data = body()
    draft = repo.get(target)
    if not draft:
        raise AppError(ErrorCode.RESOURCE_NOT_FOUND, "待审条目不存在")
    guard_project_scope(draft, project_scope(data), "知识草稿")
    action = check_choice(data.get("action"), ("approve", "reject"), "action")
    if not action:
        raise AppError(ErrorCode.PARAM_ERROR, "参数 action 不能为空")
    reviewer = optional_str(data.get("reviewer"), "reviewer", 64)
    comment = optional_str(data.get("comment"), "comment", 2000)
    result = repo.review(target, action, reviewer=reviewer, review_comment=comment)
    commit(conn)
    file_path = ""
    if action == "approve" and result.get("articleId"):
        file_path = _sync_file(conn, int(result["articleId"]))
        commit(conn)
    audit(conn, audit_service.AUDIT_ACTION_REVIEW, audit_service.RESOURCE_KNOWLEDGE_DRAFT, target, "",
          {"action": action, "articleId": result.get("articleId"), "bugId": result.get("bugId")})
    result["filePath"] = file_path
    return ok(result)


@bp.post("/drafts/batch-review")
def batch_review_drafts() -> Response:
    conn = db()
    data = body()
    ids = data.get("draftIds")
    if not isinstance(ids, list) or not ids:
        raise AppError(ErrorCode.PARAM_ERROR, "draftIds 必须是非空数组")
    action = check_choice(data.get("action"), ("approve", "reject"), "action")
    if not action:
        raise AppError(ErrorCode.PARAM_ERROR, "参数 action 不能为空")
    reviewer = optional_str(data.get("reviewer"), "reviewer", 64)
    comment = optional_str(data.get("comment"), "comment", 2000)
    result = KnowledgeDraftRepository(conn).batch_review(
        [require_int(i, "draftIds[]") for i in ids], action, reviewer=reviewer, review_comment=comment
    )
    commit(conn)
    if action == "approve":
        for article_id in result.get("succeeded", []):
            _sync_file(conn, int(article_id))
        commit(conn)
    audit(conn, audit_service.AUDIT_ACTION_REVIEW, audit_service.RESOURCE_KNOWLEDGE_DRAFT, None, "",
          {"action": action, "successCount": result["successCount"], "failCount": result["failCount"]})
    return ok(result)


# ---------------- 正式库 ----------------

@bp.get("/articles")
def list_articles() -> Response:
    conn = db()
    page_num, page_size = page_args()
    repo = KnowledgeRepository(conn)
    filters = query_filters(ARTICLE_FILTERS)
    status = request.args.get("reviewStatus")
    # 正式库未指定状态时只出已发布；reviewStatus=all 才返回全部（含已撤销）
    if status and status != "all":
        filters["review_status"] = status
    elif not status:
        filters["review_status"] = "published"
    _apply_article_scope(conn, filters)
    page = repo.list(filters, keyword_of() or None, page_num=page_num, page_size=page_size)
    payload = page_payload(page)
    payload["list"] = [_article_public(row) for row in payload["list"]]
    _attach_source_projects(conn, payload["list"])
    _attach_reference_projects(conn, payload["list"])
    return ok(payload)


@bp.get("/articles/export")
def export_articles() -> Response:
    """导出正式库清单为 CSV / JSON，筛选条件与列表接口一致。"""
    conn = db()
    fmt = tabular_format_of(request.args.get("format"))
    repo = KnowledgeRepository(conn)
    filters = query_filters(ARTICLE_FILTERS)
    status = request.args.get("reviewStatus")
    if status and status != "all":
        filters["review_status"] = status
    elif not status:
        filters["review_status"] = "published"
    _apply_article_scope(conn, filters)
    # 分批扫描全量，不再用 list_all(limit=10000) 一次载入；条数取真实 COUNT
    keyword = keyword_of() or None
    rows = [row for batch in repo.iter_rows(filters, keyword, max_rows=0) for row in batch]
    total = repo.count(filters, keyword)
    content, mimetype, extension = tabular_export.render(
        fmt, ARTICLE_TABULAR_COLUMNS, [_article_public(row) for row in rows]
    )
    audit(conn, audit_service.AUDIT_ACTION_EXPORT, audit_service.RESOURCE_KNOWLEDGE_ARTICLE,
          None, "", {"format": fmt, "count": total})
    return download_response(
        content, tabular_export.safe_filename("知识库正式库", extension), mimetype, count=total
    )


@bp.get("/articles/<pk>")
def get_article(pk: str) -> Response:
    conn = db()
    repo = KnowledgeRepository(conn)
    row = _guard_article_read(conn, path_int(pk))
    repo.increment_views(path_int(pk))
    commit(conn)
    payload = _article_public(repo.get(path_int(pk)) or {})
    if payload.get("mergedInto"):
        keeper = repo.get(int(payload["mergedInto"]))
        payload["mergedIntoTitle"] = (keeper or {}).get("title") or ""
    payload["pendingVersions"] = [
        _version_public(row) for row in KnowledgeVersionRepository(conn).pending_versions(path_int(pk))
    ]
    payload["refs"] = KnowledgeRefRepository(conn).list_refs(path_int(pk))
    _attach_source_projects(conn, [payload])
    payload["projectRefs"] = [ref for ref in payload["refs"] if ref.get("refType") == "project"]
    payload["isGlobal"] = payload.get("projectId") is None
    payload["organizeTask"] = knowledge_assistant_service.latest_task(
        conn, payload.get("organizeTaskId")
    )
    file_info = knowledge_storage.file_status(conn, repo.get(path_int(pk)) or {})
    payload["fileChanged"] = bool(file_info.get("changed"))
    payload["fileExists"] = bool(file_info.get("exists"))
    payload["fileMode"] = file_info.get("mode")
    return ok(payload)


@bp.put("/articles/<pk>")
def update_article(pk: str) -> Response:
    """编辑已发布条目 → 产生待审新版本，当前正文与索引保持不变。"""
    conn = db()
    repo = KnowledgeRepository(conn)
    target = path_int(pk)
    row = repo.get(target)
    if not row:
        raise AppError(ErrorCode.RESOURCE_NOT_FOUND, "知识条目不存在")
    data = body()
    guard_project_scope(row, project_scope(data), "知识文章")
    title = require_str(data.get("title"), "title", 500)
    content = require_str(data.get("content"), "content", 500000)
    # 只改正文时保留原分类与标签，避免新版本把元信息清空
    category = str(
        knowledge_category_service.ensure_category(conn, data.get("category"))
        if "category" in data
        else row.get("category") or ""
    )
    tags = str(
        optional_str(data.get("tags"), "tags", 500) if "tags" in data else row.get("tags") or ""
    )
    version_id = KnowledgeVersionRepository(conn).create_version(
        target,
        title=title,
        content=content,
        summary=optional_str(data.get("summary"), "summary", 2000),
        category=category,
        tags=tags,
        change_log=optional_str(data.get("changeLog"), "changeLog", 1000),
        created_by=optional_str(data.get("operator"), "operator", 64),
    )
    commit(conn)
    audit(conn, audit_service.AUDIT_ACTION_UPDATE, audit_service.RESOURCE_KNOWLEDGE_VERSION, version_id,
          title, {"articleId": target})
    return ok({"articleId": target, "versionId": version_id, "status": "pending"})


@bp.delete("/articles/<pk>")
def delete_article(pk: str) -> Response:
    conn = db()
    repo = KnowledgeRepository(conn)
    target = path_int(pk)
    row = repo.get(target)
    if not row:
        raise AppError(ErrorCode.RESOURCE_NOT_FOUND, "知识条目不存在")
    guard_project_scope(row, project_scope(), "知识文章")
    repo.delete_article(target)
    commit(conn)
    try:
        knowledge_storage.remove_article_file(conn, str(row.get("file_path") or ""))
    except (OSError, AppError) as exc:
        # 条目已经删掉了，文件删不掉不能让接口报错；记进日志，
        # 重建索引时这类孤儿文件会按「以文件为准」把条目复活。
        logger.warning("知识条目 %s 落盘文件删除失败：%s", target, exc)
    audit(conn, audit_service.AUDIT_ACTION_DELETE, audit_service.RESOURCE_KNOWLEDGE_ARTICLE, target, "")
    return ok({"id": target, "deleted": True})


@bp.post("/articles/<pk>/revoke")
def revoke_article(pk: str) -> Response:
    conn = db()
    repo = KnowledgeRepository(conn)
    target = path_int(pk)
    row = repo.get(target)
    if not row:
        raise AppError(ErrorCode.RESOURCE_NOT_FOUND, "知识条目不存在")
    data = body()
    guard_project_scope(row, project_scope(data), "知识文章")
    operator = optional_str(data.get("operator"), "operator", 64)
    result = repo.revoke(target, operator=operator)
    commit(conn)
    # 撤销只改元信息，文件保留但标注为 revoked，重建索引时不会把它算成正式资产
    _sync_file(conn, target)
    commit(conn)
    audit(conn, audit_service.AUDIT_ACTION_REVOKE, audit_service.RESOURCE_KNOWLEDGE_ARTICLE, target, "",
          {"operator": operator})
    return ok(result)


@bp.post("/articles/<pk>/restore")
def restore_article(pk: str) -> Response:
    conn = db()
    repo = KnowledgeRepository(conn)
    target = path_int(pk)
    row = repo.get(target)
    if not row:
        raise AppError(ErrorCode.RESOURCE_NOT_FOUND, "知识条目不存在")
    guard_project_scope(row, project_scope(), "知识文章")
    result = repo.restore(target)
    commit(conn)
    audit(conn, audit_service.AUDIT_ACTION_UPDATE, audit_service.RESOURCE_KNOWLEDGE_ARTICLE, target, "",
          {"restored": True})
    return ok(result)


@bp.post("/articles/<pk>/promote")
def promote_article(pk: str) -> Response:
    """把项目知识提升为全局知识；正文不变，只改归属并保留来源项目。"""
    conn = db()
    data = body()
    target = path_int(pk)
    row = KnowledgeRepository(conn).get(target)
    if not row:
        raise AppError(ErrorCode.RESOURCE_NOT_FOUND, "知识条目不存在")
    guard_project_scope(row, project_scope(data), "知识文章")
    operator = optional_str(data.get("operator"), "operator", 64)
    result = knowledge_reuse_service.promote_to_global(conn, target, operator)
    commit(conn)
    _sync_file(conn, target)
    commit(conn)
    audit(conn, audit_service.AUDIT_ACTION_UPDATE, audit_service.RESOURCE_KNOWLEDGE_ARTICLE, target, "",
          {"action": "promote_global", "sourceProjectId": result["sourceProjectId"]})
    return ok(result)


@bp.get("/articles/<pk>/references")
def list_project_references(pk: str) -> Response:
    conn = db()
    target = path_int(pk)
    if not KnowledgeRepository(conn).get(target):
        raise AppError(ErrorCode.RESOURCE_NOT_FOUND, "知识条目不存在")
    return ok(knowledge_reuse_service.project_refs(conn, target))


@bp.post("/articles/<pk>/references")
def add_project_reference(pk: str) -> Response:
    """全局知识登记到目标项目；只建引用，不复制正文。"""
    conn = db()
    data = body()
    target = path_int(pk)
    project_id = require_project(conn, require_int(data.get("projectId"), "projectId"))
    operator = optional_str(data.get("operator"), "operator", 64)
    refs = knowledge_reuse_service.reference_project(conn, target, project_id, operator)
    commit(conn)
    audit(conn, audit_service.AUDIT_ACTION_UPDATE, audit_service.RESOURCE_KNOWLEDGE_ARTICLE, target, "",
          {"action": "reference_project", "projectId": project_id})
    return ok({"articleId": target, "refs": refs})


@bp.delete("/articles/<pk>/references/<int:project_id>")
def remove_project_reference(pk: str, project_id: int) -> Response:
    conn = db()
    target = path_int(pk)
    refs = knowledge_reuse_service.unreference_project(conn, target, project_id)
    commit(conn)
    audit(conn, audit_service.AUDIT_ACTION_UPDATE, audit_service.RESOURCE_KNOWLEDGE_ARTICLE, target, "",
          {"action": "unreference_project", "projectId": project_id})
    return ok({"articleId": target, "refs": refs})


@bp.get("/articles/<pk>/organize")
def organize_status(pk: str) -> Response:
    """自动整理进度：前端轮询这个接口，避免为了看状态反复拉详情（详情会累加查看次数）。"""
    conn = db()
    target = path_int(pk)
    _guard_article_read(conn, target)
    row = KnowledgeRepository(conn).get(target) or {}
    return ok({
        "articleId": target,
        "organizeStatus": row.get("organize_status") or "",
        "organizeAt": row.get("organize_at"),
        "task": knowledge_assistant_service.latest_task(conn, row.get("organize_task_id")),
    })


@bp.post("/articles/<pk>/organize")
def organize_article(pk: str) -> Response:
    """发起问答助手来源条目的自动整理；整理只产出待审版本，不改正式正文。"""
    conn = db()
    target = path_int(pk)
    row = KnowledgeRepository(conn).get(target)
    if not row:
        raise AppError(ErrorCode.RESOURCE_NOT_FOUND, "知识条目不存在")
    data = body()
    guard_project_scope(row, project_scope(data), "知识文章")
    egress = knowledge_assistant_service.egress_plan("hybrid")
    if egress["externalPossible"] and not bool_arg(data.get("desensitized")):
        raise AppError(ErrorCode.PARAM_ERROR, "调用外部大模型前需要先确认数据已脱敏")
    result = knowledge_assistant_service.submit_organize(conn, target)
    audit(conn, audit_service.AUDIT_ACTION_GENERATE, audit_service.RESOURCE_KNOWLEDGE_ORGANIZE, target,
          "", {"taskId": result.get("taskId"), "desensitized": bool_arg(data.get("desensitized"))})
    return ok(result)


# ---------------- 版本 ----------------

@bp.get("/articles/<pk>/versions")
def list_versions(pk: str) -> Response:
    conn = db()
    target = path_int(pk)
    _guard_article_read(conn, target)
    versions = KnowledgeVersionRepository(conn).list_versions(target)
    return ok([_version_public(row) for row in versions])


@bp.get("/articles/<pk>/versions/<version>")
def get_version(pk: str, version: str) -> Response:
    conn = db()
    target = path_int(pk)
    _guard_article_read(conn, target)
    snapshot = KnowledgeVersionRepository(conn).get_version(target, path_int(version))
    if not snapshot:
        raise AppError(ErrorCode.RESOURCE_NOT_FOUND, "版本不存在")
    return ok(_version_public(snapshot))


@bp.get("/articles/<pk>/diff")
def diff_versions(pk: str) -> Response:
    conn = db()
    target = path_int(pk)
    _guard_article_read(conn, target)
    from_version = require_int(request.args.get("from"), "from")
    to_version = require_int(request.args.get("to"), "to")
    return ok(KnowledgeVersionRepository(conn).diff(target, from_version, to_version))


@bp.post("/articles/<pk>/versions/<version>/review")
def review_version(pk: str, version: str) -> Response:
    conn = db()
    target = path_int(pk)
    row = KnowledgeRepository(conn).get(target)
    if not row:
        raise AppError(ErrorCode.RESOURCE_NOT_FOUND, "知识条目不存在")
    data = body()
    guard_project_scope(row, project_scope(data), "知识文章")
    action = check_choice(data.get("action"), ("approve", "reject"), "action")
    if not action:
        raise AppError(ErrorCode.PARAM_ERROR, "参数 action 不能为空")
    reviewer = optional_str(data.get("reviewer"), "reviewer", 64)
    comment = optional_str(data.get("comment"), "comment", 2000)
    repo = KnowledgeVersionRepository(conn)
    if action == "approve":
        result = repo.apply_version(target, path_int(version), reviewer=reviewer, review_comment=comment)
        commit(conn)
        _sync_file(conn, target)
        # 被合并条目也要落一份 merged 状态的 .md，否则重建索引会把它恢复成正式条目
        for merged_id in result.get("mergedArticleIds") or []:
            _sync_file(conn, int(merged_id))
        commit(conn)
    else:
        result = repo.reject_version(target, path_int(version), reviewer=reviewer, review_comment=comment)
        commit(conn)
    audit(conn, audit_service.AUDIT_ACTION_REVIEW, audit_service.RESOURCE_KNOWLEDGE_VERSION,
          result.get("id"), "", {"action": action, "articleId": target, "version": path_int(version)})
    return ok(_version_public(result))


# ---------------- 引用 ----------------

@bp.get("/articles/<pk>/refs")
def list_refs(pk: str) -> Response:
    conn = db()
    target = path_int(pk)
    _guard_article_read(conn, target)
    return ok(KnowledgeRefRepository(conn).list_refs(target))


# ---------------- 检索 ----------------

@bp.get("/search")
def search_articles() -> Response:
    conn = db()
    keyword = require_str(request.args.get("keyword"), "keyword", 200)
    page_num, page_size = page_args()
    filters = query_filters(ARTICLE_FILTERS)
    result = KnowledgeRepository(conn).search(keyword, filters, page_num=page_num, page_size=page_size)
    rows = [dict(row) for row in result.get("list", [])]
    # 四期专项 B：有嵌入模型时把向量召回按 RRF 融进知识检索；无模型时保持原样。
    project_filter = filters.get("project_id")
    fused, used_vector = knowledge_embedding_service.fuse_with_literal(
        conn, keyword, rows,
        project_id=int(project_filter) if project_filter else None,
        limit=page_size,
    )
    if used_vector:
        result["list"] = fused
        result["total"] = max(int(result.get("total") or 0), len(fused))
        result["matchMode"] = "hybrid"
    else:
        result["list"] = rows
    result["list"] = [_article_public(row) for row in result.get("list", [])]
    return ok(result)


@bp.get("/tags")
def knowledge_tags() -> Response:
    conn = db()
    return ok(KnowledgeRepository(conn).top_tags(30))


# ---------------- 存储与索引 ----------------

def _storage_payload(conn: Any) -> dict[str, Any]:
    root = knowledge_storage.storage_root(conn)
    file_count = len(list(root.glob("*.md"))) if root.exists() else 0
    return {
        "storagePath": str(root),
        "fileMode": knowledge_storage.file_mode(conn),
        "autoReindex": knowledge_storage.auto_reindex_enabled(conn),
        "assistantDefaultMode": knowledge_storage.assistant_default_mode(conn),
        "articleCount": KnowledgeRepository(conn).published_count(),
        "fileCount": file_count,
        "exists": root.exists(),
    }


@bp.get("/storage")
def storage_info() -> Response:
    return ok(_storage_payload(db()))


@bp.put("/storage")
def update_storage() -> Response:
    """修改知识库存放目录与写入模式；只改配置，不搬动文件。"""
    conn = db()
    data = body()
    config_repo = SysConfigRepository(conn)
    mode = optional_str(data.get("fileMode"), "fileMode", 20)
    if mode:
        if mode not in knowledge_storage.FILE_MODES:
            raise AppError(ErrorCode.PARAM_ERROR, "fileMode 只能是 mirror 或 db_only")
        config_repo.set_value(knowledge_storage.CONFIG_MODE, mode, "string", "知识库文件写入模式")
    if "autoReindex" in data:
        flag = "true" if bool_arg(data.get("autoReindex")) else "false"
        config_repo.set_value(knowledge_storage.CONFIG_AUTO_REINDEX, flag, "bool", "启动时自动重建知识库索引")
    assistant_mode = optional_str(data.get("assistantDefaultMode"), "assistantDefaultMode", 20)
    if assistant_mode:
        if assistant_mode not in knowledge_storage.ASSISTANT_MODES:
            raise AppError(ErrorCode.PARAM_ERROR, "assistantDefaultMode 只能是 kb、llm 或 hybrid")
        config_repo.set_value(
            knowledge_storage.CONFIG_ASSISTANT_MODE,
            assistant_mode,
            "string",
            "知识库问答助手默认回答模式",
        )
    path = optional_str(data.get("storagePath"), "storagePath", 400)
    if path:
        knowledge_storage.set_storage_path(conn, path)
    commit(conn)
    audit(conn, audit_service.AUDIT_ACTION_CONFIG, audit_service.RESOURCE_KNOWLEDGE_ARTICLE, None,
          path or "", {"fileMode": mode, "assistantDefaultMode": assistant_mode})
    return ok(_storage_payload(conn))


@bp.post("/storage/migrate")
def migrate_storage() -> Response:
    """把落盘文件迁移到新目录，并以新目录重建索引。"""
    conn = db()
    data = body()
    target = require_str(data.get("targetPath"), "targetPath", 400)
    result = knowledge_storage.migrate(conn, target)
    commit(conn)
    audit(conn, audit_service.AUDIT_ACTION_CONFIG, audit_service.RESOURCE_KNOWLEDGE_ARTICLE, None, target,
          {"copied": result.get("copied")})
    return ok(result)


@bp.post("/reindex")
def reindex_knowledge() -> Response:
    """扫描存放目录，以文件为准回填数据库并重建全文索引。"""
    conn = db()
    result = knowledge_storage.reindex(conn)
    commit(conn)
    audit(conn, audit_service.AUDIT_ACTION_CONFIG, audit_service.RESOURCE_KNOWLEDGE_ARTICLE, None, "",
          {"scanned": result.get("scanned")})
    return ok(result)


# ---------------- 四期专项 B：向量索引状态与重建 ----------------

@bp.get("/embedding/status")
def embedding_status() -> Response:
    """嵌入通道与索引概览：可用性、分块数、各状态条目数。"""
    conn = db()
    return ok(knowledge_embedding_service.status(conn))


@bp.post("/embedding/rebuild")
def rebuild_embedding() -> Response:
    """整库增量重建向量索引；无可用嵌入模型时返回 usable=false（不报错）。"""
    conn = db()
    project_id = optional_int(request.args.get("projectId") or body().get("projectId"),
                              "projectId")
    result = knowledge_embedding_service.rebuild_all(conn, project_id=project_id)
    commit(conn)
    audit(conn, audit_service.AUDIT_ACTION_CONFIG, audit_service.RESOURCE_KNOWLEDGE_ARTICLE,
          None, "", {"embeddingRebuild": True, "articles": result.get("articles")})
    payload = {"projectId": project_id, **result,
               **knowledge_embedding_service.status(conn)}
    return ok(payload)
