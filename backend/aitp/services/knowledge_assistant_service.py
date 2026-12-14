"""知识库问答助手自演进。

四件事：
  1. 把每次问答按会话留痕（biz_ai_session / biz_ai_message），换菜单、关浏览器、
     重启服务后还能回到同一条对话线；
  2. 把模型回答连同溯源信息（提问、回答时间、模式、模型、引用）送进待审池；
  3. 自动整理只产出「待审版本」，不直接改正式库——否则会绕过编辑审核规则、
     也会撞上引用保护；
  4. 整理走后台任务，状态落库，进程被杀后由启动对账回退到「待自动整理」。
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import datetime
from typing import Any

from ..common.constants import EGRESS_NONE, EGRESS_THIRD_PARTY
from ..common.time_utils import utcnow_iso
from ..ai.client import chat_with_fallback
from ..ai.masking import cloud_mask_enabled
from ..ai.types import Message
from ..errors import AppError, ErrorCode
from ..prompts.registry import get_registry
from ..repositories.ai_session_repo import AISessionRepository
from ..repositories.knowledge_draft_repo import (
    SOURCE_ASSISTANT,
    KnowledgeDraftRepository,
    assistant_title,
    source_type_label,
)
from ..repositories.knowledge_repo import KnowledgeRepository
from ..repositories.knowledge_version_repo import KnowledgeVersionRepository
from . import job_queue, knowledge_category_service, lab_service, prompt_usage

ASSISTANT_MODES = ("llm", "hybrid")
MODE_LABELS = {"llm": "大模型回答", "kb": "知识库回答", "hybrid": "知识库+大模型补强"}

ORGANIZE_PENDING = "pending"
ORGANIZE_RUNNING = "running"
ORGANIZE_DONE = "done"

KIND_ORGANIZE = "knowledge.organize"
ORGANIZE_TASK_TITLE = "知识库自动整理"

#: 预览抽屉里单篇最多给出这么多字符，避免一次渲染几十万字卡住页面
PREVIEW_CHARS = 20000


def fingerprint(question: str, answer: str, answered_at: str) -> str:
    """同一问、同一答、同一回答时间视为同一条记录，重复点击不重复入池。"""
    raw = "\n".join(["assistant", question.strip(), answered_at.strip(), answer.strip()])
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _summary_of(answer: str) -> str:
    text = " ".join((answer or "").split())
    return text[:160]


def _quote(text: str, limit: int = 2000) -> str:
    body = (text or "").strip()
    if len(body) > limit:
        body = body[:limit] + "…"
    return "\n".join(f"> {line}" if line else ">" for line in body.splitlines())


def build_content(*, question: str, answer: str, mode: str, model: str,
                  answered_at: str, refs: list[dict[str, Any]]) -> str:
    """生成入池正文：只存回答本身，不再拼「## 提问 / ## 回答 / 来源」包装。

    BUG-05：包装文本会被检索原样拼进直答与提示词，成为噪声；提问已经进标题，
    模式/模型/回答时间/引用都有独立字段留档，正文只需要知识本身。
    """
    return (answer or "").strip()


# ---------------- 入池 ----------------

def add_answer(conn: sqlite3.Connection, *, question: str, answer: str, mode: str,
               model: str, answered_at: str, refs: list[dict[str, Any]],
               review_required: bool, category: str = "",
               module_id: int | None = None, project_id: int | None = None) -> dict[str, Any]:
    if mode not in ASSISTANT_MODES:
        raise AppError(ErrorCode.PARAM_ERROR, "知识库直答的内容来自知识库，不需要再加回知识库")
    stamp = (answered_at or "").strip() or utcnow_iso()
    digest = fingerprint(question, answer, stamp)
    repo = KnowledgeDraftRepository(conn)
    existing = repo.find_by_content_hash(digest)
    if existing:
        return {"draft": existing, "duplicated": True, "articleId": existing.get("article_id")}

    title = assistant_title(question, stamp, with_time=True)
    new_id = repo.create_draft(
        title,
        build_content(
            question=question, answer=answer, mode=mode, model=model,
            answered_at=stamp, refs=refs,
        ),
        summary=_summary_of(answer),
        category=knowledge_category_service.ensure_category(conn, category),
        tags="问答助手",
        module_id=module_id,
        project_id=project_id,
        source_type=SOURCE_ASSISTANT,
        producer=source_type_label(SOURCE_ASSISTANT),
        answered_at=stamp,
        answer_mode=mode,
        answer_model=model,
        refs_json=json.dumps(refs or [], ensure_ascii=False),
        review_required=review_required,
        content_hash=digest,
    )
    return {"draft": repo.get(new_id) or {}, "duplicated": False, "articleId": None}


# ---------------- 外发预检 ----------------

def egress_plan(mode: str) -> dict[str, Any]:
    """返回本次问答会走到的模型链路，以及「这次调用是否真的会把数据送出本机」。

    判定只看首选模型：首选是本地模型就不弹外发确认——本地问答不该被云端的事打扰。
    万一首选挂了、降级到云端，云端候选本身仍会先自动脱敏，且响应里的
    egress/egressWarning 会如实标出这次确实外发过，由界面事后提示。
    """
    if mode == "kb":
        return {"externalPossible": False, "egress": EGRESS_NONE, "candidates": []}
    candidates = lab_service.available_candidates(None)
    items = [
        {
            "provider": item.provider,
            "model": item.model,
            "isLocal": bool(item.is_local),
            "egress": item.egress,
        }
        for item in candidates
    ]
    external = bool(items) and str(items[0]["egress"]) != EGRESS_NONE
    return {
        "externalPossible": external,
        "egress": EGRESS_THIRD_PARTY if external else EGRESS_NONE,
        "candidates": items,
    }


def _scope_clause(project_id: int | None) -> tuple[str, list[Any]]:
    """项目作用域条件：None 表示全局条目，否则精确匹配项目。"""
    if project_id is None:
        return "project_id IS NULL", []
    return "project_id = ?", [int(project_id)]


def _published_assistant(
    conn: sqlite3.Connection, limit: int = 200, *,
    project_id: int | None = None, scoped: bool = False,
) -> list[dict[str, Any]]:
    where = ("is_deleted = 0 AND review_status = 'published' AND source_type = ?")
    params: list[Any] = [SOURCE_ASSISTANT]
    if scoped:
        clause, scope_params = _scope_clause(project_id)
        where += f" AND {clause}"
        params.extend(scope_params)
    rows = conn.execute(
        f"SELECT * FROM biz_knowledge_article WHERE {where}"
        " ORDER BY updated_at DESC LIMIT ?",
        [*params, limit],
    ).fetchall()
    return [dict(row) for row in rows]


def preview_files(conn: sqlite3.Connection) -> dict[str, Any]:
    """列出问答助手来源的正式条目及其 .md 全文，供外发前的站内检查。"""
    from . import knowledge_storage

    root = knowledge_storage.storage_root(conn)
    mode = knowledge_storage.file_mode(conn)
    files: list[dict[str, Any]] = []
    for row in _published_assistant(conn):
        relative = str(row.get("file_path") or "")
        absolute = ""
        exists = False
        content = str(row.get("content") or "")
        from_file = False
        if relative:
            try:
                target = knowledge_storage.safe_join(root, relative)
            except AppError:
                target = None
            if target is not None:
                absolute = str(target)
                exists = target.exists()
                if exists:
                    try:
                        content = target.read_text(encoding="utf-8")
                        from_file = True
                    except OSError:
                        exists = False
        files.append({
            "articleId": row.get("id"),
            "title": row.get("title"),
            "relativePath": relative,
            "absolutePath": absolute,
            "exists": exists,
            "fromFile": from_file,
            "truncated": len(content) > PREVIEW_CHARS,
            "content": content[:PREVIEW_CHARS],
        })
    return {
        "fileMode": mode,
        "storagePath": str(root),
        "articleCount": len(files),
        "files": files,
    }


# ---------------- 会话历史 ----------------

#: 问答历史按会话落进 biz_ai_session / biz_ai_message：换菜单、关浏览器、重启服务之后
#: 都能回到同一条对话线；这些会话同时出现在「会话记录」页，便于回看与追溯。
SESSION_MODULE = "knowledge-assistant"
#: 会话上的项目绑定标记：biz_type='project' / biz_id=projectId
BIZ_TYPE_PROJECT = "project"
SESSION_TITLE_CHARS = 60
#: 会话保留轮数：页面最多展示这么多轮（每轮=一问一答=2条消息），超过的自动归档
ACTIVE_TURNS_LIMIT = 50
#: 归档批次：每归档这么多轮一组
ARCHIVE_TURNS_PER_BUNDLE = 50
#: 一次最多回放这么多条消息：等于 50 轮 × 2 条/轮（显式 limit 的上限）
HISTORY_LIMIT = ACTIVE_TURNS_LIMIT * 2
#: 默认只回放最近 10 轮（20 条）：首屏不再一次拉 100 条约 100KB（BUG-12）
DEFAULT_HISTORY_LIMIT = 20


def _session_title(question: str) -> str:
    text = " ".join((question or "").split())
    if not text:
        return "知识库问答"
    if len(text) > SESSION_TITLE_CHARS:
        return text[:SESSION_TITLE_CHARS] + "…"
    return text


def _meta_of(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    if not isinstance(raw, str) or not raw.strip():
        return {}
    try:
        parsed = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def ensure_session(conn: sqlite3.Connection, session_id: int | None, question: str,
                   project_id: int | None = None) -> int:
    """续用给定会话，没有就新开一条；只认问答助手自己的会话。

    「清空对话」在前端就是不再带 sessionId：下一条提问自然落到新会话，
    旧会话留在库里由「会话记录」页继续可查。
    带 projectId 时把项目绑定到会话（biz_type/biz_id）：默认回放只回放
    本项目或未绑定项目的会话，避免多项目场景串上下文（BUG-12）。
    """
    repo = AISessionRepository(conn)
    if session_id is not None:
        row = repo.get(int(session_id))
        if not row or str(row.get("module") or "") != SESSION_MODULE:
            raise AppError(ErrorCode.RESOURCE_NOT_FOUND, "问答会话不存在")
        return int(session_id)
    values: dict[str, Any] = {"title": _session_title(question), "module": SESSION_MODULE}
    if project_id is not None:
        values["biz_type"] = BIZ_TYPE_PROJECT
        values["biz_id"] = int(project_id)
    return repo.insert(values)


def record_qa(
    conn: sqlite3.Connection,
    *,
    session_id: int,
    question: str,
    mode: str,
    answer: str,
    refs: list[dict[str, Any]],
    model: str,
    latency_ms: int = 0,
    usage: dict[str, Any] | None = None,
    mask: dict[str, Any] | None = None,
    egress: str = EGRESS_NONE,
    egress_warning: str = "",
    review_required: bool = False,
) -> str:
    """把一问一答写进会话，返回这条回答的留档时间。

    时间由服务端定：前端「加入知识库」要拿它算指纹，回放时也得用同一个值，
    否则同一问同答会因为时间变了再入一次待审池。
    """
    repo = AISessionRepository(conn)
    token_usage = usage or {}
    repo.add_message(
        session_id, "user", question,
        message_meta=json.dumps({"mode": mode}, ensure_ascii=False),
    )
    stamp = utcnow_iso()
    repo.add_message(
        session_id, "assistant", answer,
        model=model,
        prompt_code=None if mode == "kb" else "knowledge-assistant",
        tokens_prompt=int(token_usage.get("promptTokens") or 0),
        tokens_completion=int(token_usage.get("completionTokens") or 0),
        message_meta=json.dumps({
            "mode": mode,
            "refs": refs,
            "answeredAt": stamp,
            "latencyMs": int(latency_ms or 0),
            "egress": egress,
            "egressWarning": egress_warning,
            "mask": mask or {},
            "reviewRequired": bool(review_required),
        }, ensure_ascii=False),
    )
    # 会话列表的「模型」列取会话上的 model；知识库直答没有模型，保持原值不动
    if model:
        repo.update(session_id, {"model": model})
    return stamp


def _message_public(item: dict[str, Any], submitted_ids: set[str]) -> dict[str, Any]:
    meta = _meta_of(item.get("message_meta"))
    mode = str(meta.get("mode") or "")
    base: dict[str, Any] = {
        "id": item.get("id"),
        "role": item.get("role"),
        "content": item.get("content") or "",
        "mode": mode,
        "answeredAt": item.get("created_at"),
    }
    if item.get("role") != "assistant":
        return base
    answered_at = str(meta.get("answeredAt") or item.get("created_at") or "")
    digest = fingerprint(str(meta.get("question") or ""), str(item.get("content") or ""), answered_at)
    base.update({
        "question": str(meta.get("question") or ""),
        "refs": meta.get("refs") if isinstance(meta.get("refs"), list) else [],
        "egressWarning": str(meta.get("egressWarning") or ""),
        "mask": meta.get("mask") if isinstance(meta.get("mask"), dict) else {},
        "answeredAt": answered_at,
        "thinkingText": str(item.get("reasoning") or ""),
        "submitState": "submitted" if digest in submitted_ids else "idle",
        "meta": {
            "mode": mode,
            "modeLabel": MODE_LABELS.get(mode, mode),
            "model": str(item.get("model") or ""),
            "latencyMs": int(meta.get("latencyMs") or 0),
            "reviewRequired": bool(meta.get("reviewRequired")),
        },
    })
    return base


#: 多轮记忆的最近轮数与字符上限：以角色数组直传模型（不是拼成一段文本），
#: 轮数取大一点让「刚才/上面/之前」这类指代有足够上下文，又按字符预算裁掉过远的轮次
CHAT_TURNS_LIMIT = 10
CHAT_TURNS_CHARS = 8000


def recent_chat_history(conn: sqlite3.Connection, session_id: int | None) -> list[Message]:
    """把同一会话里最近几轮问答按原生角色数组取出，供多轮对话直传模型。

    与「拼成一段文本」不同：这里每条历史消息保留自己的 role（user/assistant），
    模型按多轮对话语义理解，能正确解析「刚才/上面/之前」这类指代，而不是当成一段
    自述来读。只认问答助手自己会话且未软删的消息；取本条提问之前的记录，
    所以当前这次问答不会把自己算进「之前聊过的」。没有历史返回空数组，
    由调用方决定是否还要带「（无）」占位。
    """
    if session_id is None:
        return []
    row = AISessionRepository(conn).get(int(session_id))
    if not row or str(row.get("module") or "") != SESSION_MODULE:
        return []
    rows = conn.execute(
        "SELECT role, content FROM biz_ai_message WHERE session_id = ? AND is_deleted = 0"
        " ORDER BY id ASC",
        (int(session_id),),
    ).fetchall()
    #: 按「问 → 答」配对，再从最近的往前裁到 CHAT_TURNS_LIMIT 轮
    turns: list[tuple[str, str]] = []
    for raw in rows:
        item = dict(raw)
        content = " ".join(str(item.get("content") or "").split())
        if not content:
            continue
        if str(item.get("role") or "") == "user":
            turns.append((content, ""))
        elif turns:
            turns[-1] = (turns[-1][0], content)
    turns = turns[-CHAT_TURNS_LIMIT:]

    budget = CHAT_TURNS_CHARS
    chosen: list[tuple[str, str]] = []
    for question, answer in reversed(turns):
        if budget - len(question) - len(answer) < 0 and chosen:
            break
        chosen.append((question, answer))
        budget -= len(question) + len(answer)
    chosen.reverse()

    history: list[Message] = []
    for question, answer in chosen:
        history.append(Message(role="user", content=question))
        if answer:
            history.append(Message(role="assistant", content=answer))
    return history


def history(
    conn: sqlite3.Connection,
    session_id: int | None = None,
    *,
    project_id: int | None = None,
    limit: int = DEFAULT_HISTORY_LIMIT,
    before_id: int | None = None,
) -> dict[str, Any]:
    """回放一条问答会话：默认最近一次，前端挂载时调用。

    ``limit`` 控制本次回放的消息条数（默认最近 10 轮），``before_id`` 用于
    「加载更早」：只取 id 小于它的消息。``project_id`` 只影响默认会话的选择：
    带项目时跳过绑定到其他项目的会话，未绑定项目的历史会话仍然可见。
    """
    repo = AISessionRepository(conn)
    if session_id is not None:
        session = repo.get(int(session_id))
        if not session or str(session.get("module") or "") != SESSION_MODULE:
            raise AppError(ErrorCode.RESOURCE_NOT_FOUND, "问答会话不存在")
    else:
        sql = (
            "SELECT * FROM biz_ai_session WHERE is_deleted = 0 AND module = ?"
            " ORDER BY updated_at DESC, id DESC LIMIT 1"
        )
        params: list[Any] = [SESSION_MODULE]
        if project_id is not None:
            # 带项目时跳过绑定到其他项目的会话；未绑定项目的历史会话仍然可见
            sql = (
                "SELECT * FROM biz_ai_session WHERE is_deleted = 0 AND module = ?"
                " AND (biz_type IS NULL OR biz_type <> ? OR biz_id IS NULL OR biz_id = ?)"
                " ORDER BY updated_at DESC, id DESC LIMIT 1"
            )
            params.extend([BIZ_TYPE_PROJECT, int(project_id)])
        row = conn.execute(sql, params).fetchone()
        session = dict(row) if row else None
    if not session:
        return {"sessionId": None, "title": "", "model": "", "messages": [],
                "truncated": False, "hasMore": False, "nextBeforeId": None}

    sid = int(session["id"])
    total = int(conn.execute(
        "SELECT COUNT(*) FROM biz_ai_message WHERE session_id = ? AND is_deleted = 0", (sid,)
    ).fetchone()[0])
    window = max(2, min(int(limit or DEFAULT_HISTORY_LIMIT), HISTORY_LIMIT))
    if before_id is not None:
        rows = conn.execute(
            "SELECT * FROM biz_ai_message WHERE session_id = ? AND is_deleted = 0"
            " AND id < ? ORDER BY id DESC LIMIT ?",
            (sid, int(before_id), window),
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT * FROM biz_ai_message WHERE session_id = ? AND is_deleted = 0"
            " ORDER BY id DESC LIMIT ?",
            (sid, window),
        ).fetchall()

    draft_hashes: list[str] = []
    items: list[dict[str, Any]] = []
    last_question = ""
    for raw in reversed(rows):
        item = dict(raw)
        if item.get("role") == "user":
            last_question = str(item.get("content") or "")
            items.append(item)
            continue
        meta = _meta_of(item.get("message_meta"))
        meta["question"] = last_question
        item["message_meta"] = meta
        if str(meta.get("mode") or "") in ASSISTANT_MODES and last_question:
            # 回放时要如实标出「已提交待审」，否则同一答会被再点一次入池
            draft_hashes.append(
                fingerprint(last_question, str(item.get("content") or ""),
                            str(meta.get("answeredAt") or item.get("created_at") or ""))
            )
        items.append(item)
    if items and items[0].get("role") == "assistant":
        # 「加载更早」的分页窗口可能从回答开始：把它的提问从上一页补回来，
        # 否则这条回答既丢了 question，也无法判断是否已提交待审
        prev = conn.execute(
            "SELECT content FROM biz_ai_message WHERE session_id = ? AND is_deleted = 0"
            " AND role = 'user' AND id < ? ORDER BY id DESC LIMIT 1",
            (sid, int(items[0]["id"])),
        ).fetchone()
        if prev is not None:
            meta = _meta_of(items[0].get("message_meta"))
            meta["question"] = str(prev["content"] or "")
            items[0]["message_meta"] = meta
    submitted: set[str] = set()
    if draft_hashes:
        placeholders = ", ".join("?" for _ in draft_hashes)
        hits = conn.execute(
            f"SELECT DISTINCT content_hash FROM biz_knowledge_draft"  # noqa: S608
            f" WHERE content_hash IN ({placeholders}) AND is_deleted = 0",
            draft_hashes,
        ).fetchall()
        submitted = {str(hit["content_hash"]) for hit in hits}
    archive_count = int(conn.execute(
        "SELECT COUNT(*) FROM biz_assistant_archive WHERE session_id = ? AND is_deleted = 0",
        (sid,),
    ).fetchone()[0])
    oldest_id = min((int(item["id"]) for item in items), default=None)
    has_more = bool(items) and int(conn.execute(
        "SELECT COUNT(*) FROM biz_ai_message WHERE session_id = ? AND is_deleted = 0"
        " AND id < ?",
        (sid, int(oldest_id or 0)),
    ).fetchone()[0]) > 0
    return {
        "sessionId": sid,
        "title": str(session.get("title") or ""),
        "model": str(session.get("model") or ""),
        "messages": [_message_public(item, submitted) for item in items],
        "truncated": total > len(rows),
        "hasMore": has_more,
        "nextBeforeId": oldest_id if has_more else None,
        "archiveCount": archive_count,
    }


# ---------------- 对话归档 ----------------

def _format_archive_no() -> str:
    """归档编号：YYYYMMDDHHMM（12 位数字，如 202611241518）。"""
    return datetime.now().astimezone().strftime("%Y%m%d%H%M")


def _format_archive_name(archive_no: str) -> str:
    """归档名称：历史对话归档 + 编号。"""
    return f"历史对话归档{archive_no}"


def _pair_turns(rows: list[dict[str, Any]]) -> list[tuple[dict[str, Any], dict[str, Any] | None]]:
    """把消息行配对成轮：(user_message, assistant_message)。"""
    turns: list[tuple[dict[str, Any], dict[str, Any] | None]] = []
    pending_user: dict[str, Any] | None = None
    for raw in rows:
        role = str(raw.get("role") or "")
        if role == "user":
            if pending_user is not None:
                # 上一个 user 没有对应 assistant，也算一轮（答未完成）
                turns.append((pending_user, None))
            pending_user = raw
        elif role == "assistant" and pending_user is not None:
            turns.append((pending_user, raw))
            pending_user = None
    if pending_user is not None:
        turns.append((pending_user, None))
    return turns


def archive_if_needed(conn: sqlite3.Connection, session_id: int) -> dict[str, Any]:
    """检查会话是否需要归档，需要则执行归档。

    规则：当前会话保留最近 ACTIVE_TURNS_LIMIT 轮，超过的轮次按 ARCHIVE_TURNS_PER_BUNDLE
    一组归档到 biz_assistant_archive，然后从 biz_ai_message 软删。
    返回本次归档的摘要（未归档时 turn_count=0）。
    """
    total_msgs = int(conn.execute(
        "SELECT COUNT(*) FROM biz_ai_message WHERE session_id = ? AND is_deleted = 0",
        (session_id,),
    ).fetchone()[0])
    if total_msgs <= HISTORY_LIMIT:
        return {"archived": False, "turnCount": 0, "messageCount": 0}

    #: 把所有消息按 id ASC 取出配对成轮
    all_rows = conn.execute(
        "SELECT * FROM biz_ai_message WHERE session_id = ? AND is_deleted = 0"
        " ORDER BY id ASC",
        (session_id,),
    ).fetchall()
    turns = _pair_turns([dict(r) for r in all_rows])
    total_turns = len(turns)
    if total_turns <= ACTIVE_TURNS_LIMIT:
        return {"archived": False, "turnCount": 0, "messageCount": 0}

    #: 需要归档的轮数 = 总轮数 - 保留轮数
    archive_turns = total_turns - ACTIVE_TURNS_LIMIT
    #: 每次归档一组 ARCHIVE_TURNS_PER_BUNDLE 轮（如果不足一组就全部归档）
    batch_size = min(archive_turns, ARCHIVE_TURNS_PER_BUNDLE)
    turns_to_archive = turns[:batch_size]

    #: 收集要归档的消息 id 和内容
    message_ids: list[int] = []
    archived_messages: list[dict[str, Any]] = []
    period_from = ""
    period_to = ""
    for user_msg, assistant_msg in turns_to_archive:
        for m in (user_msg, assistant_msg) if assistant_msg is not None else (user_msg,):
            mid = int(m["id"])
            message_ids.append(mid)
            archived_messages.append({
                "id": mid,
                "role": str(m.get("role") or ""),
                "content": str(m.get("content") or ""),
                "reasoning": str(m.get("reasoning") or ""),
                "model": str(m.get("model") or ""),
                "messageMeta": json.loads(str(m.get("message_meta") or "{}")) if m.get("message_meta") else {},
                "createdAt": str(m.get("created_at") or ""),
            })
            if not period_from or m.get("created_at", "") < period_from:
                period_from = str(m.get("created_at") or "")
            if m.get("created_at", "") > period_to:
                period_to = str(m.get("created_at") or "")

    archive_no = _format_archive_no()
    archive_name = _format_archive_name(archive_no)
    now = utcnow_iso()
    content_json = json.dumps(archived_messages, ensure_ascii=False)

    #: 归档编号是分钟级且 (session_id, archive_no) 唯一：同一分钟内再次溢出时
    #: 合并进已有归档组，否则直接 INSERT 会撞唯一键把接口打成 500。
    existing = conn.execute(
        "SELECT * FROM biz_assistant_archive"
        " WHERE session_id = ? AND archive_no = ? AND is_deleted = 0",
        (session_id, archive_no),
    ).fetchone()
    if existing is not None:
        merged = json.loads(str(existing["content_json"] or "[]")) + archived_messages
        merged_from = min(
            value for value in (str(existing["period_from"] or ""), period_from) if value
        )
        merged_to = max(
            value for value in (str(existing["period_to"] or ""), period_to) if value
        )
        conn.execute(
            "UPDATE biz_assistant_archive"
            " SET turn_count = ?, message_count = ?, period_from = ?, period_to = ?,"
            "     content_json = ?, updated_at = ?"
            " WHERE id = ?",
            (
                int(existing["turn_count"]) + len(turns_to_archive),
                int(existing["message_count"]) + len(message_ids),
                merged_from,
                merged_to,
                json.dumps(merged, ensure_ascii=False),
                now,
                int(existing["id"]),
            ),
        )
    else:
        conn.execute(
            "INSERT INTO biz_assistant_archive"
            " (session_id, archive_no, archive_name, turn_count, message_count,"
            " period_from, period_to, content_json, created_at, updated_at, is_deleted)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0)",
            (session_id, archive_no, archive_name, len(turns_to_archive), len(message_ids),
             period_from, period_to, content_json, now, now),
        )

    #: 软删已归档的消息
    if message_ids:
        placeholders = ", ".join("?" for _ in message_ids)
        conn.execute(
            f"UPDATE biz_ai_message SET is_deleted = 1, updated_at = ? WHERE id IN ({placeholders})",
            [now, *message_ids],
        )

    return {
        "archived": True,
        "turnCount": len(turns_to_archive),
        "messageCount": len(message_ids),
        "archiveNo": archive_no,
        "archiveName": archive_name,
    }


def list_archives(conn: sqlite3.Connection, session_id: int) -> list[dict[str, Any]]:
    """列出某个会话的所有归档，按归档时间倒序。"""
    rows = conn.execute(
        "SELECT * FROM biz_assistant_archive WHERE session_id = ? AND is_deleted = 0"
        " ORDER BY archive_no DESC, id DESC",
        (session_id,),
    ).fetchall()
    return [
        {
            "id": int(row["id"]),
            "sessionId": int(row["session_id"]),
            "archiveNo": str(row["archive_no"]),
            "archiveName": str(row["archive_name"]),
            "turnCount": int(row["turn_count"]),
            "messageCount": int(row["message_count"]),
            "periodFrom": str(row["period_from"]),
            "periodTo": str(row["period_to"]),
            "createdAt": str(row["created_at"]),
        }
        for row in rows
    ]


def get_archive_detail(conn: sqlite3.Connection, archive_id: int) -> dict[str, Any]:
    """查看某个归档的完整对话内容。"""
    row = conn.execute(
        "SELECT * FROM biz_assistant_archive WHERE id = ? AND is_deleted = 0",
        (archive_id,),
    ).fetchone()
    if row is None:
        raise AppError(ErrorCode.RESOURCE_NOT_FOUND, "归档不存在")
    content = json.loads(str(row["content_json"] or "[]"))
    #: 把 content 按轮次重新配对成和 history() 相同的结构
    return {
        "id": int(row["id"]),
        "sessionId": int(row["session_id"]),
        "archiveNo": str(row["archive_no"]),
        "archiveName": str(row["archive_name"]),
        "turnCount": int(row["turn_count"]),
        "messageCount": int(row["message_count"]),
        "periodFrom": str(row["period_from"]),
        "periodTo": str(row["period_to"]),
        "createdAt": str(row["created_at"]),
        "messages": content,
    }


# ---------------- 自动整理 ----------------

def _reset_state(conn: sqlite3.Connection, status: str, *,
                 project_id: int | None = None, scoped: bool = False) -> None:
    where = "source_type = ? AND is_deleted = 0"
    params: list[Any] = [status, utcnow_iso(), SOURCE_ASSISTANT]
    if scoped:
        clause, scope_params = _scope_clause(project_id)
        where += f" AND {clause}"
        params.extend(scope_params)
    conn.execute(
        "UPDATE biz_knowledge_article SET organize_status = ?, organize_task_id = NULL,"
        f" updated_at = ? WHERE {where}",
        params,
    )


def submit_organize(conn: sqlite3.Connection, article_id: int) -> dict[str, Any]:
    """为一篇问答助手条目发起自动整理；整理范围限定在该条目所属项目（含全局条目）。"""
    article = KnowledgeRepository(conn).get(article_id)
    if not article:
        raise AppError(ErrorCode.RESOURCE_NOT_FOUND, "知识条目不存在")
    if article.get("source_type") != SOURCE_ASSISTANT:
        raise AppError(ErrorCode.ILLEGAL_OPERATION, "只有来源为知识库问答助手的条目才需要自动整理")
    if article.get("review_status") != "published":
        raise AppError(ErrorCode.ILLEGAL_OPERATION, "只有已发布的条目才能自动整理")
    project_id = int(article["project_id"]) if article.get("project_id") else None
    clause, scope_params = _scope_clause(project_id)

    running = conn.execute(
        "SELECT COUNT(*) FROM biz_knowledge_article WHERE is_deleted = 0 AND source_type = ?"
        f" AND organize_status = ? AND {clause}",
        (SOURCE_ASSISTANT, ORGANIZE_RUNNING, *scope_params),
    ).fetchone()[0]
    if int(running) > 0:
        raise AppError(ErrorCode.ILLEGAL_OPERATION, "已有自动整理任务在后台执行，请等它结束")

    task = job_queue.submit(
        conn,
        kind=KIND_ORGANIZE,
        title=ORGANIZE_TASK_TITLE,
        payload={"articleId": article_id, "projectId": project_id},
        priority=120,
    )
    task_id = int(task.get("id") or 0)
    conn.execute(
        "UPDATE biz_knowledge_article SET organize_status = ?, organize_task_id = ?, updated_at = ?"
        f" WHERE is_deleted = 0 AND source_type = ? AND review_status = 'published' AND {clause}",
        (ORGANIZE_RUNNING, task_id, utcnow_iso(), SOURCE_ASSISTANT, *scope_params),
    )
    conn.commit()
    return {"task": task, "taskId": task_id}


def _proposals_from(text: str) -> dict[str, Any]:
    parsed = lab_service.extract_json(text)
    if not isinstance(parsed, dict):
        raise AppError(ErrorCode.AI_OUTPUT_INVALID_JSON, "自动整理没有返回可解析的整理提案")
    return parsed


def _as_int(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.strip().isdigit():
        return int(value.strip())
    return None


def _normalize(parsed: dict[str, Any], rows: list[dict[str, Any]],
               categories: list[str]) -> tuple[dict[int, dict[str, Any]], list[dict[str, Any]]]:
    by_id = {int(row["id"]): row for row in rows}
    groups: list[dict[str, Any]] = []
    for item in parsed.get("groups") or []:
        if not isinstance(item, dict):
            continue
        keep_id = _as_int(item.get("keepId"))
        if keep_id is None:
            continue
        merge_ids = []
        for raw in item.get("mergeIds") or []:
            value = _as_int(raw)
            if value is not None and value in by_id and value != keep_id:
                merge_ids.append(value)
        if keep_id in by_id and merge_ids:
            groups.append({"keepId": keep_id, "mergeIds": merge_ids,
                           "reason": str(item.get("reason") or "").strip()})

    merged_targets = {mid for group in groups for mid in group["mergeIds"]}
    proposals: dict[int, dict[str, Any]] = {}
    for item in parsed.get("articles") or []:
        if not isinstance(item, dict):
            continue
        article_id = _as_int(item.get("id"))
        if article_id is None:
            continue
        row = by_id.get(article_id)
        if row is None or article_id in merged_targets:
            continue
        category = str(item.get("category") or "").strip()
        proposals[article_id] = {
            "category": category if category in categories else (row.get("category") or ""),
            "tags": str(item.get("tags") or row.get("tags") or "").strip(),
            "summary": str(item.get("summary") or row.get("summary") or "").strip(),
            "title": str(item.get("title") or row.get("title") or "").strip(),
        }
    return proposals, groups


def _changes(row: dict[str, Any], proposal: dict[str, Any]) -> tuple[list[str], bool]:
    """返回变化说明与是否值得建版本。

    只改摘要措辞不值得让用户审一遍：分类/标签/标题与合并才是结构性变化。
    """
    changes: list[str] = []
    for key, label in (("title", "标题"), ("category", "分类"), ("tags", "标签")):
        old = str(row.get(key) or "").strip()
        new = str(proposal.get(key) or "").strip()
        if new and new != old:
            changes.append(f"{label}「{old or '空'}」→「{new}」")
    old_summary = str(row.get("summary") or "").strip()
    new_summary = str(proposal.get("summary") or "").strip()
    if new_summary and new_summary != old_summary:
        changes.append("摘要已重写")
    return changes, bool(changes and any(not item.startswith("摘要") for item in changes))


def _apply(conn: sqlite3.Connection, rows: list[dict[str, Any]],
           proposals: dict[int, dict[str, Any]], groups: list[dict[str, Any]]) -> dict[str, Any]:
    """把整理提案落成待审版本。

    - 与现状一致、或只改摘要措辞的提案不建版本，避免待审池被无意义条目淹没；
    - 重复问答不再复制正文到保留条目，只记录要合并的 id；审核通过后才把
      被合并条目标为 merged，退出检索与统计，正文保持原样可追溯。
    """
    versions = KnowledgeVersionRepository(conn)
    by_id = {int(row["id"]): row for row in rows}
    pending_ids = {
        int(item["article_id"])
        for item in conn.execute(
            "SELECT article_id FROM biz_knowledge_version WHERE review_status = 'pending'"
        ).fetchall()
    }

    # 已经有待审版本的保留条目不参与本轮合并，等人工先处理掉手上的提案
    merge_plans: dict[int, list[int]] = {}
    for group in groups:
        keep_id = int(group["keepId"])
        if keep_id in pending_ids:
            continue
        targets = [
            int(mid) for mid in group["mergeIds"]
            if int(mid) not in pending_ids and by_id[int(mid)].get("review_status") == "published"
        ]
        if targets:
            merge_plans[keep_id] = targets

    created = 0
    skipped = 0
    merged = 0
    for article_id, row in by_id.items():
        if article_id in pending_ids:
            skipped += 1
            continue
        proposal = proposals.get(article_id, {
            "category": row.get("category") or "",
            "tags": row.get("tags") or "",
            "summary": row.get("summary") or "",
            "title": row.get("title") or "",
        })
        change_list, structural = _changes(row, proposal)
        next_change_log = "；".join(change_list)
        merge_ids = merge_plans.get(article_id, [])
        if not structural and not merge_ids:
            skipped += 1
            continue
        if merge_ids:
            names = "、".join(
                f"《{by_id[mid].get('title') or ''}》(#{mid})" for mid in merge_ids
            )
            merge_note = f"合并 {len(merge_ids)} 条重复问答：{names}"
            change_log = (
                f"自动整理：{next_change_log}；{merge_note}"
                if next_change_log else f"自动整理：{merge_note}"
            )
            merged += len(merge_ids)
        else:
            change_log = f"自动整理：{next_change_log}"
        versions.create_version(
            article_id,
            title=proposal["title"] or str(row.get("title") or ""),
            content=str(row.get("content") or ""),
            summary=proposal["summary"],
            category=proposal["category"] or str(row.get("category") or ""),
            tags=proposal["tags"],
            change_log=change_log,
            created_by="知识库问答助手",
            merge_targets=merge_ids or None,
        )
        created += 1
    return {"versions": created, "skipped": skipped, "merged": merged, "groups": len(merge_plans)}


def run_organize(conn: sqlite3.Connection, task: dict[str, Any],
                 payload: dict[str, Any], db_path: Any) -> dict[str, Any]:
    task_id = int(task["id"])
    project_id = payload.get("projectId")
    project_id = int(project_id) if project_id not in (None, "") else None
    clause, scope_params = _scope_clause(project_id)
    try:
        rows = _published_assistant(conn, project_id=project_id, scoped=True)
        if not rows:
            raise AppError(ErrorCode.ILLEGAL_OPERATION, "没有可整理的问答助手条目")
        blocks = [
            f"[A{row['id']}] 标题：{row.get('title') or ''}\n"
            f"分类：{row.get('category') or ''}\n摘要：{row.get('summary') or ''}\n"
            f"正文：\n{_quote(str(row.get('content') or ''), 1500)}"
            for row in rows
        ]
        categories = knowledge_category_service.list_names(conn)
        prompt = get_registry().render("knowledge-organize", {
            "articles": "\n\n".join(blocks),
            "categories": "、".join(categories),
        })
        outcome = chat_with_fallback(
            lab_service.available_candidates(None),
            lab_service.build_messages(prompt),
            mask_enabled=cloud_mask_enabled(conn),
        )
        parsed = _proposals_from(outcome.result.content or "")
        proposals, groups = _normalize(parsed, rows, categories)
        summary = _apply(conn, rows, proposals, groups)
        now = utcnow_iso()
        conn.execute(
            "UPDATE biz_knowledge_article SET organize_status = ?, organize_at = ?, updated_at = ?"
            " WHERE is_deleted = 0 AND source_type = ? AND review_status = 'published'"
            f" AND {clause}",
            (ORGANIZE_DONE, now, now, SOURCE_ASSISTANT, *scope_params),
        )
        conn.commit()
        prompt_usage.record(conn, "knowledge-organize")
        summary.update({
            "articles": len(rows),
            "model": outcome.result.model or outcome.config.model,
            "taskId": task_id,
        })
        return summary
    except Exception:  # noqa: BLE001
        # 整理过程整体事务化；失败要把状态退回「待自动整理」，否则按钮永远卡在执行中
        conn.rollback()
        _reset_state(conn, ORGANIZE_PENDING, project_id=project_id, scoped=True)
        conn.commit()
        raise


def reconcile(conn: sqlite3.Connection) -> int:
    """启动对账：没有活着的整理任务时，把状态复位到「待自动整理」。"""
    cursor = conn.execute(
        "UPDATE biz_knowledge_article SET organize_status = ?, organize_task_id = NULL,"
        " updated_at = ? WHERE is_deleted = 0 AND organize_status = ?"
        " AND (organize_task_id IS NULL OR organize_task_id NOT IN"
        " (SELECT id FROM sys_task WHERE status IN ('queued', 'running')))",
        (ORGANIZE_PENDING, utcnow_iso(), ORGANIZE_RUNNING),
    )
    return int(cursor.rowcount or 0)


def latest_task(conn: sqlite3.Connection, task_id: int | None) -> dict[str, Any] | None:
    if not task_id:
        return None
    return job_queue.get_task(conn, int(task_id))


job_queue.register(KIND_ORGANIZE, run_organize)
