"""AI 层的数据类型。"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterator


@dataclass(slots=True)
class ResolvedAIConfig:
    """一次 AI 调用的最终生效配置。sources 记录每项来自哪一层。"""

    provider: str
    protocol: str
    base_url: str
    model: str
    api_key: str = ""
    temperature: float = 0.7
    max_tokens: int = 4096
    timeout: float = 120.0
    profile_id: int | None = None
    profile_name: str | None = None
    sources: dict[str, str] = field(default_factory=dict)
    priority: int = 0
    is_local: bool = False
    locality: str = "custom"
    #: 凭证缺失时的可操作提示（本地 Key 模式会写明变量名与作用域）
    credential_hint: str = ""
    #: GAP-30 档案级 token 单价（微元 / 1000 token）；两项都为 0 = 未配价，只报 token 不报钱
    price_input_micros: int = 0
    price_output_micros: int = 0
    price_currency: str = "CNY"
    #: Token Plan：'api' = 按量计费；'token_plan' = 套餐/订阅额度，按额度扣减、不按量计金额
    billing_mode: str = "api"
    token_quota: int = 0
    token_used: int = 0
    #: 档案勾选「关闭思考模式」：推理模型（qwen3 / deepseek-r1 等）跳过思考直出答案
    disable_thinking: bool = False
    #: 档案是否支持图片输入；为 False 时带图请求会跳过图片并提示，文本链路不受影响
    supports_vision: bool = True

    @property
    def has_api_key(self) -> bool:
        return bool(self.api_key)

    @property
    def is_token_plan(self) -> bool:
        return self.billing_mode == "token_plan"

    @property
    def token_remaining(self) -> int:
        """套餐剩余 token；未设额度（0）时返回 0 表示「不限量/未设」，由界面区分。"""
        if self.token_quota <= 0:
            return 0
        return max(0, self.token_quota - self.token_used)

    @property
    def egress(self) -> str:
        """输入是否会离开本机：档案标本地还不够，地址必须是回环。"""
        from ..common.constants import EGRESS_NONE, EGRESS_THIRD_PARTY
        from ..common.net import is_loopback_url

        local_safe = self.is_local and is_loopback_url(self.base_url)
        return EGRESS_NONE if local_safe else EGRESS_THIRD_PARTY

    def as_dict(self) -> dict[str, Any]:
        return {
            "provider": self.provider,
            "protocol": self.protocol,
            "baseUrl": self.base_url,
            "model": self.model,
            "profileId": self.profile_id,
            "profileName": self.profile_name,
            "sources": self.sources,
            "priority": self.priority,
            "isLocal": self.is_local,
            "locality": self.locality,
            "egress": self.egress,
            "billingMode": self.billing_mode,
            "tokenQuota": self.token_quota,
            "tokenUsed": self.token_used,
            "tokenRemaining": self.token_remaining,
            "supportsVision": self.supports_vision,
        }


@dataclass(slots=True)
class Usage:
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    estimated: bool = False
    #: 推理（思考）tokens：外部推理模型单独计费口径，展示/缓存与否都不影响计费
    reasoning_tokens: int = 0

    def as_dict(self) -> dict[str, Any]:
        return {
            "promptTokens": self.prompt_tokens,
            "completionTokens": self.completion_tokens,
            "totalTokens": self.total_tokens,
            "estimated": self.estimated,
            "reasoningTokens": self.reasoning_tokens,
        }


@dataclass(slots=True)
class ChatResult:
    content: str = ""
    reasoning: str = ""
    finish_reason: str = "stop"
    usage: Usage = field(default_factory=Usage)
    model: str = ""
    latency_ms: int = 0


@dataclass(slots=True)
class StreamEvent:
    """归一化后的流式事件。"""

    type: str  # delta / reasoning / usage / done / error
    content: str = ""
    usage: Usage | None = None
    finish_reason: str | None = None
    error_code: int | None = None
    error_message: str | None = None
    model: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class ModelInfo:
    id: str
    label: str = ""
    size_bytes: int = 0
    family: str = ""
    parameter_size: str = ""
    quantization: str = ""
    source: str = "remote"

    def as_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "label": self.label or self.id,
            "size": self.size_bytes,
            "family": self.family,
            "parameterSize": self.parameter_size,
            "quantization": self.quantization,
            "source": self.source,
        }


@dataclass(slots=True)
class Message:
    role: str
    content: str
    reasoning: str = ""
    #: 多模态图片（data URL 或 http URL），为空时按纯文本发送
    images: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        """OpenAI 兼容格式：带图时 content 变成多段数组。"""
        if not self.images:
            return {"role": self.role, "content": self.content}
        parts: list[dict[str, Any]] = [{"type": "text", "text": self.content}]
        for url in self.images:
            parts.append({"type": "image_url", "image_url": {"url": url}})
        return {"role": self.role, "content": parts}

    def as_ollama_dict(self) -> dict[str, Any]:
        """Ollama 原生格式：图片要单独放 images 数组，且只给纯 base64。"""
        payload: dict[str, Any] = {"role": self.role, "content": self.content}
        images: list[str] = []
        for url in self.images:
            images.append(_data_url_payload(url))
        if images:
            payload["images"] = images
        return payload


def _data_url_payload(url: str) -> str:
    """把 data URL 拆成纯 base64；非 data URL 原样返回。"""
    if not url.startswith("data:"):
        return url
    _, _, payload = url.partition(",")
    return payload



StreamIterator = Iterator[StreamEvent]
