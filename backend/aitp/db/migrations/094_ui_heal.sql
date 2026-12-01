-- 094: UI 自愈基础（V2.9.0）
-- 事件表记录每次自愈尝试与证据；缓存表避免同一页面/动作重复调模型。
-- 元素库补 healed 统计字段；模式开关默认 auto（验证后自动重试，写回仍需人工确认）。

CREATE TABLE IF NOT EXISTS biz_ui_heal_event (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id      INTEGER NOT NULL REFERENCES biz_project(id),
    scenario_id     INTEGER,
    scenario_run_id INTEGER,
    step_no         INTEGER,
    step_name       TEXT NOT NULL DEFAULT '',
    source_type     TEXT NOT NULL DEFAULT 'scenario',
    source_ref      TEXT NOT NULL DEFAULT '',
    page_url        TEXT NOT NULL DEFAULT '',
    page_key        TEXT NOT NULL DEFAULT '',
    action          TEXT NOT NULL DEFAULT '',
    failure_kind    TEXT NOT NULL DEFAULT '',
    error_message   TEXT NOT NULL DEFAULT '',
    old_locator     TEXT NOT NULL DEFAULT '',
    new_locator     TEXT NOT NULL DEFAULT '',
    candidates_json TEXT NOT NULL DEFAULT '[]',
    confidence      REAL NOT NULL DEFAULT 0,
    verify_json     TEXT NOT NULL DEFAULT '{}',
    evidence_json   TEXT NOT NULL DEFAULT '{}',
    status          TEXT NOT NULL DEFAULT 'suggested',
    mode            TEXT NOT NULL DEFAULT 'auto',
    model           TEXT NOT NULL DEFAULT '',
    tokens_json     TEXT NOT NULL DEFAULT '{}',
    reviewer        TEXT NOT NULL DEFAULT '',
    reviewed_at     TEXT NOT NULL DEFAULT '',
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_ui_heal_event_project
    ON biz_ui_heal_event(project_id, created_at);
CREATE INDEX IF NOT EXISTS idx_ui_heal_event_status
    ON biz_ui_heal_event(status, created_at);
CREATE INDEX IF NOT EXISTS idx_ui_heal_event_scenario
    ON biz_ui_heal_event(scenario_id, scenario_run_id);

CREATE TABLE IF NOT EXISTS biz_ui_heal_cache (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id  INTEGER NOT NULL REFERENCES biz_project(id),
    env_id      INTEGER NOT NULL DEFAULT 0,
    page_key    TEXT NOT NULL DEFAULT '',
    action_desc TEXT NOT NULL DEFAULT '',
    locator     TEXT NOT NULL,
    confidence  REAL NOT NULL DEFAULT 0,
    hits        INTEGER NOT NULL DEFAULT 0,
    last_used_at TEXT NOT NULL DEFAULT '',
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL,
    UNIQUE(project_id, env_id, page_key, action_desc)
);

ALTER TABLE biz_ui_element ADD COLUMN last_healed_at TEXT NOT NULL DEFAULT '';
ALTER TABLE biz_ui_element ADD COLUMN heal_count INTEGER NOT NULL DEFAULT 0;

INSERT OR IGNORE INTO sys_config
    (config_key, config_value, value_type, scope, description, is_system, created_at, updated_at)
VALUES
    ('automation.ui_heal_mode', 'auto', 'string', 'global',
     'UI 自愈模式：off=关闭 / suggest=只给建议 / auto=验证后自动重试（默认）；写回元素库始终需人工确认。',
     0, datetime('now'), datetime('now'));
