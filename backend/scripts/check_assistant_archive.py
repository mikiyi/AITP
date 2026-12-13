"""问答历史归档边界门禁（GAP：50 轮保留 + 单批归档上限）。

覆盖：
  * 恰好 50 轮：不归档；
  * 第 51 轮：归档 1 轮（溢出量），活跃区保留 50 轮；
  * 活跃区再涨到 100 轮：单批归档最多 50 轮，不会一次清空；
  * 归档编号为 12 位数字、名称带「历史对话归档」前缀；
  * 归档为软删，原始消息行仍在库中（可追溯）。

纯离线：临时库，不触碰正式数据。
运行：python backend/scripts/check_assistant_archive.py
"""

from __future__ import annotations

import pathlib
import sqlite3
import sys
import tempfile
from typing import Any, cast

cast(Any, sys.stdout).reconfigure(encoding="utf-8", errors="replace")

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from aitp.db.migrator import init_db  # noqa: E402
from aitp.services import knowledge_assistant_service as svc  # noqa: E402

_passed = 0
_failed = 0


def check(name: str, condition: bool, detail: str = "") -> None:
    """记录一条断言结果。"""
    global _passed, _failed
    if condition:
        _passed += 1
        print(f"[PASS] {name}")
    else:
        _failed += 1
        print(f"[FAIL] {name}  {detail}")


def open_conn(tmp: pathlib.Path) -> sqlite3.Connection:
    """在临时目录建库并返回带 Row 工厂的连接。"""
    db_path = tmp / "archive.db"
    init_db(db_path)
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    return conn


def add_turns(conn: sqlite3.Connection, session_id: int, count: int) -> None:
    """直接落库 count 轮一问一答，时间戳递增保证配对顺序稳定。"""
    for index in range(count):
        stamp = f"2026-12-11T10:{index // 60:02d}:{index % 60:02d}.000Z"
        for role, text in (("user", f"第 {index} 轮问题"), ("assistant", f"第 {index} 轮回答")):
            conn.execute(
                "INSERT INTO biz_ai_message"
                " (session_id, role, content, reasoning, model, message_meta,"
                "  created_at, updated_at, is_deleted)"
                " VALUES (?, ?, ?, '', 'mock', '{}', ?, ?, 0)",
                (session_id, role, text, stamp, stamp),
            )


def active_turns(conn: sqlite3.Connection, session_id: int) -> int:
    """统计活跃消息配成的轮数。"""
    rows = conn.execute(
        "SELECT * FROM biz_ai_message WHERE session_id = ? AND is_deleted = 0 ORDER BY id ASC",
        (session_id,),
    ).fetchall()
    return len(svc._pair_turns([dict(r) for r in rows]))  # noqa: SLF001 - 门禁直接复用配对逻辑


def message_rows(conn: sqlite3.Connection, session_id: int) -> int:
    """统计物理消息行数（含软删），用于验证归档不物理删除。"""
    return int(conn.execute(
        "SELECT COUNT(*) FROM biz_ai_message WHERE session_id = ?", (session_id,)
    ).fetchone()[0])


def main() -> int:
    """执行归档边界验收。"""
    tmp = pathlib.Path(tempfile.mkdtemp())
    conn = open_conn(tmp)
    session_id = svc.ensure_session(conn, None, "归档边界验收")

    add_turns(conn, session_id, 50)
    first = svc.archive_if_needed(conn, session_id)
    check("恰好 50 轮不归档", first["archived"] is False, str(first))
    check("50 轮时归档列表为空", len(svc.list_archives(conn, session_id)) == 0)

    add_turns(conn, session_id, 1)
    second = svc.archive_if_needed(conn, session_id)
    check("第 51 轮触发归档", second["archived"] is True, str(second))
    check("只归档溢出的 1 轮", second["turnCount"] == 1, str(second))
    check("归档 1 轮对应 2 条消息", second["messageCount"] == 2, str(second))
    check("活跃区保留 50 轮", active_turns(conn, session_id) == 50, str(active_turns(conn, session_id)))
    archives = svc.list_archives(conn, session_id)
    check("产生 1 个归档分组", len(archives) == 1, str(len(archives)))
    number = archives[0]["archiveNo"]
    check("归档编号为 12 位数字", len(number) == 12 and number.isdigit(), number)
    check("归档名称带固定前缀",
          archives[0]["archiveName"] == f"历史对话归档{number}", archives[0]["archiveName"])
    check("归档是软删不是物理删除", message_rows(conn, session_id) == 102,
          str(message_rows(conn, session_id)))

    add_turns(conn, session_id, 50)
    third = svc.archive_if_needed(conn, session_id)
    check("涨到 100 轮时单批归档 50 轮", third["turnCount"] == 50, str(third))
    check("归档后活跃区仍保留 50 轮", active_turns(conn, session_id) == 50,
          str(active_turns(conn, session_id)))
    archives = svc.list_archives(conn, session_id)
    check("同一分钟的二次归档合并进同一组", len(archives) == 1, str(len(archives)))
    check("合并后归档累计 51 轮", archives[0]["turnCount"] == 51, str(archives[0]))

    add_turns(conn, session_id, 10)
    fourth = svc.archive_if_needed(conn, session_id)
    check("溢出 10 轮归档 10 轮", fourth["turnCount"] == 10, str(fourth))
    check("活跃区恒定 50 轮", active_turns(conn, session_id) == 50,
          str(active_turns(conn, session_id)))
    merged = svc.list_archives(conn, session_id)
    check("合并后归档累计 61 轮", merged[0]["turnCount"] == 61, str(merged[0]))
    check("合并后消息条数同步累加", merged[0]["messageCount"] == 122, str(merged[0]))
    check("物理行数未被删除", message_rows(conn, session_id) == 222,
          str(message_rows(conn, session_id)))

    conn.close()
    print(f"\n归档边界门禁：PASS={_passed} FAIL={_failed}")
    return 0 if _failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
