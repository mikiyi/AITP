"""本地知识池运行状态门禁（方案 §10.3 / §16 阶段 4）。

覆盖：常驻内存卡片的三条口径文案、加载后数字与索引大小一致、释放后归零、
单池超 1 GB 拒载、未建索引拒载、释放全部、设置项读写与「图片需本地视觉模型」校验。

    python backend/scripts/check_pool_runtime.py

纯离线：临时库 + 临时资料目录 + 临时索引目录 + 临时密钥库，不碰正式服务与正式索引。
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

from aitp.app import create_app  # noqa: E402
from aitp.common.secret_store import SecretStore, set_store  # noqa: E402
from aitp.config import AppConfig  # noqa: E402
from aitp.db.connection import get_standalone_conn  # noqa: E402
from aitp.db.migrator import init_db  # noqa: E402
from aitp.errors import ErrorCode  # noqa: E402
from aitp.repositories.pool_repo import PoolRepository  # noqa: E402
from aitp.services import local_pool_index, pool_search  # noqa: E402

POOLS = "/api/v1/knowledge/pools"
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


def call(client: Any, method: str, path: str,
         payload: dict[str, Any] | None = None) -> dict[str, Any]:
    resp = client.open(path, method=method, json=payload)
    data = resp.get_json(silent=True)
    return cast(dict[str, Any], data) if isinstance(data, dict) else {"code": -1, "data": None}


def build_client(tmp: pathlib.Path) -> Any:
    db_path = tmp / "runtime.db"
    init_db(db_path)
    cfg = AppConfig(
        host="127.0.0.1",
        port=18763,
        debug=False,
        db_path=db_path,
        log_path=tmp / "runtime.log",
        deploy_log_path=tmp / "runtime-deploy.log",
        secret_key_path=tmp / ".secret_key",
        prompts_dir=ROOT / "backend" / "prompts",
        static_dir=ROOT / "backend" / "aitp" / "static",
    )
    return create_app(cfg).test_client()


def test_frontend_copy() -> None:
    view = (ROOT / "frontend" / "src" / "views" / "settings" / "KnowledgeSettingsView.vue")
    text = view.read_text(encoding="utf-8")
    check("卡片写明「常驻内存」", "常驻内存" in text)
    check("卡片写明「不会自动释放」", "不会自动释放" in text)
    check("卡片写明「可手动释放」", "可手动释放" in text)
    check("卡片给出 1 GB 单池上限", "1 GB" in text)
    check("卡片给出 15 分钟空闲释放", "15 分钟" in text)


def test_api(tmp: pathlib.Path, docs: pathlib.Path) -> None:
    client = build_client(tmp)

    status = call(client, "GET", f"{POOLS}/runtime").get("data") or {}
    check("运行状态初始为 0", status.get("residentBytes") == 0 and status.get("residentPools") == 0,
          str(status))
    check("单池上限为 1 GB", status.get("singlePoolLimitBytes") == 1024 ** 3, str(status))
    check("空闲释放为 15 分钟", status.get("idleReleaseSeconds") == 900, str(status))
    check("总常驻上限不超过 2 GB",
          0 < int(status.get("limitBytes") or 0) <= 2 * 1024 ** 3, str(status.get("limitBytes")))

    created = call(client, "POST", POOLS, {"name": "运行池", "rootPath": str(docs)})["data"]
    pool_id = int(created["id"])
    not_ready = call(client, "POST", f"{POOLS}/{pool_id}/load")
    check("未建索引时拒载并说明原因",
          not_ready.get("code") == ErrorCode.PARAM_ERROR and "可用索引" in str(not_ready.get("message")),
          str(not_ready)[:160])

    indexed = call(client, "POST", f"{POOLS}/{pool_id}/index")
    check("建索引接口返回 indexing", (indexed.get("data") or {}).get("state") == "indexing")
    for _ in range(150):
        items = (call(client, "GET", POOLS).get("data") or {}).get("items") or []
        if (items[0] if items else {}).get("state") == "ready":
            break
        import time as _time
        _time.sleep(0.2)
    enc = local_pool_index.INDEX_DIR / f"pool-{pool_id}.enc"
    check("索引密文已落盘", enc.is_file(), str(enc))
    size = enc.stat().st_size

    loaded = call(client, "POST", f"{POOLS}/{pool_id}/load")
    data = loaded.get("data") or {}
    check("加载成功", loaded.get("code") == ErrorCode.SUCCESS, str(loaded)[:160])
    check("加载占用与索引大小一致（±10%）",
          abs(int(data.get("bytes") or 0) - size) <= max(1, int(size * 0.1)),
          f"{data.get('bytes')} vs {size}")
    runtime = data.get("runtime") or {}
    check("运行状态累加常驻字节",
          int(runtime.get("residentBytes") or 0) == int(data.get("bytes") or 0), str(runtime))
    check("运行状态列出池名", any(item.get("poolName") == "运行池"
                              for item in runtime.get("items") or []), str(runtime.get("items")))

    released = call(client, "POST", f"{POOLS}/{pool_id}/release").get("data") or {}
    check("释放后归零", released.get("residentBytes") == 0
          and int(released.get("freedBytes") or 0) == int(data.get("bytes") or 0), str(released))

    # 单池超限：把上限临时改小，验证「解密前拦截 + 明确提示」
    original_limit = pool_search.MAX_POOL_BYTES
    pool_search.MAX_POOL_BYTES = 1
    try:
        too_large = call(client, "POST", f"{POOLS}/{pool_id}/load")
    finally:
        pool_search.MAX_POOL_BYTES = original_limit
    check("超单池上限拒载", too_large.get("code") == ErrorCode.PARAM_ERROR, str(too_large)[:160])
    check("超限提示给出上限与拆分建议",
          "上限" in str(too_large.get("message")) and "拆分" in str(too_large.get("message")),
          str(too_large.get("message")))
    check("拒载后没有常驻占用",
          ((call(client, "GET", f"{POOLS}/runtime").get("data") or {}).get("residentBytes")) == 0)

    call(client, "POST", f"{POOLS}/{pool_id}/load")
    cleared = call(client, "POST", f"{POOLS}/release-all").get("data") or {}
    check("一键释放生效", int(cleared.get("released") or 0) >= 1
          and int((cleared.get("runtime") or {}).get("residentBytes") or 0) == 0, str(cleared))

    settings = call(client, "GET", f"{POOLS}/settings").get("data") or {}
    conf = settings.get("settings") or {}
    check("设置项默认：总开关关、文档勾、图片不勾",
          conf.get("enabled") is False and conf.get("docs") is True
          and conf.get("images") is False, str(conf))
    check("隔离环境检测不到本地视觉模型", settings.get("visionAvailable") is False, str(settings))
    check("本机 OCR 可用", settings.get("ocrAvailable") is True, str(settings))
    check("图片索引能力为 ocr 档", settings.get("imageMode") == "ocr", str(settings.get("imageMode")))

    # 只有 OCR 与视觉都没有时才拒绝勾图片：把 OCR 探测临时关掉模拟「两种能力都缺」
    from aitp.services import pool_image

    original_ocr = pool_image.ocr_available
    pool_image.ocr_available = lambda: False
    try:
        blocked = call(client, "PUT", f"{POOLS}/settings", {"settings": {"images": True}})
    finally:
        pool_image.ocr_available = original_ocr
    check("OCR 与视觉模型都没有时禁止勾图片",
          blocked.get("code") == ErrorCode.PARAM_ERROR and "视觉模型" in str(blocked.get("message")),
          str(blocked)[:160])

    # 有 OCR 就允许勾图片：文字截图不依赖视觉模型
    allowed = call(client, "PUT", f"{POOLS}/settings", {"settings": {"images": True}})
    check("有 OCR 时允许勾图片",
          (allowed.get("data") or {}).get("settings", {}).get("images") is True,
          str(allowed)[:160])
    call(client, "PUT", f"{POOLS}/settings", {"settings": {"images": False}})

    saved = call(client, "PUT", f"{POOLS}/settings",
                 {"settings": {"enabled": True, "docs": True, "answer_hybrid": False}})
    check("保存设置项成功",
          (saved.get("data") or {}).get("settings", {}).get("enabled") is True, str(saved)[:160])
    again = (call(client, "GET", f"{POOLS}/settings").get("data") or {}).get("settings") or {}
    check("设置项回读一致", again.get("enabled") is True and again.get("answer_hybrid") is False,
          str(again))


def main() -> int:
    logging.getLogger("pypdf").setLevel(logging.CRITICAL)
    tmp = pathlib.Path(tempfile.mkdtemp())
    docs = tmp / "docs"
    docs.mkdir()
    (docs / "说明.md").write_text("# 运行状态\n\n常驻内存按索引文件大小计算。", encoding="utf-8")
    local_pool_index.INDEX_DIR = tmp / "idx"
    local_pool_index.TMP_DIR = tmp / "idx" / "tmp"
    set_store(SecretStore(tmp / "secrets"))

    test_frontend_copy()
    try:
        test_api(tmp, docs)
    finally:
        pool_search.release_all()

    # 迁移后的临时库不该留下正式库痕迹
    db_path = tmp / "runtime.db"
    conn = get_standalone_conn(db_path)
    repo = PoolRepository(conn)
    check("临时库里的池可正常读取", repo.get_by_name("运行池") is not None)
    conn.close()

    print(f"\n通过 {_passed} 项，失败 {_failed} 项")
    return 0 if _failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
