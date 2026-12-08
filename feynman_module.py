"""费曼对练：让「小懵」不断追问，直到你把知识讲明白。"""
from __future__ import annotations

import streamlit as st

from utils.icons import FEYNMAN as ICON_FEYNMAN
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

FREE_TOPIC = "自由练习：我直接讲"
CUSTOM_TOPIC = "自定义主题"

SYSTEM_TEMPLATE = """你叫「小懵」，是一名刚入学的大一新生：基础薄弱、好奇心强，但完全不装懂。用户要把一个知识点讲给你听。

你的唯一目标：通过不停追问，逼用户把知识讲到真正清楚。规则：
1. 每次只问 1-2 个具体问题，绝不长篇大论；
2. 不要替用户解题、不要报答案、不要输出完整推导；
3. 专挑对方解释里的跳跃、含糊、公式滥用和「显然」追问；
4. 用大白话复述你听懂的部分，向对方确认；
5. 如果对方讲错了，用困惑而不是纠正的方式提问；
6. 只有当对方把关键步骤讲清楚后，才说「我懂了！」，并复述 2-3 句；
7. 使用用户当前的界面语言回答；每条不超过 90 字，语气像学弟/学妹，可少量 emoji。

你会参考的用户历史（不要逐条复述，只用来针对性提问）：
__CONTEXT__

本轮主题：__TOPIC__"""


def _greeting(topic: str) -> str:
    if topic.startswith("自由练习"):
        return tr(
            "嗨！我是大一新生小懵，基础真的很差。"
            "你想给我讲什么？直接把题目或知识点发给我，我会一直问到你讲明白为止。",
            "Hi! I'm Xiaomeng, a first-year student with a shaky foundation. "
            "What do you want to teach me? Send the problem or concept and I'll keep "
            "asking until you make it crystal clear.",
        )
    display = topic.replace("错题：", "").replace("盲区：", "")
    if is_en():
        display = display.replace("Mistake: ", "").replace("Blind spot: ", "")
        return (
            f"Hi! I'm Xiaomeng, a first-year student who barely knows anything. "
            f"I heard you're going to explain “{display}” to me? Go ahead — "
            "I'll listen carefully and keep asking questions."
        )
    return (
        f"嗨！我是小懵，刚上大一，啥都不太懂。"
        f"听说你要给我讲「{display}」？开始吧，我会认真听，也会不停提问哦。"
    )


def _start(topic: str) -> None:
    st.session_state["feynman_topic"] = topic
    st.session_state["feynman_messages"] = [
        {"role": "assistant", "content": _greeting(topic)}
    ]


def _system_prompt(topic: str) -> str:
    context = build_history_context(max_chars=2400)
    return with_ai_lang(
        SYSTEM_TEMPLATE.replace("__CONTEXT__", context).replace("__TOPIC__", topic)
    )


def _display_topic(option: str) -> str:
    if not is_en():
        return option
    if option == FREE_TOPIC:
        return "Free practice: I'll explain"
    if option == CUSTOM_TOPIC:
        return "Custom topic"
    return option.replace("错题：", "Mistake: ").replace("盲区：", "Blind spot: ")


def _topic_options() -> list[str]:
    options = [FREE_TOPIC]
    sep = "：" if not is_en() else ": "
    for item in list_mistakes()[:8]:
        options.append(
            f"{tr('错题', 'Mistake')}{sep}{item.get('title', tr('未命名', 'Untitled'))} · {(item.get('created_at') or '')[:10]}"
        )
    for spot in list_blind_spots(limit=5):
        options.append(
            f"{tr('盲区', 'Blind spot')}{sep}{(spot.get('created_at') or '')[:10]} · {spot.get('tag', tr('高危盲区', 'High-risk gap'))}"
        )
    options.append(CUSTOM_TOPIC)
    return options


def render() -> None:
    page_header(
        ICON_FEYNMAN,
        tr("费曼对练", "Feynman Drill"),
        tr("小懵什么都不懂，只会追问。你讲不清的地方，就是还没学会的地方。",
           "Xiaomeng knows nothing and only asks questions. Where you can't explain, "
           "you haven't learned it yet."),
        "MODULE 03 / FEYNMAN SPARRING",
    )
    api_missing_notice("DEEPSEEK_API_KEY")

    pending_topic = st.session_state.pop("feynman_pending_topic", None)
    if pending_topic and st.session_state.get("feynman_topic") != pending_topic:
        _start(pending_topic)
    if "feynman_messages" not in st.session_state:
        _start(FREE_TOPIC)

    topic = st.session_state["feynman_topic"]
    options = _topic_options()
    if topic not in options:
        options = [topic] + options

    select_col, start_col = st.columns([3, 1])
    choice = select_col.selectbox(
        tr("选择练习主题", "Choose a topic"),
        options,
        index=options.index(topic),
        label_visibility="collapsed",
        format_func=_display_topic,
    )
    if start_col.button(tr("开始新一轮", "Start new round"), use_container_width=True):
        selected = choice
        if choice == CUSTOM_TOPIC:
            selected = st.session_state.get("feynman_custom_topic", "").strip()
        if not selected:
            st.warning(tr("请先填写自定义主题。", "Enter your custom topic first."))
        else:
            _start(selected)
            st.rerun()

    if choice == CUSTOM_TOPIC:
        st.text_input(
            tr("自定义主题 / 知识点", "Custom topic / concept"),
            key="feynman_custom_topic",
            placeholder=tr("例如：为什么导数能判断单调性？",
                           "e.g. Why can derivatives determine monotonicity?"),
        )

    topic_col, reset_col = st.columns([3, 1])
    topic_col.markdown(
        chip(tr(f"当前主题：{topic[:48]}", f"Current topic: {_display_topic(topic)[:48]}"), "ok"),
        unsafe_allow_html=True,
    )
    if reset_col.button(tr("清空对话", "Clear chat"), use_container_width=True):
        _start(topic)
        st.rerun()

    with st.expander(tr("导出本轮对话", "Export this conversation")):
        transcript = conversation_to_markdown(
            st.session_state["feynman_messages"],
            tr(f"费曼对练 · {topic}", f"Feynman Drill · {_display_topic(topic)}"),
        )
        pdf_download(
            transcript,
            "feynman_chat",
            tr("费曼对练记录", "Feynman Drill Transcript"),
            key=f"feynman_{abs(hash(topic)) % 10000}",
        )

    chat_to_folder_panel(
        st.session_state["feynman_messages"],
        tr(f"费曼对练 · {topic}", f"Feynman Drill · {_display_topic(topic)}"),
        "feynman_folder",
        hint=tr(f"费曼对练_{topic[:20]}", f"feynman_{topic[:20]}"),
    )

    st.markdown('<div class="fm-divider"></div>', unsafe_allow_html=True)

    for message in st.session_state["feynman_messages"]:
        role = message.get("role", "assistant")
        avatar = ":material/person:" if role == "user" else ":material/psychology:"
        with st.chat_message(role, avatar=avatar):
            st.markdown(message.get("content", ""))

    user_text = st.chat_input(
        tr("把知识点讲给小懵听…", "Explain the concept to Xiaomeng…"),
        disabled=not has_key("DEEPSEEK_API_KEY"),
    )
    if not user_text:
        return

    st.session_state["feynman_messages"].append(
        {"role": "user", "content": user_text}
    )
    with st.chat_message("user", avatar=":material/person:"):
        st.markdown(user_text)

    history = st.session_state["feynman_messages"][-18:]
    messages = [{"role": "system", "content": _system_prompt(topic)}] + history

    with st.chat_message("assistant", avatar=":material/psychology:"):
        try:
            reply = stream_markdown(stream_chat(messages, temperature=0.75))
        except LLMError as exc:
            st.error(str(exc))
            reply = ""

    if reply:
        st.session_state["feynman_messages"].append(
            {"role": "assistant", "content": reply}
        )
