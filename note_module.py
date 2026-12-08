"""智能笔记：课件截图 / 板书 / 手写草稿 → 对话式整理，自动存入「笔记」文件夹。"""
from __future__ import annotations

import hashlib
from datetime import datetime

import streamlit as st

from utils.folders import add_note, ensure_folder, update_note
from utils.i18n import tr, with_ai_lang
from utils.icons import NOTES as ICON_NOTES
from utils.llm_client import LLMError, has_key, stream_chat, stream_vision
from utils.ui import (
    api_missing_notice,
    chip,
    collect_stream,
    flash,
    page_header,
    section_label,
    stream_markdown,
    text_to_folder_panel,
)

NOTES_FOLDER = "笔记"
MAX_MATERIALS = 6

VISION_PROMPT = """你是课件 / 板书转录助手。请忠实提取这张图片里的内容：
1. 页面标题与小标题；
2. 知识点、定义、结论，按层级列出；
3. 公式用纯文本（例如 F = ma），并说明它出现的上下文；
4. 图表、示意图、手写批注用 1-2 句描述其含义；
5. 看不清的内容标注「看不清」，禁止编造。

输出 Markdown 大纲，不要输出与图片无关的内容。"""

COMPOSE_SYSTEM = """你是 FocusMate 的笔记整理专家。你会收到多份素材转录（PPT / 板书 / 手写草稿）和用户要求，请整理成一份可以直接复习的结构化笔记。

要求：
- 输出完整 Markdown，第一行是一级标题（# ...），标题要具体，不要只写「笔记」；
- 结构建议：知识框架 → 核心概念 → 公式 / 定理 → 例题或推导 → 易错点 → 自测问题；
- 忠实于素材：素材里没有的数字和结论不要编造；不同素材冲突时明确指出；
- 公式用纯文本（例如 F = ma），不要输出 LaTeX；
- 中文输出，适度使用表格和列表，总长度 600-1200 字；
- 在网上寻找相关知识点，补全，给出详细内容。"""

REVISE_SYSTEM = """你是 FocusMate 的笔记整理专家。用户已有一份笔记草稿，现在提出修改要求。
请按用户要求重写整份笔记（输出完整新版，不要只给改动片段），保持 Markdown 结构清晰，公式用纯文本。
如果用户要求与素材转录冲突，以素材转录为准并说明。第一行保留或更新一级标题（# ...）。"""


def _key_of(files: list) -> str:
    return "|".join(hashlib.sha1(f.getvalue()).hexdigest()[:10] for f in files)


def _pdf_pages(data: bytes, limit: int) -> list[bytes]:
    try:
        try:
            import pymupdf as fitz
        except ImportError:
            import fitz  # 旧版 PyMuPDF 兼容
    except Exception as exc:
        raise RuntimeError("缺少 PyMuPDF，请先运行：pip install PyMuPDF") from exc
    pages: list[bytes] = []
    with fitz.open(stream=data, filetype="pdf") as doc:
        for page in doc:
            if len(pages) >= limit:
                break
            pix = page.get_pixmap(matrix=fitz.Matrix(1.6, 1.6), alpha=False)
            pages.append(pix.tobytes("jpeg", jpg_quality=85))
    return pages


def _expand_materials(files: list) -> list[dict]:
    """图片原样使用；PDF 逐页渲染成图片，总量不超过 MAX_MATERIALS。"""
    materials: list[dict] = []
    for file in files:
        if len(materials) >= MAX_MATERIALS:
            break
        data = file.getvalue()
        if file.name.lower().endswith(".pdf"):
            try:
                pages = _pdf_pages(data, MAX_MATERIALS - len(materials))
            except Exception as exc:
                st.error(tr(f"PDF「{file.name}」解析失败：{exc}",
                            f"Failed to render PDF “{file.name}”: {exc}"))
                continue
            if not pages:
                st.warning(tr(f"PDF「{file.name}」没有可渲染的页面。",
                              f"PDF “{file.name}” has no renderable pages."))
            for idx, page in enumerate(pages, 1):
                materials.append({
                    "name": tr(f"{file.name} · 第 {idx} 页", f"{file.name} · page {idx}"),
                    "bytes": page,
                })
        else:
            materials.append({"name": file.name, "bytes": data})
    return materials


def _reset_round(key: str, images: list[bytes]) -> None:
    st.session_state["note_key"] = key
    st.session_state["note_images"] = images
    st.session_state["note_names"] = []
    st.session_state["note_draft"] = ""
    st.session_state["note_sources"] = []
    st.session_state["note_messages"] = []
    st.session_state["note_saved_id"] = None
    st.session_state["note_title"] = ""


def _clear_round() -> None:
    st.session_state["note_upload_round"] = st.session_state.get("note_upload_round", 0) + 1
    _reset_round("", [])


def _draft_title(draft: str) -> str:
    for line in draft.splitlines():
        line = line.strip()
        if line.startswith("# "):
            return line[2:].strip()[:60]
    return ""


def _auto_save(draft: str) -> tuple[str, str] | None:
    """生成 / 修改后自动写入「笔记」文件夹；同一轮只更新同一条笔记。"""
    title = _draft_title(draft) or tr(
        f"智能笔记 · {datetime.now():%m-%d %H:%M}",
        f"Smart Note · {datetime.now():%m-%d %H:%M}",
    )
    folder = ensure_folder(NOTES_FOLDER)
    saved_id = st.session_state.get("note_saved_id")
    if saved_id:
        note = update_note(folder["id"], saved_id, title=title, content=draft)
        if note:
            st.session_state["note_title"] = title
            return title, note["id"]
    note = add_note(folder["id"], title, draft)
    if note:
        st.session_state["note_saved_id"] = note["id"]
        st.session_state["note_title"] = title
        return title, note["id"]
    return None


def _material_block(sources: list[dict]) -> str:
    return "\n\n".join(
        tr(f"### 素材 {i}\n{src['text']}", f"### Material {i}\n{src['text']}")
        for i, src in enumerate(sources, 1)
    )


def _generate(requirement: str) -> None:
    images = st.session_state.get("note_images") or []
    if not images:
        st.warning(tr("先上传至少一张素材（PPT 截图 / 板书 / 手写草稿）。",
                      "Upload at least one material first (slide, board or draft)."))
        return

    status = st.status(tr("AI 正在分析素材并生成笔记…", "AI is reading the materials and writing notes…"), expanded=True)
    with status:
        sources: list[dict] = []
        for idx, raw in enumerate(images, 1):
            st.write(tr(f"转录第 {idx}/{len(images)} 张素材 …",
                        f"Transcribing material {idx}/{len(images)} …"))
            try:
                text = collect_stream(stream_vision(raw, with_ai_lang(VISION_PROMPT)))
            except LLMError as exc:
                status.update(label=tr("素材分析失败", "Material analysis failed"), state="error")
                st.error(str(exc))
                return
            sources.append({
                "name": tr(f"素材 {idx}", f"Material {idx}"),
                "text": text or tr("（模型没有返回转录）", "(the model returned no transcription)"),
            })

        st.write(tr("整理成结构化笔记 …", "Composing structured notes …"))
        prompt = tr(
            f"用户要求：{requirement.strip() or '无特别要求，按默认结构整理。'}\n\n"
            f"【素材转录】\n{_material_block(sources)}\n\n请输出一份完整笔记。",
            f"User request: {requirement.strip() or 'No special request; use the default structure.'}\n\n"
            f"[Material transcripts]\n{_material_block(sources)}\n\n"
            "Output one complete note.",
        )
        try:
            draft = stream_markdown(
                stream_chat(
                    [
                        {"role": "system", "content": with_ai_lang(COMPOSE_SYSTEM)},
                        {"role": "user", "content": prompt},
                    ],
                    temperature=0.4,
                )
            )
        except LLMError as exc:
            status.update(label=tr("笔记生成失败", "Note generation failed"), state="error")
            st.error(str(exc))
            return
        if not draft:
            status.update(label=tr("笔记生成失败", "Note generation failed"), state="error")
            st.error(tr("模型没有返回内容，请稍后重试。", "The model returned nothing. Try again."))
            return

        st.session_state["note_sources"] = sources
        st.session_state["note_draft"] = draft
        saved = _auto_save(draft)
        status.update(label=tr("笔记已生成并入库", "Note generated and saved"), state="complete")

    messages = st.session_state["note_messages"]
    if requirement.strip():
        messages.append({"role": "user", "content": requirement.strip()})
    if saved:
        title, _ = saved
        messages.append(
            {
                "role": "assistant",
                "content": tr(
                    f"已根据 {len(images)} 页素材整理出笔记《{title}》，并自动存入「笔记」文件夹。",
                    f"Composed “{title}” from {len(images)} page(s) of material and saved it to the Notes folder.",
                ),
            }
        )
        flash(tr(f"笔记《{title}》已存入「笔记」文件夹",
                 f"Note “{title}” saved to the Notes folder"))
    else:
        messages.append(
            {"role": "assistant",
             "content": tr("笔记已生成，但写入文件夹失败，请稍后重试。",
                           "The note was generated but saving to the folder failed. Try again.")}
        )
    st.rerun()


def _revise(requirement: str) -> None:
    draft = st.session_state.get("note_draft") or ""
    sources = st.session_state.get("note_sources") or []
    prompt = tr(
        f"【素材转录】\n{_material_block(sources) or '（无素材转录）'}\n\n"
        f"【当前笔记草稿】\n{draft}\n\n"
        f"【用户要求】\n{requirement.strip()}\n\n请输出完整的新版笔记。",
        f"[Material transcripts]\n{_material_block(sources) or '(none)'}\n\n"
        f"[Current note draft]\n{draft}\n\n"
        f"[User request]\n{requirement.strip()}\n\n"
        "Output the complete new version of the note.",
    )
    with st.status(tr("按你的要求更新笔记…", "Updating the note as requested…"), expanded=True) as status:
        try:
            new_draft = stream_markdown(
                stream_chat(
                    [
                        {"role": "system", "content": with_ai_lang(REVISE_SYSTEM)},
                        {"role": "user", "content": prompt},
                    ],
                    temperature=0.4,
                )
            )
        except LLMError as exc:
            status.update(label=tr("更新失败", "Update failed"), state="error")
            st.error(str(exc))
            return
        if not new_draft:
            status.update(label=tr("更新失败", "Update failed"), state="error")
            st.error(tr("模型没有返回内容，请稍后重试。", "The model returned nothing. Try again."))
            return

        st.session_state["note_draft"] = new_draft
        saved = _auto_save(new_draft)
        status.update(label=tr("笔记已更新", "Note updated"), state="complete")

    messages = st.session_state["note_messages"]
    messages.append({"role": "user", "content": requirement.strip()})
    if saved:
        title, _ = saved
        messages.append(
            {"role": "assistant",
             "content": tr(f"已按你的要求更新笔记《{title}》，改动已同步到「笔记」文件夹。",
                           f"Updated “{title}” as requested; changes are synced to the Notes folder.")}
        )
        flash(tr("笔记已更新并同步到「笔记」文件夹",
                 "Note updated and synced to the Notes folder"))
    else:
        messages.append(
            {"role": "assistant",
             "content": tr("笔记已更新，但同步到文件夹失败，请稍后重试。",
                           "The note was updated but syncing to the folder failed. Try again.")}
        )
    st.rerun()


def render() -> None:
    page_header(
        ICON_NOTES,
        tr("智能笔记", "Smart Notes"),
        tr("上传课件截图、板书照片或手写草稿，提要求，AI 整理成结构化笔记，并自动存入「笔记」文件夹。",
           "Upload slides, board photos or handwritten drafts, tell AI how to organize them, "
           "and get structured notes saved to your Notes folder automatically."),
        "MODULE 05 / SMART NOTES",
    )
    api_missing_notice("QWEN_API_KEY", "DEEPSEEK_API_KEY")
    ready = has_key("QWEN_API_KEY") and has_key("DEEPSEEK_API_KEY")

    round_no = st.session_state.get("note_upload_round", 0)
    uploaded = st.file_uploader(
        tr("上传素材（PPT 截图 / PDF 课件 / 板书照片 / 手写草稿）",
           "Upload materials (slides / PDF / board photos / handwritten drafts)"),
        type=["png", "jpg", "jpeg", "webp", "pdf"],
        accept_multiple_files=True,
        key=f"note_upload_{round_no}",
    )
    files = list(uploaded or [])
    oversized = [f for f in files if len(f.getvalue()) > 15 * 1024 * 1024]
    if oversized:
        st.error(tr("部分文件超过 15MB，已忽略：" + "、".join(f.name for f in oversized),
                    "Some files exceed 15 MB and were skipped: " + ", ".join(f.name for f in oversized)))
        files = [f for f in files if f not in oversized]
    if len(files) > MAX_MATERIALS:
        st.warning(tr(f"一次最多 {MAX_MATERIALS} 份素材，已只保留前 {MAX_MATERIALS} 份。",
                      f"At most {MAX_MATERIALS} materials per round; only the first "
                      f"{MAX_MATERIALS} were kept."))
        files = files[:MAX_MATERIALS]

    key = _key_of(files)
    if st.session_state.get("note_key") != key:
        had_draft = bool(st.session_state.get("note_draft"))
        materials = _expand_materials(files)
        _reset_round(key, [m["bytes"] for m in materials])
        st.session_state["note_names"] = [m["name"] for m in materials]
        if had_draft:
            flash(tr("素材已变动，本轮笔记已重置，请重新生成",
                     "Materials changed — this round's note was reset. Generate again."))

    images = st.session_state.get("note_images") or []
    names = st.session_state.get("note_names") or []
    if images:
        cols = st.columns(min(len(images), 3))
        for idx, raw in enumerate(images):
            with cols[idx % len(cols)]:
                caption = names[idx] if idx < len(names) else tr(f"素材 {idx + 1}", f"Material {idx + 1}")
                st.image(raw, caption=caption, use_container_width=True)
    else:
        st.info(
            tr("支持 JPG / PNG / WebP 图片与 PDF 课件（自动渲染前 "
               f"{MAX_MATERIALS} 页）；PPT 可导出为 PDF 或截图后上传。",
               "JPG / PNG / WebP images and PDF decks are supported (the first "
               f"{MAX_MATERIALS} pages are rendered). Export PPT to PDF or upload screenshots.")
        )

    draft = st.session_state.get("note_draft") or ""
    generate_col, clear_col = st.columns([3, 1])
    if generate_col.button(
        tr("重新生成笔记", "Regenerate note") if draft else tr("生成笔记初稿", "Generate draft"),
        type="primary",
        use_container_width=True,
        disabled=not ready or not files,
    ):
        _generate("")
    if clear_col.button(tr("清空本轮", "Clear round"), use_container_width=True):
        _clear_round()
        st.rerun()

    notes_name = tr("笔记", "Notes")
    st.markdown(
        " ".join(
            [
                chip(tr(f"自动归入「{NOTES_FOLDER}」文件夹", f"Auto-filed into the {notes_name} folder"), "ok"),
                chip(tr(f"单轮最多 {MAX_MATERIALS} 页素材", f"Up to {MAX_MATERIALS} pages per round"), "ok"),
                chip(
                    tr("Qwen-VL + DeepSeek 待命", "Qwen-VL + DeepSeek ready")
                    if ready else tr("等待 API Key", "Waiting for API key"),
                    "ok" if ready else "warn",
                ),
            ]
        ),
        unsafe_allow_html=True,
    )

    sources = st.session_state.get("note_sources") or []

    if draft:
        st.markdown('<div class="fm-divider"></div>', unsafe_allow_html=True)
        section_label(tr("CURRENT NOTE / 当前笔记", "CURRENT NOTE"))
        st.markdown(draft)
        title = st.session_state.get("note_title") or tr("未命名", "Untitled")
        st.caption(
            tr(f"已自动同步到「{NOTES_FOLDER}」文件夹 · 《{title}》（可在学习首页查看）",
               f"Synced to the {notes_name} folder · “{title}” (view it from Home)")
        )
        text_to_folder_panel(
            draft,
            title if title != tr("未命名", "Untitled") else (_draft_title(draft) or tr("智能笔记", "Smart Note")),
            "note_folder",
            hint=tr("智能笔记", "Smart Notes"),
            caption=tr("这份笔记已自动存入「笔记」文件夹；也可以另存到其他学习文件夹。",
                       "This note is already in the Notes folder; you can also save a copy elsewhere."),
        )

    if sources:
        with st.expander(tr("查看素材转录（AI 提取的原始内容）",
                            "View material transcripts (raw AI extraction)")):
            for src in sources:
                st.markdown(f"**{src['name']}**")
                st.markdown(src["text"])

    st.markdown('<div class="fm-divider"></div>', unsafe_allow_html=True)
    section_label(tr("CHAT / 对笔记提要求", "CHAT / ASK FOR CHANGES"))

    for message in st.session_state.get("note_messages", []):
        role = message.get("role", "assistant")
        avatar = ":material/person:" if role == "user" else ":material/edit_note:"
        with st.chat_message(role, avatar=avatar):
            st.markdown(message.get("content", ""))

    if not draft:
        st.caption(
            tr("先上传素材并生成初稿；之后可以直接提要求，例如：按考试重点重排、"
               "补充两道例题、压缩成一页复习提纲。",
               "Upload materials and generate a draft first. Then ask for changes, e.g. "
               "reorder by exam priorities, add two worked examples, or condense to one page.")
        )

    requirement = st.chat_input(
        tr("提要求，例如：按章节整理、补充例题、压缩成复习提纲…",
           "Ask for changes: organize by chapter, add examples, condense…"),
        disabled=not ready,
    )
    if requirement:
        if draft:
            _revise(requirement)
        elif st.session_state.get("note_images"):
            _generate(requirement)
        else:
            st.warning(tr("先上传素材（PPT 截图 / 板书 / 手写草稿），再告诉我怎么整理。",
                          "Upload materials first, then tell me how to organize them."))
