"""AI 外发脱敏。

云端模型的输入会离开本机，系统提示词、用户输入、知识检索结果都要经过这一层。
只有「档案标记本地且地址是回环」的模型才不出本机、不做脱敏；远程/局域网地址按云端处理；是否对云端模型脱敏由 sys_config 的
``ai.mask.enabled`` 控制，默认开启；规则集由 ``ai.mask.rules`` 定制，未配置时用内置默认。
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass, field
from typing import Any

from ..common import pii
from ..common.net import is_loopback_url
from ..common.pii import TYPE_LABELS, scan_sensitive
from .types import Message

MASK_CONFIG_KEY = "ai.mask.enabled"
#: 定制规则（JSON 数组）；缺省或清空即回到 pii.DEFAULT_RULES
MASK_RULES_CONFIG_KEY = "ai.mask.rules"

#: 类型码 → 中文名；前端展示与 AI 记录共用后端这一份
MASK_TYPE_LABELS = TYPE_LABELS

_DISABLED_VALUES = frozenset({"false", "0", "no", "off"})

#: 进程内策略副本：脱敏发生在 AI 层，那里不一定拿得到连接
_policy_enabled = True
_rules_raw = ""


@dataclass(slots=True)
class MaskInfo:
    """一次调用的脱敏结果。只带类型与数量，不保留原文。"""

    enabled: bool = True
    applied: bool = False
    types: list[dict[str, Any]] = field(default_factory=list)
    count: int = 0

    def as_dict(self) -> dict[str, Any]:
        return {
            "enabled": self.enabled,
            "applied": self.applied,
            "types": self.types,
            "count": self.count,
        }


def default_rule_specs() -> list[dict[str, Any]]:
    return [rule.as_dict() for rule in pii.DEFAULT_RULES]


def rule_specs() -> list[dict[str, Any]]:
    """当前生效规则，附带「是否已定制」标记供设置页展示。"""
    specs: list[dict[str, Any]] = []
    for rule in pii.active_rules():
        default = pii.DEFAULT_BY_CODE.get(rule.code)
        specs.append({
            **rule.as_dict(),
            "customized": default is not None and (
                default.pattern != rule.pattern
                or default.replacement != rule.replacement
                or default.enabled != rule.enabled
            ),
        })
    return specs


def sync_rules(conn: sqlite3.Connection | None) -> tuple[pii.MaskRule, ...]:
    """把 ``ai.mask.rules`` 同步进进程内规则表。

    只在配置文本变化时重新装载；库里是坏 JSON 或非法正则时回落到内置默认，
    宁可不定制也不能让调用链报错。
    """
    global _rules_raw
    if conn is None:
        return pii.active_rules()
    from ..repositories.sys_config_repo import SysConfigRepository

    raw = str(SysConfigRepository(conn).get_value(MASK_RULES_CONFIG_KEY, "") or "")
    if raw == _rules_raw:
        return pii.active_rules()
    _rules_raw = raw
    try:
        specs = json.loads(raw) if raw.strip() else []
        if not isinstance(specs, list):
            specs = []
    except (TypeError, ValueError):
        specs = []
    try:
        return pii.set_rules(specs)
    except pii.RuleError:
        return pii.reset_rules()


def apply_rules(conn: sqlite3.Connection, specs: list[Any] | None) -> None:
    """保存设置后立即生效（同一进程内），不等重启。"""
    global _rules_raw
    from ..repositories.sys_config_repo import SysConfigRepository

    SysConfigRepository(conn).set_value(
        MASK_RULES_CONFIG_KEY, json.dumps(specs or [], ensure_ascii=False), "json",
        "外发脱敏规则定制（空 = 内置默认）",
    )
    _rules_raw = ""
    sync_rules(conn)


def cloud_mask_enabled(conn: sqlite3.Connection | None = None) -> bool:
    """云端模型是否脱敏：未配置或配置不是明确关闭时都按开启处理。

    顺带同步规则集，调用方不必单独加载定制。
    """
    global _policy_enabled
    if conn is None:
        return _policy_enabled
    from ..repositories.sys_config_repo import SysConfigRepository

    raw = SysConfigRepository(conn).get_value(MASK_CONFIG_KEY, "true")
    _policy_enabled = str(raw).strip().lower() not in _DISABLED_VALUES
    sync_rules(conn)
    return _policy_enabled


def info_from_counts(
    counts: dict[str, int], *, enabled: bool = True, applied: bool = True
) -> MaskInfo:
    types: list[dict[str, Any]] = [
        {"code": code, "label": pii.label_of(code), "count": count}
        for code, count in counts.items()
        if count > 0
    ]
    count = sum(int(item["count"]) for item in types)
    return MaskInfo(
        enabled=enabled,
        applied=applied and count > 0,
        types=types,
        count=count,
    )


def mask_messages(messages: list[Message]) -> tuple[list[Message], MaskInfo]:
    """对消息正文脱敏，返回新消息列表；入参不会被修改。"""
    masked_messages: list[Message] = []
    totals: dict[str, int] = {}
    for message in messages:
        masked_text, counts = scan_sensitive(message.content)
        for code, count in counts.items():
            totals[code] = totals.get(code, 0) + count
        masked_messages.append(
            Message(
                role=message.role,
                content=masked_text,
                reasoning=message.reasoning,
                images=list(message.images),
            )
        )
    return masked_messages, info_from_counts(totals)


def prepare_messages(
    config: Any, messages: list[Message], *, mask_enabled: bool | None = None
) -> tuple[list[Message], MaskInfo]:
    """外发前的唯一收口：回环地址的本机模型原样发送，其余一律脱敏。

    「本地」不能只信档案标记：远程/局域网地址即使标了本地，数据仍会离开本机，
    必须按云端处理。``mask_enabled`` 为 None 时跟随设置页开关；显式 False 才允许跳过。
    """
    enabled = _policy_enabled if mask_enabled is None else bool(mask_enabled)
    local_safe = bool(getattr(config, "is_local", False)) and is_loopback_url(
        str(getattr(config, "base_url", "") or "")
    )
    if local_safe:
        return messages, MaskInfo(enabled=enabled, applied=False)
    if not enabled:
        return messages, MaskInfo(enabled=False, applied=False)
    masked, info = mask_messages(messages)
    info.enabled = True
    return masked, info


def preview_mask(text: str, *, enabled: bool = True) -> tuple[str, MaskInfo]:
    """站内试跑：返回脱敏后文本与命中类型/数量，供设置页直观展示效果。

    只在本进程内计算，不落库、不外发；命中的原文片段不会出现在返回值里。
    """
    masked, counts = scan_sensitive(text)
    return masked, info_from_counts(counts, enabled=enabled, applied=False)
