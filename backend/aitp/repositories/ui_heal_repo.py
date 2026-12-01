"""V2.9.0 UI 自愈仓储：事件留痕 + 定位器缓存（迁移 094）。

两张表都是「运行产生的事实」而非用户资产，因此不做软删除：删除即真删，
列表口径也不掺 is_deleted，避免自愈事件被误当成可回收的草稿。
"""

from __future__ import annotations

from typing import Any

from ..common.time_utils import utcnow_iso
from .base import BaseRepository


class UiHealEventRepository(BaseRepository):
    table = "biz_ui_heal_event"
    soft_delete_enabled = False
    default_order = "created_at"
    default_order_dir = "desc"
    order_whitelist = {"id", "created_at", "confidence", "reviewed_at"}
    searchable = ["step_name", "page_url", "old_locator", "new_locator", "error_message"]

    def status_counts(self, project_id: int | None = None) -> dict[str, int]:
        clauses = ["1=1"]
        params: list[Any] = []
        if project_id:
            clauses.append("project_id = ?")
            params.append(int(project_id))
        rows = self.conn.execute(
            f"SELECT status, COUNT(*) AS c FROM biz_ui_heal_event "
            f"WHERE {' AND '.join(clauses)} GROUP BY status",
            params,
        ).fetchall()
        return {str(r["status"]): int(r["c"]) for r in rows}


class UiHealCacheRepository(BaseRepository):
    table = "biz_ui_heal_cache"
    soft_delete_enabled = False
    default_order = "last_used_at"
    default_order_dir = "desc"
    order_whitelist = {"id", "created_at", "last_used_at", "hits", "confidence"}
    searchable = ["page_key", "action_desc", "locator"]

    def lookup(self, project_id: int, env_id: int, page_key: str,
               action_desc: str) -> dict[str, Any] | None:
        row = self.conn.execute(
            "SELECT * FROM biz_ui_heal_cache WHERE project_id = ? AND env_id = ? "
            "AND page_key = ? AND action_desc = ?",
            (int(project_id), int(env_id or 0), page_key, action_desc),
        ).fetchone()
        return dict(row) if row else None

    def remember(self, project_id: int, env_id: int, page_key: str, action_desc: str,
                 locator: str, confidence: float) -> None:
        """记下「这个页面这个动作现在该用哪个定位器」，同键覆盖并保留累计命中数。"""
        now = utcnow_iso()
        self.conn.execute(
            "INSERT INTO biz_ui_heal_cache (project_id, env_id, page_key, action_desc,"
            " locator, confidence, hits, last_used_at, created_at, updated_at)"
            " VALUES (?, ?, ?, ?, ?, ?, 1, ?, ?, ?)"
            " ON CONFLICT(project_id, env_id, page_key, action_desc) DO UPDATE SET"
            " locator = excluded.locator, confidence = excluded.confidence,"
            " last_used_at = excluded.last_used_at, updated_at = excluded.updated_at",
            (int(project_id), int(env_id or 0), page_key, action_desc,
             locator, float(confidence), now, now, now),
        )

    def touch_hit(self, cache_id: int) -> None:
        now = utcnow_iso()
        self.conn.execute(
            "UPDATE biz_ui_heal_cache SET hits = hits + 1, last_used_at = ?,"
            " updated_at = ? WHERE id = ?",
            (now, now, int(cache_id)),
        )

    def invalidate(self, project_id: int, locator: str) -> int:
        """元素被人工改写后，旧的自愈缓存不能再被采信。"""
        cursor = self.conn.execute(
            "DELETE FROM biz_ui_heal_cache WHERE project_id = ? AND locator = ?",
            (int(project_id), locator),
        )
        return int(cursor.rowcount)
