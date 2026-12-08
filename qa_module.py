"""自由答疑：带错题历史的个性化问答。"""
from __future__ import annotations

import streamlit as st

from utils.icons import QA as ICON_QA
from utils.i18n import is_en, tr, with_ai_lang
from utils.llm_client import LLMError, has_key, stream_chat
from utils.storage import build_history_context, list_blind_spots, list_mistakes
from utils.ui import (
    api_missing_notice,
    chat_to_folder_panel,
    chip,
    conversation_to_markdown,
    page_header,
    pdf_download,
    stream_markdown,
)

QA_SYSTEM = """你是 FocusMate 的私人学习导师，一名耐心、严谨的全科助教。

回答要求：
- 先给结论 / 答案，再给步骤；能用类比就用类比；
- 使用 Markdown；数学公式可以用 LaTeX（$...$）；
- 如果问题与用户的历史错题 / 盲区相关，主动指出关联和易错点；
- 不要编造历史记录，不确定就明确说不确定；
- 默认控制在 500 字以内，除非用户要求展开。

用户历史错题 / 盲区（可能为空，仅作为个性化参考）：
__CONTEXT__"""

SUGGESTIONS = (
    "用大白话讲讲我最近的一道错题",
    "根据我的盲区出 2 道自测题",
    "帮我安排今晚 40 分钟的复习",
)

SUGGESTIONS_EN = (
    "Explain my most recent mistake in plain words",
    "Give me 2 self-test questions from my blind spots",
    "Plan a 40-minute review session for tonight",
)


def _suggestions() -> tuple[str, ...]:
    return SUGGESTIONS_EN if is_en() else SUGGESTIONS


def _handle_question(text: str, context: str) -> None:
    st.session_state["qa_messages"].append({"role": "user", "content": text})
    with st.chat_message("user", avatar=":material/person:"):
        st.markdown(text)

    history = st.session_state["qa_messages"][-18:]
    messages = [
        {
            "role": "system",
            "content": with_ai_lang(QA_SYSTEM.replace("__CONTEXT__", context)),
        }
    ] + history

    with st.chat_message("assistant", avatar=":material/school:"):
        try:
            reply = stream_markdown(stream_chat(messages, temperature=0.5))
        except LLMError as exc:
            st.error(str(exc))
            return

    if reply:
        st.session_state["qa_messages"].append(
            {"role": "assistant", "content": reply}
        )


def render() -> None:
    page_header(
        ICON_QA,
        tr("自由答疑", "Free Q&A"),
        tr("直接问。导师会带着你的错题历史和盲区回答，而不是给一套通用答案。",
           "Just ask. Your tutor answers with your mistake history and blind spots in mind, "
           "not with generic advice."),
        "MODULE 04 / ASK ANYTHING",
    )
    api_missing_notice("DEEPSEEK_API_KEY")

    if "qa_messages" not in st.session_state:
        st.session_state["qa_messages"] = []

    mistakes = list_mistakes()
    spots = list_blind_spots(limit=5)
    context = build_history_context(max_chars=2600)
    key_ready = has_key("DEEPSEEK_API_KEY")

    st.markdown(
        chip(tr(f"已注入 {len(mistakes)} 条错题", f"{len(mistakes)} mistakes loaded"), "ok")
        + " "
        + chip(tr(f"{len(spots)} 条盲区", f"{len(spots)} blind spots"), "warn" if spots else "ok")
        + " "
        + chip(
            tr("DeepSeek 待命", "DeepSeek ready") if key_ready
            else tr("DeepSeek 未配置", "DeepSeek not configured"),
            "ok" if key_ready else "warn",
        ),
        unsafe_allow_html=True,
    )

    with st.expander(tr(":material/psychology: 本次注入的个性化上下文",
                        ":material/psychology: Personal context injected this session")):
        st.markdown(context)

    top_left, top_right = st.columns([1, 2])
    if top_left.button(tr("清空对话", "Clear chat"), use_container_width=True):
        st.session_state["qa_messages"] = []
        st.rerun()
    with top_right.expander(tr("导出本轮对话", "Export this conversation")):
        transcript = conversation_to_markdown(
            st.session_state["qa_messages"], tr("自由答疑记录", "Free Q&A Transcript")
        )
        pdf_download(
            transcript,
            "qa_chat",
            tr("自由答疑记录", "Free Q&A Transcript"),
            key="qa_export",
        )

    chat_to_folder_panel(
        st.session_state["qa_messages"],
        tr("自由答疑记录", "Free Q&A Transcript"),
        "qa_folder",
        hint=tr("自由答疑", "Free Q&A"),
    )

    st.markdown('<div class="fm-divider"></div>', unsafe_allow_html=True)

    pending = st.session_state.pop("_qa_pending", None)

    for message in st.session_state["qa_messages"]:
        role = message.get("role", "assistant")
        avatar = (
            ":material/person:" if role == "user" else ":material/school:"
        )
        with st.chat_message(role, avatar=avatar):
            st.markdown(message.get("content", ""))

    if not st.session_state["qa_messages"] and not pending:
        st.caption(tr("不知道从哪问？试试：", "Not sure where to start? Try:"))
        columns = st.columns(3)
        for column, suggestion in zip(columns, _suggestions()):
            if column.button(
                suggestion,
                key=f"qa_suggestion_{suggestion}",
                use_container_width=True,
                disabled=not key_ready,
            ):
                st.session_state["_qa_pending"] = suggestion
                st.rerun()

    user_text = st.chat_input(
        tr("问任何学习问题…", "Ask any study question…"),
        disabled=not key_ready,
    )
    if pending:
        user_text = pending

    if user_text:
        _handle_question(user_text, context)
