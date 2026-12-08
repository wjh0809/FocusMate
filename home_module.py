"""学习首页：主题文件夹、文件总览与学习状态归档。"""
from __future__ import annotations

import hashlib
import html
import os
from datetime import datetime

import streamlit as st

from config import BASE_DIR, NAV_FOCUS, NAV_MISTAKE
from utils.folders import (
    add_file,
    add_note,
    create_folder,
    get_folder,
    list_folders,
    resolve_file,
    update_links,
)
from utils.i18n import LABEL_LANGS, LANG_LABELS, current_lang, is_en, set_lang, tr
from utils.storage import (
    due_count,
    is_due,
    list_focus_sessions,
    list_mistakes,
    mistake_stats,
)
from utils.ui import flash

ACCENTS = {
    "mint": ("#10B981", "#D1FAE5"),
    "sky": ("#3B82F6", "#DBEAFE"),
    "amber": ("#F59E0B", "#FEF3C7"),
    "violet": ("#8B5CF6", "#EDE9FE"),
    "teal": ("#14B8A6", "#CCFBF1"),
}

FOLDER_SVG = (
    '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" '
    'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
    '<path d="M3.5 7.5a2 2 0 0 1 2-2h3.4l2 2h7.6a2 2 0 0 1 2 2v7.5a2 2 0 0 1-2 2h-13a2 2 0 0 1-2-2z"/>'
    "</svg>"
)

SPARK_SVG = (
    '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" '
    'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
    '<path d="M12 3v18M3 12h18M6 6l12 12M18 6 6 18" opacity=".55"/>'
    '<circle cx="12" cy="12" r="2.4" fill="currentColor" stroke="none"/></svg>'
)

MASCOT_SVG = """
<svg viewBox="0 0 260 230" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="FocusMate 学习伙伴">
  <defs>
    <linearGradient id="fmBotBody" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0" stop-color="#5EEAD4"/><stop offset="1" stop-color="#10B981"/>
    </linearGradient>
    <linearGradient id="fmBotFace" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0" stop-color="#FFFFFF"/><stop offset="1" stop-color="#ECFDF5"/>
    </linearGradient>
  </defs>
  <circle cx="132" cy="120" r="94" fill="#D1FAE5" opacity=".55"/>
  <circle cx="132" cy="120" r="68" fill="#A7F3D0" opacity=".45"/>
  <path d="M58 198c0-10 9-18 20-18h108c11 0 20 8 20 18z" fill="#34D399" opacity=".3"/>
  <g class="fm-sparkle" transform="translate(176 52)">
    <circle r="17" fill="#FFFFFF"/>
    <path d="M-6 0.5 2 4.5M0 -7l3.5 8" stroke="#10B981" stroke-width="2.4" stroke-linecap="round"/>
  </g>
  <g transform="translate(26 62)">
    <rect width="56" height="32" rx="11" fill="#FFFFFF" stroke="#D1FAE5"/>
    <circle cx="14" cy="16" r="4" fill="#FBBF24"/>
    <text x="36" y="20" text-anchor="middle" font-size="10.5" fill="#059669"
      font-family="'Microsoft YaHei','PingFang SC',sans-serif">错题 +1</text>
  </g>
  <g transform="translate(200 166)">
    <path d="M0-10 3-3l7 0-5.6 4.4L6.6 8 0 3.8-6.6 8l2.2-6.6L-10-3l7 0z" fill="#FCD34D"/>
  </g>
  <g class="fm-bot">
    <path d="M132 34v17" stroke="#059669" stroke-width="5" stroke-linecap="round"/>
    <circle cx="132" cy="30" r="8" fill="#FBBF24"/>
    <rect x="50" y="92" width="16" height="34" rx="8" fill="#34D399"/>
    <rect x="198" y="92" width="16" height="34" rx="8" fill="#34D399"/>
    <rect x="64" y="50" width="136" height="116" rx="40" fill="url(#fmBotBody)"/>
    <rect x="80" y="70" width="104" height="78" rx="28" fill="url(#fmBotFace)"/>
    <circle cx="110" cy="106" r="7.5" fill="#065F46"/>
    <circle cx="158" cy="106" r="7.5" fill="#065F46"/>
    <circle cx="112.6" cy="103" r="2.4" fill="#FFFFFF"/>
    <circle cx="160.6" cy="103" r="2.4" fill="#FFFFFF"/>
    <circle cx="96" cy="122" r="4" fill="#6EE7B7" opacity=".85"/>
    <circle cx="172" cy="122" r="4" fill="#6EE7B7" opacity=".85"/>
    <path d="M114 127c6 7 26 7 32 0" stroke="#10B981" stroke-width="4.5" stroke-linecap="round" fill="none"/>
    <rect x="88" y="166" width="88" height="32" rx="16" fill="#059669"/>
    <rect x="100" y="176" width="64" height="13" rx="6.5" fill="#FDE68A"/>
    <rect x="76" y="150" width="22" height="30" rx="11" fill="#10B981" transform="rotate(20 76 150)"/>
    <rect x="162" y="150" width="22" height="30" rx="11" fill="#10B981" transform="rotate(-20 162 150)"/>
  </g>
</svg>
"""


def _mascot_svg() -> str:
    return MASCOT_SVG.replace(
        "错题 +1", tr("错题 +1", "Mistake")
    ).replace("FocusMate 学习伙伴", "FocusMate study buddy")


def _greeting() -> str:
    hour = datetime.now().hour
    if 5 <= hour < 11:
        return tr("早上好", "Good morning")
    if 11 <= hour < 13:
        return tr("中午好", "Good afternoon")
    if 13 <= hour < 18:
        return tr("下午好", "Good afternoon")
    return tr("晚上好", "Good evening")


def _display_name() -> str:
    name = str(st.session_state.get("fm_user_name") or "").strip()
    if not name:
        name = os.environ.get("FOCUSMATE_USER_NAME", "").strip()
    return name or tr("同学", "there")


def _accent(folder: dict) -> tuple[str, str]:
    return ACCENTS.get(str(folder.get("accent")), ACCENTS["mint"])


def _folder_icon(color: str) -> str:
    return f'<span class="fm-folder-icon" style="color:{color}">{FOLDER_SVG}</span>'


def _size_text(size: int) -> str:
    if size >= 1024 * 1024:
        return f"{size / 1024 / 1024:.1f} MB"
    if size >= 1024:
        return f"{size / 1024:.0f} KB"
    return f"{size} B"


def _duration_text(seconds: float) -> str:
    seconds = int(seconds or 0)
    if seconds >= 3600:
        hours, rem = divmod(seconds, 3600)
        minutes = rem // 60
        if is_en():
            return f"{hours} h {minutes} min"
        return f"{hours} 小时 {minutes} 分"
    if seconds >= 60:
        minutes, secs = divmod(seconds, 60)
        if is_en():
            return f"{minutes} min {secs} s"
        return f"{minutes} 分 {secs} 秒"
    return f"{seconds}s" if is_en() else f"{seconds} 秒"


def _counts(folder: dict) -> str:
    if is_en():
        return (
            f"{len(folder.get('notes', []))} notes · "
            f"{len(folder.get('files', []))} files · "
            f"{len(folder.get('mistake_ids', []))} mistakes · "
            f"{len(folder.get('focus_session_ids', []))} sessions"
        )
    return (
        f"{len(folder.get('notes', []))} 篇笔记 · "
        f"{len(folder.get('files', []))} 份资料 · "
        f"{len(folder.get('mistake_ids', []))} 道错题 · "
        f"{len(folder.get('focus_session_ids', []))} 段状态"
    )


def _home_header() -> str:
    left, right, lang_col = st.columns([1.55, 1, 0.55], vertical_alignment="bottom")
    with left:
        st.markdown(
            f"""
            <div class="fm-home-hello">{_greeting()}{", " if is_en() else "，"}{html.escape(_display_name())}</div>
            <div class="fm-home-sub">{
                tr("今天也一起，把不会的变成会的。",
                   "Let's turn what you don't know into what you do.")
            }</div>
            """,
            unsafe_allow_html=True,
        )
    with right:
        query = st.text_input(
            tr("搜索文件", "Search files"),
            placeholder=tr("搜索文件夹 / 笔记…", "Search folders / notes…"),
            label_visibility="collapsed",
            icon=":material/search:",
            key="home_search",
        )
    with lang_col:
        labels = list(LANG_LABELS.values())
        choice = st.selectbox(
            tr("界面语言", "Language"),
            labels,
            index=labels.index(LANG_LABELS[current_lang()]),
            label_visibility="collapsed",
            key="home_lang_select",
        )
        if choice in LABEL_LANGS and LABEL_LANGS[choice] != current_lang():
            set_lang(LABEL_LANGS[choice])
            st.rerun()
    return (query or "").strip()


def _hero() -> None:
    due = due_count()
    with st.container(key="fm_hero"):
        left, right = st.columns([1.62, 1], vertical_alignment="center")
        with left:
            st.markdown(
                f"""
                <div class="fm-home-badge">{SPARK_SVG}
                  <span>{tr(f"今日待复习 {due} 题 · 拍照即重构", f"{due} due for review · snap & rebuild")}</span>
                </div>
                <div class="fm-home-title">{tr("错题不该被重复错，", "Mistakes shouldn't repeat.")}
                <br><span>{tr("让 AI 陪你把漏洞补上。", "Let AI help you close the gaps.")}</span></div>
                <div class="fm-home-desc">{
                    tr("上传一张错题照片，自动还原题干、定位考点、诊断错因，"
                       "再生成同源题并按艾宾浩斯节奏提醒复习。",
                       "Upload a photo of a wrong answer. We restore the question, "
                       "locate the key concept, diagnose the error, generate similar "
                       "problems and schedule reviews with spaced repetition.")
                }</div>
                """,
                unsafe_allow_html=True,
            )
            if st.button(
                tr("开始错题重构", "Start rebuilding"),
                type="primary",
                key="home_start_mistake",
            ):
                st.session_state["_pending_page"] = NAV_MISTAKE
                st.rerun()
        with right:
            st.markdown(
                f'<div class="fm-home-art">{_mascot_svg()}</div>',
                unsafe_allow_html=True,
            )


def _new_folder_form(form_key: str, compact: bool = False) -> None:
    with st.form(form_key, clear_on_submit=True):
        name = st.text_input(
            tr("文件夹名称", "Folder name"),
            placeholder=tr("例如：物理 · 力学 / 高数期末", "e.g. Physics · Mechanics / Calculus finals"),
            max_chars=30,
            label_visibility="collapsed",
        )
        if st.form_submit_button(
            tr("创建文件夹", "Create folder"),
            type="primary",
            use_container_width=compact,
            icon=":material/create_new_folder:",
        ):
            if not name.strip():
                st.warning(tr("先给文件夹起个名字。", "Give the folder a name first."))
                return
            folder = create_folder(name)
            flash(tr(f"已创建文件夹「{folder['name']}」", f"Folder “{folder['name']}” created"))
            st.rerun()


def _folder_card(folder: dict) -> None:
    color, soft = _accent(folder)
    folder_id = folder.get("id", "")
    latest_note = next(
        (note.get("title", "") for note in folder.get("notes", []) if note.get("title")),
        "",
    )
    html_block = f"""
    <div class="fm-folder-top">
      <span class="fm-folder-badge" style="background:{soft};color:{color}">{_folder_icon(color)}</span>
      <div>
        <div class="fm-folder-name">{html.escape(folder.get("name", tr("未命名文件夹", "Untitled folder")))}</div>
        <div class="fm-folder-meta">{html.escape(_counts(folder))}</div>
      </div>
    </div>
    <div class="fm-folder-note">{
        html.escape(latest_note or tr("还没有笔记，点开建立第一条。",
                                      "No notes yet — open it to add the first one."))
    }</div>
    """
    with st.container(key=f"fm_fcard_{folder_id}"):
        st.markdown(html_block, unsafe_allow_html=True)
        if st.button(
            tr("打开文件夹", "Open folder"),
            key=f"fm_open_{folder_id}",
            use_container_width=True,
        ):
            st.session_state["home_folder_open"] = folder_id
            st.rerun()


def _matches(folder: dict, query: str) -> bool:
    if not query:
        return True
    needle = query.lower()
    if needle in str(folder.get("name", "")).lower():
        return True
    for note in folder.get("notes", []):
        if needle in str(note.get("title", "")).lower():
            return True
        if needle in str(note.get("content", "")).lower():
            return True
    for file in folder.get("files", []):
        if needle in str(file.get("name", "")).lower():
            return True
    return False


def _files_window(query: str) -> None:
    folders = [folder for folder in list_folders() if _matches(folder, query)]
    stats = mistake_stats()
    note_total = sum(len(folder.get("notes", [])) for folder in folders)
    with st.container(key="fm_files_window"):
        head_left, head_right = st.columns([3.4, 1.15], vertical_alignment="center")
        with head_left:
            st.markdown(
                f"""
                <div class="fm-files-head">
                  <div>
                    <div class="fm-files-title">{tr("文件", "Files")}</div>
                    <div class="fm-files-sub">{
                        tr(f"{len(folders)} 个主题文件夹 · {note_total} 篇笔记 · "
                           f"错题本 {stats['total']} 题，点开即可查看往期数据",
                           f"{len(folders)} folders · {note_total} notes · "
                           f"{stats['total']} mistakes. Open a folder to see its history.")
                    }</div>
                  </div>
                </div>
                """,
                unsafe_allow_html=True,
            )
        with head_right:
            with st.popover(
                tr("新建文件夹", "New folder"),
                use_container_width=True,
                icon=":material/create_new_folder:",
            ):
                st.caption(tr("按主题整理笔记、资料、错题与专注记录。",
                              "Organize notes, files, mistakes and focus sessions by topic."))
                _new_folder_form("fm_new_folder_form")

        if not folders:
            empty_title = (
                tr("没有匹配的文件夹", "No matching folders")
                if query
                else tr("先建一个属于你的文件夹", "Create your first folder")
            )
            empty_sub = (
                tr("换个关键词试试，或新建一个主题。", "Try another keyword or create a topic.")
                if query
                else tr("例如「物理 · 力学」，把笔记、资料和错题收在一起。",
                        "e.g. “Physics · Mechanics” — keep notes, files and mistakes together.")
            )
            st.markdown(
                f"""
                <div class="fm-empty-files">
                  <div class="fm-empty-icon">{FOLDER_SVG}</div>
                  <div class="fm-empty-title">{empty_title}</div>
                  <div class="fm-empty-sub">{empty_sub}</div>
                </div>
                """,
                unsafe_allow_html=True,
            )
            if not query:
                _new_folder_form("fm_new_folder_form_empty")
            return

        columns = st.columns(3)
        for index, folder in enumerate(folders):
            with columns[index % 3]:
                _folder_card(folder)


def _notes_tab(folder: dict) -> None:
    folder_id = folder["id"]
    with st.form(f"fm_note_form_{folder_id}", clear_on_submit=True):
        title = st.text_input(
            tr("笔记标题", "Note title"),
            placeholder=tr("例如：动量守恒的三个陷阱", "e.g. Three pitfalls of momentum conservation"),
        )
        content = st.text_area(
            tr("笔记内容", "Note content"),
            height=140,
            placeholder=tr("支持 Markdown：公式、列表、结论都可以写。",
                           "Markdown supported: formulas, lists and conclusions."),
        )
        submitted = st.form_submit_button(
            tr("保存笔记", "Save note"), type="primary", use_container_width=True
        )
    if submitted:
        note = add_note(folder_id, title, content)
        if note:
            flash(tr(f"笔记「{note['title']}」已保存", f"Note “{note['title']}” saved"))
            st.rerun()
        else:
            st.warning(tr("标题和内容至少写一项。", "Write a title or some content."))

    notes = folder.get("notes", [])
    if not notes:
        st.caption(tr("这个文件夹还没有笔记。", "This folder has no notes yet."))
        return
    for note in notes:
        created = str(note.get("created_at", "")).replace("T", " ")[:16]
        with st.expander(f"{note.get('title', tr('随手笔记', 'Quick note'))} · {created}"):
            st.markdown(note.get("content") or tr("（空笔记）", "(empty note)"))
            st.caption(tr(f"创建于 {created}", f"Created {created}"))


def _files_tab(folder: dict) -> None:
    folder_id = folder["id"]
    uploaded = st.file_uploader(
        tr("添加资料（PPT / PDF / 图片 / 文档）", "Add files (PPT / PDF / images / docs)"),
        accept_multiple_files=True,
        key=f"fm_upload_{folder_id}",
    )
    seen_key = f"fm_upload_seen_{folder_id}"
    seen: set[str] = st.session_state.setdefault(seen_key, set())
    added = 0
    if uploaded:
        for uploaded_file in uploaded:
            data = uploaded_file.getvalue()
            digest = hashlib.sha1(data).hexdigest()
            if digest in seen:
                continue
            item = add_file(folder_id, uploaded_file.name, data)
            seen.add(digest)
            if item:
                added += 1
    if added:
        flash(tr(f"已添加 {added} 份资料到「{folder.get('name', '')}」",
                 f"Added {added} file(s) to “{folder.get('name', '')}”"))
        st.rerun()

    files = folder.get("files", [])
    if not files:
        st.caption(tr("还没有资料，上传后会出现在这里。",
                      "No files yet — uploads will appear here."))
        return
    for item in files:
        row_left, row_right = st.columns([3.4, 1], vertical_alignment="center")
        with row_left:
            st.markdown(
                f"""
                <div class="fm-file-row">
                  <span class="fm-file-name">{html.escape(item.get('name', tr('资料', 'File')))}</span>
                  <span class="fm-file-meta">{_size_text(int(item.get('size', 0)))} ·
                  {str(item.get('created_at', ''))[:10]}</span>
                </div>
                """,
                unsafe_allow_html=True,
            )
        path = resolve_file(item.get("stored_path", ""))
        with row_right:
            if path is None:
                st.caption(tr("文件缺失", "File missing"))
            else:
                st.download_button(
                    tr("下载", "Download"),
                    data=path.read_bytes(),
                    file_name=item.get("name", tr("资料", "File")),
                    key=f"fm_dl_{item.get('id', '')}",
                    use_container_width=True,
                )


def _mistakes_tab(folder: dict) -> None:
    folder_id = folder["id"]
    mistakes = list_mistakes()
    by_id = {item["id"]: item for item in mistakes}
    defaults = [mid for mid in folder.get("mistake_ids", []) if mid in by_id]
    labels = {
        item["id"]: f"{str(item.get('title', tr('未命名', 'Untitled')))[:22]} · {str(item.get('created_at', ''))[:10]}"
        for item in mistakes
    }
    with st.form(f"fm_mistake_links_{folder_id}"):
        chosen = st.multiselect(
            tr("关联错题", "Linked mistakes"),
            options=list(by_id),
            default=defaults,
            format_func=lambda mid: labels.get(mid, mid),
            placeholder=tr("从错题本里挑选要归入这个文件夹的题目",
                           "Pick mistakes to file under this folder"),
        )
        saved = st.form_submit_button(
            tr("保存关联", "Save links"), type="primary", use_container_width=True
        )
    if saved:
        update_links(folder_id, mistake_ids=chosen)
        flash(tr("错题关联已更新", "Mistake links updated"))
        st.rerun()

    if not chosen:
        st.caption(tr("还没有关联错题，可从上方选择，或去错题本新增。",
                      "No linked mistakes yet. Pick some above or add new ones."))
        if st.button(
            tr("去错题重构", "Open mistake rebuilder"),
            key=f"fm_go_mistake_{folder_id}",
            use_container_width=False,
        ):
            st.session_state["_pending_page"] = NAV_MISTAKE
            st.rerun()
        return

    for mid in chosen:
        item = by_id.get(mid)
        if item is None:
            continue
        if is_due(item):
            state = tr("今日待复习", "Due today")
        elif not item.get("next_review"):
            state = tr("已掌握", "Mastered")
        else:
            state = tr(f"下次 {item['next_review']}", f"Next {item['next_review']}")
        image_col, body_col = st.columns([1, 3.2], vertical_alignment="top")
        image_path = item.get("image_path")
        with image_col:
            if image_path:
                absolute = BASE_DIR / image_path
                if absolute.is_file():
                    st.image(str(absolute), width=110)
        with body_col:
            st.markdown(f"**{item.get('title', tr('未命名错题', 'Untitled mistake'))}**")
            st.caption(f"{str(item.get('created_at', ''))[:10]} · {state}")
            with st.expander(tr("查看解析", "View analysis")):
                st.markdown(item.get("analysis", "") or tr("（无解析）", "(no analysis)"))


def _status_tab(folder: dict) -> None:
    folder_id = folder["id"]
    sessions = list_focus_sessions(limit=12)
    by_id = {item["id"]: item for item in sessions}
    defaults = [sid for sid in folder.get("focus_session_ids", []) if sid in by_id]

    def label(sid: str) -> str:
        item = by_id.get(sid, {})
        stats = item.get("stats", {}) or {}
        created = str(item.get("created_at", "")).replace("T", " ")[:16]
        return (
            f"{created} · {_duration_text(item.get('duration', 0))} · "
            f"{tr('均分', 'avg')} {round(float(stats.get('avg_score', 0) or 0))}"
        )

    with st.form(f"fm_focus_links_{folder_id}"):
        chosen = st.multiselect(
            tr("关联学习状态", "Linked focus sessions"),
            options=list(by_id),
            default=defaults,
            format_func=label,
            placeholder=tr("挑选要归档的实时监测记录",
                           "Pick focus sessions to file here"),
        )
        saved = st.form_submit_button(
            tr("保存关联", "Save links"), type="primary", use_container_width=True
        )
    if saved:
        update_links(folder_id, focus_session_ids=chosen)
        flash(tr("学习状态归档已更新", "Focus session links updated"))
        st.rerun()

    if not chosen:
        st.caption(tr("还没有关联专注记录，去「专注防线」完成一次实时监测吧。",
                      "No focus sessions linked yet. Run a session in Focus Guard."))
        if st.button(
            tr("去专注防线", "Open focus guard"),
            key=f"fm_go_focus_{folder_id}",
            use_container_width=False,
        ):
            st.session_state["_pending_page"] = NAV_FOCUS
            st.rerun()
        return

    total_seconds = 0.0
    scores: list[float] = []
    distractions = 0
    for sid in chosen:
        item = by_id.get(sid, {})
        stats = item.get("stats", {}) or {}
        total_seconds += float(item.get("duration", 0) or 0)
        scores.append(float(stats.get("avg_score", 0) or 0))
        distractions += int(stats.get("distraction_count", 0) or 0)

    metric_cols = st.columns(3)
    metric_cols[0].metric(tr("累计专注", "Total focus"), _duration_text(total_seconds))
    metric_cols[1].metric(
        tr("平均专注分", "Avg. score"),
        f"{round(sum(scores) / len(scores)) if scores else 0}",
    )
    metric_cols[2].metric(tr("走神次数", "Away count"), distractions)

    for sid in chosen:
        item = by_id.get(sid, {})
        stats = item.get("stats", {}) or {}
        with st.expander(label(sid)):
            st.markdown(
                tr(
                    f"- 专注占比：{round(float(stats.get('focus_ratio', 0) or 0) * 100)}%\n"
                    f"- 最长连续专注：{_duration_text(stats.get('longest_focus_seconds', 0))}\n"
                    f"- 走神：{int(stats.get('distraction_count', 0) or 0)} 次 / "
                    f"{_duration_text(stats.get('distraction_seconds', 0))}\n"
                    f"- 闭眼困倦：{int(stats.get('drowsy_count', 0) or 0)} 次\n"
                    f"- 离开画面：{int(stats.get('offscreen_count', 0) or 0)} 次",
                    f"- Focus ratio: {round(float(stats.get('focus_ratio', 0) or 0) * 100)}%\n"
                    f"- Longest focus: {_duration_text(stats.get('longest_focus_seconds', 0))}\n"
                    f"- Away: {int(stats.get('distraction_count', 0) or 0)} times / "
                    f"{_duration_text(stats.get('distraction_seconds', 0))}\n"
                    f"- Drowsy: {int(stats.get('drowsy_count', 0) or 0)} times\n"
                    f"- Off-screen: {int(stats.get('offscreen_count', 0) or 0)} times",
                )
            )


def _folder_detail(folder: dict) -> None:
    back_col, _ = st.columns([1, 3.2], vertical_alignment="center")
    with back_col:
        if st.button(tr("← 返回文件", "← Back to files"), key="fm_folder_back", use_container_width=True):
            st.session_state.pop("home_folder_open", None)
            st.rerun()

    color, _soft = _accent(folder)
    created = str(folder.get("created_at", "")).replace("T", " ")[:16]
    updated = str(folder.get("updated_at", "")).replace("T", " ")[:16]
    st.markdown(
        f"""
        <div class="fm-folder-detail-head">
          <span class="fm-folder-detail-icon" style="color:{color}">{FOLDER_SVG}</span>
          <div>
            <div class="fm-folder-detail-title">{
                html.escape(folder.get('name', tr('未命名文件夹', 'Untitled folder')))
            }</div>
            <div class="fm-folder-detail-sub">{html.escape(_counts(folder))} · {
                tr(f"创建 {created} · 更新 {updated}", f"created {created} · updated {updated}")
            }</div>
          </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    with st.container(key="fm_folder_page"):
        notes_count = len(folder.get("notes", []))
        files_count = len(folder.get("files", []))
        mistake_count = len(folder.get("mistake_ids", []))
        status_count = len(folder.get("focus_session_ids", []))
        notes_tab, files_tab, mistakes_tab, status_tab = st.tabs(
            [
                tr(f"笔记 {notes_count}", f"Notes {notes_count}"),
                tr(f"资料 {files_count}", f"Files {files_count}"),
                tr(f"错题 {mistake_count}", f"Mistakes {mistake_count}"),
                tr(f"学习状态 {status_count}", f"Focus {status_count}"),
            ]
        )
        with notes_tab:
            _notes_tab(folder)
        with files_tab:
            _files_tab(folder)
        with mistakes_tab:
            _mistakes_tab(folder)
        with status_tab:
            _status_tab(folder)


def render() -> None:
    open_id = st.session_state.get("home_folder_open")
    folder = get_folder(open_id) if open_id else None
    if open_id and folder is None:
        st.session_state.pop("home_folder_open", None)

    if folder is not None:
        _folder_detail(folder)
        return

    query = _home_header()
    _hero()
    _files_window(query)
