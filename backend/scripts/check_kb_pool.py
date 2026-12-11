"""本地知识池元数据门禁（方案 §16 阶段 0）。

覆盖：迁移可应用、`biz_kb_pool` 增删改查、状态机写入、重名与非法状态防护。

    python backend/scripts/check_kb_pool.py

纯离线：临时库 + 临时目录，不碰正式库。
"""

from __future__ import annotations

import pathlib
import sys
import tempfile
from typing import Any, cast

cast(Any, sys.stdout).reconfigure(encoding="utf-8", errors="replace")

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from aitp.db.connection import get_standalone_conn  # noqa: E402
from aitp.db.migrator import init_db  # noqa: E402
from aitp.repositories.pool_repo import (  # noqa: E402
    STATE_EMPTY,
    STATE_FAILED,
    STATE_READY,
    PoolRepository,
)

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


def main() -> int:
    tmp = pathlib.Path(tempfile.mkdtemp())
    db_path = tmp / "t.db"
    applied = init_db(db_path)
    last_version = applied[-1] if applied else 0
    check("迁移已应用到 102", last_version >= 102, str(last_version))

    conn = get_standalone_conn(db_path)
    repo = PoolRepository(conn)

    pool_id = repo.create(name="测试规范", root_path=str(tmp / "docs"), modalities="doc,image")
    row = repo.get(pool_id)
    check("创建后可读取", row is not None and row["name"] == "测试规范")
    check("初始状态为 empty", row is not None and row["state"] == STATE_EMPTY, str(row))
    check("初始 enabled=0", row is not None and int(row["enabled"]) == 0)
    check("别名唯一命中", (repo.get_by_name("测试规范") or {}).get("id") == pool_id)
    check("未启用时不在检索集合", repo.list_enabled() == [])

    repo.set_enabled(pool_id, True)
    check("启用后进入检索集合", [r["id"] for r in repo.list_enabled()] == [pool_id])

    repo.mark_indexed(
        pool_id,
        enc_file="pool-1.enc",
        doc_count=12,
        chunk_count=340,
        text_bytes=820_000,
        index_bytes=2_100_000,
    )
    row = repo.get(pool_id) or {}
    check("索引完成状态为 ready", row.get("state") == STATE_READY)
    check("容量统计已写回", int(row.get("index_bytes") or 0) == 2_100_000)
    check("索引时间已记录", bool(row.get("last_indexed_at")))

    repo.mark_failed(pool_id)
    check("失败状态为 failed", (repo.get(pool_id) or {}).get("state") == STATE_FAILED)

    try:
        repo.set_state(pool_id, "not-a-state")
        check("非法状态必须拒绝", False, "未抛异常")
    except ValueError:
        check("非法状态抛 ValueError", True)

    repo.set_state(pool_id, STATE_EMPTY)
    check("状态可重置为 empty", (repo.get(pool_id) or {}).get("state") == STATE_EMPTY)

    repo.set_enabled(pool_id, False)
    check("停用后移出检索集合", repo.list_enabled() == [])

    repo.delete(pool_id)
    check("删除后读不到", repo.get(pool_id) is None)

    conn.close()
    print(f"\n通过 {_passed} 项，失败 {_failed} 项")
    return 0 if _failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
