-- =====================================================================
-- AITP 迁移 102：本地知识池（SAG2）元数据
--   biz_kb_pool  池别名/只读根目录/模态/状态/容量统计
--
-- 说明：
--   * 这里只存元数据，不含任何正文；正文在加密索引 pool-<id>.enc 内；
--   * root_path 为绝对路径，随池对象下发供本机设置页回显与编辑；密文文件名等内部路径不对外暴露；
--   * 池不区分项目（全局可见），因此没有 project_id 列。
-- =====================================================================

CREATE TABLE IF NOT EXISTS biz_kb_pool (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    name            TEXT    NOT NULL UNIQUE,
    root_path       TEXT    NOT NULL,
    modalities      TEXT    NOT NULL DEFAULT 'doc',
    enabled         INTEGER NOT NULL DEFAULT 0,
    state           TEXT    NOT NULL DEFAULT 'empty',
    doc_count       INTEGER NOT NULL DEFAULT 0,
    chunk_count     INTEGER NOT NULL DEFAULT 0,
    text_bytes      INTEGER NOT NULL DEFAULT 0,
    index_bytes     INTEGER NOT NULL DEFAULT 0,
    enc_file        TEXT    NOT NULL DEFAULT '',
    last_indexed_at TEXT,
    created_at      TEXT    NOT NULL,
    updated_at      TEXT    NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_kb_pool_enabled ON biz_kb_pool(enabled);
CREATE INDEX IF NOT EXISTS idx_kb_pool_state ON biz_kb_pool(state);
