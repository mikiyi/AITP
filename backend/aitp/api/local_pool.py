"""本地知识池 API：挂载目录、建索引、启停、清除。

路径前缀：``/api/v1/knowledge/pools``

约定：

* ``root_path`` 是绝对路径，设置页需要回显与修改，所以随池对象下发；
  该接口只服务本机管理页面，MCP 侧不暴露任何池信息；
* 建索引是长任务，接口起后台线程后立刻返回 ``state=indexing``，前端轮询同一个 GET；
* 同一池不允许并发建索引（``_RUNNING`` 里已存在就返回 409 语义）；
* 失败提示统一走 ``pool_crypto.describe_error``，保证换机/口令错/损坏三套口径一致。
"""

from __future__ import annotations

import logging
import threading
from pathlib import Path
from typing import Any

from flask import Blueprint, Response, current_app, request

from ..db.connection import get_standalone_conn
from ..envelope import ok
from ..errors import AppError, ErrorCode
from ..repositories.pool_repo import STATE_INDEXING, PoolRepository
from ..services import local_pool_index, pool_crypto, pool_image, pool_search
from .helpers import body, commit, db, path_int

bp = Blueprint("local_pool", __name__)
logger = logging.getLogger(__name__)

#: pool_id -> 正在跑的索引线程或变更占位，防止同一池被并发操作
_RUNNING: dict[int, threading.Thread | "_MutationGuard"] = {}
_LOCK = threading.Lock()


class _MutationGuard:
    """变更占位：改目录/删除/清除期间占住 `_RUNNING`，让并发建索引直接被拒。

    占位只在 `_LOCK` 内做检查与登记，真正的 DB 写操作在锁外执行：
    索引线程会先拿库写锁再在 finally 里拿 `_LOCK`，若请求线程持锁写库，
    两把锁会交叉等待形成死锁。
    """

    def is_alive(self) -> bool:
        """对 `_RUNNING` 的调用方保持「运行中」语义。"""
        return True


_MUTATING = _MutationGuard()


def _reserve_mutation(pool_id: int, busy_message: str) -> None:
    """在 `_LOCK` 内确认没有索引跑着并占位，失败抛参数错误。"""
    with _LOCK:
        running = _RUNNING.get(pool_id)
        if running is not None and running.is_alive():
            raise AppError(ErrorCode.PARAM_ERROR, busy_message)
        _RUNNING[pool_id] = _MUTATING


def _release_mutation(pool_id: int) -> None:
    """释放变更占位；只清自己登记的占位，不误删真实线程。"""
    with _LOCK:
        if _RUNNING.get(pool_id) is _MUTATING:
            _RUNNING.pop(pool_id, None)



def _public(row: dict[str, Any]) -> dict[str, Any]:
    """对外结构：别名、目录与容量统计（不含密文文件名等内部路径）。"""
    return {
        "id": int(row["id"]),
        "name": str(row["name"]),
        "rootPath": str(row.get("root_path") or ""),
        "modalities": str(row.get("modalities") or "doc"),
        "enabled": bool(row.get("enabled")),
        "state": str(row.get("state") or "empty"),
        "docCount": int(row.get("doc_count") or 0),
        "chunkCount": int(row.get("chunk_count") or 0),
        "textBytes": int(row.get("text_bytes") or 0),
        "indexBytes": int(row.get("index_bytes") or 0),
        "lastIndexedAt": row.get("last_indexed_at"),
        "hasIndex": bool(row.get("enc_file")),
    }


def _get_or_404(repo: PoolRepository, pool_id: int) -> dict[str, Any]:
    row = repo.get(pool_id)
    if row is None:
        raise AppError(ErrorCode.RESOURCE_NOT_FOUND, "知识池不存在")
    return row


def _local_vision_available() -> bool:
    """本机是否有可用的本地视觉模型：图片描述只准走本地，没有就不调用。"""
    from ..common.constants import EGRESS_NONE
    from ..services import lab_service

    try:
        candidates = lab_service.available_candidates(None)
    except Exception:  # noqa: BLE001 - 模型档案读不出来时按「不可用」处理
        return False
    return any(bool(getattr(item, "supports_vision", False)) and item.egress == EGRESS_NONE
               for item in candidates)


def _image_mode() -> str:
    """图片索引能力：``ocr+vlm`` > ``ocr`` > ``none``。

    文字截图靠 OCR 就能索引，所以没有视觉模型时**不该**禁止勾图片；
    只有 OCR 与视觉都缺时才拒绝，避免用户勾了却什么都索引不到。
    """
    vision = _local_vision_available()
    ocr = pool_image.ocr_available()
    if vision and ocr:
        return "ocr+vlm"
    if ocr:
        return "ocr"
    if vision:
        return "vlm"
    return "none"


def _run_index(pool_id: int, db_path: str) -> None:
    """后台线程：独立连接 + 结束后无论成败都摘掉运行标记。

    ``db_path`` 必须由请求线程传进来：后台线程里没有应用上下文，
    ``current_app.config`` 取不到库路径，直接调用会抛异常并让池永远停在 indexing。
    """
    conn = None
    try:
        conn = get_standalone_conn(Path(db_path))
        repo = PoolRepository(conn)
        pool = repo.get(pool_id)
        if pool is None:
            return
        stats = local_pool_index.index_pool(conn, pool)
        commit(conn)
        logger.info(
            "知识池索引完成 pool=%s docs=%s chunks=%s failures=%s",
            pool_id,
            stats["docCount"],
            stats["chunkCount"],
            len(stats["failures"]),
        )
    except Exception:  # noqa: BLE001 - 后台任务不能把异常抛给请求线程
        logger.exception("知识池索引失败 pool=%s", pool_id)
        if conn is not None:
            try:
                commit(conn)
            except Exception:  # noqa: BLE001
                logger.exception("知识池失败状态写回失败 pool=%s", pool_id)
    finally:
        if conn is not None:
            conn.close()
        with _LOCK:
            _RUNNING.pop(pool_id, None)


@bp.get("")
def list_pools() -> Response:
    """列出全部池（含资料目录，供设置页回显与编辑目录）。"""
    repo = PoolRepository(db())
    page = repo.list(page_num=1, page_size=200, order_by="id", order="asc")
    return ok({"items": [_public(row) for row in page.list], "total": page.total})


@bp.post("")
def create_pool() -> Response:
    """新建池：校验目录合法性后落库，此时还没有索引。"""
    payload = body()
    name = str(payload.get("name") or "").strip()
    root_path = str(payload.get("rootPath") or "").strip()
    if not name:
        raise AppError(ErrorCode.PARAM_ERROR, "请填写池名称")
    try:
        normalized = local_pool_index.normalize_root(root_path)
    except local_pool_index.PoolPathError as exc:
        raise AppError(ErrorCode.PARAM_ERROR, str(exc)) from exc
    conn = db()
    repo = PoolRepository(conn)
    if repo.get_by_name(name) is not None:
        raise AppError(ErrorCode.UNIQUE_CONFLICT, f"池名称「{name}」已存在")
    modalities = str(payload.get("modalities") or "doc")
    pool_id = repo.create(
        name=name,
        root_path=str(normalized),
        modalities=modalities,
        enabled=bool(payload.get("enabled", False)),
    )
    commit(conn)
    return ok(_public(_get_or_404(repo, pool_id)))


@bp.patch("/<pool_id>")
def update_pool(pool_id: Any) -> Response:
    """启停池、调整模态或更换资料目录。

    换目录时旧索引一定作废：必须先清索引并释放常驻内存，否则问答会继续
    命中旧目录的资料。清完不自动重建，返回 ``reindexRequired`` 提示用户手动建。
    """
    pk = path_int(pool_id)
    payload = body()
    conn = db()
    repo = PoolRepository(conn)
    row = _get_or_404(repo, pk)
    reindex_required = False
    stale_enc = ""
    if "rootPath" in payload:
        raw = str(payload.get("rootPath") or "").strip()
        try:
            normalized = local_pool_index.normalize_root(raw)
        except local_pool_index.PoolPathError as exc:
            raise AppError(ErrorCode.PARAM_ERROR, str(exc)) from exc
        if str(normalized) != str(row.get("root_path") or ""):
            _reserve_mutation(pk, "该池正在建索引，请等完成后再更换目录")
            try:
                stale_enc = local_pool_index.reset_pool_metadata(conn, pk)
                pool_search.release(pk)
                repo.update(pk, {"root_path": str(normalized)})
                reindex_required = True
            finally:
                _release_mutation(pk)
    if "enabled" in payload:
        repo.set_enabled(pk, bool(payload.get("enabled")))
    if "modalities" in payload:
        repo.update(pk, {"modalities": str(payload.get("modalities") or "doc")})
    commit(conn)
    # 先提交元数据再删旧密文：删文件失败最多留个孤儿文件，不会出现「说有索引却没文件」
    local_pool_index.remove_index_file(stale_enc)
    data = _public(_get_or_404(repo, pk))
    data["reindexRequired"] = reindex_required
    return ok(data)


@bp.delete("/<pool_id>")
def delete_pool(pool_id: Any) -> Response:
    """删除池：连带删除密文索引，不动原目录任何文件。"""
    pk = path_int(pool_id)
    conn = db()
    repo = PoolRepository(conn)
    _get_or_404(repo, pk)
    stale_enc = ""
    _reserve_mutation(pk, "该池正在建索引，请等完成后再删除")
    try:
        stale_enc = local_pool_index.reset_pool_metadata(conn, pk)
        pool_search.release(pk)
        repo.delete(pk)
        commit(conn)
    finally:
        _release_mutation(pk)
    local_pool_index.remove_index_file(stale_enc)
    return ok({"id": pk, "deleted": True})


@bp.post("/<pool_id>/index")
def start_index(pool_id: Any) -> Response:
    """触发建索引（后台执行），立刻返回 indexing 状态。"""
    pk = path_int(pool_id)
    conn = db()
    repo = PoolRepository(conn)
    _get_or_404(repo, pk)
    with _LOCK:
        running = _RUNNING.get(pk)
        if running is not None and running.is_alive():
            raise AppError(ErrorCode.PARAM_ERROR, "该池正在建索引，请稍候")
        repo.set_state(pk, STATE_INDEXING)
        commit(conn)
        db_path = str(current_app.config["AITP_DB_PATH"])
        thread = threading.Thread(
            target=_run_index, args=(pk, db_path), name=f"pool-index-{pk}", daemon=True
        )
        _RUNNING[pk] = thread
        thread.start()
    return ok(_public(_get_or_404(repo, pk)))


@bp.post("/<pool_id>/clear")
def clear_index(pool_id: Any) -> Response:
    """清除索引，回到「未建索引」，原目录资料保持不变。"""
    pk = path_int(pool_id)
    conn = db()
    repo = PoolRepository(conn)
    _get_or_404(repo, pk)
    stale_enc = ""
    _reserve_mutation(pk, "该池正在建索引，请等完成后再清除")
    try:
        stale_enc = local_pool_index.reset_pool_metadata(conn, pk)
        pool_search.release(pk)
        commit(conn)
    finally:
        _release_mutation(pk)
    local_pool_index.remove_index_file(stale_enc)
    return ok(_public(_get_or_404(repo, pk)))


@bp.get("/crypto-status")
def crypto_status() -> Response:
    """页面用于显示「当前为默认口令」风险提示，不返回口令本身。"""
    return ok(
        {
            "encryption": "aes-256-gcm",
            "usesDefaultPassphrase": pool_crypto.uses_default_passphrase(),
            "machineBound": True,
        }
    )


@bp.get("/runtime")
def runtime_status() -> Response:
    """常驻内存快照：设置页卡片与问答页一行提示都用它，数字与「可手动释放」同源。"""
    return ok(pool_search.runtime())


@bp.post("/release-all")
def release_all_pools() -> Response:
    """一键释放全部常驻内存（不删索引，下次检索会自动重新加载）。"""
    released = pool_search.release_all()
    return ok({"released": released, "runtime": pool_search.runtime()})


@bp.post("/<pool_id>/load")
def load_pool(pool_id: Any) -> Response:
    """把某个池加载进常驻内存，返回占用字节数与当前总占用。"""
    pk = path_int(pool_id)
    conn = db()
    row = _get_or_404(PoolRepository(conn), pk)
    name = str(row.get("name") or "")
    try:
        info = pool_search.load(conn, pk)
    except pool_search.PoolNotReady as exc:
        raise AppError(ErrorCode.PARAM_ERROR, str(exc)) from exc
    except (pool_search.PoolTooLarge, pool_search.PoolLimitExceeded) as exc:
        raise AppError(ErrorCode.PARAM_ERROR, str(exc)) from exc
    except pool_crypto.PoolCryptoError as exc:
        detail = pool_crypto.describe_error(exc, name)
        raise AppError(ErrorCode.PARAM_ERROR, f"{detail['title']}：{detail['detail']}") from exc
    return ok({**info, "runtime": pool_search.runtime()})


@bp.post("/<pool_id>/release")
def release_pool(pool_id: Any) -> Response:
    """释放某个池的常驻内存（索引文件保留，检索时会自动重新加载）。"""
    pk = path_int(pool_id)
    _get_or_404(PoolRepository(db()), pk)
    return ok({**pool_search.release(pk), "runtime": pool_search.runtime()})


@bp.get("/settings")
def get_pool_settings() -> Response:
    """本地资料参与范围：总开关、文档/图片、问答模式、外发方式。"""
    conn = db()
    mode = _image_mode()
    return ok({
        "settings": pool_search.settings(conn),
        "defaults": pool_search.SETTING_DEFAULTS,
        "visionAvailable": _local_vision_available(),
        "ocrAvailable": pool_image.ocr_available(),
        "imageMode": mode,
    })


@bp.put("/settings")
def save_pool_settings() -> Response:
    """保存参与范围；勾「图片资料」需要本机至少有一种本地识别能力（OCR 或视觉）。"""
    payload = body()
    raw_settings = payload.get("settings")
    values: dict[str, Any] = raw_settings if isinstance(raw_settings, dict) else dict(payload)
    mode = _image_mode()
    if bool(values.get("images", False)) and mode == "none":
        raise AppError(
            ErrorCode.PARAM_ERROR,
            "勾选「图片资料」需要本机有可用的 OCR 引擎（rapidocr_onnxruntime）或本地视觉模型；"
            "当前两者都未检测到，请先安装后再勾选。",
        )
    conn = db()
    saved = pool_search.save_settings(conn, values)
    commit(conn)
    return ok({"settings": saved, "visionAvailable": _local_vision_available(),
               "ocrAvailable": pool_image.ocr_available(), "imageMode": mode})


@bp.get("/<pool_id>/errors")
def pool_errors(pool_id: Any) -> Response:
    """按需把最近的加密失败翻译成友好提示（供「无法解密」弹窗使用）。"""
    pk = path_int(pool_id)
    repo = PoolRepository(db())
    row = _get_or_404(repo, pk)
    code = str(request.args.get("code") or "").strip()
    mapping = {
        pool_crypto.MachineMismatch.code: pool_crypto.MachineMismatch,
        pool_crypto.DecryptFailed.code: pool_crypto.DecryptFailed,
        pool_crypto.IndexFormatError.code: pool_crypto.IndexFormatError,
    }
    exc_type = mapping.get(code)
    if exc_type is None:
        raise AppError(ErrorCode.PARAM_ERROR, "未知的失败类型")
    return ok(pool_crypto.describe_error(exc_type(""), str(row["name"])))
