"""本地知识池索引加密门禁（方案 §17 第 8–10 条）。

覆盖：往返、密文无明文、错口令、篡改、换机、格式错误、内存库可用、
口令存储、文件落盘只有密文。

    python backend/scripts/check_pool_crypto.py

纯离线：不启服务、不碰正式库，全部在临时目录里跑。
"""

from __future__ import annotations

import os
import pathlib
import sqlite3
import sys
import tempfile
from typing import Any, cast

cast(Any, sys.stdout).reconfigure(encoding="utf-8", errors="replace")

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from aitp.common import secret_store  # noqa: E402
from aitp.services import pool_crypto  # noqa: E402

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


def build_sample_db(path: pathlib.Path) -> bytes:
    """造一个带 FTS5 的明文库并序列化，模拟真实索引。"""
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE pool_chunk (id INTEGER PRIMARY KEY, text TEXT, origin TEXT)")
    conn.execute("CREATE VIRTUAL TABLE pool_chunk_fts USING fts5(text)")
    conn.execute(
        "INSERT INTO pool_chunk (text, origin) VALUES (?, ?)",
        ("支付回调幂等：重复通知只处理一次", "doc"),
    )
    conn.execute("INSERT INTO pool_chunk_fts (text) VALUES (?)", ("支付回调幂等",))
    conn.commit()
    blob = conn.serialize()
    conn.close()
    return blob


def main() -> int:
    plain = build_sample_db(pathlib.Path(tempfile.mkdtemp()) / "index.db")
    check("样本库可序列化", plain.startswith(b"SQLite format 3"))

    # 1) 往返
    blob = pool_crypto.encrypt_bytes(plain)
    check("密文带 AITP 魔数", pool_crypto.is_pool_index(blob), blob[:8].hex())
    check("解密后与原库一致", pool_crypto.decrypt_bytes(blob) == plain)

    # 2) 密文不含明文特征
    check("密文不含 SQLite 文件头", b"SQLite format 3" not in blob)
    check("密文不含原始中文", "支付回调幂等".encode("utf-8") not in blob)
    check("密文与原库长度不同", len(blob) != len(plain))

    # 3) 错口令
    try:
        pool_crypto.decrypt_bytes(blob, "wrong-passphrase")
        check("错口令必须失败", False, "未抛异常")
    except pool_crypto.DecryptFailed:
        check("错口令抛 DecryptFailed", True)
    except pool_crypto.PoolCryptoError as exc:
        check("错口令抛 DecryptFailed", False, type(exc).__name__)

    # 4) 篡改 1 字节
    tampered = bytearray(blob)
    tampered[-1] ^= 0x01
    try:
        pool_crypto.decrypt_bytes(bytes(tampered))
        check("篡改必须失败", False, "未抛异常")
    except pool_crypto.DecryptFailed:
        check("篡改抛 DecryptFailed", True)
    except pool_crypto.PoolCryptoError as exc:
        check("篡改抛 DecryptFailed", False, type(exc).__name__)

    # 5) 换机（机器指纹变化）
    pool_crypto.machine_hash.cache_clear()
    os.environ[pool_crypto.MACHINE_ENV] = "another-machine-guid"
    try:
        pool_crypto.decrypt_bytes(blob)
        check("换机必须失败", False, "未抛异常")
    except pool_crypto.MachineMismatch:
        check("换机抛 MachineMismatch", True)
    finally:
        os.environ.pop(pool_crypto.MACHINE_ENV, None)
        pool_crypto.machine_hash.cache_clear()
    check("恢复本机指纹后可解密", pool_crypto.decrypt_bytes(blob) == plain)

    # 6) 格式错误
    for name, payload in (("非池文件", b"not-a-pool-file" * 8), ("空文件", b"")):
        try:
            pool_crypto.decrypt_bytes(payload)
            check(f"{name}必须失败", False, "未抛异常")
        except pool_crypto.IndexFormatError:
            check(f"{name}抛 IndexFormatError", True)
        except pool_crypto.PoolCryptoError as exc:
            check(f"{name}抛 IndexFormatError", False, type(exc).__name__)

    bad_version = bytearray(blob)
    bad_version[len(pool_crypto.MAGIC)] = 99
    try:
        pool_crypto.decrypt_bytes(bytes(bad_version))
        check("版本不支持必须失败", False, "未抛异常")
    except pool_crypto.IndexFormatError:
        check("版本不支持抛 IndexFormatError", True)

    # 7) 内存库可用（Python 3.11+）
    check("支持内存反序列化", pool_crypto.supports_memory_db())
    conn = pool_crypto.open_memory_db(blob)
    row = conn.execute("SELECT text, origin FROM pool_chunk").fetchone()
    check("内存库可读回正文", row is not None and row["origin"] == "doc", str(row))
    fts_count = conn.execute(
        "SELECT COUNT(*) FROM pool_chunk_fts WHERE pool_chunk_fts MATCH ?", ("支付回调幂等",)
    ).fetchone()[0]
    check("内存库 FTS5 可用", int(fts_count) > 0, str(fts_count))
    conn.close()

    # 8) 文件落盘只有密文
    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = pathlib.Path(tmp)
        src = tmp_dir / "index.db"
        dst = tmp_dir / "pool-1.enc"
        src.write_bytes(plain)
        size = pool_crypto.encrypt_file(src, dst)
        check("加密文件大小与返回一致", dst.stat().st_size == size)
        files = sorted(p.name for p in tmp_dir.iterdir())
        check("目录里只有密文与源文件", files == ["index.db", "pool-1.enc"], str(files))
        check("密文文件可解密", pool_crypto.decrypt_bytes(dst.read_bytes()) == plain)
        src.unlink()
        check("删除源文件后仍可解密", pool_crypto.decrypt_bytes(dst.read_bytes()) == plain)

    # 9) 口令存储（用临时目录的 SecretStore，不碰正式 secrets）
    with tempfile.TemporaryDirectory() as tmp:
        store = secret_store.default_store(pathlib.Path(tmp))
        check("默认无口令时用 AITP", pool_crypto.resolve_passphrase(store=store) == "AITP")
        check("默认口令风险标记", pool_crypto.uses_default_passphrase(store) is True)
        pool_crypto.store_passphrase("my-strong-pass", store)
        check("口令写入后可读回", pool_crypto.resolve_passphrase(store=store) == "my-strong-pass")
        check("自定义口令后风险标记消失", pool_crypto.uses_default_passphrase(store) is False)
        check("显式传入优先于存储", pool_crypto.resolve_passphrase("inline", store) == "inline")
        pool_crypto.clear_passphrase(store)
        check("清除后回到默认口令", pool_crypto.resolve_passphrase(store=store) == "AITP")

    # 9) 失败提示文案（换机友好度）
    machine_info = pool_crypto.describe_error(pool_crypto.MachineMismatch("x"), "测试规范")
    check("换机提示 code 正确", machine_info["code"] == "machine_mismatch", str(machine_info["code"]))
    check("换机提示带池名", "测试规范" in str(machine_info["title"]), str(machine_info["title"]))
    machine_text = str(machine_info["title"]) + str(machine_info["detail"])
    check("换机提示说明不是数据损坏", "不是数据损坏" in machine_text)
    check("换机提示说明口令没问题", "口令也没有问题" in machine_text)
    check("换机提示说明原目录未改动", "原目录" in machine_text)
    check("换机提示给出三步操作", len(machine_info["steps"]) == 3, str(machine_info["steps"]))
    check(
        "换机提示主操作是重建",
        machine_info["primaryAction"] == {"key": "reindex", "label": "重新建立索引"},
        str(machine_info["primaryAction"]),
    )
    check("换机提示可关闭", machine_info["dismissible"] is True)

    decrypt_info = pool_crypto.describe_error(pool_crypto.DecryptFailed("x"))
    check("口令错提示 code 正确", decrypt_info["code"] == "decrypt_failed")
    check("口令错提示主操作是重试口令", decrypt_info["primaryAction"]["key"] == "retry_passphrase")
    check("口令错提示含重建兜底", "重新建立索引" in str(decrypt_info["steps"]))

    format_info = pool_crypto.describe_error(pool_crypto.IndexFormatError("x"))
    check("格式错提示 code 正确", format_info["code"] == "index_format_error")
    check("格式错提示说明资料不删", "资料不会被删除" in str(format_info["detail"]))

    forbidden = ("GCM", "InvalidTag", "Traceback", "sqlite", "pbkdf2", "None")
    shown = " ".join(
        str(info.get(key, ""))
        for info in (machine_info, decrypt_info, format_info)
        for key in ("title", "detail", "steps")
    )
    leaked = [word for word in forbidden if word in shown]
    check("提示文案不含技术黑话", not leaked, str(leaked))

    print(f"\n通过 {_passed} 项，失败 {_failed} 项")
    return 0 if _failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
