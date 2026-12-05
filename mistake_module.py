"""错题重构：Qwen-VL 识题 → 同源题生成 → 错题本 + 艾宾浩斯复习计划。"""
from __future__ import annotations

import hashlib
import html

import streamlit as st

from config import BASE_DIR, EBBINGHAUS_INTERVALS, NAV_FEYNMAN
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
    return "错题重构"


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
    section_label("MISTAKE BOOK / 艾宾浩斯复习")
    stats = mistake_stats()
    col1, col2, col3 = st.columns(3)
    col1.metric("错题总数", stats["total"])
    col2.metric("今日待复习", stats["due"])
    col3.metric("已掌握", stats["mastered"])
    st.caption(
        "复习节点：录入后第 "
        + " / ".join(str(day) for day in EBBINGHAUS_INTERVALS)
        + " 天，点「标记今日已复习」自动推进。"
    )

    items = list_mistakes()
    if not items:
        st.info("错题本还是空的。上传一道错题，FocusMate 会帮你建立复习节奏。")
        return

    due_only = st.toggle("只显示今日待复习", value=False)
    if due_only:
        items = [item for item in items if is_due(item)]
        if not items:
            st.success("今天的复习任务已清空")
            return

    for item in items[:30]:
        item_id = item.get("id", "")
        count = int(item.get("review_count", 0))
        next_review = item.get("next_review")
        due = is_due(item)
        if not next_review:
            marker, state = ":material/check_circle:", "已掌握"
        elif due:
            marker, state = ":material/error:", "今日待复习"
        else:
            marker, state = ":material/schedule:", f"下次 {next_review}"

        title = item.get("title", "未命名错题")
        created = (item.get("created_at") or "")[:10]
        with st.expander(f"{marker} {title} · {created}"):
            st.caption(
                f"状态：{state} · 已完成 {min(count, len(EBBINGHAUS_INTERVALS))}/"
                f"{len(EBBINGHAUS_INTERVALS)} 次复习 · 录入 {created}"
            )

            image_path = item.get("image_path")
            if image_path:
                absolute = BASE_DIR / image_path
                if absolute.is_file():
                    st.image(str(absolute), width=320)

            st.markdown(item.get("analysis", ""))
            similar = item.get("similar_questions", "")
            if similar:
                with st.expander(":material/science: 查看同源题"):
                    st.markdown(similar)

            action1, action2 = st.columns(2)
            if action1.button(
                "标记今日已复习",
                key=f"review_{item_id}",
                use_container_width=True,
                disabled=not next_review,
            ):
                updated = mark_reviewed(item_id)
                if updated:
                    if updated.get("next_review"):
                        flash(f"复习完成，下次复习：{updated['next_review']}")
                    else:
                        flash("全部复习节点已完成，标记为掌握！")
                    st.rerun()

            if action2.button(
                "用费曼法讲这题",
                key=f"feynman_{item_id}",
                use_container_width=True,
            ):
                st.session_state["_pending_page"] = NAV_FEYNMAN
                st.session_state["feynman_pending_topic"] = title
                st.rerun()

            with st.expander("导出这道错题"):
                content = f"# {title}\n\n{item.get('analysis', '').strip()}"
                if similar:
                    content += f"\n\n---\n\n{similar}"
                pdf_download(
                    content,
                    f"mistake_{item_id}",
                    "错题重构 · 同源题报告",
                    key=f"history_{item_id}",
                )


def _mobile_qr_markup() -> str:
    url = mobile_upload_url()
    uri = qr_data_uri(url)
    if not uri:
        return (
            '<div class="fm-qr-card fm-qr-fallback">'
            f"<span>手机访问</span><b>{html.escape(url)}</b></div>"
        )
    return (
        f'<a class="fm-qr-card" href="{html.escape(url)}" target="_blank" '
        f'rel="noopener noreferrer" title="用手机扫码打开上传页 · {html.escape(url)}">'
        f'<img src="{uri}" alt="手机扫码上传错题二维码" />'
        "<span>手机扫码上传</span></a>"
    )


def _mobile_help() -> None:
    url = mobile_upload_url()
    with st.expander("手机扫码打不开？", expanded=False):
        st.markdown(
            "1. 确认手机连的是与电脑**同一个 Wi-Fi**（不是移动数据），也别连访客网络。\n"
            "2. 校园网、公司网常开启「客户端隔离」，手机访问不到电脑：可让"
            "**手机开热点、电脑连热点**，或用**手机 USB 共享网络**，刷新本页后二维码会自动换成新地址。\n"
            f"3. 也可以让手机浏览器直接访问：`{url}`"
        )


def render() -> None:
    page_header(
        ICON_MISTAKE,
        "错题重构",
        "拍一张错题，还原题目与错因，再让 AI 生成 3 道同源题并安排复习。",
        "MODULE 02 / MISTAKE REBUILD",
        meta=_mobile_qr_markup(),
    )
    _mobile_help()
    api_missing_notice("QWEN_API_KEY")

    uploaded = st.file_uploader(
        "上传错题照片",
        type=["png", "jpg", "jpeg", "webp"],
        accept_multiple_files=False,
    )
    mobile_raw, mobile_meta = _pending_mobile_image()

    raw: bytes | None = None
    source_kind = "upload"
    image_caption = "待重构的错题"
    if uploaded is not None:
        raw = uploaded.getvalue()
    elif mobile_raw is not None:
        raw = mobile_raw
        source_kind = "mobile"
        stamp = str((mobile_meta or {}).get("saved_at", "")).replace("T", " ")
        image_caption = f"来自手机同步 · {stamp[5:16]}" if stamp else "来自手机同步"

    if raw is None:
        st.info(
            "支持 JPG / PNG / WebP，建议光线均匀、题目占满画面；"
            "手机端上传后会自动同步到这里。"
        )
    elif len(raw) > 10 * 1024 * 1024:
        st.error("图片超过 10MB，请压缩后再上传。")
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
            st.caption("手机端新上传：已自动同步到本页，可直接识别。")
        st.image(raw, caption=image_caption, use_container_width=True)

        if st.button(
            "识别并解析",
            type="primary",
            use_container_width=True,
            disabled=not has_key("QWEN_API_KEY"),
        ):
            try:
                analysis = stream_markdown(
                    stream_vision(raw, MISTAKE_ANALYSIS_PROMPT)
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
            section_label("QWEN-VL ANALYSIS / 错题解析")
            st.markdown(analysis)

            if st.button(
                "生成 3 道同源题",
                use_container_width=True,
                disabled=not has_key("DEEPSEEK_API_KEY"),
            ):
                prompt = SIMILAR_PROMPT.replace("{analysis}", analysis[:6000])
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
                section_label("SIBLING QUESTIONS / 同源题")
                st.markdown(similar)

            content = f"# 错题重构报告\n\n{analysis}"
            if similar:
                content += f"\n\n---\n\n{similar}"
            pdf_download(
                content,
                f"mistake_report_{image_hash[:8]}",
                "错题重构 · 同源题报告",
                key=f"mistake_{image_hash[:8]}",
            )

            text_to_folder_panel(
                content,
                _report_title(analysis),
                f"mistake_folder_{image_hash[:8]}",
                hint="错题重构",
                caption="把这份错因解析和同源题收进学习文件夹，首页「文件」里随时翻看。",
            )

            saved_id = st.session_state.get("mistake_saved_id")
            if st.button(
                "更新错题本记录" if saved_id else "存入错题本",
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
                    flash("错题本记录已更新")
                else:
                    item = add_mistake(
                        analysis,
                        image_bytes=raw,
                        similar_questions=similar,
                        source=source_kind,
                    )
                    st.session_state["mistake_saved_id"] = item["id"]
                    flash("已存入错题本，艾宾浩斯复习计划已启动")
                st.rerun()

            if saved_id:
                st.caption(f"已入库 · 记录 ID {saved_id}")

    if uploaded is not None or mobile_raw is not None:
        st.markdown('<div class="fm-divider"></div>', unsafe_allow_html=True)
    _render_history()
