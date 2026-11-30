"""项目仓储。"""

from __future__ import annotations

from typing import Any

from ..common.pagination import MAX_PAGE_SIZE, Page, RowDict, build_page
from .base import BaseRepository


class ProjectRepository(BaseRepository):
    table = "biz_project"
    default_order = "created_at"
    order_whitelist = {"id", "code", "name", "status", "created_at", "updated_at"}
    searchable = ["code", "name", "description"]

    def get_by_code(self, code: str) -> RowDict | None:
        row = self.conn.execute(
            "SELECT * FROM biz_project WHERE code = ? AND is_deleted = 0", (code,)
        ).fetchone()
        return dict(row) if row else None

    def list_deleted(self, keyword: str | None = None, page_num: int = 1, page_size: int = 20) -> Page:
        where = "is_deleted = 1"
        params: list[Any] = []
        if keyword:
            like = f"%{keyword}%"
            where += " AND (code LIKE ? OR name LIKE ? OR description LIKE ?)"
            params.extend([like, like, like])
        limit = max(1, min(int(page_size or 20), MAX_PAGE_SIZE))
        offset = (max(1, int(page_num or 1)) - 1) * limit
        total = int(self.conn.execute(
            f"SELECT COUNT(*) FROM {self.table} WHERE {where}", params
        ).fetchone()[0])
        rows = self.conn.execute(
            f"SELECT * FROM {self.table} WHERE {where} "
            "ORDER BY updated_at DESC, id DESC LIMIT ? OFFSET ?",
            [*params, limit, offset],
        ).fetchall()
        return build_page(rows, total, page_num, limit)

    def code_exists(self, code: str, exclude_id: int | None = None) -> bool:
        sql = "SELECT 1 FROM biz_project WHERE code = ? AND is_deleted = 0"
        params: list[Any] = [code]
        if exclude_id is not None:
            sql += " AND id <> ?"
            params.append(exclude_id)
        return self.conn.execute(sql, params).fetchone() is not None
