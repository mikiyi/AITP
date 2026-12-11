-- =====================================================================
-- AITP 迁移 098：清理全站悬挂测试节点引用
--   v2.8.1 之前删除测试节点不会给业务数据解绑，历史库里会留下 module_id
--   指向已软删节点的引用。需求→用例流水线把它当能力绑定解析，会直接报
--   「功能点不存在」；其它页面则表现为模块名空白或分组丢失。
--
--   处理口径：
--   - 活绑定（需求/AI 任务/自动化脚本/测试数据/待办/SQL 分析）：置空；
--   - 全局知识（正式/草稿）：只按节点是否存在判断，置空后成为未挂节点的知识；
--   - 执行快照（轮次用例）：置空失效 id，冻结的模块名文本保持不变；
--   - 节点级断言规则：随节点失效，软删；
--   - 节点级能力绑定：纯配置，直接删除悬挂行。
-- =====================================================================

-- 需求：流水线/采纳都把它当活绑定使用
UPDATE biz_requirement
   SET module_id = NULL
 WHERE module_id IS NOT NULL
   AND NOT EXISTS (
       SELECT 1 FROM biz_module m
        WHERE m.id = biz_requirement.module_id
          AND m.is_deleted = 0
          AND (biz_requirement.project_id IS NULL OR m.project_id = biz_requirement.project_id)
   );

-- AI 任务：历史运行记录，保留任务本身，去掉失效节点引用
UPDATE biz_ai_task
   SET module_id = NULL
 WHERE module_id IS NOT NULL
   AND NOT EXISTS (
       SELECT 1 FROM biz_module m
        WHERE m.id = biz_ai_task.module_id
          AND m.is_deleted = 0
          AND (biz_ai_task.project_id IS NULL OR m.project_id = biz_ai_task.project_id)
   );

-- 自动化脚本 / 测试数据批次 / 待办 / SQL 分析：节点只是可选归属
UPDATE biz_automation_script
   SET module_id = NULL
 WHERE module_id IS NOT NULL
   AND NOT EXISTS (
       SELECT 1 FROM biz_module m
        WHERE m.id = biz_automation_script.module_id
          AND m.is_deleted = 0
          AND (biz_automation_script.project_id IS NULL OR m.project_id = biz_automation_script.project_id)
   );

UPDATE biz_test_data_batch
   SET module_id = NULL
 WHERE module_id IS NOT NULL
   AND NOT EXISTS (
       SELECT 1 FROM biz_module m
        WHERE m.id = biz_test_data_batch.module_id
          AND m.is_deleted = 0
          AND (biz_test_data_batch.project_id IS NULL OR m.project_id = biz_test_data_batch.project_id)
   );

UPDATE biz_todo
   SET module_id = NULL
 WHERE module_id IS NOT NULL
   AND NOT EXISTS (
       SELECT 1 FROM biz_module m
        WHERE m.id = biz_todo.module_id
          AND m.is_deleted = 0
          AND (biz_todo.project_id IS NULL OR m.project_id = biz_todo.project_id)
   );

UPDATE biz_sql_analysis
   SET module_id = NULL
 WHERE module_id IS NOT NULL
   AND NOT EXISTS (
       SELECT 1 FROM biz_module m
        WHERE m.id = biz_sql_analysis.module_id
          AND m.is_deleted = 0
          AND (biz_sql_analysis.project_id IS NULL OR m.project_id = biz_sql_analysis.project_id)
   );

-- 全局知识可以挂到任意项目的节点上，项目为空也合法，这里只按节点是否可用判断
UPDATE biz_knowledge_article
   SET module_id = NULL
 WHERE module_id IS NOT NULL
   AND NOT EXISTS (
       SELECT 1 FROM biz_module m
        WHERE m.id = biz_knowledge_article.module_id
          AND m.is_deleted = 0
   );

UPDATE biz_knowledge_draft
   SET module_id = NULL
 WHERE module_id IS NOT NULL
   AND NOT EXISTS (
       SELECT 1 FROM biz_module m
        WHERE m.id = biz_knowledge_draft.module_id
          AND m.is_deleted = 0
   );

-- 轮次用例是执行快照：module 文本列已冻结模块名，失效 id 置空即可
UPDATE biz_test_run_case
   SET module_id = NULL
 WHERE module_id IS NOT NULL
   AND NOT EXISTS (
       SELECT 1 FROM biz_module m
        WHERE m.id = biz_test_run_case.module_id
          AND m.is_deleted = 0
   );

-- 节点级断言规则离了节点就没有生效范围，随节点软删
UPDATE biz_assertion_rule
   SET is_deleted = 1
 WHERE module_id IS NOT NULL
   AND is_deleted = 0
   AND NOT EXISTS (
       SELECT 1 FROM biz_module m
        WHERE m.id = biz_assertion_rule.module_id
          AND m.is_deleted = 0
          AND m.project_id = biz_assertion_rule.project_id
   );

-- 能力绑定是纯配置，悬挂行直接删除
DELETE FROM biz_module_ai_capability
 WHERE NOT EXISTS (
       SELECT 1 FROM biz_module m
        WHERE m.id = biz_module_ai_capability.module_id
          AND m.is_deleted = 0
   );
