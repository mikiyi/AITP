-- =====================================================================
-- AITP 迁移 100：流水线评审状态联动 + 旧版评审条目重建
--   1) 评审通过/驳回后运行主状态同步翻转：awaiting_review → approved /
--      rejected，运行历史、详情页与状态筛选不再停留在「待审核」；
--   2) 旧版解析把表格每个单元格都切成一条意见（「序号」「维度」各成一条），
--      可读性差。未被人工判定过的 review_items / open_questions /
--      acceptance_criteria 清掉，下次读取按新版「整行一条」的解析规则重算；
--      已有人工判定或人工补充的面板原样保留，不覆盖用户结论。
-- =====================================================================

UPDATE biz_ai_pipeline_run
SET status = 'approved'
WHERE status = 'awaiting_review' AND review_status = 'approved';

UPDATE biz_ai_pipeline_run
SET status = 'rejected'
WHERE status = 'awaiting_review' AND review_status = 'rejected';

DELETE FROM biz_ai_pipeline_artifact
WHERE artifact_type = 'review_items'
  AND json_valid(payload_json)
  AND NOT EXISTS (
      SELECT 1
      FROM json_each(json_extract(payload_json, '$.rows')) AS entry
      WHERE COALESCE(json_extract(entry.value, '$.decision'), 'pending') <> 'pending'
         OR TRIM(COALESCE(json_extract(entry.value, '$.note'), '')) <> ''
  );

DELETE FROM biz_ai_pipeline_artifact
WHERE artifact_type = 'open_questions'
  AND json_valid(payload_json)
  AND NOT EXISTS (
      SELECT 1
      FROM json_each(json_extract(payload_json, '$.rows')) AS entry
      WHERE COALESCE(json_extract(entry.value, '$.status'), 'pending') <> 'pending'
         OR TRIM(COALESCE(json_extract(entry.value, '$.answer'), '')) <> ''
         OR COALESCE(json_extract(entry.value, '$.source'), 'ai') = 'manual'
         OR COALESCE(json_extract(entry.value, '$.synced'), 0) <> 0
  );

DELETE FROM biz_ai_pipeline_artifact
WHERE artifact_type = 'acceptance_criteria'
  AND json_valid(payload_json)
  AND NOT EXISTS (
      SELECT 1
      FROM json_each(json_extract(payload_json, '$.rows')) AS entry
      WHERE COALESCE(json_extract(entry.value, '$.source'), 'ai') = 'manual'
         OR COALESCE(json_extract(entry.value, '$.synced'), 0) <> 0
         OR COALESCE(json_extract(entry.value, '$.checked'), 0) <>
            (CASE WHEN COALESCE(json_extract(entry.value, '$.alreadyCovered'), 0)
                  THEN 0 ELSE 1 END)
  );
