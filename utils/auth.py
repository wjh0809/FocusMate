"""账号系统：注册 / 登录 / 记住登录 / 数据目录隔离。

账号信息存放在 data/accounts.json（只存 PBKDF2 加盐哈希，不存明文密码）；
每个账号的学习数据保存在 data/users/<uid>/ 下，互不可见。

记住登录依赖一个 HMAC 签名的 Cookie（fm_auth = uid.signature），
签名密钥优先读环境变量 FOCUSMATE_SECRET，否则保存在 data/secret.key。
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import shutil
import threading
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

import streamlit as st

from config import (
    ACCOUNTS_FILE,
    DATA_DIR,
    SECRET_FILE,
    USER_DATA_DIRS,
    USER_DATA_FILES,
    USERS_DIR,
)

_LOCK = threading.RLock()
_USERNAME_RE = re.compile(r"^[\w\u4e00-\u9fff]{2,20}$")
_PBKDF2_ROUNDS = 200_000
_COOKIE_NAME = "fm_auth"
_COOKIE_MAX_AGE = 30 * 24 * 3600


# ---------------------------------------------------------------------------
# 基础存储
# ---------------------------------------------------------------------------
def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _read_accounts() -> dict[str, Any]:
    if not ACCOUNTS_FILE.exists():
        return {"users": []}
    try:
        with ACCOUNTS_FILE.open("r", encoding="utf-8") as fh:
            data = json.load(fh)
        if not isinstance(data, dict) or not isinstance(data.get("users"), list):
            raise ValueError("schema mismatch")
        return data
    except Exception:
        backup = ACCOUNTS_FILE.with_name(
            f"{ACCOUNTS_FILE.stem}.corrupt-{datetime.now():%Y%m%d%H%M%S}{ACCOUNTS_FILE.suffix}"
        )
        try:
            ACCOUNTS_FILE.replace(backup)
        except OSError:
            pass
        return {"users": []}


def _write_accounts(data: dict[str, Any]) -> None:
    ACCOUNTS_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = ACCOUNTS_FILE.with_suffix(ACCOUNTS_FILE.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2)
    os.replace(tmp, ACCOUNTS_FILE)


def list_accounts() -> list[dict[str, Any]]:
    with _LOCK:
        return list(_read_accounts()["users"])


def has_accounts() -> bool:
    return bool(list_accounts())


def get_account(uid: str) -> dict[str, Any] | None:
    if not uid:
        return None
    for account in list_accounts():
        if account.get("id") == uid:
            return account
    return None


def display_name_of(account: dict[str, Any] | None) -> str:
    if not account:
        return "同学"
    return str(account.get("display_name") or account.get("name") or "同学")


# ---------------------------------------------------------------------------
# 口令哈希
# ---------------------------------------------------------------------------
def _hash_password(password: str, salt: bytes | None = None) -> tuple[str, str]:
    salt = salt or os.urandom(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, _PBKDF2_ROUNDS)
    return salt.hex(), digest.hex()


def _verify_password(password: str, salt_hex: str, hash_hex: str) -> bool:
    try:
        salt = bytes.fromhex(salt_hex)
    except ValueError:
        return False
    _, digest = _hash_password(password, salt)
    return hmac.compare_digest(digest, hash_hex)


# ---------------------------------------------------------------------------
# 注册 / 验证
# ---------------------------------------------------------------------------
def register(
    username: str,
    password: str,
    confirm: str,
    display_name: str = "",
) -> tuple[dict[str, Any] | None, str]:
    """创建账号并初始化用户目录；第一个账号会导入本机旧版数据。"""
    username = (username or "").strip()
    display_name = " ".join((display_name or "").split())[:20] or username
    if not _USERNAME_RE.match(username):
        return None, "用户名需为 2-20 位中文、字母、数字或下划线。"
    if len(password or "") < 6:
        return None, "密码至少 6 位。"
    if password != confirm:
        return None, "两次输入的密码不一致。"

    with _LOCK:
        data = _read_accounts()
        lowered = username.casefold()
        if any(str(u.get("name", "")).casefold() == lowered for u in data["users"]):
            return None, "这个用户名已经被注册了，换一个试试。"
        first_account = not data["users"]
        salt_hex, hash_hex = _hash_password(password)
        account = {
            "id": uuid.uuid4().hex[:12],
            "name": username,
            "display_name": display_name,
            "salt": salt_hex,
            "password_hash": hash_hex,
            "created_at": _now(),
        }
        data["users"].append(account)
        _write_accounts(data)

    _ensure_user_dirs(account["id"])
    if first_account:
        migrate_legacy_data(account["id"])
    return account, ""


def authenticate(username: str, password: str) -> dict[str, Any] | None:
    username = (username or "").strip().casefold()
    if not username or not password:
        return None
    for account in list_accounts():
        if str(account.get("name", "")).casefold() != username:
            continue
        if _verify_password(
            password, str(account.get("salt", "")), str(account.get("password_hash", ""))
        ):
            return account
    return None


def _ensure_user_dirs(uid: str) -> Path:
    root = USERS_DIR / uid
    root.mkdir(parents=True, exist_ok=True)
    for name in USER_DATA_DIRS:
        (root / name).mkdir(parents=True, exist_ok=True)
    return root


def migrate_legacy_data(uid: str) -> bool:
    """把旧版 data/ 根目录下的全局数据复制进第一个账号，原文件保留不动。"""
    target = _ensure_user_dirs(uid)

    def rewrite(text: str) -> str:
        for sub in USER_DATA_DIRS:
            text = text.replace(f'"data/{sub}/', f'"data/users/{uid}/{sub}/')
        return text

    copied = False
    for name in USER_DATA_FILES:
        src = DATA_DIR / name
        if not src.is_file():
            continue
        try:
            (target / name).write_text(rewrite(src.read_text("utf-8")), "utf-8")
            copied = True
        except OSError:
            continue

    for sub in USER_DATA_DIRS:
        src_dir = DATA_DIR / sub
        if not src_dir.is_dir():
            continue
        for item in src_dir.rglob("*"):
            if not item.is_file():
                continue
            dest = target / sub / item.relative_to(src_dir)
            dest.parent.mkdir(parents=True, exist_ok=True)
            try:
                if item.name == "latest.json":
                    dest.write_text(rewrite(item.read_text("utf-8")), "utf-8")
                else:
                    shutil.copy2(item, dest)
                copied = True
            except OSError:
                continue
    return copied


# ---------------------------------------------------------------------------
# 登录态
# ---------------------------------------------------------------------------
def _secret() -> bytes:
    env = os.environ.get("FOCUSMATE_SECRET", "").strip()
    if env:
        return env.encode("utf-8")
    with _LOCK:
        try:
            value = SECRET_FILE.read_text("utf-8").strip()
        except OSError:
            value = ""
        if not value:
            value = os.urandom(32).hex()
            SECRET_FILE.parent.mkdir(parents=True, exist_ok=True)
            SECRET_FILE.write_text(value, "utf-8")
            try:
                SECRET_FILE.chmod(0o600)
            except OSError:
                pass
        return value.encode("utf-8")


def _signature(uid: str) -> str:
    return hmac.new(_secret(), uid.encode("utf-8"), hashlib.sha256).hexdigest()[:40]


def _token(uid: str) -> str:
    return f"{uid}.{_signature(uid)}"


def _verify_token(value: str) -> str:
    uid, _, signature = (value or "").partition(".")
    if not uid or not signature:
        return ""
    return uid if hmac.compare_digest(signature, _signature(uid)) else ""


def _set_session(account: dict[str, Any]) -> None:
    st.session_state["fm_uid"] = account["id"]
    st.session_state["fm_user_name"] = display_name_of(account)


def _apply_cookie(uid: str, remember: bool) -> None:
    max_age = f"; max-age={_COOKIE_MAX_AGE}" if remember else ""
    script = (
        "<script>document.cookie='"
        f"{_COOKIE_NAME}={_token(uid)}; path=/{max_age}; samesite=lax';</script>"
    )
    try:
        st.components.v1.html(script, height=0)
    except Exception:
        pass


def _clear_cookie() -> None:
    script = (
        "<script>document.cookie='"
        f"{_COOKIE_NAME}=; path=/; max-age=0; samesite=lax';</script>"
    )
    try:
        st.components.v1.html(script, height=0)
    except Exception:
        pass


def start_session(account: dict[str, Any], remember: bool = True) -> None:
    _set_session(account)
    # 登录成功后马上会 st.rerun()，当次渲染的组件脚本来不及执行；
    # 记下待写入的 Cookie，在下一次已登录的页面渲染时再写。
    st.session_state["_fm_cookie_set"] = (account["id"], bool(remember))


def logout() -> None:
    try:
        st.session_state.clear()
    except Exception:
        for key in list(st.session_state.keys()):
            st.session_state.pop(key, None)
    st.session_state["_fm_cookie_clear"] = True


def _flush_cookie_ops() -> None:
    pending = st.session_state.pop("_fm_cookie_set", None)
    if isinstance(pending, tuple) and pending:
        _apply_cookie(str(pending[0]), bool(pending[1]))
    if st.session_state.pop("_fm_cookie_clear", False):
        _clear_cookie()


def _restore_from_cookie() -> bool:
    try:
        raw = st.context.cookies.get(_COOKIE_NAME, "")
    except Exception:
        return False
    uid = _verify_token(raw)
    account = get_account(uid) if uid else None
    if account is None:
        return False
    _set_session(account)
    return True


def ensure_authenticated() -> bool:
    """已登录返回 True；否则渲染登录页并返回 False。"""
    _flush_cookie_ops()
    if st.session_state.get("fm_uid"):
        if get_account(str(st.session_state["fm_uid"])):
            return True
        st.session_state.clear()
    if _restore_from_cookie():
        return True
    import login_page

    login_page.render()
    return False


# ---------------------------------------------------------------------------
# 手机扫码上传：URL 里带上目标账号与签名
# ---------------------------------------------------------------------------
def mobile_token(uid: str) -> str:
    return _signature(uid)


def mobile_target(params: Any) -> str | None:
    uid = str(params.get("u", "")).strip()
    token = str(params.get("t", "")).strip()
    if not uid or not token:
        return None
    if not hmac.compare_digest(token, _signature(uid)):
        return None
    return uid if get_account(uid) else None
