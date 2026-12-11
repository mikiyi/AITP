"""AI 自检、生效状态与模型列表。

自检是真实调用：不走本地规则、不做模拟，失败时按错误类型给出可操作的中文提示。
未保存的配置也能直接参与自检；密钥只在内存里用一次，不落库、不回传前端。
"""

from __future__ import annotations

import sqlite3
import time
from pathlib import Path
from typing import Any

from ..ai import resolver
from ..ai.client import AIClient, degrade_reason_of
from ..ai.errors import (
    AIAuthFailed,
    AICredentialMissing,
    AIKeyDecryptFailed,
    AIModelNotFound,
    AITimeout,
    AIUnreachable,
)
from ..ai.types import Message, ResolvedAIConfig
from ..common.constants import (
    EGRESS_NONE,
    SOURCE_DB,
    SOURCE_DEFAULT,
    SOURCE_DRAFT,
    SOURCE_ENV,
    SOURCE_NONE,
)
from ..errors import AppError, ErrorCode
from ..repositories.ai_profile_repo import AIProfileRepository

SOURCE_LABELS: dict[str, str] = {
    SOURCE_DB: "AI 设置（数据库）",
    SOURCE_ENV: "环境变量",
    SOURCE_DEFAULT: "内置默认",
    SOURCE_NONE: "未配置",
    SOURCE_DRAFT: "待保存配置",
}

PROBE_PROMPT = "请只回复两个字：就绪"
REPLY_LIMIT = 500
# 推理模型（商汤日日新 / DeepSeek-R1 等）会先把额度花在思考上，
# 探测预算给小了正文就是空的，自检看着"通过"却没有任何回复可用
PROBE_MAX_TOKENS = 512
_EMPTY_REPLY_HINT = (
    "服务可正常访问，但本次没有返回正文，上面展示的是推理内容。"
    "推理模型需要更多输出额度，请把「单次最大 Token」调大后重试。"
)

# 请求字段 → 档案字段（档案表用的是下划线列名）
_OVERRIDE_COLUMNS: tuple[tuple[str, str], ...] = (
    ("provider", "provider"),
    ("protocol", "protocol"),
    ("baseUrl", "base_url"),
    ("model", "model"),
)
_NUMERIC_OVERRIDES: tuple[tuple[str, str, type[Any]], ...] = (
    ("temperature", "temperature", float),
    ("maxTokens", "max_tokens", int),
    ("timeout", "timeout", float),
)
# 档案字段 → resolver 记录的来源键
_SOURCE_KEYS: tuple[tuple[str, str], ...] = (
    ("provider", "provider"),
    ("base_url", "baseUrl"),
    ("model", "model"),
)


def _text(params: dict[str, Any], key: str) -> str:
    value = params.get(key)
    if value is None:
        return ""
    return str(value).strip()


def _overrides(params: dict[str, Any]) -> dict[str, Any]:
    """把请求里的未保存配置转成档案列名。"""
    result: dict[str, Any] = {}
    for key, column in _OVERRIDE_COLUMNS:
        value = _text(params, key)
        if value:
            result[column] = value
    # 未保存的「启用本地 Key」也要参与自检：变量名与作用域随草稿传过来
    if "useEnvKey" in params:
        result["use_env_key"] = 1 if params.get("useEnvKey") else 0
    if "envKeyName" in params:
        result["env_key_name"] = _text(params, "envKeyName")
    if "envKeyScope" in params:
        result["env_key_scope"] = _text(params, "envKeyScope") or "user"
    for key, column, caster in _NUMERIC_OVERRIDES:
        raw = params.get(key)
        if raw is None or raw == "":
            continue
        try:
            result[column] = caster(raw)
        except (TypeError, ValueError):
            raise AppError(ErrorCode.PARAM_ERROR, f"参数 {key} 必须是数字") from None
    return result


def _key_path() -> Path | None:
    try:
        from flask import current_app

        raw = current_app.config.get("AITP_SECRET_KEY_PATH")
    except Exception:  # noqa: BLE001
        return None
    return Path(raw) if raw else None


def build_config(conn: sqlite3.Connection, params: dict[str, Any]) -> tuple[ResolvedAIConfig, bool]:
    """构造自检/模型列表要用的配置。

    返回 (配置, 是否用了未保存的草稿配置)。
    """
    overrides = _overrides(params)
    profile_id = params.get("profileId")
    row: dict[str, Any] | None = None
    if profile_id not in (None, "", 0):
        row = AIProfileRepository(conn).get_by_id(int(profile_id))
        if row is None:
            raise AppError(ErrorCode.RESOURCE_NOT_FOUND, "AI 档案不存在")

    if row is None and not overrides:
        config = resolver.resolve(key_path=_key_path(), require_key=False)
        return config, False

    if row is None:
        # 草稿是「局部覆盖」：没选的字段从当前生效档案补齐。
        # 否则只传一个 protocol（例如嵌入面板在地址为空时点「拉取模型列表」）
        # 会被当成完整配置——provider 回落 custom、地址为空，直接报「未配置接口地址」，
        # 即使本机已经配好本地档案也用不上。
        row = resolver.default_profile()

    merged: dict[str, Any] = dict(row or {})
    merged.update(overrides)
    config = resolver.resolve(profile=merged, key_path=_key_path(), require_key=False)

    if overrides:
        for column, source_key in _SOURCE_KEYS:
            if column in overrides:
                config.sources[source_key] = SOURCE_DRAFT

    api_key = _text(params, "apiKey")
    if api_key:
        config.api_key = api_key
        config.sources["apiKey"] = SOURCE_DRAFT
    return config, bool(overrides)


def _hint_of(exc: Exception, config: ResolvedAIConfig) -> str:
    """把异常翻译成用户能直接照做的提示。"""
    if isinstance(exc, AICredentialMissing):
        message = str(exc)
        if "环境变量" in message:
            return f"未读取到本地 Key：{message}"
        return "未配置 AI 凭证：请在「设置 → AI 设置 → 大模型设置 → 编辑档案」里设置 API Key，或设置环境变量后再试。"
    if isinstance(exc, AIAuthFailed):
        return "鉴权失败：API Key 无效或没有该模型的权限，请重新设置 Key。"
    if isinstance(exc, AIModelNotFound):
        model = config.model or "（未指定模型）"
        if config.is_local:
            return f"模型不存在：{model}。请先在本地模型服务里拉取该模型（ollama pull {model}）。"
        return f"模型不存在：{model}。请确认模型名是否正确，或改用该服务已开放的模型。"
    if isinstance(exc, AITimeout):
        return f"请求超时（{int(config.timeout)} 秒）：可调大超时时间，或换用响应更快的模型。"
    if isinstance(exc, AIKeyDecryptFailed):
        return "密钥解密失败：系统密钥库不可用，请重新设置 API Key。"
    if isinstance(exc, AIUnreachable):
        if config.is_local:
            return (
                f"无法连接本地模型服务（{config.base_url}）："
                "请先启动 Ollama（ollama serve），或确认地址与端口是否正确。"
            )
        return f"无法连接 AI 服务（{config.base_url}）：请检查接口地址与网络连通性。"
    return f"AI 请求失败：{exc}"


def _config_summary(config: ResolvedAIConfig) -> dict[str, Any]:
    return {
        "provider": config.provider,
        "model": config.model,
        "baseUrl": config.base_url,
        "profileId": config.profile_id,
        "profileName": config.profile_name,
        "priority": config.priority,
        "isLocal": config.is_local,
        "locality": config.locality,
        "egress": config.egress,
        "hasApiKey": config.has_api_key,
    }


def _primary_of(config: ResolvedAIConfig) -> dict[str, Any]:
    """能力卡展示用的首选模型摘要（不含任何密钥）。"""
    return {
        "profileId": config.profile_id,
        "profileName": config.profile_name,
        "provider": config.provider,
        "model": config.model,
        "isLocal": config.is_local,
        "egress": config.egress,
    }


def _capabilities(candidates: list[ResolvedAIConfig], conn: sqlite3.Connection) -> dict[str, Any]:
    """按能力类别汇总「现在谁在跑」：对话 / 图片理解 / 向量检索。

    与执行层同源：对话与图片理解都取自 resolve_candidates（已过滤不可用候选），
    向量检索直接复用 embeddings 的口径，避免前端各自推测导致结论漂移。
    """
    from ..ai import embeddings, vision as vision_route

    chat = candidates[0] if candidates else None
    mode = vision_route.read_mode(conn)
    vision_candidates = [item for item in candidates if vision_route.is_vision(item)]
    local_vision = [item for item in vision_candidates if vision_route.is_local_vision(item)]
    vision = vision_candidates[0] if vision_candidates else None
    # 「图片将由谁处理」与执行层同一口径：仅本机模式下只认本机视觉档案
    if mode == vision_route.MODE_LOCAL_ONLY:
        image_target = local_vision[0] if local_vision else None
    else:
        image_target = vision
    local_only_blocked = mode == vision_route.MODE_LOCAL_ONLY and not local_vision
    if image_target is not None:
        vision_reason = ""
    elif local_only_blocked:
        vision_reason = vision_route.NO_LOCAL_VISION_NOTE
    else:
        vision_reason = "没有可用且开启「支持图片输入」的档案，上传的截图会被跳过并说明"
    embedding = embeddings.describe(embeddings.settings(conn))
    return {
        "chat": {
            "kind": "chat",
            "label": "对话大模型",
            "supported": True,
            "available": chat is not None,
            "reason": "" if chat else "还没有可用的模型档案，AI 生成、评审与用例生成等能力不可用",
            "primary": _primary_of(chat) if chat else None,
            "candidateCount": len(candidates),
        },
        "vision": {
            "kind": "vision",
            "label": "图片理解",
            "supported": True,
            "available": image_target is not None,
            "reason": vision_reason,
            "primary": _primary_of(vision) if vision else None,
            "candidateCount": len(vision_candidates),
            # 图片选路：auto 跟随档案优先级，local_only 只给本机视觉档案
            "mode": mode,
            "imageTarget": _primary_of(image_target) if image_target else None,
            "localOnlyBlocked": local_only_blocked,
            # 本地视觉通道：本地知识池图片入模型的前置条件，仅此展示、不构成开关
            "localChannel": {
                "available": bool(local_vision),
                "profileName": local_vision[0].profile_name if local_vision else None,
                "model": local_vision[0].model if local_vision else None,
            },
        },
        "embedding": {
            "kind": "embedding",
            "label": "向量检索",
            "supported": True,
            "available": bool(embedding["usable"]),
            "reason": str(embedding["reason"]),
            "protocol": str(embedding["protocol"]),
            "baseUrl": str(embedding["baseUrl"]),
            "model": str(embedding["model"]),
            "local": bool(embedding["local"]),
            "enabled": bool(embedding["enabled"]),
            "defaultBaseUrl": str(embedding.get("defaultBaseUrl") or ""),
        },
    }


def status(conn: sqlite3.Connection) -> dict[str, Any]:
    """当前生效的 AI 配置、各字段来源层与候选模型清单。"""
    payload: dict[str, Any] = {
        "configured": False,
        "provider": "",
        "model": "",
        "baseUrl": "",
        "profileId": None,
        "profileName": None,
        "priority": 0,
        "isLocal": False,
        "locality": "",
        "egress": EGRESS_NONE,
        "hasApiKey": False,
        "sources": {},
        "sourceLabels": {},
        "candidates": [],
        "capabilities": {},
        "error": "",
    }
    try:
        config = resolver.resolve(key_path=_key_path(), require_key=False)
    except Exception as exc:  # noqa: BLE001 - 状态页不应因配置不完整而报错
        payload["error"] = str(exc)
        return payload

    payload.update(_config_summary(config))
    payload["configured"] = bool(config.base_url)
    payload["sources"] = dict(config.sources)
    payload["sourceLabels"] = {
        key: SOURCE_LABELS.get(value, value) for key, value in config.sources.items()
    }

    candidates = resolver.resolve_candidates(key_path=_key_path(), require_key=False)
    for candidate in candidates:
        payload["candidates"].append({
            "provider": candidate.provider,
            "model": candidate.model,
            "profileId": candidate.profile_id,
            "profileName": candidate.profile_name,
            "priority": candidate.priority,
            "isLocal": candidate.is_local,
            "hasApiKey": candidate.has_api_key,
            "supportsVision": candidate.supports_vision,
            "source": candidate.sources.get("provider", SOURCE_DB),
            "sourceLabel": SOURCE_LABELS.get(candidate.sources.get("provider", SOURCE_DB), ""),
        })
    payload["capabilities"] = _capabilities(candidates, conn)
    return payload


def self_check(conn: sqlite3.Connection, params: dict[str, Any]) -> dict[str, Any]:
    """真实调用一次 AI，返回延迟、回复片段、用量与失败原因。"""
    config, draft = build_config(conn, params)
    if config.credential_hint and not config.api_key:
        payload = _config_summary(config)
        payload.update({
            "ok": False,
            "reason": "credential_missing",
            "message": config.credential_hint,
            "hint": config.credential_hint,
            "latencyMs": 0,
            "reply": "",
            "usage": {},
            "draft": draft,
        })
        return payload
    started = time.perf_counter()
    try:
        result = AIClient(config).chat(
            [Message(role="user", content=PROBE_PROMPT)],
            max_tokens=PROBE_MAX_TOKENS,
        )
    except Exception as exc:  # noqa: BLE001 - 自检要把失败原因原样回传
        latency = int((time.perf_counter() - started) * 1000)
        payload = _config_summary(config)
        payload.update({
            "ok": False,
            "reason": degrade_reason_of(exc),
            "message": str(exc),
            "hint": _hint_of(exc, config),
            "latencyMs": latency,
            "reply": "",
            "usage": {},
            "draft": draft,
        })
        return payload

    latency = int((time.perf_counter() - started) * 1000)
    content = (result.content or "").strip()
    # 推理模型正文为空时，把思考片段回显出来，否则用户只看到一个空盒子
    reply = (content or (result.reasoning or "").strip())[:REPLY_LIMIT]
    payload = _config_summary(config)
    payload.update({
        "ok": True,
        "reason": "",
        "message": "自检通过",
        "hint": "" if content else _EMPTY_REPLY_HINT,
        "latencyMs": result.latency_ms or latency,
        "reply": reply,
        "usage": result.usage.as_dict(),
        "draft": draft,
    })
    return payload


def list_models(conn: sqlite3.Connection, params: dict[str, Any]) -> list[dict[str, Any]]:
    """列出服务端的可用模型（Ollama 走 /api/tags，OpenAI 兼容走 /models）。"""
    config, _ = build_config(conn, params)
    models = AIClient(config).list_models()
    return [model.as_dict() for model in models]
