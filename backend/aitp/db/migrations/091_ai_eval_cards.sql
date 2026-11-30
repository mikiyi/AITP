-- AI 评测专属卡片绑定：与实验室能力、模块绑定和提示词覆盖表保持只读隔离。

ALTER TABLE biz_eval_config ADD COLUMN ai_eval_capability_code TEXT NOT NULL DEFAULT '';
ALTER TABLE biz_eval_config ADD COLUMN ai_eval_module_id INTEGER REFERENCES biz_module(id);
ALTER TABLE biz_eval_config ADD COLUMN ai_eval_prompt_code TEXT NOT NULL DEFAULT '';
ALTER TABLE biz_eval_config ADD COLUMN ai_eval_prompt_hash TEXT NOT NULL DEFAULT '';
ALTER TABLE biz_eval_config ADD COLUMN ai_eval_binding_json TEXT NOT NULL DEFAULT '{}';

CREATE INDEX IF NOT EXISTS idx_biz_eval_config_ai_eval_capability
    ON biz_eval_config(project_id, ai_eval_capability_code);
