"""本地知识池检索融合门禁（方案 §11 / §16 阶段 3）。

覆盖：问句切词、池内召回、与正式库的二次 RRF、来源标注（source=pool/relPath）、
同内容去重（正式库优先）、关池/清索引/换机三种「不引用池」的降级路径与提示文案。

    python backend/scripts/check_pool_fusion.py

纯离线：临时库 + 临时资料目录 + 临时索引目录 + 临时密钥库，不碰正式库与正式索引，
也不读正式库里已保存的加密口令（否则本机设过口令就会解不开默认口令建的索引）。
"""

from __future__ import annotations

import logging
import os
import pathlib
import sys
import tempfile
from typing import Any, cast

cast(Any, sys.stdout).reconfigure(encoding="utf-8", errors="replace")

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from aitp.common.secret_store import SecretStore, set_store  # noqa: E402
from aitp.db.connection import get_standalone_conn  # noqa: E402
from aitp.db.migrator import init_db  # noqa: E402
from aitp.repositories.pool_repo import PoolRepository  # noqa: E402
from aitp.services import lab_service, local_pool_index, pool_crypto, pool_search  # noqa: E402

_passed = 0
_failed = 0

QUESTION = "支付回调重复推送怎么保证幂等？"
BODY = "# 支付回调\n\n幂等要求：重复通知只处理一次，超时重试用同一笔订单号。"


def check(name: str, condition: bool, detail: str = "") -> None:
    global _passed, _failed
    if condition:
        _passed += 1
        print(f"[PASS] {name}")
    else:
        _failed += 1
        print(f"[FAIL] {name}  {detail}")


def sources_of(refs: list[dict[str, Any]]) -> list[str]:
    return [str(item.get("source") or "") for item in refs]


def test_terms() -> None:
    terms = pool_search.query_terms(QUESTION)
    check("问句切出 2-gram 词", "回调" in terms and "幂等" in terms, str(terms[:8]))
    check("切词数量有上限", len(terms) <= pool_search.MAX_TERMS, str(len(terms)))
    check("空问句不产生词", pool_search.query_terms("   ") == [])
    expression = pool_search._match_expression(["回调", "幂等"])
    check("FTS 表达式为前缀 OR", expression == '"回调"* OR "幂等"*', expression)


def test_fuse() -> None:
    formal = [{"id": 9, "title": "支付回调规范", "content": BODY, "category": "业务"}]
    duplicate = [{
        "source": "pool", "poolId": 1, "poolName": "研发规范", "relPath": "规范.md",
        "headingPath": "支付回调", "text": "支付回调 幂等要求：重复通知只处理一次，超时重试用同一笔订单号。",
        "origin": "doc", "rank": 1,
    }]
    fused = pool_search.fuse_with_formal(formal, duplicate, 5)
    check("同内容只保留一条", len(fused) == 1, str(len(fused)))
    check("重复时保留正式库那条", bool(fused) and fused[0]["source"] == "kb", str(fused))

    other = [{
        "source": "pool", "poolId": 1, "poolName": "研发规范", "relPath": "排障.md",
        "headingPath": "排查步骤", "text": "先查支付网关回调日志，再看订单状态机是否卡在待支付。",
        "origin": "doc", "rank": 1,
    }]
    fused = pool_search.fuse_with_formal(formal, other, 5)
    check("不同内容两条都保留", len(fused) == 2, str(len(fused)))
    check("同分时正式库排在前", fused[0]["source"] == "kb", str([r["source"] for r in fused]))
    check("池引用带可读标题", "排障.md" in str(fused[1].get("title")), str(fused[1].get("title")))

    check("超限按 limit 截断", len(pool_search.fuse_with_formal(formal, other, 1)) == 1)
    check("无问题时不产生提示", pool_search.warning_text([]) == "")


def test_retrieval(tmp: pathlib.Path, docs: pathlib.Path) -> None:
    local_pool_index.INDEX_DIR = tmp / "idx"
    local_pool_index.TMP_DIR = tmp / "idx" / "tmp"
    # 口令库指向临时目录：本机正式库里若存过自定义口令，不该影响这里的默认口令索引
    set_store(SecretStore(tmp / "secrets"))

    db_path = tmp / "fusion.db"
    init_db(db_path)
    conn = get_standalone_conn(db_path)
    repo = PoolRepository(conn)
    pool_id = repo.create(name="研发规范", root_path=str(docs), modalities="doc")
    stats = local_pool_index.index_pool(conn, repo.get(pool_id) or {})
    conn.commit()
    check("池索引建成", int(stats["chunkCount"]) > 0, str(stats))

    # 0) 总开关关：即使单池已启用，池也不参与（阶段 4 的设置项）
    repo.set_enabled(pool_id, True)
    conn.commit()
    _, refs, _, _ = lab_service.retrieve_knowledge_context(conn, QUESTION)
    check("总开关关闭时池不参与", sources_of(refs) == [], str(sources_of(refs)))
    pool_search.save_settings(conn, {"enabled": True})
    conn.commit()

    # 1) 关池：引用里不应出现池来源
    repo.set_enabled(pool_id, False)
    conn.commit()
    context, refs, error, warning = lab_service.retrieve_knowledge_context(conn, QUESTION)
    check("关池时无 pool 引用", sources_of(refs) == [], str(sources_of(refs)))
    check("关池时无提示", warning == "" and error == "", f"{warning}|{error}")

    # 2) 开池：引用带 source=pool 与池名/相对路径
    repo.set_enabled(pool_id, True)
    conn.commit()
    context, refs, error, warning = lab_service.retrieve_knowledge_context(conn, QUESTION)
    check("开池后召回池内容", bool(context) and "幂等" in context, context[:60])
    check("引用标注来源为 pool", sources_of(refs) == ["pool"], str(sources_of(refs)))
    ref = refs[0] if refs else {}
    check("池引用带池名与相对路径",
          ref.get("poolName") == "研发规范" and ref.get("relPath") == "规范.md", str(ref))
    check("池引用没有正式库条目 id", ref.get("articleId") is None, str(ref.get("articleId")))
    check("池引用标题可读", "规范.md" in str(ref.get("title")), str(ref.get("title")))
    check("池引用标记为 K1", ref.get("marker") == "K1", str(ref.get("marker")))
    check("内存库只缓存一份", pool_search.cached_count() == 1, str(pool_search.cached_count()))

    # 3) 清索引：跳过池，不报错
    local_pool_index.clear_pool_index(conn, pool_id)
    conn.commit()
    _, refs, error, warning = lab_service.retrieve_knowledge_context(conn, QUESTION)
    check("清索引后无 pool 引用", sources_of(refs) == [], str(sources_of(refs)))
    check("清索引不算检索失败", error == "", error)

    # 4) 换机：不抛异常，给出「索引属于另一台电脑」的提示
    local_pool_index.index_pool(conn, repo.get(pool_id) or {})
    conn.commit()
    original = os.environ.get(pool_crypto.MACHINE_ENV, "")
    os.environ[pool_crypto.MACHINE_ENV] = "another-machine-for-gate"
    pool_crypto.machine_hash.cache_clear()
    try:
        _, refs, error, warning = lab_service.retrieve_knowledge_context(conn, QUESTION)
    finally:
        if original:
            os.environ[pool_crypto.MACHINE_ENV] = original
        else:
            os.environ.pop(pool_crypto.MACHINE_ENV, None)
        pool_crypto.machine_hash.cache_clear()
    check("换机时降级为空引用而不是报错", refs == [] and error == "", f"{refs}|{error}")
    check("换机提示说明属于另一台电脑", "另一台电脑" in warning, warning)
    check("换机提示给出重建入口", "重新建立索引" in warning, warning)

    # 5) 恢复机器指纹后池重新可用（缓存按文件指纹分键，不受上一次失败影响）
    _, refs, _, warning = lab_service.retrieve_knowledge_context(conn, QUESTION)
    check("恢复后可再次引用池", sources_of(refs) == ["pool"] and warning == "",
          f"{sources_of(refs)}|{warning}")

    conn.close()
    check("释放缓存后归零", pool_search.release_all() >= 1 and pool_search.cached_count() == 0)


def main() -> int:
    logging.getLogger("pypdf").setLevel(logging.CRITICAL)
    tmp = pathlib.Path(tempfile.mkdtemp())
    docs = tmp / "docs"
    docs.mkdir()
    (docs / "规范.md").write_text(BODY, encoding="utf-8")
    (docs / "排障.txt").write_text("先查支付网关回调日志，再看订单状态机。", encoding="utf-8")

    test_terms()
    test_fuse()
    try:
        test_retrieval(tmp, docs)
    finally:
        pool_search.release_all()

    print(f"\n通过 {_passed} 项，失败 {_failed} 项")
    return 0 if _failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
