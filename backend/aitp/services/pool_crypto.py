"""本地知识池索引加密（整库 AES-256-GCM + 机器绑定）。

设计口径（对应方案 §9）：

* **整库加密**：索引先建成明文 SQLite，再整体加密成 `pool-<id>.enc`，
  磁盘上不留明文副本；检索时解密后用 ``sqlite3.Connection.deserialize``
  装进内存库，FTS5 与向量检索代码无需改动；
* **密钥绑定本机**：``PBKDF2(口令 | MachineGuid)``，换电脑或换 Windows 用户后
  即使口令相同也解不开，只能重建索引——这是刻意的，不是缺陷；
* **口令持久化**：走现有 ``SecretStore``（Windows 为 DPAPI），绝不写进 sys_config；
* **失败不降级**：解密失败一律抛异常，禁止回退明文、禁止自动重建。

文件格式（大端直排）：

    MAGIC(8) | VER(1) | SALT(32) | MACHINE_HASH(16) | NONCE(12) | 密文+认证标签

``MACHINE_HASH`` 用于区分「换了电脑」与「口令输错」两种失败，
它只是指纹哈希，不可逆，放在密文头部不构成泄露。
"""

from __future__ import annotations

import hashlib
import os
import sqlite3
from functools import lru_cache
from pathlib import Path
from typing import Any

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from ..common.secret_store import SecretStore, atomic_write_bytes, get_store

#: 文件魔数：用于快速判断「这是不是 AITP 知识池索引」
MAGIC = b"AITPPOOL"
#: 当前格式版本
VERSION = 1
SALT_BYTES = 32
MACHINE_BYTES = 16
NONCE_BYTES = 12
TAG_BYTES = 16
#: PBKDF2 迭代次数：20 万次约 0.15s，只在加载时算一次
PBKDF2_ITERATIONS = 200_000
#: 默认口令：满足「开箱可用」，但只防误拷贝，UI 必须常驻风险提示
DEFAULT_PASSPHRASE = "AITP"
#: 口令在 SecretStore 里的引用键
PASSPHRASE_REF = "kb_pool:passphrase"
#: 测试/CI 覆盖机器指纹的环境变量，正常运行不要设置
MACHINE_ENV = "AITP_POOL_MACHINE_ID"

_HEADER_LEN = len(MAGIC) + 1 + SALT_BYTES + MACHINE_BYTES
_OFF_VERSION = len(MAGIC)
_OFF_SALT = _OFF_VERSION + 1
_OFF_MACHINE = _OFF_SALT + SALT_BYTES


class PoolCryptoError(Exception):
    """知识池索引加解密失败基类。

    ``code`` 供接口层直接透传给前端做分支处理，
    页面文案统一由 :func:`describe_error` 生成，避免各处自己拼文案。
    """

    code = "pool_crypto_error"
    title = "知识池索引不可用"


class IndexFormatError(PoolCryptoError):
    """不是池索引文件，或版本不受支持、内容被截断。"""

    code = "index_format_error"
    title = "索引文件不可用"


class MachineMismatch(PoolCryptoError):
    """机器指纹不匹配：索引来自其他电脑或用户，只能重建。"""

    code = "machine_mismatch"
    title = "这份索引属于另一台电脑"


class DecryptFailed(PoolCryptoError):
    """口令不正确，或密文被篡改（GCM 认证失败无法区分二者）。"""

    code = "decrypt_failed"
    title = "索引无法解密"


#: 页面可直接渲染的提示结构
PoolErrorInfo = dict[str, Any]


def describe_error(exc: BaseException, pool_name: str = "") -> PoolErrorInfo:
    """把加密失败翻译成面向用户的提示，换机场景要明确「不是坏了」。

    返回结构固定，前端按 ``code`` 分支、直接渲染 ``title/detail/steps``，
    避免各页面自行拼文案造成口径不一致。

    :param exc: 加解密抛出的异常
    :param pool_name: 池别名，用于把提示定位到具体池
    :return: ``code/title/detail/steps/primaryAction/secondaryAction`` 等
    """
    label = f"「{pool_name}」" if pool_name else "本地知识池"

    if isinstance(exc, MachineMismatch):
        return {
            "code": exc.code,
            "title": f"{label}的索引属于另一台电脑",
            "detail": (
                "索引会与创建它的电脑绑定，用于防止资料被随意外拷。"
                "换电脑、重装系统或更换 Windows 账户后，旧索引无法解密——"
                "这不是数据损坏，你输入的口令也没有问题，旧电脑上的原目录和资料都没有被改动。"
            ),
            "steps": [
                "确认存放这些资料的本地目录在新的电脑上可以正常打开",
                "在「本地知识池」里重新挂载该目录，点击「重新建立索引」",
                "新索引建好后，可以删除旧索引文件释放磁盘空间",
            ],
            "primaryAction": {"key": "reindex", "label": "重新建立索引"},
            "secondaryAction": {"key": "delete_index", "label": "删除旧索引"},
            "dismissible": True,
        }

    if isinstance(exc, DecryptFailed):
        return {
            "code": exc.code,
            "title": f"{label}无法解密",
            "detail": (
                "可能是加密口令不正确，也可能是索引文件被改动或损坏。"
                "请先重新输入口令；如果确认口令无误，说明文件已损坏，需要重建索引。"
            ),
            "steps": [
                "重新输入加密口令后再试一次",
                "仍失败则点击「重新建立索引」，原目录中的资料不受影响",
            ],
            "primaryAction": {"key": "retry_passphrase", "label": "重试口令"},
            "secondaryAction": {"key": "reindex", "label": "重新建立索引"},
            "dismissible": True,
        }

    if isinstance(exc, IndexFormatError):
        return {
            "code": exc.code,
            "title": f"{label}的索引文件不可用",
            "detail": (
                "该文件不是有效的知识池索引，可能被截断、被其他程序覆盖，"
                "或是旧版本遗留的格式。重建索引即可恢复，原始资料不会被删除。"
            ),
            "steps": [
                "点击「重新建立索引」",
                "建好后可删除损坏的旧索引文件",
            ],
            "primaryAction": {"key": "reindex", "label": "重新建立索引"},
            "secondaryAction": {"key": "delete_index", "label": "删除旧索引"},
            "dismissible": True,
        }

    return {
        "code": getattr(exc, "code", "pool_crypto_error"),
        "title": getattr(exc, "title", "知识池索引不可用"),
        "detail": "索引处理失败，请重建索引；原始资料不受影响。",
        "steps": ["点击「重新建立索引」"],
        "primaryAction": {"key": "reindex", "label": "重新建立索引"},
        "secondaryAction": {"key": "dismiss", "label": "暂不处理"},
        "dismissible": True,
    }


def machine_fingerprint() -> str:
    """本机指纹：优先 Windows MachineGuid，其余平台用主机名+用户名兜底。"""
    override = os.environ.get(MACHINE_ENV, "").strip()
    if override:
        return override
    if os.name == "nt":
        try:
            import winreg

            with winreg.OpenKey(
                winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Cryptography"
            ) as key:
                guid, _ = winreg.QueryValueEx(key, "MachineGuid")
                if guid:
                    return str(guid)
        except OSError:
            pass
    import getpass
    import socket

    try:
        user = getpass.getuser()
    except (KeyError, OSError):
        user = ""
    return f"{socket.gethostname()}|{user}"


@lru_cache(maxsize=1)
def machine_hash() -> bytes:
    """机器指纹的短哈希，写进密文头部用于诊断失败原因。"""
    digest = hashlib.sha256(machine_fingerprint().encode("utf-8")).digest()
    return digest[:MACHINE_BYTES]


def derive_key(passphrase: str, salt: bytes) -> bytes:
    """PBKDF2-HMAC-SHA256 派生 32 字节密钥；口令与机器指纹一起参与。"""
    material = f"{passphrase}|{machine_fingerprint()}".encode("utf-8")
    return hashlib.pbkdf2_hmac("sha256", material, salt, PBKDF2_ITERATIONS, dklen=32)


def is_pool_index(blob: bytes) -> bool:
    """判断字节流是否为池索引（只看魔数，不做解密）。"""
    return len(blob) >= _HEADER_LEN + NONCE_BYTES + TAG_BYTES and blob.startswith(MAGIC)


def encrypt_bytes(plain: bytes, passphrase: str = DEFAULT_PASSPHRASE) -> bytes:
    """整库加密：返回「头部 + nonce + 密文（含认证标签）」。"""
    salt = os.urandom(SALT_BYTES)
    nonce = os.urandom(NONCE_BYTES)
    header = MAGIC + bytes([VERSION]) + salt + machine_hash()
    key = derive_key(passphrase, salt)
    sealed = AESGCM(key).encrypt(nonce, plain, header)
    return header + nonce + sealed


def decrypt_bytes(blob: bytes, passphrase: str = DEFAULT_PASSPHRASE) -> bytes:
    """整库解密；三类失败抛不同异常，便于页面给出准确文案。

    :raises IndexFormatError: 不是池索引文件 / 版本不支持 / 内容被截断
    :raises MachineMismatch: 机器指纹不匹配（换电脑或换用户）
    :raises DecryptFailed: 口令错误或密文被篡改
    """
    if len(blob) < _HEADER_LEN + NONCE_BYTES + TAG_BYTES or not blob.startswith(MAGIC):
        raise IndexFormatError("不是 AITP 知识池索引文件")
    version = blob[_OFF_VERSION]
    if version != VERSION:
        raise IndexFormatError(f"索引版本 {version} 不受支持，请重建索引")
    stored_machine = blob[_OFF_MACHINE:_OFF_MACHINE + MACHINE_BYTES]
    if stored_machine != machine_hash():
        raise MachineMismatch("检测到索引来自其他电脑或用户，无法解密，需重建索引")
    header = blob[:_HEADER_LEN]
    salt = blob[_OFF_SALT:_OFF_SALT + SALT_BYTES]
    nonce = blob[_HEADER_LEN:_HEADER_LEN + NONCE_BYTES]
    sealed = blob[_HEADER_LEN + NONCE_BYTES:]
    try:
        return AESGCM(derive_key(passphrase, salt)).decrypt(nonce, sealed, header)
    except InvalidTag as exc:
        raise DecryptFailed("索引解密失败：加密口令不正确，或文件已损坏，需重建索引") from exc


def encrypt_file(src: Path, dst: Path, passphrase: str = DEFAULT_PASSPHRASE) -> int:
    """把明文索引文件加密写到 ``dst``，返回密文字节数。

    调用方负责在建完之后删除 ``src``；这里不删，避免中途异常把唯一的明文弄丢。
    索引受单池 1 GB 上限约束，因此整文件读入内存是可控的。
    """
    plain = Path(src).read_bytes()
    blob = encrypt_bytes(plain, passphrase)
    atomic_write_bytes(Path(dst), blob)
    return len(blob)


def supports_memory_db() -> bool:
    """当前解释器是否支持 ``sqlite3.Connection.deserialize``（Python 3.11+）。"""
    return hasattr(sqlite3.Connection, "deserialize")


def open_memory_db(blob: bytes, passphrase: str = DEFAULT_PASSPHRASE) -> sqlite3.Connection:
    """解密并装进内存 SQLite；磁盘上不产生任何明文副本。

    :raises RuntimeError: 解释器低于 3.11，不支持内存反序列化
    """
    if not supports_memory_db():
        raise RuntimeError("当前 Python 不支持 sqlite3 内存反序列化，需 3.11 及以上")
    plain = decrypt_bytes(blob, passphrase)
    # check_same_thread=False：内存库在进程内共享，加载与释放可能落在不同的请求线程。
    # 并发访问由 pool_search 的查询锁串行化，不在这里放开给多个线程同时查。
    conn = sqlite3.connect(":memory:", check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.deserialize(plain)
    return conn


def resolve_passphrase(
    provided: str | None = None, store: SecretStore | None = None
) -> str:
    """口令解析顺序：显式传入 > SecretStore > 默认口令。"""
    if provided:
        return provided
    secret = (store or get_store()).get(PASSPHRASE_REF)
    return secret or DEFAULT_PASSPHRASE


def store_passphrase(passphrase: str, store: SecretStore | None = None) -> None:
    """把口令写进 SecretStore（Windows 走 DPAPI，绑定当前用户）。"""
    (store or get_store()).set(PASSPHRASE_REF, passphrase)


def clear_passphrase(store: SecretStore | None = None) -> None:
    """清除已保存口令；清除后只能靠默认口令或重建索引。"""
    (store or get_store()).delete(PASSPHRASE_REF)


def uses_default_passphrase(store: SecretStore | None = None) -> bool:
    """页面据此显示「当前为默认口令，仅防误拷贝」风险提示。"""
    return not (store or get_store()).get(PASSPHRASE_REF)
