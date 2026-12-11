"""本地知识池检索与融合（方案 §11 / §16 阶段 3）。

职责三件：

1. **解密加载**：把池的 ``.enc`` 解密进内存 SQLite，按「池 id + 文件 mtime + 大小」
   做键缓存，同一份索引在进程内只解一次；
2. **关键词召回**：中文没有分词器，默认 unicode61 会把一整串汉字当成一个 token，
   所以这里把问句切成 2-gram 前缀词再 OR 起来，召回后再用量化排序；
3. **与正式库融合**：二次 RRF（K=60），同内容只留一条且**正式库优先**，
   池结果统一标 ``source=pool``，供引用卡显示「本地资料」徽标。

口径：
  - 池只读：任何解密失败都不回退明文、不自动重建，错误原样交给调用方提示；
  - 池不区分项目，全局可见；正式库的 ``review_status='published'`` 约束不影响池；
  - P0 只参与文档块（``origin=doc``），图片留给阶段 5。
"""

from __future__ import annotations

import hashlib
import logging
import re
import sqlite3
import threading
import time
from collections import OrderedDict
from typing import Any

from ..repositories.pool_repo import STATE_READY, PoolRepository
from . import local_pool_index, pool_crypto

logger = logging.getLogger(__name__)

#: 进程内最多缓存几份内存库：与方案「总常驻 ≤ 2 GB」口径一致，先按份数兜住
CACHE_LIMIT = 2
#: RRF 常数，与正式库向量融合保持一致
RRF_K = 60
#: 单次检索每个池最多取多少块
PER_POOL_LIMIT = 10
#: 问句切词上限：太多会让 FTS 查询过长且噪声变大
MAX_TERMS = 16

#: 单池索引上限：超过拒绝加载，提示按目录拆分（方案 §10.2）
MAX_POOL_BYTES = 1024 ** 3
#: 总常驻上限上限值：实际取「2 GB」与「可用内存 25%」中较小者
TOTAL_LIMIT_BYTES = 2 * 1024 ** 3
#: 空闲多久自动释放：15 分钟无检索即回收（方案 §10.2）
IDLE_RELEASE_SECONDS = 15 * 60
#: 设置项在 sys_config 里的前缀
SETTING_PREFIX = "knowledge.pool."
#: 设置项默认值：总开关关、文档勾、图片不勾、直答与混合都勾、脱敏外发不勾
SETTING_DEFAULTS: dict[str, bool] = {
    "enabled": False,
    "docs": True,
    "images": False,
    "answer_kb": True,
    "answer_hybrid": True,
    "egress_masked": False,
}

SOURCE_KB = "kb"
SOURCE_POOL = "pool"

_TOKEN_RE = re.compile(r"[\u4e00-\u9fff]+|[A-Za-z0-9_]+")

#: 缓存项：key -> {conn, poolId, poolName, bytes, lastUsed(monotonic)}
_CACHE: OrderedDict[tuple[int, int, int], dict[str, Any]] = OrderedDict()
_CACHE_LOCK = threading.Lock()
#: 内存库查询锁：一条连接被多个请求线程共用，查询必须串行，否则游标会互相踩
_QUERY_LOCK = threading.Lock()


class PoolTooLarge(ValueError):
    """单池索引超过 1 GB 上限：拒绝加载，提示拆分。"""

    code = "pool_too_large"

    def __init__(self, size_bytes: int, limit_bytes: int) -> None:
        super().__init__(
            f"该池索引 {format_bytes(size_bytes)}，超过单池 {format_bytes(limit_bytes)} 上限，"
            "无法加载。请按目录拆分后重试。"
        )
        self.size_bytes = size_bytes
        self.limit_bytes = limit_bytes


class PoolLimitExceeded(ValueError):
    """总常驻内存已到上限：提示先释放不用的池。"""

    code = "pool_limit_exceeded"

    def __init__(self, resident_bytes: int, limit_bytes: int) -> None:
        super().__init__(
            f"常驻内存已用 {format_bytes(resident_bytes)} / {format_bytes(limit_bytes)}，"
            "请释放不用的池，或把过大的目录拆分成多个池。"
        )
        self.resident_bytes = resident_bytes
        self.limit_bytes = limit_bytes


class PoolNotReady(ValueError):
    """池还没有可加载的索引。"""

    code = "pool_not_ready"

    def __init__(self, pool_name: str) -> None:
        super().__init__(f"本地知识池「{pool_name}」还没有可用索引，请先建立索引再加载。")



def query_terms(question: str) -> list[str]:
    """把问句切成 FTS 前缀词：汉字走 2-gram，英文数字按整词，长词优先。

    整串汉字在 FTS5 里是**一个** token，直接拿整句去 MATCH 必然 0 命中；
    切成 2-gram 后 ``"回调"*`` 能命中「回调幂等」这类以它开头的 token。
    """
    terms: list[str] = []
    for run in _TOKEN_RE.findall(str(question or "")):
        if run[0].isascii():
            if len(run) >= 2:
                terms.append(run.lower())
            continue
        if len(run) <= 8:
            terms.append(run)
        terms.extend(run[index:index + 2] for index in range(len(run) - 1))
    unique = list(dict.fromkeys(terms))
    unique.sort(key=len, reverse=True)
    return unique[:MAX_TERMS]


def _match_expression(terms: list[str]) -> str:
    return " OR ".join(f'"{term}"*' for term in terms)


def format_bytes(size: int) -> str:
    """人类可读的容量：卡片刻度与提示文案共用一套口径。"""
    value = float(max(0, int(size)))
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if value < 1024 or unit == "TB":
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} TB"


def available_bytes() -> int:
    """本机可用内存；取不到时返回 0（此时只按 2 GB 上限兜底）。"""
    try:
        from . import server_metrics_service

        memory = server_metrics_service.local_metrics().get("memory") or {}
        total = int(memory.get("totalBytes") or 0)
        used = int(memory.get("usedBytes") or 0)
        return max(0, total - used)
    except Exception:  # noqa: BLE001 - 采不到内存不能影响加载判断
        return 0


def total_limit_bytes() -> int:
    """总常驻上限 = min(2 GB, 可用内存 25%)；可用内存未知时退回 2 GB。"""
    available = available_bytes()
    if available <= 0:
        return TOTAL_LIMIT_BYTES
    return min(TOTAL_LIMIT_BYTES, int(available * 0.25))


def _resident_bytes() -> int:
    with _CACHE_LOCK:
        return sum(int(item["bytes"]) for item in _CACHE.values())


def _evict_idle(now: float | None = None) -> int:
    """回收空闲超过 15 分钟的内存库，返回释放字节数。"""
    deadline = (now if now is not None else time.monotonic()) - IDLE_RELEASE_SECONDS
    freed = 0
    with _CACHE_LOCK:
        stale = [key for key, item in _CACHE.items() if float(item["lastUsed"]) < deadline]
        for key in stale:
            item = _CACHE.pop(key)
            item["conn"].close()
            freed += int(item["bytes"])
    return freed


def _open_entry(pool: dict[str, Any], passphrase: str | None) -> dict[str, Any]:
    """取池的内存库条目：命中缓存直接返回，否则解密加载并做容量校验。

    两道闸门都在**解密前**判断：单池超 1 GB 直接拒绝；总常驻超上限先按 LRU 淘汰，
    淘汰后仍放不下就报错——绝不把机器内存吃满再崩。
    """
    path = local_pool_index.INDEX_DIR / str(pool.get("enc_file") or "")
    stat = path.stat()
    size = int(stat.st_size)
    if size > MAX_POOL_BYTES:
        raise PoolTooLarge(size, MAX_POOL_BYTES)
    key = (int(pool["id"]), int(stat.st_mtime_ns), size)
    with _CACHE_LOCK:
        cached = _CACHE.get(key)
        if cached is not None:
            cached["lastUsed"] = time.monotonic()
            _CACHE.move_to_end(key)
            return cached
        limit = total_limit_bytes()
        resident = sum(int(item["bytes"]) for item in _CACHE.values())
        while _CACHE and resident + size > limit:
            _, evicted = _CACHE.popitem(last=False)
            evicted["conn"].close()
            resident -= int(evicted["bytes"])
        if resident + size > limit:
            raise PoolLimitExceeded(resident, limit)

    opened = pool_crypto.open_memory_db(
        path.read_bytes(), passphrase or pool_crypto.resolve_passphrase())
    entry = {
        "conn": opened,
        "poolId": int(pool["id"]),
        "poolName": str(pool.get("name") or ""),
        "bytes": size,
        "lastUsed": time.monotonic(),
        "loadedAt": time.time(),
    }
    with _CACHE_LOCK:
        existing = _CACHE.get(key)
        if existing is not None:
            opened.close()
            existing["lastUsed"] = time.monotonic()
            _CACHE.move_to_end(key)
            return existing
        _CACHE[key] = entry
        while len(_CACHE) > CACHE_LIMIT:
            _, evicted = _CACHE.popitem(last=False)
            evicted["conn"].close()
    return entry


def load(conn: sqlite3.Connection, pool_id: int, passphrase: str | None = None) -> dict[str, Any]:
    """手动加载一个池到常驻内存，返回池名、占用字节数与当前总占用。

    未建索引抛 ``PoolNotReady``；超单池/总上限抛 ``PoolTooLarge`` / ``PoolLimitExceeded``；
    换机、口令错等仍走 ``pool_crypto`` 的三态异常，由调用方翻成友好文案。
    """
    row = PoolRepository(conn).get(pool_id)
    if row is None:
        raise KeyError(pool_id)
    name = str(row.get("name") or "")
    if str(row.get("state") or "") != STATE_READY or not row.get("enc_file"):
        raise PoolNotReady(name)
    entry = _open_entry(row, passphrase)
    return {
        "poolId": int(pool_id),
        "poolName": name,
        "bytes": int(entry["bytes"]),
        "residentBytes": _resident_bytes(),
        "limitBytes": total_limit_bytes(),
    }


def release(pool_id: int) -> dict[str, Any]:
    """释放指定池的常驻内存，返回释放字节数与剩余占用。"""
    freed = 0
    removed = 0
    with _CACHE_LOCK:
        keys = [key for key, item in _CACHE.items() if int(item["poolId"]) == int(pool_id)]
        for key in keys:
            item = _CACHE.pop(key)
            item["conn"].close()
            freed += int(item["bytes"])
            removed += 1
        resident = sum(int(item["bytes"]) for item in _CACHE.values())
    return {"poolId": int(pool_id), "freedBytes": freed, "removed": removed,
            "residentBytes": resident}


def release_all() -> int:
    """释放全部缓存的内存库，返回释放的份数（设置页「手动释放」与测试用）。"""
    with _CACHE_LOCK:
        count = len(_CACHE)
        while _CACHE:
            _, item = _CACHE.popitem(last=False)
            item["conn"].close()
    return count


def cached_count() -> int:
    with _CACHE_LOCK:
        return len(_CACHE)


def runtime() -> dict[str, Any]:
    """常驻内存快照：设置页卡片直接渲染，数字与「不会自动释放」的说明同源。"""
    now = time.monotonic()
    with _CACHE_LOCK:
        items: list[dict[str, Any]] = [{
            "poolId": int(item["poolId"]),
            "poolName": str(item["poolName"]),
            "bytes": int(item["bytes"]),
            "idleSeconds": max(0, int(now - float(item["lastUsed"]))),
        } for item in _CACHE.values()]
    resident = sum(item["bytes"] for item in items)
    return {
        "residentBytes": resident,
        "residentPools": len(items),
        "limitBytes": total_limit_bytes(),
        "singlePoolLimitBytes": MAX_POOL_BYTES,
        "availableBytes": available_bytes(),
        "idleReleaseSeconds": IDLE_RELEASE_SECONDS,
        "items": items,
    }


def settings(conn: sqlite3.Connection) -> dict[str, bool]:
    """读设置项：总开关、模态勾选、问答模式、外发方式，缺省按方案默认值。"""
    from ..repositories.sys_config_repo import SysConfigRepository

    repo = SysConfigRepository(conn)
    result: dict[str, bool] = {}
    for key, default in SETTING_DEFAULTS.items():
        raw = repo.get_value(SETTING_PREFIX + key, "true" if default else "false")
        result[key] = str(raw).strip().lower() in {"1", "true", "yes", "on"}
    return result


def save_settings(conn: sqlite3.Connection, values: dict[str, Any]) -> dict[str, bool]:
    """保存设置项；只认已知键，未知字段忽略，避免页面拼错把脏数据写进配置。"""
    from ..repositories.sys_config_repo import SysConfigRepository

    repo = SysConfigRepository(conn)
    for key in SETTING_DEFAULTS:
        if key in values:
            repo.set_value(SETTING_PREFIX + key, "true" if bool(values[key]) else "false", "boolean")
    return settings(conn)


def _rows_of(mem: sqlite3.Connection, terms: list[str], limit: int,
             origins: tuple[str, ...]) -> list[sqlite3.Row]:
    """池内召回：先 FTS 前缀查询，空结果再退化为 LIKE（小池兜底，避免零命中）。"""
    marks = ", ".join("?" for _ in origins)
    params: list[Any] = [_match_expression(terms), *origins, int(limit)]
    try:
        return mem.execute(
            "SELECT c.id AS chunk_id, c.heading_path, c.text, c.origin, d.rel_path"
            " FROM pool_chunk_fts f"
            " JOIN pool_chunk c ON c.id = f.rowid"
            " JOIN pool_doc d ON d.id = c.doc_id"
            f" WHERE pool_chunk_fts MATCH ? AND c.origin IN ({marks})"
            " ORDER BY bm25(pool_chunk_fts) LIMIT ?",
            params,
        ).fetchall()
    except sqlite3.Error as exc:
        logger.warning("池 FTS 查询失败，退化 LIKE：%s", exc)
    pattern = f"%{terms[0]}%"
    return mem.execute(
        "SELECT c.id AS chunk_id, c.heading_path, c.text, c.origin, d.rel_path"
        " FROM pool_chunk c JOIN pool_doc d ON d.id = c.doc_id"
        f" WHERE c.origin IN ({marks}) AND (c.text LIKE ? OR c.heading_path LIKE ?) LIMIT ?",
        [*origins, pattern, pattern, int(limit)],
    ).fetchall()


def search(conn: sqlite3.Connection, question: str, limit: int = PER_POOL_LIMIT,
           passphrase: str | None = None) -> dict[str, Any]:
    """在全部已启用的池里检索，返回 ``{rows, pools, warnings}``。

    解密失败不抛：把 ``describe_error`` 的友好文案收进 ``warnings``，
    让问答照常返回正式库结果，同时把「哪份索引不可用」明确告诉用户。
    """
    terms = query_terms(question)
    if not terms:
        return {"rows": [], "pools": 0, "warnings": []}
    # 总开关决定池是否参与；文档/图片各自可单独关，关掉的不进召回
    conf = settings(conn)
    origins = tuple(
        origin for origin, enabled in (
            (local_pool_index.ORIGIN_DOC, conf["enabled"] and conf["docs"]),
            (local_pool_index.ORIGIN_IMAGE, conf["enabled"] and conf["images"]),
        ) if enabled
    )
    if not origins:
        return {"rows": [], "pools": 0, "warnings": []}
    _evict_idle()

    enabled = [row for row in PoolRepository(conn).list_enabled()
               if str(row.get("state") or "") == STATE_READY and row.get("enc_file")]
    rows: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    used = 0
    for pool in enabled:
        name = str(pool.get("name") or "")
        try:
            entry = _open_entry(pool, passphrase)
            with _QUERY_LOCK:
                hits = _rows_of(entry["conn"], terms, limit, origins)
        except (PoolTooLarge, PoolLimitExceeded, PoolNotReady) as exc:
            warnings.append({
                "poolId": int(pool["id"]), "poolName": name,
                "code": getattr(exc, "code", "pool_unavailable"),
                "title": str(exc), "detail": "",
            })
            continue
        except pool_crypto.PoolCryptoError as exc:
            info = pool_crypto.describe_error(exc, name)
            warnings.append({
                "poolId": int(pool["id"]), "poolName": name,
                "code": info["code"], "title": info["title"], "detail": info["detail"],
            })
            continue
        except (OSError, RuntimeError) as exc:
            logger.warning("本地知识池不可读 %s: %s", name, exc)
            warnings.append({
                "poolId": int(pool["id"]), "poolName": name,
                "code": "index_unreadable", "title": "本地知识池索引不可读",
                "detail": "索引文件可能已被移走或没有读取权限，重建索引即可恢复。",
            })
            continue
        used += 1
        for rank, hit in enumerate(hits, start=1):
            rows.append({
                "source": SOURCE_POOL,
                "poolId": int(pool["id"]),
                "poolName": name,
                "relPath": str(hit["rel_path"] or ""),
                "headingPath": str(hit["heading_path"] or ""),
                "text": str(hit["text"] or ""),
                "origin": str(hit["origin"] or local_pool_index.ORIGIN_DOC),
                "rank": rank,
            })
    return {"rows": rows, "pools": used, "warnings": warnings}


def _normalize(text: str) -> str:
    return " ".join(str(text or "").split())


def _digest(text: str) -> str:
    return hashlib.sha256(_normalize(text).encode("utf-8")).hexdigest()


def fuse_with_formal(formal_rows: list[dict[str, Any]], pool_rows: list[dict[str, Any]],
                     limit: int) -> list[dict[str, Any]]:
    """二次 RRF 融合：``1/(60+rank)`` 计分，同分正式库优先，重复内容只留正式库那条。

    重复判定按「归一化后内容哈希相同」或「池块正文已被某条正式条目包含」，
    后者覆盖「正式库全文 vs 池里同文件的某个片段」这种最常见的情况。
    """
    formal_texts: list[str] = []
    seen: set[str] = set()
    merged: list[dict[str, Any]] = []
    for index, row in enumerate(formal_rows, start=1):
        text = str(row.get("content") or "")
        formal_texts.append(_normalize(text))
        seen.add(_digest(text))
        merged.append({
            **row,
            "source": SOURCE_KB,
            "rank": index,
            "score": 1.0 / (RRF_K + index),
            "content": text,
        })

    for row in pool_rows:
        text = str(row.get("text") or "")
        norm = _normalize(text)
        digest = _digest(text)
        if digest in seen or (norm and any(norm in item for item in formal_texts)):
            continue
        seen.add(digest)
        rank = int(row.get("rank") or 0)
        merged.append({
            **row,
            "title": _pool_title(row),
            "content": text,
            "score": 1.0 / (RRF_K + rank),
        })

    merged.sort(key=lambda item: (-float(item["score"]),
                                  0 if item.get("source") == SOURCE_KB else 1))
    return merged[:max(1, int(limit))]


def _pool_title(row: dict[str, Any]) -> str:
    """池引用标题：文件名 +（有标题路径时）小节名，方便用户认出出自哪份资料。"""
    rel = str(row.get("relPath") or "").strip()
    heading = str(row.get("headingPath") or "").strip()
    if heading and rel and heading != rel.rsplit(".", 1)[0]:
        return f"{rel} · {heading}"
    return rel or heading


def mask_rows(rows: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], int]:
    """外发前脱敏：正文、标题、相对路径一律过一遍现有 PII 规则。

    口径（方案 §12）：``masked_text`` 档只发脱敏后文本；图片块一律过滤——
    图片描述里可能包含截图原文，宁可本次不引用也不能外发。
    返回 (脱敏后的行, 命中敏感信息总数)，数字只用于提示，不回显原文。
    """
    from ..common import pii

    masked_rows: list[dict[str, Any]] = []
    hits = 0
    for row in rows:
        if str(row.get("origin") or "") == local_pool_index.ORIGIN_IMAGE:
            continue
        text, text_counts = pii.scan_sensitive(str(row.get("text") or ""))
        title, title_counts = pii.scan_sensitive(str(row.get("title") or ""))
        rel_path, rel_counts = pii.scan_sensitive(str(row.get("relPath") or ""))
        hits += sum(text_counts.values()) + sum(title_counts.values()) + sum(rel_counts.values())
        masked_rows.append({**row, "text": text, "title": title, "relPath": rel_path})
    return masked_rows, hits


def warning_text(warnings: list[dict[str, Any]]) -> str:
    """把不可用的池拼成一行提示；没有问题时返回空串。

    池名已经写进 ``describe_error`` 的标题里（例如「研发规范」的索引属于另一台电脑），
    这里只在标题没带池名时补前缀，避免出现「「研发规范」「研发规范」…」这种重复。
    """
    if not warnings:
        return ""
    parts: list[str] = []
    for item in warnings:
        name = str(item.get("poolName") or "")
        title = str(item.get("title") or "不可用")
        parts.append(title if name and name in title else f"本地知识池「{name}」{title}")
    return "；".join(parts) + "。本次回答只引用了正式知识库，可在「设置 → 本地知识池」重新建立索引。"
