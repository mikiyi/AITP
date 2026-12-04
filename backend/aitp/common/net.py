"""网络地址口径：判断外发目标是否本机回环。

「本地模型不出本机」的安全含义只能落到回环地址上：127.0.0.0/8、localhost、::1。
局域网地址（192.168.x / 10.x）同样会离开本机，必须按云端处理（脱敏 + 计为外发）。
"""

from __future__ import annotations

import ipaddress
from urllib.parse import urlsplit


def is_loopback_url(url: str | None) -> bool:
    """只认回环地址；空地址、局域网、公网、域名一律返回 False（默认按外发处理）。

    不能用 ``startswith("127.")``：``127.evil.com`` / ``127.0.0.1.evil.com``
    都是会解析到公网的域名，曾因此被误判成本机并跳过脱敏。
    ``localhost`` 按约定视为本机；其他域名即使解析结果可能是 127.0.0.1
    也不做 DNS 查询，统一按外发处理，避免 DNS  rebinding 与环境差异。
    """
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
    if host == "localhost":
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    return ip.is_loopback
