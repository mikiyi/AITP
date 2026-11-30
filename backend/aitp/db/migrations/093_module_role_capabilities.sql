-- 093: 测试节点层级角色的全局 AI 能力配置。
-- 值为 JSON 对象：{角色名: [capability...]}；节点单独配置优先，未配置时按角色生效。

INSERT OR IGNORE INTO sys_config
    (config_key, config_value, value_type, scope, description, is_system, created_at, updated_at)
VALUES
    ('module.role_capabilities', '{}', 'json', 'global',
     '层级角色级全局 AI 能力（节点单独配置优先）', 0, datetime('now'), datetime('now'));
