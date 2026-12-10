"""本地知识池外发闸门（方案 §12 / §16 阶段 6）。

覆盖：`local_only` 下云端模型拿不到任何池正文（宁可不引用）、`masked_text` 下只给脱敏文本、
本机模型照常拿原文、图片块在脱敏档一律过滤、引用标题/相对路径同样脱敏、
提示文案说明「原文未外发」且不回显原文。

    python backend/scripts/check_pool_egress.py

纯离线：临时库 + 临时资料目录 + 临时索引目录 + 临时密钥库。
"""

from __future__ import annotations

import logging
import pathlib
import sys
import tempfile
from typing import Any, cast

cast(Any, sys.stdout).reconfigure(encoding="utf-8", errors="replace")

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from aitp.common.constants import EGRESS_NONE, EGRESS_THIRD_PARTY  # noqa: E402
from aitp.common.secret_store import SecretStore, set_store  # noqa: E402
from aitp.db.connection import get_standalone_conn  # noqa: E402
from aitp.db.migrator import init_db  # noqa: E402
from aitp.repositories.pool_repo import PoolRepository  # noqa: E402
from aitp.services import lab_service, local_pool_index, pool_search  # noqa: E402

PHONE = "13800138000"
MAIL = "ops@example.com"
BODY = (
    "# 支付回调\n\n幂等要求：重复通知只处理一次，超时重试用同一笔订单号。\n\n"
    f"值班联系人电话 {PHONE}，邮箱 {MAIL}。\n"
)
QUESTION = "支付回调重复推送怎么保证幂等？"

_passed = 0
_failed = 0


def check(name: str, condition: bool, detail: str = "") -> None:
    global _passed, _failed
    if condition:
        _passed += 1
        print(f"[PASS] {name}")
    else:
        _failed += 1
        print(f"[FAIL] {name}  {detail}")


def test_mask_rows() -> None:
    rows = [
        {"source": "pool", "poolId": 1, "poolName": "研发", "relPath": f"{PHONE}.md",
         "headingPath": "联系人", "text": f"电话 {PHONE}", "origin": "doc", "rank": 1},
        {"source": "pool", "poolId": 1, "poolName": "研发", "relPath": "图.png",
         "headingPath": "截图", "text": "截图里的文字", "origin": "image", "rank": 2},
    ]
    masked, hits = pool_search.mask_rows(rows)
    check("图片块在脱敏档一律过滤", len(masked) == 1, str([r["relPath"] for r in masked]))
    row = masked[0]
    check("正文手机号被脱敏", PHONE not in row["text"], row["text"])
    check("相对路径同样脱敏", PHONE not in str(row["relPath"]), str(row["relPath"]))
    check("命中数不少于 2 处", hits >= 2, str(hits))
    check("脱敏行仍保留原字段", row["source"] == "pool" and row["poolId"] == 1, str(row))


def test_gate(conn: Any) -> None:
    # 1) 本机模型：原文照给
    context, refs, error, warning = lab_service.retrieve_knowledge_context(
        conn, QUESTION, egress=EGRESS_NONE)
    check("本机模型可用池原文", "pool" in [ref.get("source") for ref in refs] and PHONE in context,
          context[:80])
    check("本机模型无外发提示", warning == "" and error == "", f"{warning}|{error}")

    # 2) local_only + 云端：剔除池，提示不外发
    pool_search.save_settings(conn, {"egress_masked": False})
    conn.commit()
    context, refs, _, warning = lab_service.retrieve_knowledge_context(
        conn, QUESTION, egress=EGRESS_THIRD_PARTY)
    check("不外发时云端拿不到池正文", PHONE not in context and MAIL not in context, context[:80])
    check("不外发时不产生池引用", refs == [], str(refs))
    check("不外发提示说明原因与改法",
          "不外发" in warning and "外发方式" in warning, warning)
    check("不外发提示不泄露正文", PHONE not in warning, warning)

    # 3) masked_text + 云端：只给脱敏文本
    pool_search.save_settings(conn, {"egress_masked": True})
    conn.commit()
    context, refs, _, warning = lab_service.retrieve_knowledge_context(
        conn, QUESTION, egress=EGRESS_THIRD_PARTY)
    check("脱敏档云端仍可用池内容", "幂等" in context, context[:80])
    check("脱敏档引用仍标 pool", [ref.get("source") for ref in refs] == ["pool"], str(refs))
    check("脱敏档正文不含手机号", PHONE not in context, context[:120])
    check("脱敏档正文不含邮箱", MAIL not in context, context[:120])
    check("脱敏档正文保留业务信息", "幂等" in context and "支付回调" in context, context[:80])
    check("脱敏提示说明原文未外发",
          "脱敏" in warning and "原文未外发" in warning, warning)
    check("脱敏提示不暴露原文", PHONE not in warning and MAIL not in warning, warning)
    check("引用标题同样脱敏",
          all(PHONE not in str(ref.get("title") or "") for ref in refs), str(refs))

    # 4) 关池/关总开关时闸门不影响正式库：检索结果为空但不报错
    pool_search.save_settings(conn, {"enabled": False, "egress_masked": True})
    conn.commit()
    _, refs, error, warning = lab_service.retrieve_knowledge_context(
        conn, QUESTION, egress=EGRESS_THIRD_PARTY)
    check("关总开关时不产生池引用与提示", refs == [] and warning == "" and error == "",
          f"{refs}|{warning}|{error}")


def main() -> int:
    logging.getLogger("pypdf").setLevel(logging.CRITICAL)
    tmp = pathlib.Path(tempfile.mkdtemp())
    docs = tmp / "docs"
    docs.mkdir()
    (docs / "规范.md").write_text(BODY, encoding="utf-8")
    local_pool_index.INDEX_DIR = tmp / "idx"
    local_pool_index.TMP_DIR = tmp / "idx" / "tmp"
    set_store(SecretStore(tmp / "secrets"))

    db_path = tmp / "egress.db"
    init_db(db_path)
    conn = get_standalone_conn(db_path)
    repo = PoolRepository(conn)
    pool_id = repo.create(name="研发", root_path=str(docs), modalities="doc")
    repo.set_enabled(pool_id, True)
    local_pool_index.index_pool(conn, repo.get(pool_id) or {})
    pool_search.save_settings(conn, {"enabled": True, "docs": True,
                                     "answer_kb": True, "answer_hybrid": True})
    conn.commit()

    test_mask_rows()
    try:
        test_gate(conn)
    finally:
        pool_search.release_all()
        conn.close()

    print(f"\n通过 {_passed} 项，失败 {_failed} 项")
    return 0 if _failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
