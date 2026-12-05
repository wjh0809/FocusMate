"""当前账号上下文：所有学习数据按账号隔离到 data/users/<uid>/ 下。

普通页面从 st.session_state 读取登录账号；手机扫码上传页没有登录态，
通过 set_user_override() 显式指定本次会话要写入哪个账号的数据。
"""
from __future__ import annotations

from contextvars import ContextVar
from pathlib import Path

import streamlit as st

from config import USERS_DIR

_UID_OVERRIDE: ContextVar[str] = ContextVar("fm_uid_override", default="")


def set_user_override(uid: str) -> None:
    _UID_OVERRIDE.set(uid or "")


def current_uid() -> str:
    uid = _UID_OVERRIDE.get()
    if uid:
        return uid
    try:
        return str(st.session_state.get("fm_uid") or "")
    except Exception:
        return ""


def user_root(*, create: bool = True) -> Path:
    uid = current_uid()
    if not uid:
        raise RuntimeError("用户未登录，无法访问学习数据")
    root = USERS_DIR / uid
    if create:
        root.mkdir(parents=True, exist_ok=True)
    return root


def user_file(name: str) -> Path:
    return user_root() / name


def user_dir(name: str, *, create: bool = True) -> Path:
    path = user_root(create=create) / name
    if create:
        path.mkdir(parents=True, exist_ok=True)
    return path
