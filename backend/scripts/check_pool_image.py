"""本地知识池图片索引门禁（方案 §16 阶段 5）。

覆盖：OCR 可探测与可抽取、无本地视觉模型时不发任何图片（描述为空）、
图片按 ``origin=image`` 入池并在检索里按「图片」开关分别放行/拦截、
重复图片去重、超大图片跳过、原图不被修改、脱敏档过滤图片块。

    python backend/scripts/check_pool_image.py

纯离线：临时库 + 临时资料目录 + 临时索引目录 + 临时密钥库；不打桩 OCR，
用 Pillow 现画一张英文大字的图走真识别（本机已装 rapidocr_onnxruntime）。
"""

from __future__ import annotations

import logging
import pathlib
import sys
import tempfile
from typing import Any, cast

cast(Any, sys.stdout).reconfigure(encoding="utf-8", errors="replace")

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from aitp.common.secret_store import SecretStore, set_store  # noqa: E402
from aitp.db.connection import get_standalone_conn  # noqa: E402
from aitp.db.migrator import init_db  # noqa: E402
from aitp.repositories.pool_repo import PoolRepository  # noqa: E402
from aitp.services import local_pool_index, pool_crypto, pool_image, pool_search  # noqa: E402

QUESTION = "PAYMENT idempotency 怎么处理"
_passed = 0
_failed = 0


def check(name: str, condition: bool, detail: str = "") -> None:
    global _passed, _failed
    if condition:
        _passed += 1
        print(f"[PASS] {name}")
    else:
        _failed += 1
        print(f"[FAIL] {name}  {detail}")


def make_image(path: pathlib.Path, text: str) -> None:
    """画一张白底黑字大图：字号够大，OCR 才稳定识别。"""
    from PIL import Image, ImageDraw

    image = Image.new("RGB", (900, 220), "white")
    draw = ImageDraw.Draw(image)
    draw.text((30, 80), text, fill="black")
    image.save(path)


def test_text_pipeline(tmp: pathlib.Path) -> None:
    pic = tmp / "docs" / "回调流程.png"
    make_image(pic, "PAYMENT IDEMPOTENCY RETRY ONCE")
    check("OCR 引擎可探测", pool_image.ocr_available())
    text = pool_image.image_text(pic)
    check("图片文本带文件名", "回调流程.png" in text, text[:60])
    check("OCR 抽到了图中文字", "PAYMENT" in text.upper(), text[:120])
    check("隔离环境没有本地视觉模型", pool_image.local_vision_available() is False)
    check("没有视觉模型时不产生描述", pool_image.caption(pic) == "")
    check("没有视觉模型时不写「图片内容」段", "【图片内容】" not in text, text[:120])


def test_index(tmp: pathlib.Path, docs: pathlib.Path) -> None:
    db_path = tmp / "image.db"
    init_db(db_path)
    conn = get_standalone_conn(db_path)
    repo = PoolRepository(conn)
    pool_id = repo.create(name="图文池", root_path=str(docs), modalities="doc,image")
    before = {item.name: (item.stat().st_size, item.stat().st_mtime_ns)
              for item in docs.iterdir()}
    stats = local_pool_index.index_pool(conn, repo.get(pool_id) or {})
    conn.commit()
    check("图片计入 imageCount", int(stats.get("imageCount") or 0) == 1, str(stats))
    check("docCount 含 1 篇文档 + 1 张图", int(stats["docCount"]) == 2, str(stats))
    check("重复图片被去重（跳过数 >=1）", int(stats["skipped"]) >= 1, str(stats["skipped"]))
    after = {item.name: (item.stat().st_size, item.stat().st_mtime_ns)
             for item in docs.iterdir()}
    check("原图与文档都未被修改", before == after, str(after))

    repo.set_enabled(pool_id, True)
    pool_search.save_settings(conn, {"enabled": True, "docs": True, "images": False})
    conn.commit()
    _, refs, _, _ = __import__("aitp.services.lab_service", fromlist=["x"]).retrieve_knowledge_context(
        conn, QUESTION)
    check("图片开关关时不召回图片块", all(ref.get("source") != "pool" for ref in refs), str(refs))

    pool_search.save_settings(conn, {"images": True})
    conn.commit()
    result = pool_search.search(conn, QUESTION)
    origins = {str(row.get("origin")) for row in result["rows"]}
    check("图片开关开时可召回图片块", local_pool_index.ORIGIN_IMAGE in origins, str(origins))
    check("图片块带相对路径", all(row.get("relPath") for row in result["rows"]), str(result["rows"])[:120])

    masked, _ = pool_search.mask_rows(result["rows"])
    check("脱敏档过滤图片块（不外发图片描述）",
          all(row.get("origin") != local_pool_index.ORIGIN_IMAGE for row in masked), str(masked))

    conn.close()


def test_limits(tmp: pathlib.Path) -> None:
    big = tmp / "docs" / "超大图.png"
    big.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\0" * (pool_image.MAX_IMAGE_BYTES + 1024))
    other = tmp / "limits"
    other.mkdir()
    huge = other / "超大图.png"
    huge.write_bytes(big.read_bytes())
    big.unlink()
    db_path = tmp / "limits.db"
    init_db(db_path)
    conn = get_standalone_conn(db_path)
    repo = PoolRepository(conn)
    pool_id = repo.create(name="超限池", root_path=str(other), modalities="doc,image")
    stats = local_pool_index.build_pool_database(
        other, ["doc", "image"], tmp / "limits.db.tmp")
    check("超过 10 MB 的图片被跳过", int(stats["imageCount"]) == 0 and int(stats["skipped"]) >= 1,
          str(stats))
    check("超限池不产生块", int(stats["chunkCount"]) == 0, str(stats))
    repo.delete(pool_id)
    conn.commit()
    conn.close()
    pool_crypto.supports_memory_db()


def main() -> int:
    logging.getLogger("pypdf").setLevel(logging.CRITICAL)
    tmp = pathlib.Path(tempfile.mkdtemp())
    docs = tmp / "docs"
    docs.mkdir()
    (docs / "说明.md").write_text("# 支付回调\n\n幂等要求：重复通知只处理一次。", encoding="utf-8")
    (docs / "副本.md").write_text("# 支付回调\n\n幂等要求：重复通知只处理一次。", encoding="utf-8")
    pic = docs / "回调流程.png"
    make_image(pic, "PAYMENT IDEMPOTENCY RETRY ONCE")
    # 同内容不同文件名：内容哈希相同，应去重
    (docs / "回调流程副本.png").write_bytes(pic.read_bytes())
    local_pool_index.INDEX_DIR = tmp / "idx"
    local_pool_index.TMP_DIR = tmp / "idx" / "tmp"
    set_store(SecretStore(tmp / "secrets"))

    test_text_pipeline(tmp)
    try:
        test_index(tmp, docs)
        test_limits(tmp)
    finally:
        pool_search.release_all()

    print(f"\n通过 {_passed} 项，失败 {_failed} 项")
    return 0 if _failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
