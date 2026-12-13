"""本地知识池索引任务：扫描 → 解析 → 切块 → 建明文库 → 加密落盘。

分工（对应方案 §5 / §16 阶段 2）：

* 本模块只认「一个池目录 + 一个临时明文库」，不碰 HTTP、不碰正式库；
* 切块复用正式库同一套 ``chunk_article``，保证池与正式库的块结构一致；
* 明文只存在于 ``data/local_pool/tmp/``，加密完成后立即删除，磁盘最终只剩 ``.enc``；
* 单个文件解析失败只记一条 failed，不中断整池索引。

P0 只处理文档（md/txt/pdf/docx）；图片留给 P1，命中时按不支持跳过。
"""

from __future__ import annotations

import hashlib
import logging
import os
import sqlite3
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from ..config import PROJECT_ROOT
from ..repositories.pool_repo import (
    STATE_EMPTY,
    STATE_READY,
    PoolRepository,
)
from .knowledge_embedding_service import chunk_article
from .pool_crypto import encrypt_file, resolve_passphrase
from .pool_image import IMAGE_EXTENSIONS, MAX_IMAGE_BYTES, image_text, is_image

logger = logging.getLogger(__name__)

#: 池索引与临时文件的根目录（与 aitp.db 同盘，不对外暴露）
#: 索引目录：默认 data/local_pool；E2E 等隔离工装用 AITP_POOL_INDEX_DIR 指到临时目录，
#: 避免把测试索引写进正式数据目录
INDEX_DIR = Path(os.environ.get("AITP_POOL_INDEX_DIR") or (PROJECT_ROOT / "data" / "local_pool"))
TMP_DIR = INDEX_DIR / "tmp"

#: 单文件大小上限：超过直接跳过，避免个别巨型文件拖垮整池
MAX_DOC_BYTES = 20 * 1024 * 1024

TEXT_EXTENSIONS = {".md", ".markdown", ".txt"}
PDF_EXTENSIONS = {".pdf"}
DOCX_EXTENSIONS = {".docx"}
SUPPORTED_DOC_EXTENSIONS = TEXT_EXTENSIONS | PDF_EXTENSIONS | DOCX_EXTENSIONS

ORIGIN_DOC = "doc"
ORIGIN_IMAGE = "image"
#: 单池最多索引多少张图片：OCR/视觉都是逐张跑，防止有人把几万张截图丢进来
MAX_IMAGES_PER_POOL = 2000
#: 支持的图片扩展名（与 pool_image 共用一份，避免两处不一致）
SUPPORTED_IMAGE_EXTENSIONS = IMAGE_EXTENSIONS


class PoolPathError(ValueError):
    """池目录不合法（空、相对路径、含 ..、不存在、不可读）。"""


class UnsupportedDocument(Exception):
    """当前阶段不支持的文档类型。"""


def normalize_root(raw: str) -> Path:
    """校验并规范化池根目录。

    拒绝一切可能导致越权的写法：相对路径、``..`` 段、非目录、不可读。
    符号链接不在这里拦，逐个文件遍历时再跳过。
    """
    text = str(raw or "").strip()
    if not text:
        raise PoolPathError("目录不能为空")
    candidate = Path(text)
    if ".." in candidate.parts:
        raise PoolPathError("目录中不允许出现 ..")
    if not candidate.is_absolute():
        raise PoolPathError("请填写绝对路径")
    resolved = candidate.resolve()
    if not resolved.is_dir():
        raise PoolPathError("目录不存在或不是文件夹")
    return resolved


def index_paths() -> tuple[Path, Path]:
    """返回 (索引目录, 临时目录)，并确保两者存在。"""
    INDEX_DIR.mkdir(parents=True, exist_ok=True)
    TMP_DIR.mkdir(parents=True, exist_ok=True)
    return INDEX_DIR, TMP_DIR


def iter_documents(root: Path, modalities: list[str]) -> Iterator[tuple[Path, str]]:
    """稳定顺序遍历池内文件，返回 ``(路径, origin)``。

    文档始终参与；图片仅在 ``modalities`` 含 ``image`` 时才遍历（阶段 5）。
    跳过隐藏文件、符号链接——一个软链就能把池指到目录外面去。
    """
    with_images = "image" in modalities
    for path in sorted(root.rglob("*")):
        if not path.is_file() or path.is_symlink():
            continue
        if path.name.startswith("."):
            continue
        suffix = path.suffix.lower()
        if suffix in SUPPORTED_DOC_EXTENSIONS:
            yield path, ORIGIN_DOC
        elif with_images and is_image(path):
            yield path, ORIGIN_IMAGE


def read_document(path: Path) -> str:
    """按扩展名抽取正文；不支持的类型抛 ``UnsupportedDocument``。"""
    suffix = path.suffix.lower()
    if suffix in TEXT_EXTENSIONS:
        return path.read_text(encoding="utf-8", errors="replace")
    if suffix in PDF_EXTENSIONS:
        from pypdf import PdfReader

        reader = PdfReader(str(path))
        return "\n\n".join((page.extract_text() or "") for page in reader.pages)
    if suffix in DOCX_EXTENSIONS:
        import docx

        document = docx.Document(str(path))
        return "\n".join(paragraph.text for paragraph in document.paragraphs)
    raise UnsupportedDocument(f"不支持的文档类型：{suffix}")


def content_digest(text: str) -> str:
    """正文哈希：同内容不同文件名（复制件）只索引一次。"""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _create_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE pool_doc (
            id           INTEGER PRIMARY KEY AUTOINCREMENT,
            rel_path     TEXT NOT NULL,
            content_hash TEXT NOT NULL,
            size_bytes   INTEGER NOT NULL,
            mtime_ms     INTEGER NOT NULL,
            origin       TEXT NOT NULL,
            state        TEXT NOT NULL
        );
        CREATE UNIQUE INDEX idx_pool_doc_hash ON pool_doc(content_hash);
        CREATE TABLE pool_chunk (
            id           INTEGER PRIMARY KEY AUTOINCREMENT,
            doc_id       INTEGER NOT NULL,
            seq          INTEGER NOT NULL,
            heading_path TEXT NOT NULL,
            text         TEXT NOT NULL,
            origin       TEXT NOT NULL,
            start_ms     INTEGER
        );
        CREATE VIRTUAL TABLE pool_chunk_fts USING fts5(
            text, heading_path, content='pool_chunk', content_rowid='id'
        );
        """
    )


def build_pool_database(
    root: Path, modalities: list[str], db_path: Path,
) -> dict[str, Any]:
    """把池目录灌进一个明文 SQLite，返回统计与失败清单。

    单文件失败只记录，不抛出——一个坏 PDF 不该让整池建不起来。
    图片走「OCR + 可选本地视觉描述」生成文本，不产生任何外发。
    """
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    try:
        _create_schema(conn)
        seen: set[str] = set()
        doc_count = 0
        image_count = 0
        chunk_count = 0
        text_bytes = 0
        skipped = 0
        failures: list[dict[str, str]] = []

        for path, origin in iter_documents(root, modalities):
            rel = path.relative_to(root).as_posix()
            is_pic = origin == ORIGIN_IMAGE
            if is_pic and image_count >= MAX_IMAGES_PER_POOL:
                skipped += 1
                continue
            try:
                stat = path.stat()
                limit = MAX_IMAGE_BYTES if is_pic else MAX_DOC_BYTES
                if stat.st_size > limit:
                    skipped += 1
                    continue
                text = image_text(path) if is_pic else read_document(path)
            except Exception as exc:  # noqa: BLE001 - 单文件失败不能中断整池
                failures.append({"path": rel, "error": type(exc).__name__})
                continue
            if not text.strip():
                skipped += 1
                continue
            # 图片按**原图字节**去重：同一张图换个文件名也还是同一张，
            # 文本哈希会因为文件名不同而失效，去不掉
            digest = hashlib.sha256(path.read_bytes()).hexdigest() if is_pic else content_digest(text)
            if digest in seen:
                skipped += 1
                continue
            seen.add(digest)
            cursor = conn.execute(
                "INSERT INTO pool_doc (rel_path, content_hash, size_bytes, mtime_ms, origin, state)"
                " VALUES (?, ?, ?, ?, ?, 'ok')",
                (rel, digest, int(stat.st_size), int(stat.st_mtime * 1000), origin),
            )
            doc_id = int(cursor.lastrowid or 0)
            doc_count += 1
            if is_pic:
                image_count += 1
            title = f"{path.name}" if is_pic else path.stem
            for seq, chunk in enumerate(chunk_article(title, text)):
                chunk_cursor = conn.execute(
                    "INSERT INTO pool_chunk (doc_id, seq, heading_path, text, origin, start_ms)"
                    " VALUES (?, ?, ?, ?, ?, NULL)",
                    (doc_id, seq, chunk["headingPath"], chunk["text"], origin),
                )
                conn.execute(
                    "INSERT INTO pool_chunk_fts (rowid, text, heading_path) VALUES (?, ?, ?)",
                    (int(chunk_cursor.lastrowid or 0), chunk["text"], chunk["headingPath"]),
                )
                chunk_count += 1
            text_bytes += len(text.encode("utf-8"))

        conn.commit()
        return {
            "docCount": doc_count,
            "imageCount": image_count,
            "chunkCount": chunk_count,
            "textBytes": text_bytes,
            "skipped": skipped,
            "failures": failures,
        }
    finally:
        conn.close()


def index_pool(
    conn: sqlite3.Connection,
    pool: dict[str, Any],
    *,
    passphrase: str | None = None,
) -> dict[str, Any]:
    """建索引主流程：扫描 → 建库 → 加密 → 写回元数据 → 清理临时文件。

    失败时把池状态置为 failed 并清理临时产物，然后把异常抛给调用方决定提示。
    """
    repo = PoolRepository(conn)
    pool_id = int(pool["id"])
    index_dir, tmp_dir = index_paths()
    tmp_db = tmp_dir / f"pool-{pool_id}.db"
    target = index_dir / f"pool-{pool_id}.enc"

    try:
        root = normalize_root(str(pool.get("root_path") or ""))
        modalities = [part for part in str(pool.get("modalities") or "doc").split(",") if part]
        stats = build_pool_database(root, modalities, tmp_db)
        size = encrypt_file(tmp_db, target, passphrase or resolve_passphrase())
        repo.mark_indexed(
            pool_id,
            enc_file=target.name,
            doc_count=int(stats["docCount"]),
            chunk_count=int(stats["chunkCount"]),
            text_bytes=int(stats["textBytes"]),
            index_bytes=int(size),
        )
        return {**stats, "indexBytes": size, "state": STATE_READY}
    except Exception:
        repo.mark_failed(pool_id)
        raise
    finally:
        tmp_db.unlink(missing_ok=True)


def reset_pool_metadata(conn: sqlite3.Connection, pool_id: int) -> str:
    """只把池的状态与容量统计清回 empty，返回原密文文件名，**不删文件**。

    调用方应在事务提交成功后再调 :func:`remove_index_file`：先改元数据再删文件，
    即使删文件失败也只会多留一个孤儿密文，不会出现「元数据说有索引、磁盘上没有」。
    """
    repo = PoolRepository(conn)
    pool = repo.get(pool_id)
    if pool is None:
        return ""
    enc_name = str(pool.get("enc_file") or "")
    repo.update(
        pool_id,
        {
            "state": STATE_EMPTY,
            "enc_file": "",
            "doc_count": 0,
            "chunk_count": 0,
            "text_bytes": 0,
            "index_bytes": 0,
            "last_indexed_at": None,
        },
    )
    return enc_name


def remove_index_file(enc_name: str) -> bool:
    """尽力删除密文索引；文件名称为空或删除失败只记日志，不打断主流程。"""
    name = str(enc_name or "").strip()
    if not name:
        return False
    try:
        (INDEX_DIR / name).unlink(missing_ok=True)
        return True
    except OSError:
        logger.warning("知识池密文索引删除失败 %s", name, exc_info=True)
        return False


def clear_pool_index(conn: sqlite3.Connection, pool_id: int) -> bool:
    """清空池索引并立即删除密文；不删除原目录中的任何文件。

    保留「立即删除」语义供离线脚本与直接调用方使用；接口层需要
    「先提交元数据再删文件」时，改用 :func:`reset_pool_metadata` +
    :func:`remove_index_file` 组合。
    """
    repo = PoolRepository(conn)
    if repo.get(pool_id) is None:
        return False
    enc_name = reset_pool_metadata(conn, pool_id)
    remove_index_file(enc_name)
    return True
