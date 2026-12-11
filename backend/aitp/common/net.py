"""网络地址口径：判断外发目标是否本机回环。

「本地模型不出本机」的安全含义只能落到回环地址上：127.0.0.0/8、localhost、::1。
局域网地址（192.168.x / 10.x）同样会离开本机，必须按云端处理（脱敏 + 计为外发）。
"""

from __future__ import annotations

import ipaddress
import socket
import urllib.request
from typing import Any
from urllib.parse import urlsplit

#: 外发目标命中内网时的统一报错文案（保存与投递两处共用，便于前端提示与门禁断言）
PRIVATE_TARGET_HINT = "不允许指向本机回环、链路本地或私网地址"


class BlockedOutboundError(ValueError):
    """外发目标被出口策略拒绝（回环 / 链路本地 / 私网）。"""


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


def _blocked_ip(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    """回环、私网、链路本地、保留段、组播、未指定地址一律视为内网目标。"""
    return bool(
        ip.is_loopback
        or ip.is_private
        or ip.is_link_local
        or ip.is_reserved
        or ip.is_multicast
        or ip.is_unspecified
    )


def _resolve_ips(host: str) -> list[ipaddress.IPv4Address | ipaddress.IPv6Address]:
    """解析域名；解析失败返回空列表（投递阶段自然会失败，不在这里误拒公网域名）。"""
    try:
        infos = socket.getaddrinfo(host, None)
    except (socket.gaierror, UnicodeError, OSError):
        return []
    result: list[ipaddress.IPv4Address | ipaddress.IPv6Address] = []
    for info in infos:
        raw = str(info[4][0]).split("%")[0]
        try:
            result.append(ipaddress.ip_address(raw))
        except ValueError:
            continue
    return result


def _private_reason(url: str | None) -> str:
    """返回内网判定原因；非内网目标返回空串。"""
    text = str(url or "").strip()
    if not text:
        return ""
    if "://" not in text:
        text = f"http://{text}"
    try:
        host = (urlsplit(text).hostname or "").strip().lower()
    except ValueError:
        return ""
    if not host:
        return ""
    if host == "localhost" or host.endswith(".localhost"):
        return "本机回环地址"
    try:
        literal: ipaddress.IPv4Address | ipaddress.IPv6Address | None = ipaddress.ip_address(host)
    except ValueError:
        literal = None
    if literal is not None:
        return f"内网地址 {literal}" if _blocked_ip(literal) else ""
    for ip in _resolve_ips(host):
        if _blocked_ip(ip):
            return f"内网地址 {ip}"
    return ""


def is_private_outbound_url(url: str | None) -> bool:
    """目标（域名按解析结果）落在回环/私网/链路本地即返回 True。"""
    return bool(_private_reason(url))


def assert_outbound_url(url: str, *, allow_private: bool = False) -> str:
    """校验外发地址；命中内网且未显式放行时抛 :class:`BlockedOutboundError`。"""
    if allow_private:
        return url
    reason = _private_reason(url)
    if reason:
        raise BlockedOutboundError(
            f"Webhook 地址{PRIVATE_TARGET_HINT}（{reason}）；"
            "如确需访问内网，请先开启 notify.allow_private_webhook"
        )
    return url


class GuardedRedirectHandler(urllib.request.HTTPRedirectHandler):
    """跟随 3xx 前逐个校验跳转目标，防止用重定向把请求带到内网地址。

    只拦「跳转到哪」，不禁止跳转本身：钉钉/企微等渠道存在正常 302。
    初始解析与真正连接之间的 DNS rebinding 窗口仍是已知残余风险。
    """

    def __init__(self, *, allow_private: bool = False) -> None:
        super().__init__()
        self._allow_private = allow_private

    def redirect_request(self, req: Any, fp: Any, code: int, msg: str,
                         headers: Any, newurl: str) -> Any:
        """跳转目标先过出口策略，再交给标准实现。"""
        assert_outbound_url(newurl, allow_private=self._allow_private)
        return super().redirect_request(req, fp, code, msg, headers, newurl)
