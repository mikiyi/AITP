"""导航未读角标。

AI 产出一键添加到资产后，对应导航入口显示未读数；
用户进入该页面查看后清零。count 落在 sys_nav_badge，一个分区一行。
"""

from __future__ import annotations

import sqlite3
from typing import Any

from ..common.time_utils import utcnow_iso
from ..repositories.todo_repo import TodoRepository

#: 允许出现角标的分区（与前端菜单映射保持一致）
SECTIONS: tuple[str, ...] = (
    "requirements",
    "cases",
    "bugs",
    "regressions",
    "reports",
    "automation_web",
    "automation_app",
    "automation_api",
    "automation_performance",
    "sql_analyses",
    "sql_scripts",
    # 知识库待审数、AI 产出待复核数、任务中心未完成数、自愈待确认数都是实时状态，不走未读累加
    "knowledge",
    "review",
    "todos",
    "ui_heal",
)


def _check(section: str) -> str:
    value = str(section or "").strip()
    if value not in SECTIONS:
        raise ValueError(f"未知的分区：{section}")
    return value


def list_badges(
    conn: sqlite3.Connection, todo_stats: dict[str, int] | None = None,
    project_id: int | None = None,
) -> dict[str, int]:
    """返回全部分区计数；没记录的按 0 处理。

    knowledge / review / todos / ui_heal 是实时状态，分别读待审池、
    待复核 AI 产出、全部未完成任务、待确认自愈事件，不随进入页面清零，
    也不受筛选或分页限制。
    """
    counts = {section: 0 for section in SECTIONS}
    for row in conn.execute("SELECT section, unread FROM sys_nav_badge"):
        section = str(row["section"])
        if section in counts:
            counts[section] = int(row["unread"] or 0)
    counts["knowledge"] = pending_knowledge_count(conn)
    counts["review"] = pending_review_count(conn)
    stats = todo_stats if todo_stats is not None else TodoRepository(conn).badge_stats()
    counts["todos"] = stats["active"]
    counts["ui_heal"] = pending_ui_heal_count(conn, project_id)
    return counts


def pending_ui_heal_count(conn: sqlite3.Connection, project_id: int | None = None) -> int:
    """待人工处理的自愈事件：建议待确认与已自愈待写回都算。"""
    sql = ("SELECT COUNT(*) FROM biz_ui_heal_event"
           " WHERE status IN ('suggested', 'healed')")
    params: list[Any] = []
    if project_id:
        sql += " AND project_id = ?"
        params.append(int(project_id))
    row = conn.execute(sql, params).fetchone()
    return int(row[0]) if row else 0


def pending_knowledge_count(conn: sqlite3.Connection) -> int:
    """待审池的真实条数：驱动知识库导航角标，>0 才显示。"""
    row = conn.execute(
        "SELECT COUNT(*) FROM biz_knowledge_draft WHERE is_deleted = 0 AND review_status = 'pending'"
    ).fetchone()
    return int(row[0]) if row else 0


def pending_review_count(conn: sqlite3.Connection) -> int:
    """待人工复核的 AI 产出条数：需复核且尚未通过/驳回，驱动「审核」导航角标。"""
    row = conn.execute(
        "SELECT COUNT(*) FROM biz_ai_record"
        " WHERE is_deleted = 0 AND review_required = 1 AND review_status = 'pending'"
    ).fetchone()
    return int(row[0]) if row else 0


def increase(conn: sqlite3.Connection, section: str, count: int = 1) -> int:
    """未读数 += count，返回累加后的值。"""
    target = _check(section)
    step = max(1, int(count or 1))
    now = utcnow_iso()
    conn.execute(
        """
        INSERT INTO sys_nav_badge (section, unread, updated_at) VALUES (?, ?, ?)
        ON CONFLICT(section) DO UPDATE SET
            unread = unread + excluded.unread,
            updated_at = excluded.updated_at
        """,
        (target, step, now),
    )
    row = conn.execute(
        "SELECT unread FROM sys_nav_badge WHERE section = ?", (target,)
    ).fetchone()
    return int(row["unread"] if row else step)


def clear(conn: sqlite3.Connection, section: str) -> int:
    """进入页面查看后清零，返回清零前的未读数。"""
    target = _check(section)
    row = conn.execute(
        "SELECT unread FROM sys_nav_badge WHERE section = ?", (target,)
    ).fetchone()
    before = int(row["unread"] if row else 0)
    conn.execute(
        "UPDATE sys_nav_badge SET unread = 0, updated_at = ? WHERE section = ?",
        (utcnow_iso(), target),
    )
    return before


def increase_for(conn: sqlite3.Connection, section: str, count: int = 1) -> None:
    """业务侧调用：失败不该影响主流程，吞掉异常由调用方决定是否提交。"""
    try:
        increase(conn, section, count)
    except (ValueError, sqlite3.Error):
        return


def as_dict(conn: sqlite3.Connection, todos_project_id: int | None = None) -> dict[str, Any]:
    todo_stats = TodoRepository(conn).badge_stats(todos_project_id)
    return {
        "items": list_badges(conn, todo_stats, todos_project_id),
        "sections": list(SECTIONS),
        "overdue": {"todos": todo_stats["overdue"] > 0},
    }
