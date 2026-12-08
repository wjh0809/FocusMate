"""错题重构：Qwen-VL 识题 → 同源题生成 → 错题本 + 艾宾浩斯复习计划。"""
from __future__ import annotations

import hashlib
import html

import streamlit as st

from config import BASE_DIR, EBBINGHAUS_INTERVALS, NAV_FEYNMAN
from utils.i18n import tr, with_ai_lang
from utils.icons import MISTAKE as ICON_MISTAKE
from utils.llm_client import LLMError, has_key, stream_chat, stream_vision
from utils.qr import mobile_upload_url, qr_data_uri
from utils.storage import (
    add_mistake,
    is_due,
    list_mistakes,
    mark_reviewed,
    mistake_stats,
    save_mobile_upload,
    update_mistake,
)
from utils.ui import (
    api_missing_notice,
    flash,
    page_header,
    pdf_download,
    section_label,
    stream_markdown,
    text_to_folder_panel,
)

MISTAKE_ANALYSIS_PROMPT = """你是一名严谨的错题重构教练，擅长数理化与工科题目。
请识别这张错题照片（可能包含题目、手写过程、批改痕迹），严格按 Markdown 输出：

## 题目还原
忠实转述题干和已知条件；看不清的内容标注「无法辨认」，禁止编造数据。

## 考点定位
- 知识点：...
- 核心方法：...

## 解题路径
1. ...
2. ...

## 错因诊断
结合可见的作答 / 批改痕迹推测；如果信息不足就写「仅凭照片无法判断」。

## 易错提醒
- ...

要求：公式使用纯文本（例如 F = ma），不要输出 LaTeX；总字数控制在 500 字以内。"""

SIMILAR_PROMPT = """基于下面的错题解析，生成 3 道「同源题」，由易到难。

要求：
- 保留核心考点与解题方法，但更换情境、数据和设问角度；
- 不要照抄原题；
- 每题包含【题目】【关键提示】【答案】，答案简述关键步骤；
- 使用 Markdown，标题为「## 同源题 1 / 2 / 3」；
- 公式使用纯文本，不要输出 LaTeX。

错题解析：
{analysis}"""


def _reset_upload_state(image_hash: str) -> None:
    if st.session_state.get("mistake_hash") == image_hash:
        return
    st.session_state["mistake_hash"] = image_hash
    st.session_state["mistake_analysis"] = ""
    st.session_state["mistake_similar"] = ""
    st.session_state["mistake_saved_id"] = None


def _report_title(analysis: str) -> str:
    for raw in (analysis or "").splitlines():
        line = raw.strip().lstrip("#>-*• ").strip()
        if line and not line.startswith("|"):
            return line[:24]
    return tr("错题重构", "Mistake Rebuild")


def _pending_mobile_image() -> tuple[bytes | None, dict | None]:
    pending = st.session_state.get("_mobile_sync_pending")
    if not isinstance(pending, dict) or not pending.get("path"):
        return None, None
    stamp = pending.get("saved_at")
    if st.session_state.get("mistake_mobile_at") == stamp:
        data = st.session_state.get("mistake_mobile_bytes")
        return (data if isinstance(data, bytes) else None), pending
    path = (BASE_DIR / pending["path"]).resolve()
    try:
        data = path.read_bytes() if BASE_DIR.resolve() in path.parents and path.is_file() else None
    except OSError:
        data = None
    st.session_state["mistake_mobile_at"] = stamp
    st.session_state["mistake_mobile_bytes"] = data
    return data, pending


def _render_history() -> None:
    st.markdown('<div class="fm-divider"></div>', unsafe_allow_html=True)
    section_label(tr("MISTAKE BOOK / 艾宾浩斯复习", "MISTAKE BOOK / EBBINGHAUS REVIEW"))
    stats = mistake_stats()
    col1, col2, col3 = st.columns(3)
    col1.metric(tr("错题总数", "Mistakes"), stats["total"])
    col2.metric(tr("今日待复习", "Due today"), stats["due"])
    col3.metric(tr("已掌握", "Mastered"), stats["mastered"])
    st.caption(
        tr("复习节点：录入后第 "
           + " / ".join(str(day) for day in EBBINGHAUS_INTERVALS)
           + " 天，点「标记今日已复习」自动推进。",
           "Review intervals: days "
           + " / ".join(str(day) for day in EBBINGHAUS_INTERVALS)
           + " after adding; “Mark reviewed today” advances the schedule.")
    )

    items = list_mistakes()
    if not items:
        st.info(tr("错题本还是空的。上传一道错题，FocusMate 会帮你建立复习节奏。",
                   "Your mistake book is empty. Upload one and FocusMate will build a review schedule."))
        return

    due_only = st.toggle(tr("只显示今日待复习", "Only due today"), value=False)
    if due_only:
        items = [item for item in items if is_due(item)]
        if not items:
            st.success(tr("今天的复习任务已清空", "Today's review queue is clear"))
            return

    for item in items[:30]:
        item_id = item.get("id", "")
        count = int(item.get("review_count", 0))
        next_review = item.get("next_review")
        due = is_due(item)
        if not next_review:
            marker, state = ":material/check_circle:", tr("已掌握", "Mastered")
        elif due:
            marker, state = ":material/error:", tr("今日待复习", "Due today")
        else:
            marker, state = ":material/schedule:", tr(f"下次 {next_review}", f"Next {next_review}")

        title = item.get("title", tr("未命名错题", "Untitled mistake"))
        created = (item.get("created_at") or "")[:10]
        with st.expander(f"{marker} {title} · {created}"):
            st.caption(
                tr(f"状态：{state} · 已完成 {min(count, len(EBBINGHAUS_INTERVALS))}/"
                   f"{len(EBBINGHAUS_INTERVALS)} 次复习 · 录入 {created}",
                   f"Status: {state} · {min(count, len(EBBINGHAUS_INTERVALS))}/"
                   f"{len(EBBINGHAUS_INTERVALS)} reviews · added {created}")
            )

            image_path = item.get("image_path")
            if image_path:
                absolute = BASE_DIR / image_path
                if absolute.is_file():
                    st.image(str(absolute), width=320)

            st.markdown(item.get("analysis", ""))
            similar = item.get("similar_questions", "")
            if similar:
                with st.expander(tr(":material/science: 查看同源题", ":material/science: View sibling questions")):
                    st.markdown(similar)

            action1, action2 = st.columns(2)
            if action1.button(
                tr("标记今日已复习", "Mark reviewed today"),
                key=f"review_{item_id}",
                use_container_width=True,
                disabled=not next_review,
            ):
                updated = mark_reviewed(item_id)
                if updated:
                    if updated.get("next_review"):
                        flash(tr(f"复习完成，下次复习：{updated['next_review']}",
                                 f"Reviewed. Next up: {updated['next_review']}"))
                    else:
                        flash(tr("全部复习节点已完成，标记为掌握！",
                                 "All reviews done — marked as mastered!"))
                    st.rerun()

            if action2.button(
                tr("用费曼法讲这题", "Explain this with Feynman"),
                key=f"feynman_{item_id}",
                use_container_width=True,
            ):
                st.session_state["_pending_page"] = NAV_FEYNMAN
                st.session_state["feynman_pending_topic"] = title
                st.rerun()

            with st.expander(tr("导出这道错题", "Export this mistake")):
                content = f"# {title}\n\n{item.get('analysis', '').strip()}"
                if similar:
                    content += f"\n\n---\n\n{similar}"
                pdf_download(
                    content,
                    f"mistake_{item_id}",
                    tr("错题重构 · 同源题报告", "Mistake Rebuild · Sibling Question Report"),
                    key=f"history_{item_id}",
                )


def _mobile_qr_markup() -> str:
    url = mobile_upload_url()
    uri = qr_data_uri(url)
    if not uri:
        return (
            '<div class="fm-qr-card fm-qr-fallback">'
            f"<span>{tr('手机访问', 'Open on phone')}</span><b>{html.escape(url)}</b></div>"
        )
    return (
        f'<a class="fm-qr-card" href="{html.escape(url)}" target="_blank" '
        f'rel="noopener noreferrer" title="{tr("用手机扫码打开上传页", "Scan to open the upload page on your phone")} · {html.escape(url)}">'
        f'<img src="{uri}" alt="{tr("手机扫码上传错题二维码", "QR code for mobile upload")}" />'
        f"<span>{tr('手机扫码上传', 'Scan to upload')}</span></a>"
    )


def _mobile_help() -> None:
    url = mobile_upload_url()
    with st.expander(tr("手机扫码打不开？", "QR code not opening?"), expanded=False):
        st.markdown(
            tr(
                "1. 确认手机连的是与电脑**同一个 Wi-Fi**（不是移动数据），也别连访客网络。\n"
                "2. 校园网、公司网常开启「客户端隔离」，手机访问不到电脑：可让"
                "**手机开热点、电脑连热点**，或用**手机 USB 共享网络**，刷新本页后二维码会自动换成新地址。\n"
                f"3. 也可以让手机浏览器直接访问：`{url}`",
                "1. Make sure your phone is on the **same Wi-Fi** as the computer "
                "(not mobile data) and not a guest network.\n"
                "2. Campus/corporate Wi-Fi often enables client isolation, so the phone "
                "cannot reach the computer. Turn on a **phone hotspot and connect the "
                "computer to it**, or use **USB tethering**, then refresh this page — the "
                "QR code will point to the new address.\n"
                f"3. You can also open this URL directly on your phone: `{url}`",
            )
        )


def render() -> None:
    page_header(
        ICON_MISTAKE,
        tr("错题重构", "Mistake Rebuild"),
        tr("拍一张错题，还原题目与错因，再让 AI 生成 3 道同源题并安排复习。",
           "Snap a wrong answer, restore the question and error, then let AI "
           "create 3 sibling problems and a review schedule."),
        "MODULE 02 / MISTAKE REBUILD",
        meta=_mobile_qr_markup(),
    )
    _mobile_help()
    api_missing_notice("QWEN_API_KEY")

    uploaded = st.file_uploader(
        tr("上传错题照片", "Upload a mistake photo"),
        type=["png", "jpg", "jpeg", "webp"],
        accept_multiple_files=False,
    )
    mobile_raw, mobile_meta = _pending_mobile_image()

    raw: bytes | None = None
    source_kind = "upload"
    image_caption = tr("待重构的错题", "Mistake to rebuild")
    if uploaded is not None:
        raw = uploaded.getvalue()
    elif mobile_raw is not None:
        raw = mobile_raw
        source_kind = "mobile"
        stamp = str((mobile_meta or {}).get("saved_at", "")).replace("T", " ")
        image_caption = tr(f"来自手机同步 · {stamp[5:16]}", f"Synced from phone · {stamp[5:16]}") if stamp else tr("来自手机同步", "Synced from phone")

    if raw is None:
        st.info(
            tr("支持 JPG / PNG / WebP，建议光线均匀、题目占满画面；"
               "手机端上传后会自动同步到这里。",
               "JPG / PNG / WebP supported. Use even lighting and fill the frame; "
               "uploads from your phone sync here automatically.")
        )
    elif len(raw) > 10 * 1024 * 1024:
        st.error(tr("图片超过 10MB，请压缩后再上传。", "The image is over 10 MB — compress it first."))
    else:
        image_hash = hashlib.sha1(raw).hexdigest()
        if (
            uploaded is not None
            and st.session_state.get("mistake_synced_hash") != image_hash
        ):
            saved = save_mobile_upload(raw)
            st.session_state["mistake_synced_hash"] = image_hash
            if saved:
                st.session_state["_mobile_sync_seen"] = saved.get("saved_at")
                st.session_state["_mobile_sync_pending"] = saved
                st.session_state["mistake_mobile_at"] = saved.get("saved_at")
                st.session_state["mistake_mobile_bytes"] = raw
        _reset_upload_state(image_hash)
        if source_kind == "mobile":
            st.caption(tr("手机端新上传：已自动同步到本页，可直接识别。",
                          "New upload from your phone — synced here, ready to read."))
        st.image(raw, caption=image_caption, use_container_width=True)

        if st.button(
            tr("识别并解析", "Read & analyze"),
            type="primary",
            use_container_width=True,
            disabled=not has_key("QWEN_API_KEY"),
        ):
            try:
                analysis = stream_markdown(
                    stream_vision(raw, with_ai_lang(MISTAKE_ANALYSIS_PROMPT))
                )
            except LLMError as exc:
                st.error(str(exc))
                analysis = ""
            if analysis:
                st.session_state["mistake_analysis"] = analysis
                st.session_state["mistake_similar"] = ""
                st.session_state["mistake_saved_id"] = None

        analysis = st.session_state.get("mistake_analysis", "")
        similar = st.session_state.get("mistake_similar", "")

        if analysis:
            st.markdown('<div class="fm-divider"></div>', unsafe_allow_html=True)
            section_label(tr("QWEN-VL ANALYSIS / 错题解析", "QWEN-VL ANALYSIS"))
            st.markdown(analysis)

            if st.button(
                tr("生成 3 道同源题", "Generate 3 sibling problems"),
                use_container_width=True,
                disabled=not has_key("DEEPSEEK_API_KEY"),
            ):
                prompt = with_ai_lang(SIMILAR_PROMPT.replace("{analysis}", analysis[:6000]))
                try:
                    generated = stream_markdown(
                        stream_chat(
                            [{"role": "user", "content": prompt}],
                            temperature=0.55,
                        )
                    )
                except LLMError as exc:
                    st.error(str(exc))
                    generated = ""
                if generated:
                    st.session_state["mistake_similar"] = generated
                    similar = generated

            if similar:
                section_label(tr("SIBLING QUESTIONS / 同源题", "SIBLING QUESTIONS"))
                st.markdown(similar)

            content = f"# {tr('错题重构报告', 'Mistake Rebuild Report')}\n\n{analysis}"
            if similar:
                content += f"\n\n---\n\n{similar}"
            pdf_download(
                content,
                f"mistake_report_{image_hash[:8]}",
                tr("错题重构 · 同源题报告", "Mistake Rebuild · Sibling Question Report"),
                key=f"mistake_{image_hash[:8]}",
            )

            text_to_folder_panel(
                content,
                _report_title(analysis),
                f"mistake_folder_{image_hash[:8]}",
                hint=tr("错题重构", "Mistake Rebuild"),
                caption=tr("把这份错因解析和同源题收进学习文件夹，首页「文件」里随时翻看。",
                           "File this analysis and the sibling problems in a study folder "
                           "so you can revisit them from Home → Files."),
            )

            saved_id = st.session_state.get("mistake_saved_id")
            if st.button(
                tr("更新错题本记录", "Update mistake book") if saved_id
                else tr("存入错题本", "Save to mistake book"),
                type="primary",
                use_container_width=True,
            ):
                updated = None
                if saved_id:
                    updated = update_mistake(
                        saved_id,
                        analysis=analysis,
                        similar_questions=similar,
                    )
                if updated:
                    flash(tr("错题本记录已更新", "Mistake book entry updated"))
                else:
                    item = add_mistake(
                        analysis,
                        image_bytes=raw,
                        similar_questions=similar,
                        source=source_kind,
                    )
                    st.session_state["mistake_saved_id"] = item["id"]
                    flash(tr("已存入错题本，艾宾浩斯复习计划已启动",
                             "Saved to your mistake book — spaced review started"))
                st.rerun()

            if saved_id:
                st.caption(tr(f"已入库 · 记录 ID {saved_id}", f"Saved · record ID {saved_id}"))

    if uploaded is not None or mobile_raw is not None:
        st.markdown('<div class="fm-divider"></div>', unsafe_allow_html=True)
    _render_history()
