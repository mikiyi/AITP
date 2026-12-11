"""本地知识池元数据仓储。

只操作 `biz_kb_pool`（池别名、只读根目录、模态、状态、容量统计），
不碰加密索引内部的数据。

口径：
  * 池全局可见，不按项目隔离，因此没有 project_id；
  * 池元数据不含正文，明文存储；正文只在 `pool-<id>.enc` 里；
  * `root_path` 是绝对路径，随池对象下发给本机设置页做回显与编辑；
    密文文件名等索引内部路径不对外暴露。
"""

from __future__ import annotations

from typing import Any

from ..common.time_utils import utcnow_iso
from .base import BaseRepository

#: 索引状态：空 / 建索引中 / 就绪 / 失败
STATE_EMPTY = "empty"
STATE_INDEXING = "indexing"
STATE_READY = "ready"
STATE_FAILED = "failed"
STATES = (STATE_EMPTY, STATE_INDEXING, STATE_READY, STATE_FAILED)


class PoolRepository(BaseRepository):
    """`biz_kb_pool` 的读写入口。"""

    table = "biz_kb_pool"
    soft_delete_enabled = False
    default_order = "id"
    default_order_dir = "asc"
    order_whitelist = {"id", "name", "state", "updated_at"}
    searchable = ["name"]

    def get_by_name(self, name: str) -> dict[str, Any] | None:
        """按池别名取一条；别名唯一，用于创建前的重名校验。"""
        row = self.conn.execute(
            f"SELECT * FROM {self.table} WHERE name = ?", (str(name),)
        ).fetchone()
        return dict(row) if row else None

    def list_enabled(self) -> list[dict[str, Any]]:
        """取出所有已启用的池，供检索合并时遍历。"""
        rows = self.conn.execute(
            f"SELECT * FROM {self.table} WHERE enabled = 1 ORDER BY id"
        ).fetchall()
        return [dict(row) for row in rows]

    def create(
        self,
        *,
        name: str,
        root_path: str,
        modalities: str = "doc",
        enabled: bool = False,
    ) -> int:
        """新建池；状态从 empty 起步，索引成功后由 mark_indexed 推进。"""
        now = utcnow_iso()
        return self.insert(
            {
                "name": str(name),
                "root_path": str(root_path),
                "modalities": str(modalities),
                "enabled": 1 if enabled else 0,
                "state": STATE_EMPTY,
                "doc_count": 0,
                "chunk_count": 0,
                "text_bytes": 0,
                "index_bytes": 0,
                "enc_file": "",
                "created_at": now,
                "updated_at": now,
            }
        )

    def set_enabled(self, pk: int, enabled: bool) -> bool:
        """开关池；关闭只是不参与检索，不删除索引。"""
        return self.update(pk, {"enabled": 1 if enabled else 0})

    def set_state(self, pk: int, state: str) -> bool:
        """推进索引状态；非法状态直接拒绝，避免脏值进入统计。"""
        if state not in STATES:
            raise ValueError(f"未知的池状态：{state}")
        return self.update(pk, {"state": state})

    def mark_indexed(
        self,
        pk: int,
        *,
        enc_file: str,
        doc_count: int,
        chunk_count: int,
        text_bytes: int,
        index_bytes: int,
    ) -> bool:
        """索引成功后一次性写回容量统计，供页面「内存占用」卡片读取。"""
        return self.update(
            pk,
            {
                "state": STATE_READY,
                "enc_file": str(enc_file),
                "doc_count": int(doc_count),
                "chunk_count": int(chunk_count),
                "text_bytes": int(text_bytes),
                "index_bytes": int(index_bytes),
                "last_indexed_at": utcnow_iso(),
            },
        )

    def mark_failed(self, pk: int) -> bool:
        """索引失败：保留旧统计，只把状态置为 failed。"""
        return self.update(pk, {"state": STATE_FAILED})
