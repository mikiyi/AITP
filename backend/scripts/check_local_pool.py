"""本地知识池索引任务门禁（方案 §16 阶段 2）。

覆盖：路径校验、去重、单文件失败不阻断、加密落盘、临时文件清理、清除索引、
以及「原目录一个文件都不动」；末尾用 ``create_app`` + test client 冒烟接口，
确认蓝图注册、后台建索引线程与状态流转真的跑得通。

    python backend/scripts/check_local_pool.py

纯离线：临时库 + 临时资料目录 + 临时索引目录，不碰正式库与正式索引。
"""

from __future__ import annotations

import logging
import pathlib
import sys
import tempfile
import time
from typing import Any, cast

cast(Any, sys.stdout).reconfigure(encoding="utf-8", errors="replace")
# 坏 PDF 会让 pypdf 打警告，这里只关心断言结果
logging.getLogger("pypdf").setLevel(logging.CRITICAL)

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from aitp.app import create_app  # noqa: E402
from aitp.config import AppConfig  # noqa: E402
from aitp.db.connection import get_standalone_conn  # noqa: E402
from aitp.db.migrator import init_db  # noqa: E402
from aitp.errors import ErrorCode  # noqa: E402
from aitp.repositories.pool_repo import (  # noqa: E402
    STATE_EMPTY,
    STATE_FAILED,
    STATE_READY,
    PoolRepository,
)
from aitp.services import local_pool_index, pool_crypto  # noqa: E402

_POOLS = "/api/v1/knowledge/pools"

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


def expect_path_error(label: str, raw: str) -> None:
    try:
        local_pool_index.normalize_root(raw)
        check(label, False, "未抛异常")
    except local_pool_index.PoolPathError:
        check(label, True)


def build_client(tmp: pathlib.Path) -> Any:
    """用临时库与临时日志起一个完整应用，拿到 test client。"""
    db_path = tmp / "api.db"
    init_db(db_path)
    cfg = AppConfig(
        host="127.0.0.1",
        port=18761,
        debug=False,
        db_path=db_path,
        log_path=tmp / "api.log",
        deploy_log_path=tmp / "api-deploy.log",
        secret_key_path=tmp / ".secret_key",
        prompts_dir=ROOT / "backend" / "prompts",
        static_dir=ROOT / "backend" / "aitp" / "static",
    )
    return create_app(cfg).test_client()


def call(client: Any, method: str, path: str,
         payload: dict[str, Any] | None = None) -> dict[str, Any]:
    resp = client.open(path, method=method, json=payload)
    payload_out = resp.get_json(silent=True)
    if not isinstance(payload_out, dict):
        return {"code": -1, "message": "非 JSON 响应", "data": None}
    return cast(dict[str, Any], payload_out)


def wait_state(client: Any, pool_id: int, want: str, timeout_s: float = 30.0) -> str:
    """轮询列表接口，等后台建索引线程把状态推进到目标值。"""
    deadline = time.time() + timeout_s
    state = ""
    while time.time() < deadline:
        body = call(client, "GET", _POOLS)
        items = (body.get("data") or {}).get("items") or []
        row = next((item for item in items if int(item.get("id") or 0) == pool_id), None)
        state = str((row or {}).get("state") or "")
        if state in (want, STATE_FAILED):
            return state
        time.sleep(0.2)
    return state


def test_api(tmp: pathlib.Path, docs: pathlib.Path) -> None:
    """接口冒烟：注册、CRUD、后台建索引、错误文案、清除与删除。"""
    client = build_client(tmp)

    listed = call(client, "GET", _POOLS)
    check("池列表接口可用", listed.get("code") == ErrorCode.SUCCESS
          and (listed.get("data") or {}).get("total") == 0, str(listed)[:200])

    bad = call(client, "POST", _POOLS, {"name": "相对路径", "rootPath": "docs"})
    check("相对路径被接口拒绝", bad.get("code") == ErrorCode.PARAM_ERROR, str(bad)[:200])

    created = call(client, "POST", _POOLS, {"name": "接口池", "rootPath": str(docs)})
    data = created.get("data") or {}
    pool_id = int(data.get("id") or 0)
    check("新建池成功且状态 empty", created.get("code") == ErrorCode.SUCCESS
          and data.get("state") == STATE_EMPTY and pool_id > 0, str(created)[:200])
    check("接口下发 rootPath 供页面回显", data.get("rootPath") == str(docs.resolve()),
          str(data.get("rootPath")))
    check("接口不下发内部密文路径", "root_path" not in data and "enc_file" not in data,
          str(data.keys()))

    dup = call(client, "POST", _POOLS, {"name": "接口池", "rootPath": str(docs)})
    check("重名被接口拒绝", dup.get("code") == ErrorCode.UNIQUE_CONFLICT, str(dup)[:200])

    started = call(client, "POST", f"{_POOLS}/{pool_id}/index")
    check("建索引接口立刻返回 indexing", (started.get("data") or {}).get("state") == "indexing",
          str(started)[:200])
    check("后台建索引最终 ready", wait_state(client, pool_id, STATE_READY) == STATE_READY)

    after = call(client, "GET", _POOLS).get("data") or {}
    row: dict[str, Any] = next((item for item in after.get("items") or []
                                if int(item.get("id") or 0) == pool_id), {})
    check("索引统计写回接口", int(row.get("docCount") or 0) == 2 and row.get("hasIndex") is True,
          str(row)[:200])
    check("列表接口回显 rootPath", row.get("rootPath") == str(docs.resolve()),
          str(row.get("rootPath")))
    enc_name = f"pool-{pool_id}.enc"
    check("密文落在索引目录", (local_pool_index.INDEX_DIR / enc_name).is_file(), enc_name)

    status = call(client, "GET", f"{_POOLS}/crypto-status").get("data") or {}
    check("加密状态接口与路径参数不冲突",
          status.get("encryption") == "aes-256-gcm"
          and status.get("usesDefaultPassphrase") is True, str(status))
    check("加密状态不返回口令本身", "passphrase" not in status, str(status))

    hint = call(client, "GET", f"{_POOLS}/{pool_id}/errors?code=machine_mismatch").get("data") or {}
    check("换机提示可下发且说明不是损坏",
          "另一台电脑" in str(hint.get("title"))
          and "不是数据损坏" in str(hint.get("detail")), str(hint)[:200])
    unknown = call(client, "GET", f"{_POOLS}/{pool_id}/errors?code=nope")
    check("未知失败类型被拒", unknown.get("code") == ErrorCode.PARAM_ERROR, str(unknown)[:200])

    toggled = call(client, "PATCH", f"{_POOLS}/{pool_id}", {"enabled": True}).get("data") or {}
    check("启停开关生效", toggled.get("enabled") is True, str(toggled)[:200])

    # 更换目录：页面可编辑路径，改完旧索引必须作废并提示重建
    other = docs.parent / "other"
    other.mkdir()
    bad_move = call(client, "PATCH", f"{_POOLS}/{pool_id}", {"rootPath": "docs"})
    check("更换目录拒绝相对路径", bad_move.get("code") == ErrorCode.PARAM_ERROR,
          str(bad_move)[:200])
    moved = call(client, "PATCH", f"{_POOLS}/{pool_id}", {"rootPath": str(other)}).get("data") or {}
    check("更换目录成功并回显新路径",
          moved.get("rootPath") == str(other.resolve()), str(moved.get("rootPath")))
    check("更换目录提示需重建索引", moved.get("reindexRequired") is True, str(moved)[:200])
    check("更换目录后旧密文被删除",
          moved.get("state") == STATE_EMPTY and moved.get("hasIndex") is False
          and not (local_pool_index.INDEX_DIR / enc_name).exists(), str(moved)[:200])

    # 改回原目录并重建，继续验证清除接口
    back = call(client, "PATCH", f"{_POOLS}/{pool_id}", {"rootPath": str(docs)}).get("data") or {}
    check("改回原目录同样清空索引", back.get("reindexRequired") is True, str(back)[:200])
    call(client, "POST", f"{_POOLS}/{pool_id}/index")
    check("改回后可重新建索引", wait_state(client, pool_id, STATE_READY) == STATE_READY)

    cleared = call(client, "POST", f"{_POOLS}/{pool_id}/clear").get("data") or {}
    check("清除接口回到 empty 且密文被删",
          cleared.get("state") == STATE_EMPTY and cleared.get("hasIndex") is False
          and not (local_pool_index.INDEX_DIR / enc_name).exists(), str(cleared)[:200])

    removed = call(client, "DELETE", f"{_POOLS}/{pool_id}")
    check("删除接口成功", removed.get("code") == ErrorCode.SUCCESS, str(removed)[:200])
    check("删除后列表为空",
          (call(client, "GET", _POOLS).get("data") or {}).get("total") == 0)
    check("删除不存在的池返回 404 语义",
          call(client, "DELETE", f"{_POOLS}/{pool_id}").get("code") == ErrorCode.RESOURCE_NOT_FOUND)


def main() -> int:
    tmp = pathlib.Path(tempfile.mkdtemp())
    docs = tmp / "docs"
    docs.mkdir()
    (docs / "规范.md").write_text("# 支付回调\n\n幂等要求：重复通知只处理一次。", encoding="utf-8")
    (docs / "副本.md").write_text("# 支付回调\n\n幂等要求：重复通知只处理一次。", encoding="utf-8")
    (docs / "说明.txt").write_text("回归范围包含订单、退款两条主链路。", encoding="utf-8")
    (docs / ".hidden.md").write_text("不该被扫描到", encoding="utf-8")
    (docs / "图.png").write_bytes(b"not-a-doc")
    (docs / "坏文件.pdf").write_bytes(b"%PDF-broken")
    (docs / "空.md").write_text("   \n  ", encoding="utf-8")

    # 1) 路径校验
    expect_path_error("拒绝空目录", "")
    expect_path_error("拒绝相对路径", "docs")
    expect_path_error("拒绝 .. 穿越", str(docs / ".." / "docs"))
    expect_path_error("拒绝不存在的目录", str(tmp / "nope"))

    # 2) 索引目录指向临时位置，避免污染 data/
    local_pool_index.INDEX_DIR = tmp / "idx"
    local_pool_index.TMP_DIR = tmp / "idx" / "tmp"

    db_path = tmp / "t.db"
    init_db(db_path)
    conn = get_standalone_conn(db_path)
    repo = PoolRepository(conn)
    pool_id = repo.create(name="测试规范", root_path=str(docs), modalities="doc")
    pool = repo.get(pool_id) or {}

    # 3) 建索引
    stats = local_pool_index.index_pool(conn, pool)
    row = repo.get(pool_id) or {}
    check("状态变为 ready", row.get("state") == STATE_READY, str(row.get("state")))
    check("去重后文档数为 2", stats["docCount"] == 2, str(stats["docCount"]))
    check("坏 PDF 记入失败而不中断", len(stats["failures"]) == 1, str(stats["failures"]))
    check("跳过计数覆盖隐藏/空/图片", stats["skipped"] >= 2, str(stats["skipped"]))
    check("切块数大于 0", stats["chunkCount"] > 0, str(stats["chunkCount"]))
    check("统计写回元数据", int(row.get("chunk_count") or 0) == stats["chunkCount"])

    # 4) 落盘只有密文，临时目录为空
    enc_file = local_pool_index.INDEX_DIR / str(row.get("enc_file") or "")
    check("密文存在", enc_file.is_file(), str(enc_file))
    check("临时目录已清空", list(local_pool_index.TMP_DIR.glob("*.db")) == [])
    check("密文可解密且是 SQLite", pool_crypto.decrypt_bytes(enc_file.read_bytes())[:16]
          == b"SQLite format 3\x00")

    # 5) 内存库可检索到正文
    mem = pool_crypto.open_memory_db(enc_file.read_bytes())
    hit = mem.execute(
        "SELECT c.text, c.origin FROM pool_chunk c JOIN pool_chunk_fts f ON f.rowid = c.id"
        " WHERE f.text MATCH ? LIMIT 1",
        ("幂等*",),
    ).fetchone()
    check("FTS 命中池正文", hit is not None and hit["origin"] == "doc", str(hit))
    check("文档相对路径未泄露绝对路径",
          "docs" not in str(mem.execute("SELECT rel_path FROM pool_doc").fetchall()))
    mem.close()

    # 6) 原目录文件未被改动
    check("原目录文件数不变", len(list(docs.iterdir())) == 7, str(len(list(docs.iterdir()))))

    # 7) 坏目录：状态置 failed 且不产出密文
    bad_id = repo.create(name="坏目录", root_path=str(tmp / "docs"))
    conn.execute("UPDATE biz_kb_pool SET root_path = ? WHERE id = ?", (str(tmp / "gone"), bad_id))
    conn.commit()
    bad = repo.get(bad_id) or {}
    enc_before = local_pool_index.INDEX_DIR / f"pool-{bad_id}.enc"
    try:
        local_pool_index.index_pool(conn, bad)
        check("坏目录必须失败", False, "未抛异常")
    except local_pool_index.PoolPathError:
        check("坏目录抛 PoolPathError", True)
    check("失败后状态为 failed", (repo.get(bad_id) or {}).get("state") == STATE_FAILED)
    check("失败后不产出密文", not enc_before.exists())

    # 8) 清除索引
    local_pool_index.clear_pool_index(conn, pool_id)
    row = repo.get(pool_id) or {}
    check("清除后状态回 empty", row.get("state") == STATE_EMPTY)
    check("清除后密文已删除", not enc_file.exists())
    check("清除后统计归零", int(row.get("chunk_count") or 0) == 0)

    conn.close()

    # 9) 接口冒烟（独立临时库，复用同一临时资料目录）
    test_api(tmp, docs)

    print(f"\n通过 {_passed} 项，失败 {_failed} 项")
    return 0 if _failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
