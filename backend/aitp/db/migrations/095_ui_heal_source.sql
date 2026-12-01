-- 095: UI 自愈审批意见（V2.9.0 Sprint 2）
-- 来源与脚本关联沿用 094 的 source_type / source_ref（script:<编号>/run:<执行号>）；
-- 这里只补一条人工驳回/写回时留下的说明，避免审批流只有状态没有理由。

ALTER TABLE biz_ui_heal_event ADD COLUMN review_note TEXT NOT NULL DEFAULT '';

CREATE INDEX IF NOT EXISTS idx_ui_heal_event_source
    ON biz_ui_heal_event(source_type, created_at);
