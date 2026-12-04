"""网络地址口径：判断外发目标是否本机回环。

「本地模型不出本机」的安全含义只能落到回环地址上：127.0.0.0/8、localhost、::1。
局域网地址（192.168.x / 10.x）同样会离开本机，必须按云端处理（脱敏 + 计为外发）。
"""

from __future__ import annotations

from urllib.parse import urlsplit

_LOOPBACK_HOSTS = frozenset({"localhost", "::1"})


def is_loopback_url(url: str | None) -> bool:
    """只认回环地址；空地址、局域网、公网一律返回 False（默认按外发处理）。"""
    text = str(url or "").strip()
    if not text:
        return False
    if "://" not in text:
        text = f"http://{text}"
    try:
        host = (urlsplit(text).hostname or "").strip().lower()
    except ValueError:
        return False
    if not host:
        return False
    if host in _LOOPBACK_HOSTS:
        return True
    return host.startswith("127.")
