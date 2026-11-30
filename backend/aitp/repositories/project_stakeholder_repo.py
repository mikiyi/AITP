"""项目干系人仓储。

只做项目维度的联系人台账：除邮箱格式外不做业务校验，字段允许空串。
"""

from __future__ import annotations

from .base import BaseRepository


class ProjectStakeholderRepository(BaseRepository):
    table = "biz_project_stakeholder"
    soft_delete_enabled = True
    default_order = "updated_at"
    default_order_dir = "desc"
    order_whitelist = {
        "id", "project_id", "name", "role_title", "entity_type",
        "phone", "email", "status", "updated_at",
    }
    searchable = ["name", "role_title", "phone", "email", "remark"]
