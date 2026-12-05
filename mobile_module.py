"""手机端错题上传页：扫码进入，上传后电脑端自动同步并跳转。"""
from __future__ import annotations

import hashlib

import streamlit as st

from utils import auth
from utils.icons import MISTAKE as ICON_MISTAKE
from utils.storage import save_mobile_upload
from utils.ui import page_header


def _mobile_css() -> None:
    st.markdown(
        """
        <style>
        [data-testid="stSidebar"],
        [data-testid="stSidebarCollapsedControl"] { display: none; }
        .block-container { max-width: 540px; padding-top: 1.8rem; }
        .fm-mobile-tip {
          margin-top: 14px; padding: 16px 18px; border-radius: 18px;
          background: #fff; border: 1px solid var(--fm-line-2);
          box-shadow: 0 8px 24px rgba(149, 157, 165, 0.10);
          font-size: 13px; line-height: 1.7; color: var(--fm-text-3);
        }
        .fm-mobile-tip b { color: var(--fm-text-1); display: block; margin-bottom: 4px; }
        </style>
        """,
        unsafe_allow_html=True,
    )


def render() -> None:
    _mobile_css()
    uid = auth.mobile_target(st.query_params)
    if not uid:
        page_header(
            ICON_MISTAKE,
            "链接已失效",
            "请回到电脑端「错题重构」页面，用最新的二维码重新扫码。",
            "MOBILE UPLOAD / 手机扫码",
        )
        return
    # 手机端没有登录态，这里显式把上传写入扫码时所在的账号目录
    from utils.user_context import set_user_override

    set_user_override(uid)

    page_header(
        ICON_MISTAKE,
        "上传错题",
        "拍清楚题目，电脑端会自动打开「错题重构」并开始识别。",
        "MOBILE UPLOAD / 手机扫码",
    )

    uploaded = st.file_uploader(
        "选择或拍摄错题照片",
        type=["png", "jpg", "jpeg", "webp"],
        accept_multiple_files=False,
        label_visibility="collapsed",
        key="mobile_upload_file",
    )

    if uploaded is not None:
        data = uploaded.getvalue()
        digest = hashlib.sha1(data).hexdigest()[:10]
        if st.session_state.get("mobile_upload_digest") != digest:
            saved = save_mobile_upload(data)
            st.session_state["mobile_upload_digest"] = digest
            st.session_state["mobile_upload_saved"] = saved
        saved = st.session_state.get("mobile_upload_saved")
        if saved:
            stamp = str(saved.get("saved_at", "")).replace("T", " ")[11:19]
            st.success(
                f"已同步到电脑 · {stamp}。电脑端会自动跳到「错题重构」并载入这张照片。"
            )
        elif saved is None and st.session_state.get("mobile_upload_digest") == digest:
            st.error("照片保存失败，请重新拍照上传。")
        st.image(data, caption="刚上传的错题照片", width="stretch")
    else:
        st.session_state.pop("mobile_upload_digest", None)
        st.session_state.pop("mobile_upload_saved", None)

    st.markdown(
        """
        <div class="fm-mobile-tip">
          <b>拍摄建议</b>
          光线均匀、题目占满画面、避免反光；手写过程一并拍进来，方便定位错因。<br/>
          手机与电脑需连接同一个 Wi-Fi。若扫码后打不开，请在电脑防火墙中允许 8501 端口。
        </div>
        """,
        unsafe_allow_html=True,
    )
