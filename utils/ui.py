"""Streamlit 通用 UI 片段：页头、流式输出、PDF 下载、会话导出。"""
from __future__ import annotations

import hashlib
import html
import os
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable, Sequence

import streamlit as st


def page_header(
    icon: str, title: str, subtitle: str, eyebrow: str, meta: str = ""
) -> None:
    icon_html = f'<span class="fm-hero-icon">{icon}</span>' if icon else ""
    meta_html = (
        f'<div class="fm-hero-meta">{meta}</div>' if meta else ""
    )
    st.markdown(
        f"""
        <div class="fm-hero">
          <div class="fm-hero-main">
            <div class="fm-eyebrow">{html.escape(eyebrow)}</div>
            <h1>{icon_html}{html.escape(title)}</h1>
            <p>{html.escape(subtitle)}</p>
          </div>
          {meta_html}
        </div>
        """,
        unsafe_allow_html=True,
    )


def section_label(text: str) -> None:
    st.markdown(
        f'<div class="fm-section-label">{html.escape(text)}</div>',
        unsafe_allow_html=True,
    )


def chip(text: str, tone: str = "ok") -> str:
    return f'<span class="fm-chip {tone}">{html.escape(str(text))}</span>'


def api_missing_notice(*env_names: str) -> bool:
    missing = [name for name in env_names if not os.environ.get(name, "").strip()]
    if missing:
        st.warning(
            "未检测到 API Key：**"
            + "、".join(missing)
            + "**。请把 `.env.example` 复制为 `.env` 并填写后重启应用。",
            icon=":material/key:",
        )
        return True
    return False


def stream_markdown(chunks: Iterable[str], placeholder: Any | None = None) -> str:
    """把流式文本写进页面，返回完整文本。"""
    box = placeholder if placeholder is not None else st.empty()
    parts: list[str] = []
    try:
        for chunk in chunks:
            if not chunk:
                continue
            parts.append(chunk)
            box.markdown("".join(parts) + " ▌")
    except Exception:
        if parts:
            box.markdown("".join(parts))
        raise

    text = "".join(parts).strip()
    box.markdown(text if text else "> 模型没有返回内容。")
    return text


def collect_stream(chunks: Iterable[str]) -> str:
    return "".join(chunk for chunk in chunks if chunk).strip()


def flash(message: str) -> None:
    st.session_state["_fm_flash"] = message


def show_flash() -> None:
    message = st.session_state.pop("_fm_flash", None)
    if message:
        st.toast(message, icon=":material/check_circle:")


def pdf_download(markdown_text: str, filename_stem: str, title: str, key: str = "") -> None:
    """生成 PDF 后再展示下载按钮，避免每次 rerun 都重新排版。"""
    if not (markdown_text or "").strip():
        return

    from utils.pdf_generator import markdown_to_pdf

    digest = hashlib.md5(markdown_text.encode("utf-8")).hexdigest()[:10]
    state_key = f"fm_pdf_path_{digest}_{key}"
    generate_key = f"fm_pdf_gen_{digest}_{key}"
    download_key = f"fm_pdf_dl_{digest}_{key}"

    left, right = st.columns([1, 1])
    if left.button("生成 PDF", key=generate_key, use_container_width=True):
        try:
            with st.spinner("正在排版 PDF（内置中文字体）…"):
                path = markdown_to_pdf(markdown_text, title=title)
            st.session_state[state_key] = str(path)
        except Exception as exc:
            st.error(f"PDF 生成失败：{exc}")

    path_str = st.session_state.get(state_key)
    if not path_str:
        right.caption("先点左侧生成，再下载。")
        return

    path = Path(path_str)
    if path.is_file():
        right.download_button(
            "下载 PDF",
            data=path.read_bytes(),
            file_name=f"{filename_stem}.pdf",
            mime="application/pdf",
            key=download_key,
            use_container_width=True,
        )
    else:
        right.caption("PDF 已过期，请重新生成。")


def chat_to_folder_panel(
    messages: Sequence[dict[str, Any]],
    title: str,
    key_prefix: str,
    hint: str = "",
) -> None:
    """会话记录按需存入学习文件夹：新建文件夹或选已有文件夹，存笔记或 .md 文件。"""
    has_content = any(
        str(m.get("content", "")).strip() and m.get("role") != "system"
        for m in messages
    )
    text = conversation_to_markdown(messages, title) if has_content else ""
    text_to_folder_panel(
        text,
        title,
        key_prefix,
        hint=hint,
        empty_hint="还没有对话内容，聊几轮再来保存。",
    )


def text_to_folder_panel(
    markdown_text: str,
    title: str,
    key_prefix: str,
    hint: str = "",
    empty_hint: str = "还没有可保存的内容。",
    caption: str = "保存是可选操作，不点不会写入任何位置。",
) -> None:
    """把一段 Markdown 内容按需存入学习文件夹（新建 / 已有，笔记 / .md 文件）。"""
    from utils import folders

    with st.expander(":material/folder_open: 存入学习文件夹", expanded=False):
        if not (markdown_text or "").strip():
            st.caption(empty_hint)
            return

        existing = folders.list_folders()
        st.caption(caption)

        targets = ["新建文件夹"]
        if existing:
            targets.append("选择已有文件夹")
        target = st.radio(
            "保存位置",
            targets,
            horizontal=True,
            key=f"{key_prefix}_target",
        )

        folder_id = ""
        new_name = ""
        if target == "选择已有文件夹":
            name_by_id = {f["id"]: f.get("name", "未命名文件夹") for f in existing}
            folder_id = st.selectbox(
                "选择文件夹",
                list(name_by_id),
                format_func=lambda fid: name_by_id.get(fid, fid),
                key=f"{key_prefix}_folder",
            )
        else:
            new_name = st.text_input(
                "新文件夹名称",
                value=(hint or title)[:30],
                key=f"{key_prefix}_new_name_{abs(hash(title)) % 100000}",
            )

        fmt = st.radio(
            "保存形式",
            ["存为一篇笔记", "生成 Markdown 文件"],
            horizontal=True,
            key=f"{key_prefix}_format",
        )

        if st.button(
            "存入文件夹",
            type="primary",
            use_container_width=True,
            key=f"{key_prefix}_save",
        ):
            if target == "新建文件夹":
                if not (new_name or "").strip():
                    st.warning("先给新文件夹起个名字。")
                    return
                folder = folders.create_folder(new_name)
                folder_id = folder["id"]
                folder_name = folder["name"]
            else:
                folder = folders.get_folder(folder_id)
                folder_name = (folder or {}).get("name", "")
                if folder is None:
                    st.error("目标文件夹不存在，可能已被删除。")
                    return

            if fmt == "生成 Markdown 文件":
                slug = (hint or title).replace(" ", "_")[:40]
                filename = f"{slug}_{datetime.now():%Y%m%d_%H%M}.md"
                item = folders.add_file(folder_id, filename, markdown_text.encode("utf-8"))
            else:
                item = folders.add_note(folder_id, title, markdown_text)

            if not item:
                st.error("保存失败，请检查文件夹状态后重试。")
                return
            flash(f"已存入文件夹「{folder_name}」")
            st.rerun()


def conversation_to_markdown(
    messages: Sequence[dict[str, Any]], title: str = "对话记录"
) -> str:
    parts = [f"# {title}", "", f"导出时间：{datetime.now():%Y-%m-%d %H:%M}", ""]
    for message in messages:
        role = message.get("role")
        if role == "system":
            continue
        who = "我" if role == "user" else "FocusMate"
        content = str(message.get("content", "")).strip()
        if not content:
            continue
        parts.extend([f"## {who}", "", content, ""])
    return "\n".join(parts)
