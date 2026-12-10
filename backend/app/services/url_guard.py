"""外呼 URL 安全校验：只允许公网 http/https，拒绝内网/回环/保留地址与重定向绕过。

用于运营配置的岗位同步 URL、Webhook 等由用户输入决定目标主机的场景，
避免服务端被当作访问内网或云元数据服务的跳板。
"""

from __future__ import annotations

import ipaddress
import socket
from urllib.parse import urlparse

import requests


class UnsafeUrl(ValueError):
    """目标地址不符合外呼安全策略。"""


def _is_public_ip(value: str) -> bool:
    try:
        ip = ipaddress.ip_address(value)
    except ValueError:
        return False
    return not (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_reserved
        or ip.is_multicast
        or ip.is_unspecified
    )


def validate_public_url(url: str) -> None:
    parsed = urlparse((url or "").strip())
    if parsed.scheme not in {"http", "https"}:
        raise UnsafeUrl("仅支持 http/https 地址")
    if not parsed.hostname:
        raise UnsafeUrl("地址缺少主机名")
    if parsed.username or parsed.password:
        raise UnsafeUrl("地址不能包含账号或密码")
    host = parsed.hostname.lower().rstrip(".")
    if (
        host == "localhost"
        or host.endswith(".localhost")
        or host.endswith(".local")
        or host.endswith(".internal")
    ):
        raise UnsafeUrl("不允许访问内网地址")
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    try:
        infos = socket.getaddrinfo(host, port, proto=socket.IPPROTO_TCP)
    except OSError as exc:
        raise UnsafeUrl(f"域名解析失败：{exc}") from exc
    if not infos:
        raise UnsafeUrl("域名解析失败")
    for info in infos:
        if not _is_public_ip(info[4][0]):
            raise UnsafeUrl("不允许访问内网地址")


def safe_get(
    url: str,
    *,
    headers: dict | None = None,
    params: dict | None = None,
    timeout: float = 30,
    max_redirects: int = 3,
):
    """逐跳校验后 GET，防止 30x 把请求带到内网地址。"""
    current = (url or "").strip()
    for index in range(max_redirects + 1):
        validate_public_url(current)
        response = requests.get(
            current,
            headers=headers,
            params=params if index == 0 else None,
            timeout=timeout,
            allow_redirects=False,
        )
        location = response.headers.get("Location") if response.is_redirect else None
        if location:
            current = requests.compat.urljoin(current, location)
            continue
        return response
    raise UnsafeUrl("重定向次数过多，已拒绝访问")
