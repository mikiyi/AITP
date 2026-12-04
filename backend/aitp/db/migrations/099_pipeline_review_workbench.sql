-- =====================================================================
-- AITP 迁移 099：流水线审阅工作台
--   1) run 增加 parent_run_id：「带修订重跑」把上一轮已确认的澄清、勾选与
--      人工编辑带进新一轮，两轮之间要做差异对比，必须有谱系；
--   2) 评审条目 / 待确认问题 / 验收标准 / 澄清回写 直接复用 artifact 表的
--      (run_id, artifact_type) 唯一键，不另建新表；
--   3) 旧运行没有这些产物，读取时由服务层按已存的评审 Markdown 现算补齐，
--      所以这里不回填数据，避免用假条目污染历史运行的审核结论。
-- =====================================================================

ALTER TABLE biz_ai_pipeline_run ADD COLUMN parent_run_id INTEGER
    REFERENCES biz_ai_pipeline_run(id);

CREATE INDEX IF NOT EXISTS idx_ai_pipeline_run_parent
    ON biz_ai_pipeline_run(parent_run_id);
