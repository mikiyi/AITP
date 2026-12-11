-- =====================================================================
-- AITP 迁移 101：能力卡产出审核状态机收口（P0-1 / P0-2 / P0-6）
--   biz_ai_record.reviewer           复核人（人工/采纳人）
--   biz_ai_record_review_log         审核轨迹：谁/何时/从什么到什么/意见
--   biz_ai_record_adoption           采纳幂等键：record_id + target 唯一
-- =====================================================================

ALTER TABLE biz_ai_record ADD COLUMN reviewer TEXT NOT NULL DEFAULT '';

CREATE TABLE IF NOT EXISTS biz_ai_record_review_log (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    record_id   INTEGER NOT NULL,
    action      TEXT NOT NULL,
    from_status TEXT NOT NULL DEFAULT '',
    to_status   TEXT NOT NULL DEFAULT '',
    note        TEXT NOT NULL DEFAULT '',
    reviewer    TEXT NOT NULL DEFAULT '',
    created_at  TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_ai_record_review_log_record
    ON biz_ai_record_review_log(record_id, id);

CREATE TABLE IF NOT EXISTS biz_ai_record_adoption (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    record_id    INTEGER NOT NULL,
    target       TEXT NOT NULL,
    payload_json TEXT NOT NULL DEFAULT '{}',
    created_at   TEXT NOT NULL,
    updated_at   TEXT NOT NULL,
    UNIQUE(record_id, target)
);

CREATE INDEX IF NOT EXISTS idx_ai_record_adoption_record
    ON biz_ai_record_adoption(record_id);
