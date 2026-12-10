"""图片选路：决定带图请求交给哪条档案。

设计要点：

- 「档案优先级」只服务文本对话；图片是否限定本机是另一个问题，不能用排序表达
  （置顶视觉档案会把文本对话一并切到小模型）。
- 选路收口在本模块，知识问答、实验室调用与能力矩阵共用，避免多处各判一次。
- ``local_only`` 严格失败：没有可用的本机视觉档案时丢弃图片并给出说明，
  绝不静默改发第三方（脱敏不覆盖图片，只能靠选路兜住）。
"""

from __future__ import annotations

import sqlite3

from ..common.constants import EGRESS_NONE
from ..repositories.sys_config_repo import SysConfigRepository
from .types import ResolvedAIConfig

#: 配置键；删键即回退 auto
MODE_KEY = "ai.vision.mode"
MODE_AUTO = "auto"
MODE_LOCAL_ONLY = "local_only"

NO_LOCAL_VISION_NOTE = (
    "已选择「图片仅本机」，但当前没有可用的本机视觉档案，本次已跳过图片，"
    "仅使用文本与文档内容（图片未发送给任何第三方）。"
)
NO_VISION_NOTE = "当前模型未标记支持图片输入，本次已跳过图片，仅使用文本与文档内容。"


def read_mode(conn: sqlite3.Connection | None) -> str:
    """读取图片选路模式；未配置或非法值一律回落 ``auto``（不阻断请求）。"""
    if conn is None:
        return MODE_AUTO
    try:
        raw = SysConfigRepository(conn).get_value(MODE_KEY, MODE_AUTO)
    except Exception:  # noqa: BLE001 - 配置读失败不应影响问答
        return MODE_AUTO
    return MODE_LOCAL_ONLY if str(raw or "").strip() == MODE_LOCAL_ONLY else MODE_AUTO


def is_vision(item: ResolvedAIConfig) -> bool:
    """档案是否勾选「支持图片输入」。"""
    return bool(getattr(item, "supports_vision", True))


def is_local_vision(item: ResolvedAIConfig) -> bool:
    """既支持图片、又不出本机。"""
    return is_vision(item) and item.egress == EGRESS_NONE


def order_for_images(
    candidates: list[ResolvedAIConfig],
    images: list[str],
    mode: str = MODE_AUTO,
) -> tuple[list[ResolvedAIConfig], list[str], str]:
    """按图片选路模式调整候选顺序与图片。

    返回 ``(候选, 保留的图片, 说明)``，与 ``adapt_candidates`` 的契约一致。
    """
    if not images:
        return candidates, images, ""
    if mode == MODE_LOCAL_ONLY:
        local = [item for item in candidates if is_local_vision(item)]
        if local:
            # 严格模式：候选链一并收窄到本机视觉档案，降级也不出本机
            return local, images, ""
        return candidates, [], NO_LOCAL_VISION_NOTE
    vision = [item for item in candidates if is_vision(item)]
    if vision:
        rest = [item for item in candidates if item not in vision]
        return vision + rest, images, ""
    return candidates, [], NO_VISION_NOTE
