"""手机扫码上传用的局域网地址与二维码工具。"""
from __future__ import annotations

import base64
import io
import os
import socket
from urllib.parse import quote

# 手机热点 / USB 共享网络 / Windows 移动热点 的典型网段
_PREFERRED_PREFIXES = ("192.168.137.", "192.168.42.", "192.168.43.", "172.20.10.")


def _default_route_ip() -> str:
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.connect(("8.8.8.8", 80))
        return sock.getsockname()[0]
    except OSError:
        return ""
    finally:
        sock.close()


def _local_ipv4s() -> list[str]:
    ips: list[str] = []
    try:
        import psutil

        for _name, addrs in psutil.net_if_addrs().items():
            for addr in addrs:
                if addr.family == socket.AF_INET and addr.address:
                    ips.append(addr.address)
    except Exception:
        pass
    if not ips:
        try:
            info = socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)
            ips = [item[4][0] for item in info]
        except OSError:
            pass
    seen: set[str] = set()
    result: list[str] = []
    for ip in ips:
        if ip in seen or ip.startswith(("127.", "169.254.")):
            continue
        seen.add(ip)
        result.append(ip)
    return result


def _lan_ip() -> str:
    entries = _local_ipv4s()
    for prefix in _PREFERRED_PREFIXES:
        for ip in entries:
            if ip.startswith(prefix):
                return ip
    default = _default_route_ip()
    if default and not default.startswith(("127.", "169.254.")):
        return default
    return entries[0] if entries else "127.0.0.1"


def _port() -> str:
    env = os.environ.get("FOCUSMATE_PORT", "").strip()
    if env:
        return env
    try:
        import streamlit as st

        port = st.get_option("server.port")
        if port:
            return str(int(port))
    except Exception:
        pass
    return "8501"


def mobile_upload_url() -> str:
    base = os.environ.get("FOCUSMATE_PUBLIC_URL", "").strip().rstrip("/")
    url = f"{base}/?mobile=1" if base else f"http://{_lan_ip()}:{_port()}/?mobile=1"
    # URL 里带上账号与签名，手机端无需登录就能上传到发起扫码的账号
    try:
        from utils import auth
        from utils.user_context import current_uid

        uid = current_uid()
        if uid:
            url += f"&u={quote(uid)}&t={quote(auth.mobile_token(uid))}"
    except Exception:
        pass
    return url


def qr_data_uri(text: str, box_size: int = 5) -> str | None:
    try:
        import qrcode
    except Exception:
        return None
    image = qrcode.make(text, box_size=box_size, border=1)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode()
