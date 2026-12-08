"""登录 / 注册页：暖浅色卡片，登录后按账号进入独立的学习数据空间。"""
from __future__ import annotations

import streamlit as st

from config import NAV_HOME
from utils import auth
from utils.i18n import tr

_ERROR_EN = {
    "用户名需为 2-20 位中文、字母、数字或下划线。":
        "Username must be 2–20 characters (letters, digits, underscore or Chinese).",
    "密码至少 6 位。": "Password must be at least 6 characters.",
    "两次输入的密码不一致。": "The two passwords do not match.",
    "这个用户名已经被注册了，换一个试试。": "That username is taken. Try another one.",
}


def _error_text(error: str) -> str:
    return tr(error, _ERROR_EN.get(error, error))

_LOGIN_CSS = """
<style>
/* 登录页隐藏侧栏与折叠按钮（覆盖主样式里的强制显示） */
section[data-testid="stSidebar"],
[data-testid="stSidebarCollapsedControl"],
[data-testid="stExpandSidebarButton"],
[data-testid="stSidebarCollapseButton"],
[data-testid="collapsedControl"] { display: none !important; }

.block-container { max-width: 520px; padding-top: 4.2vh; padding-bottom: 3rem; }

.fm-login-hero { text-align: center; margin: 6px 0 18px; }
.fm-login-logo {
  width: 64px; height: 64px; margin: 0 auto 14px;
  display: grid; place-items: center; border-radius: 20px;
  background: linear-gradient(135deg, #ECFDF5, #D1FAE5);
  border: 1px solid var(--fm-accent-line);
  color: var(--fm-accent-deep);
  box-shadow: 0 12px 28px rgba(16, 185, 129, 0.18);
}
.fm-login-logo svg { width: 32px; height: 32px; }
.fm-login-title {
  font-size: 26px; font-weight: 800; letter-spacing: 0.2px;
  color: var(--fm-ink);
}
.fm-login-title span {
  margin-left: 6px; font-size: 13px; font-weight: 600;
  color: var(--fm-accent-deep); vertical-align: middle;
}
.fm-login-sub {
  margin-top: 8px; font-size: 13px; line-height: 1.7; color: var(--fm-text-3);
}
.fm-login-badges {
  display: flex; justify-content: center; gap: 8px; flex-wrap: wrap;
  margin: 14px 0 20px;
}
.fm-login-badges span {
  padding: 4px 12px; border-radius: 999px; font-size: 11.5px;
  color: var(--fm-accent-deep); background: #F3FBF7;
  border: 1px solid #D6F2E4;
}
.st-key-fm_login_card {
  padding: 20px 20px 12px;
  border: 1px solid var(--fm-line);
  border-radius: 22px;
  background: #FFFFFF;
  box-shadow: 0 18px 48px rgba(149, 157, 165, 0.16);
}
.st-key-fm_login_card [data-baseweb="tab-list"] { margin-bottom: 6px; }
.st-key-fm_login_card [data-baseweb="tab"] { font-size: 13.5px; font-weight: 600; }
.st-key-fm_login_card .stForm { border: none; padding: 0; }
.fm-login-foot {
  margin-top: 16px; text-align: center; font-size: 11.5px;
  line-height: 1.7; color: var(--fm-text-4);
}
.fm-login-note {
  margin: 0 0 12px; padding: 10px 14px; border-radius: 12px;
  background: #F2F8F5; border: 1px solid #D6F2E4;
  font-size: 12.5px; line-height: 1.65; color: var(--fm-text-2);
}
</style>
"""

_LOGO_SVG = """
<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"
  stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
  <circle cx="12" cy="12" r="3.2"/>
  <circle cx="12" cy="12" r="7.5" opacity=".5"/>
  <path d="M12 1.5v3M12 19.5v3M1.5 12h3M19.5 12h3"/>
</svg>
"""


def _hero() -> None:
    st.markdown(
        f"""
        <div class="fm-login-hero">
          <div class="fm-login-logo">{_LOGO_SVG}</div>
          <div class="fm-login-title">FocusMate<span>{tr("AI 伴学", "AI Study")}</span></div>
          <div class="fm-login-sub">{
              tr("登录后，错题、笔记、文件夹与专注记录<br>都会收进你自己的学习空间。",
                 "Sign in and your mistakes, notes, folders and focus<br>"
                 "sessions all live in your own study space.")
          }</div>
        </div>
        <div class="fm-login-badges">
          <span>{tr("错题重构", "Mistake Rebuild")}</span><span>{tr("智能笔记", "Smart Notes")}</span>
          <span>{tr("专注防线", "Focus Guard")}</span><span>{tr("费曼对练", "Feynman Drill")}</span>
        </div>
        """,
        unsafe_allow_html=True,
    )


def _finish_login(account: dict, remember: bool) -> None:
    auth.start_session(account, remember=remember)
    st.session_state["nav"] = NAV_HOME
    st.rerun()


def _login_form() -> None:
    with st.form("fm_login_form"):
        username = st.text_input(
            tr("用户名", "Username"),
            placeholder=tr("输入你的用户名", "Enter your username"),
            max_chars=20,
        )
        password = st.text_input(
            tr("密码", "Password"),
            type="password",
            placeholder=tr("输入密码", "Enter your password"),
        )
        remember = st.checkbox(tr("30 天内自动登录", "Keep me signed in for 30 days"), value=True)
        submitted = st.form_submit_button(
            tr("登录", "Sign in"), type="primary", use_container_width=True
        )

    if not submitted:
        return
    if not username.strip() or not password:
        st.error(tr("请填写用户名和密码。", "Enter your username and password."))
        return
    account = auth.authenticate(username, password)
    if account is None:
        st.error(tr("用户名或密码不正确。", "Incorrect username or password."))
        return
    _finish_login(account, remember)


def _register_form(first: bool = False) -> None:
    if first:
        st.markdown(
            f'<div class="fm-login-note">{
                tr("这是本机第一次使用：创建你的学习账号即可开始，"
                   "旧版 data/ 里已有的错题、笔记和专注记录会自动导入这个账号。",
                   "First run on this machine: create your account to start. "
                   "Existing mistakes, notes and focus records under data/ "
                   "will be imported into this account automatically.")
            }</div>',
            unsafe_allow_html=True,
        )
    with st.form("fm_register_form"):
        username = st.text_input(
            tr("用户名", "Username"),
            placeholder=tr("2-20 位中文、字母、数字或下划线",
                           "2–20 characters: letters, digits, underscore or Chinese"),
            max_chars=20,
        )
        display = st.text_input(
            tr("称呼（可选）", "Display name (optional)"),
            placeholder=tr("首页问候里显示的名字，默认同用户名",
                           "Shown in the home greeting; defaults to your username"),
            max_chars=20,
        )
        password = st.text_input(
            tr("密码", "Password"),
            type="password",
            placeholder=tr("至少 6 位", "At least 6 characters"),
        )
        confirm = st.text_input(
            tr("确认密码", "Confirm password"),
            type="password",
            placeholder=tr("再输入一次", "Type it again"),
        )
        submitted = st.form_submit_button(
            tr("创建账号", "Create account") if first else tr("注册并登录", "Sign up & sign in"),
            type="primary",
            use_container_width=True,
        )

    if not submitted:
        return
    account, error = auth.register(username, password, confirm, display)
    if account is None:
        st.error(_error_text(error))
        return
    st.toast(
        tr(f"账号「{auth.display_name_of(account)}」创建成功",
           f"Account “{auth.display_name_of(account)}” created"),
        icon=":material/celebration:",
    )
    _finish_login(account, remember=True)


def render() -> None:
    st.markdown(_LOGIN_CSS, unsafe_allow_html=True)
    _hero()
    with st.container(key="fm_login_card"):
        if auth.has_accounts():
            login_tab, register_tab = st.tabs(
                [tr("账号登录", "Sign in"), tr("注册新账号", "Create account")]
            )
            with login_tab:
                _login_form()
            with register_tab:
                _register_form()
        else:
            _register_form(first=True)

    st.markdown(
        f'<div class="fm-login-foot">{
            tr("每个账号拥有独立的错题本、笔记、文件夹与专注记录，"
               "彼此不可见。<br>数据保存在本机服务器的 data/users/ 目录中。",
               "Each account has its own mistakes, notes, folders and focus records, "
               "invisible to others.<br>Data stays under data/users/ on this machine.")
        }</div>',
        unsafe_allow_html=True,
    )
