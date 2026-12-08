"""手机端错题上传页：扫码进入，上传后电脑端自动同步并跳转。"""
from __future__ import annotations

import hashlib

import streamlit as st

from utils import auth
from utils.i18n import reload_lang, tr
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
            tr("链接已失效", "Link expired"),
            tr("请回到电脑端「错题重构」页面，用最新的二维码重新扫码。",
               "Go back to Mistake Rebuild on your computer and scan the latest QR code."),
            tr("MOBILE UPLOAD / 手机扫码", "MOBILE UPLOAD / SCAN QR"),
        )
        return
    # 手机端没有登录态，这里显式把上传写入扫码时所在的账号目录
    from utils.user_context import set_user_override

    set_user_override(uid)
    reload_lang()

    page_header(
        ICON_MISTAKE,
        tr("上传错题", "Upload a mistake"),
        tr("拍清楚题目，电脑端会自动打开「错题重构」并开始识别。",
           "Take a clear photo; your computer will open Mistake Rebuild and start reading it."),
        tr("MOBILE UPLOAD / 手机扫码", "MOBILE UPLOAD / SCAN QR"),
    )

    uploaded = st.file_uploader(
        tr("选择或拍摄错题照片", "Choose or take a photo"),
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
                tr(f"已同步到电脑 · {stamp}。电脑端会自动跳到「错题重构」并载入这张照片。",
                   f"Synced to your computer · {stamp}. "
                   "Mistake Rebuild will open and load this photo automatically.")
            )
        elif saved is None and st.session_state.get("mobile_upload_digest") == digest:
            st.error(tr("照片保存失败，请重新拍照上传。",
                        "Failed to save the photo. Please take it again."))
        st.image(data, caption=tr("刚上传的错题照片", "Just uploaded"), width="stretch")
    else:
        st.session_state.pop("mobile_upload_digest", None)
        st.session_state.pop("mobile_upload_saved", None)

    st.markdown(
        f"""
        <div class="fm-mobile-tip">
          <b>{tr("拍摄建议", "Photo tips")}</b>
          {tr("光线均匀、题目占满画面、避免反光；手写过程一并拍进来，方便定位错因。<br/>"
              "手机与电脑需连接同一个 Wi-Fi。若扫码后打不开，请在电脑防火墙中允许 8501 端口。",
              "Even lighting, fill the frame with the question, avoid glare; "
              "include your handwritten work so the error can be located.<br/>"
              "Phone and computer must share the same Wi-Fi. If the page won't open, "
              "allow port 8501 in your computer's firewall.")}
        </div>
        """,
        unsafe_allow_html=True,
    )
