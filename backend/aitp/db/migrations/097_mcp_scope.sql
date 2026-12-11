-- =====================================================================
-- AITP 迁移 097：MCP 令牌项目作用域 + 调用限流配置
--   1) 令牌可绑定项目白名单（空数组 = 全部项目）；工具层据此收敛读范围；
--   2) 调用限流默认 120 次/分钟（0 = 不限），避免外部客户端轮询把库压垮；
--   3) 预留执行类工具开关，默认关闭。
-- =====================================================================

ALTER TABLE sys_mcp_token ADD COLUMN project_scope_json TEXT NOT NULL DEFAULT '[]';

INSERT OR IGNORE INTO sys_config
    (config_key, config_value, value_type, scope, description, is_system, created_at, updated_at)
VALUES
    ('mcp.rate_limit_per_min', '120', 'int', 'global',
     'MCP 每分钟调用上限，0 = 不限', 1, datetime('now'), datetime('now')),
    ('mcp.allow_execute', '0', 'bool', 'global',
     'MCP 是否允许执行类工具（流水线/自动化/场景/调度）', 1, datetime('now'), datetime('now'));
