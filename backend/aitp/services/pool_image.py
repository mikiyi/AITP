"""本地图片索引文本（方案 §16 阶段 5）：OCR 必选、VLM 可选，全程不出本机。

两段式设计的原因：文字截图/表格靠 OCR 最准也最快（毫秒级），纯图（架构图、流程图、
界面截图）才需要视觉模型补一句描述。两条通道各自可缺——没装视觉模型时 OCR 照跑，
装了才自动叠加描述，不会因为缺模型整池建不起来。

红线：只认**本机**视觉模型（``egress=none``），没有任何本地视觉模型时直接跳过描述，
绝不把图片发给云端；图片本身不进索引，只进 OCR/描述生成的文本。
"""

from __future__ import annotations

import importlib.util
import io
import logging
import threading
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

#: 单张图片上限（超过直接跳过，避免一张大图把建索引拖死）
MAX_IMAGE_BYTES = 10 * 1024 * 1024
#: 送给视觉模型前把长边压到 1024：CPU 推理耗时约与像素数成正比
MAX_EDGE = 1024
#: OCR 文本截断：单张图最多贡献这么多字，防止整屏截图把块撑爆
MAX_OCR_CHARS = 1200
#: 视觉描述只取一句：不要长篇转写（转写交给 OCR，模型容易编造）
MAX_CAPTION_CHARS = 120
#: 视觉描述提示词：明确「看不清就说看不清」，减少编造
VLM_PROMPT = ("用一句中文说明这张图的内容与关键信息；看不清的文字不要猜测，直接说明看不清。")
#: 支持的图片扩展名
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}

_ENGINE: Any = None
_ENGINE_LOCK = threading.Lock()


def is_image(path: Path) -> bool:
    return path.suffix.lower() in IMAGE_EXTENSIONS


def ocr_available() -> bool:
    """本机是否有可用的 OCR 引擎（rapidocr_onnxruntime，纯 CPU、onnx 推理）。"""
    return importlib.util.find_spec("rapidocr_onnxruntime") is not None


def _engine() -> Any:
    global _ENGINE
    with _ENGINE_LOCK:
        if _ENGINE is None:
            # 第三方 OCR 包没有类型标注：这里只取它返回的 (结果, 耗时) 二元组
            from rapidocr_onnxruntime import RapidOCR  # type: ignore[import-untyped]

            _ENGINE = RapidOCR()
        return _ENGINE


def ocr_text(path: Path) -> str:
    """本地 OCR 抽文字；缺引擎或识别失败返回空串（不阻断整池建索引）。"""
    if not ocr_available():
        return ""
    try:
        result, _ = _engine()(str(path))
    except Exception as exc:  # noqa: BLE001 - 单图识别失败只影响这张图
        logger.warning("图片 OCR 失败 %s: %s", path.name, exc)
        return ""
    lines = [str(item[1]).strip() for item in (result or []) if len(item) >= 2]
    return " ".join(line for line in lines if line)[:MAX_OCR_CHARS]


def _resized_data_url(path: Path) -> str:
    """压到长边 1024 的 JPEG data URL，控制视觉模型的输入体积与耗时。"""
    from PIL import Image

    from .attachment_service import to_data_url

    with Image.open(path) as image:
        frame = image.convert("RGB")
        frame.thumbnail((MAX_EDGE, MAX_EDGE))
        buffer = io.BytesIO()
        frame.save(buffer, format="JPEG", quality=85)
    return to_data_url("image/jpeg", buffer.getvalue())


def local_vision_available(key_path: Path | None = None) -> bool:
    """本机是否配置了可用的视觉模型（必须是 egress=none 的本地档案）。

    直接走 ``resolve_candidates`` 而不是 ``lab_service.available_candidates``：
    建索引在后台线程里跑，没有 Flask 应用上下文。
    """
    try:
        from ..ai.resolver import resolve_candidates
        from ..common.constants import EGRESS_NONE

        return any(bool(getattr(item, "supports_vision", False)) and item.egress == EGRESS_NONE
                   for item in resolve_candidates(key_path=key_path, require_key=False))
    except Exception:  # noqa: BLE001 - 读不到档案按「不可用」处理，别把图发出去
        return False


def _local_vision_candidates(key_path: Path | None) -> list[Any]:
    from ..ai.resolver import resolve_candidates
    from ..common.constants import EGRESS_NONE

    return [item for item in resolve_candidates(key_path=key_path, require_key=False)
            if bool(getattr(item, "supports_vision", False)) and item.egress == EGRESS_NONE]


def caption(path: Path, key_path: Path | None = None) -> str:
    """用本机视觉模型给一句描述；没有本地视觉模型时直接返回空串。"""
    try:
        candidates = _local_vision_candidates(key_path)
        if not candidates:
            return ""
        url = _resized_data_url(path)
    except Exception as exc:  # noqa: BLE001 - 预处理失败不影响 OCR 结果
        logger.warning("图片预处理失败 %s: %s", path.name, exc)
        return ""
    try:
        from ..ai.client import chat_with_fallback

        from . import lab_service

        outcome = chat_with_fallback(
            candidates,
            lab_service.build_messages(VLM_PROMPT, images=[url]),
            mask_enabled=False,
        )
    except Exception as exc:  # noqa: BLE001 - 视觉调用失败只丢描述
        logger.warning("图片描述失败 %s: %s", path.name, exc)
        return ""
    text = (outcome.result.content or "").strip()
    return text[:MAX_CAPTION_CHARS]


def image_text(path: Path, key_path: Path | None = None, *, use_vlm: bool = True) -> str:
    """把一张图变成可检索文本：文件名 + OCR 文字 +（可选）视觉描述。"""
    parts = [f"【图片】{path.name}"]
    text = ocr_text(path)
    if text:
        parts.append(f"【图片文字】{text}")
    if use_vlm:
        described = caption(path, key_path)
        if described:
            parts.append(f"【图片内容】{described}")
    return "\n".join(part for part in parts if part)
