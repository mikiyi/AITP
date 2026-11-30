-- 092: 项目干系人（项目与版本页「项目干系人」子页签）。
-- 除邮箱格式外不做业务校验，字段允许空串；内部/外部与在岗/离岗用枚举文本。

CREATE TABLE IF NOT EXISTS biz_project_stakeholder (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id   INTEGER NOT NULL REFERENCES biz_project(id),
    name         TEXT NOT NULL DEFAULT '',
    role_title   TEXT NOT NULL DEFAULT '',
    entity_type  TEXT NOT NULL DEFAULT 'internal',
    phone        TEXT NOT NULL DEFAULT '',
    email        TEXT NOT NULL DEFAULT '',
    status       TEXT NOT NULL DEFAULT 'active',
    remark       TEXT NOT NULL DEFAULT '',
    created_at   TEXT NOT NULL DEFAULT '',
    updated_at   TEXT NOT NULL DEFAULT '',
    is_deleted   INTEGER NOT NULL DEFAULT 0
);

CREATE INDEX IF NOT EXISTS idx_project_stakeholder_project
    ON biz_project_stakeholder(project_id, is_deleted);
