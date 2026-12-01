-- =====================================================================
-- AITP 迁移 096：需求测试流水线（V2.9.0 主线 2）
--   1) run 保存一次「需求→用例」全流程的状态与输入快照；
--   2) artifact 保存需求评审、测试点树、用例草稿、覆盖审计与审核结果；
--   3) 模型跑完但待人工审核时状态为 awaiting_review，不能记成 success；
--   4) 草稿不写 biz_test_case，审核通过后由采纳动作一次性物化。
-- =====================================================================

CREATE TABLE IF NOT EXISTS biz_ai_pipeline_run (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id         INTEGER NOT NULL REFERENCES biz_project(id),
    requirement_id     INTEGER REFERENCES biz_requirement(id),
    version_id         INTEGER REFERENCES biz_project_version(id),
    session_id         INTEGER REFERENCES biz_ai_session(id),
    parent_task_id     INTEGER REFERENCES biz_ai_task(id),
    template_code      TEXT    NOT NULL DEFAULT 'requirement_to_cases',
    title              TEXT    NOT NULL DEFAULT '',
    requirement_title  TEXT    NOT NULL DEFAULT '',
    status             TEXT    NOT NULL DEFAULT 'running',
    review_status      TEXT    NOT NULL DEFAULT 'pending',
    input_json         TEXT    NOT NULL DEFAULT '{}',
    steps_json         TEXT    NOT NULL DEFAULT '[]',
    gate_json          TEXT    NOT NULL DEFAULT '{}',
    review_json        TEXT    NOT NULL DEFAULT '{}',
    adopted_json       TEXT    NOT NULL DEFAULT '{}',
    error_message      TEXT    NOT NULL DEFAULT '',
    created_at         TEXT    NOT NULL,
    updated_at         TEXT    NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_ai_pipeline_run_project
    ON biz_ai_pipeline_run(project_id, created_at);
CREATE INDEX IF NOT EXISTS idx_ai_pipeline_run_status
    ON biz_ai_pipeline_run(status, created_at);
CREATE INDEX IF NOT EXISTS idx_ai_pipeline_run_requirement
    ON biz_ai_pipeline_run(requirement_id);

CREATE TABLE IF NOT EXISTS biz_ai_pipeline_artifact (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id        INTEGER NOT NULL REFERENCES biz_ai_pipeline_run(id),
    artifact_type TEXT    NOT NULL,
    step_order    INTEGER NOT NULL DEFAULT 0,
    step_name     TEXT    NOT NULL DEFAULT '',
    payload_json  TEXT    NOT NULL DEFAULT '{}',
    status        TEXT    NOT NULL DEFAULT 'ready',
    created_at    TEXT    NOT NULL,
    updated_at    TEXT    NOT NULL,
    UNIQUE(run_id, artifact_type)
);

CREATE INDEX IF NOT EXISTS idx_ai_pipeline_artifact_run
    ON biz_ai_pipeline_artifact(run_id, step_order);

INSERT OR IGNORE INTO sys_config
    (config_key, config_value, value_type, scope, description, is_system, created_at, updated_at)
VALUES
    ('ai.pipeline.coverage_gate_mode', 'warn', 'string', 'global',
     '需求测试流水线覆盖门禁模式：warn=默认仅警告，block=门禁不通过时阻断审核；单次运行可覆盖。',
     0, datetime('now'), datetime('now'));
