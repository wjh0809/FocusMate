"""专注时间线渲染：彩色时间条、专注度曲线、事件表与历史存档。

由 focus_module.py（专注防线页面）调用；本身不启动摄像头。
"""
from __future__ import annotations

import html
import math
from datetime import datetime
from typing import Any

import altair as alt
import pandas as pd
import streamlit as st

from utils.icons import CLOCK as ICON_CLOCK
from utils.icons import EYE as ICON_EYE
from utils.icons import FACE as ICON_FACE
from utils.icons import FEYNMAN as ICON_SIGNAL
from utils.icons import STAR as ICON_STAR
from utils.storage import clear_focus_sessions, list_focus_sessions
from utils.ui import chip, flash, section_label
from realtime_monitor import TARGET_FPS

LEVEL_COLORS = {
    "高度专注": "#10B981",
    "专注": "#34D399",
    "轻度分心": "#FBBF24",
    "走神": "#F87171",
    "发呆": "#A78BFA",
    "困倦": "#FB923C",
    "离屏": "#9CA3AF",
    "校准中": "#60A5FA",
    "未知": "#9CA3AF",
}
LEVEL_LABELS = ("高度专注", "专注", "轻度分心", "走神", "发呆", "困倦", "离屏", "校准中")
EVENT_COLORS = {
    "走神": "#F87171",
    "发呆": "#A78BFA",
    "困倦": "#FB923C",
    "离屏": "#9CA3AF",
}
EVENT_LABELS = {
    "走神": "走神",
    "发呆": "发呆",
    "困倦": "困倦",
    "离屏": "离屏",
}


def _clock(seconds: float) -> str:
    total = int(max(0, round(float(seconds or 0))))
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}"


def _time_text(iso: str) -> str:
    try:
        return datetime.fromisoformat(iso).strftime("%m-%d %H:%M:%S")
    except (TypeError, ValueError):
        return iso or "—"


def _tone(score: int) -> str:
    if score >= 60:
        return "ok"
    if score >= 40:
        return "warn"
    return "bad"


def _kind(event: dict[str, Any]) -> str:
    kind = str(event.get("kind") or "走神")
    return kind if kind in EVENT_LABELS else "走神"


def _clamp_percent(value: float) -> int:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return 0
    if not math.isfinite(number):
        return 0
    return int(max(0.0, min(100.0, round(number))))


def _status_pill(text: str, tone: str = "") -> str:
    cls = f" {tone}" if tone else ""
    return (
        f'<span class="fm-status-pill{cls}"><span class="dot"></span>'
        f"{html.escape(text)}</span>"
    )


def _feature_card(
    icon: str,
    kicker: str,
    title: str,
    value: str,
    unit: str,
    pill: str,
    online: bool,
    rows: list[tuple[str, str]],
    tone: str = "",
) -> str:
    row_html = "".join(
        f'<div class="fm-feature-row"><span>{html.escape(label)}</span>'
        f"<b>{html.escape(str(val))}</b></div>"
        for label, val in rows
    )
    pill_cls = "" if online else " off"
    tone_cls = f" {tone}" if tone else ""
    return (
        '<div class="fm-feature">'
        '<div class="fm-feature-top">'
        f'<div class="fm-feature-icon{tone_cls}">{icon}</div>'
        "<div>"
        f'<div class="fm-feature-kicker">{html.escape(kicker)}</div>'
        f'<div class="fm-feature-title">{html.escape(title)}</div>'
        "</div>"
        f'<span class="fm-feature-pill{pill_cls}">{html.escape(pill)}</span>'
        "</div>"
        f'<div class="fm-feature-value">{html.escape(value)}'
        f"<span>{html.escape(unit)}</span></div>"
        f'<div class="fm-feature-rows">{row_html}</div>'
        "</div>"
    )


def render_overview_cards(snap: dict[str, Any] | None) -> None:
    running = bool((snap or {}).get("running"))
    debug = (snap or {}).get("debug") or {}
    face = running and bool(debug.get("face"))
    signal = str(debug.get("signal") or "")
    calibrating = signal == "校准中" or bool(debug.get("calibrating"))

    yaw = float(debug.get("pose_dev_yaw") or 0.0)
    pitch = float(debug.get("pose_dev_pitch") or 0.0)
    pose_dev = max(abs(yaw), abs(pitch))

    if face:
        stability = _clamp_percent(100 - pose_dev * 1.6)
        face_value = str(stability)
        face_rows = [
            ("头姿 YAW", f"{yaw:+.1f}°"),
            ("俯仰 PITCH", f"{pitch:+.1f}°"),
            ("基线校准", "校准中" if calibrating else "完成"),
        ]
        face_pill, face_online = ("校准中" if calibrating else "已对齐"), True
    else:
        face_value = "—"
        face_rows = [("头姿 YAW", "—"), ("俯仰 PITCH", "—"), ("基线校准", "待机")]
        face_pill, face_online = "待机", False

    gaze_available = face and bool(debug.get("gaze_available"))
    if gaze_available:
        gaze_dev = float(debug.get("gaze_dev") or 0.0)
        gaze_focus = _clamp_percent(100 - max(0.0, gaze_dev - 0.05) * 260)
        gaze_value = str(gaze_focus)
        gaze_rows = [
            ("视线偏移", f"{gaze_dev:.2f}"),
            ("瞳孔暗像素", f"{float(debug.get('pupil_dark') or 0):.2f}"),
            (
                "虹膜状态",
                "可见" if debug.get("pupil_visible") else "被遮挡",
            ),
        ]
        gaze_pill, gaze_online = "在线", True
    else:
        gaze_value = "—"
        gaze_rows = [
            ("视线偏移", "—"),
            ("瞳孔暗像素", "—"),
            ("虹膜状态", "受限" if face else "待机"),
        ]
        gaze_pill, gaze_online = ("受限" if face else "待机"), False

    if face:
        perclos = float(debug.get("perclos") or 0.0)
        alertness = _clamp_percent(100 - perclos * 100)
        ear = float(debug.get("ear") or 0.0)
        ear_base = float(debug.get("ear_baseline") or 0.0)
        eyelid_rows = [
            ("EAR / 基线", f"{ear:.2f} / {ear_base:.2f}"),
            ("眨眼频率", f"{float(debug.get('blink_rate') or 0):.0f} 次/分"),
            ("微睡眠", f"{int(debug.get('microsleep_count') or 0)} 次"),
        ]
        eyelid_pill, eyelid_online = debug.get("eye_state", "在线"), True
    else:
        alertness = None
        eyelid_rows = [
            ("EAR / 基线", "—"),
            ("眨眼频率", "—"),
            ("微睡眠", "—"),
        ]
        eyelid_pill, eyelid_online = "待机", False

    cards = [
        _feature_card(
            ICON_FACE,
            "FACE BASELINE",
            "人脸基准",
            face_value,
            "%",
            face_pill,
            face_online,
            face_rows,
            "purple",
        ),
        _feature_card(
            ICON_EYE,
            "IRIS TRACK",
            "虹膜追踪",
            gaze_value,
            "%",
            gaze_pill,
            gaze_online,
            gaze_rows,
            "info",
        ),
        _feature_card(
            ICON_SIGNAL,
            "EYELID STATE",
            "眼睑状态",
            "—" if alertness is None else str(alertness),
            "%",
            eyelid_pill,
            eyelid_online,
            eyelid_rows,
        ),
    ]
    cols = st.columns(3, gap="small")
    for col, card in zip(cols, cards):
        col.markdown(card, unsafe_allow_html=True)


def render_status_bar(snap: dict[str, Any] | None) -> None:
    running = bool((snap or {}).get("running"))
    if running:
        debug = snap.get("debug") or {}
        level = str(snap.get("level") or "校准中")
        score = int(snap.get("score") or 0)
        if level == "校准中":
            tone = "warn"
        else:
            tone = "ok" if score >= 60 else ("warn" if score >= 40 else "bad")
        duration = float(snap.get("duration") or 0)
        frames = int(snap.get("frames") or 0)
        fps = frames / duration if duration > 0 else 0.0
        pills = (
            _status_pill(f"实时监测 · {level}", tone)
            + _status_pill(f"REC {_clock(duration)}", "bad")
        )
        meta = (
            f"<div>推理帧率<b>{fps:.1f} FPS</b></div>"
            f"<div>已分析<b>{frames} 帧</b></div>"
            f"<div>人脸<b>{'已捕获' if debug.get('face') else '未检测'}</b></div>"
        )
    else:
        pills = _status_pill("摄像头待机", "") + _status_pill("本地推理", "")
        meta = (
            f"<div>目标帧率<b>约 {TARGET_FPS:.0f} FPS</b></div>"
            "<div>会话时长<b>00:00:00</b></div>"
            "<div>视频帧<b>不落盘</b></div>"
        )
    st.markdown(
        f'<div class="fm-livebar">{pills}<div class="fm-livebar-meta">{meta}</div></div>',
        unsafe_allow_html=True,
    )


def render_verdict(snap: dict[str, Any] | None) -> None:
    running = bool((snap or {}).get("running"))
    debug = (snap or {}).get("debug") or {}
    face = running and bool(debug.get("face"))

    if running:
        score = int(snap.get("score") or 0)
        level = str(snap.get("level") or "校准中")
        calibrating = level == "校准中"
        if calibrating:
            tone = "idle"
            title = "基线校准中 · 请保持正脸"
            check = "◌"
        else:
            tone = "ok" if score >= 60 else "warn"
            title = "防线稳定 · 专注在线" if score >= 60 else f"需要调整 · {level}"
            check = "✓" if score >= 60 else "!"
        desc = str(snap.get("reason") or "").strip() or "正在持续比对个人基线。"
        tags = [f"判定 {level}", f"专注度 {score} / 100"]
        if face:
            pose_dev = max(
                abs(float(debug.get("pose_dev_yaw") or 0.0)),
                abs(float(debug.get("pose_dev_pitch") or 0.0)),
            )
            tags.append(f"头姿 {pose_dev:.0f}°")
            if debug.get("gaze_available"):
                tags.append(f"视线 {float(debug.get('gaze_dev') or 0):.2f}")
            tags.append(f"PERCLOS {float(debug.get('perclos') or 0) * 100:.0f}%")
        tags.append("本机推理")
        pill = _status_pill(level, "warn" if calibrating else tone)
    else:
        score = 0
        tone = "idle"
        title = "等待启动 · 摄像头待机"
        check = "○"
        desc = "开始实时监测后，这里会显示当前判定、专注度与相对个人基线的偏移。"
        tags = ["未开始监测", "数据仅保存在本机"]
        pill = _status_pill("待机", "")

    tag_html = "".join(
        f'<span class="fm-tag">{html.escape(str(tag))}</span>' for tag in tags
    )
    st.markdown(
        f'<div class="fm-card">'
        '<div class="fm-card-head"><div class="fm-card-head-main">'
        f'<span class="fm-card-icon">{ICON_STAR}</span>'
        '<div><div class="fm-card-kicker">FOCUS VERDICT</div>'
        '<div class="fm-card-title">当前判定结论</div></div>'
        f"</div>{pill}</div>"
        f'<div class="fm-verdict-score">{score}<span>/ 100</span></div>'
        f'<div class="fm-bar"><i style="width:{score}%"></i></div>'
        '<div class="fm-bar-note"><span>专注度</span><span>相对个人基线</span></div>'
        f'<div class="fm-verify {tone}">'
        f'<div class="fm-verify-head"><span class="fm-verify-check">{check}</span>'
        f"{html.escape(title)}</div>"
        f"<p>{html.escape(desc)}</p>"
        f'<div class="fm-tags">{tag_html}</div>'
        "</div></div>",
        unsafe_allow_html=True,
    )


def _stream_rows(events: list[dict[str, Any]], limit: int = 6) -> str:
    rows = sorted(events, key=lambda item: item.get("start", 0), reverse=True)[:limit]
    if not rows:
        return '<div class="fm-stream-empty">暂无事件 · 防线持续监测中，走神、发呆、困倦会实时出现在这里。</div>'
    tone_map = {"走神": "bad", "困倦": "warn", "发呆": "info", "离屏": ""}
    parts: list[str] = []
    for event in rows:
        kind = _kind(event)
        tone = tone_map.get(kind, "")
        tone_cls = f" {tone}" if tone else ""
        desc = str(event.get("detail") or event.get("reason") or f"{kind}事件")
        desc = desc.replace("\n", " ")[:90]
        duration = float(event.get("duration", 0))
        status = "进行中" if event.get("ongoing") else "已结束"
        parts.append(
            '<div class="fm-stream-row">'
            f'<span class="fm-stream-time">{_clock(event.get("start", 0))}</span>'
            f'<span class="fm-stream-kind{tone_cls}">{html.escape(kind)}</span>'
            f'<span class="fm-stream-desc">{html.escape(desc)} · {status}</span>'
            f'<span class="fm-stream-dur">{duration:.1f}s</span>'
            "</div>"
        )
    return "".join(parts)


def render_stream(events: list[dict[str, Any]]) -> None:
    st.markdown(
        '<div class="fm-stream">'
        f'<div class="fm-stream-head"><div class="fm-stream-title">{ICON_CLOCK}实时事件流</div>'
        "<span>LIVE EVENT STREAM</span></div>"
        f"{_stream_rows(events)}</div>",
        unsafe_allow_html=True,
    )


def render_idle_overview() -> None:
    render_status_bar(None)
    with st.expander("特征模块 / 本次会话数据与判定（点击展开）", expanded=False):
        section_label("MODULE OVERVIEW / 特征模块")
        render_overview_cards(None)
        section_label("SESSION METRICS / 本次会话")
        cols = st.columns(4)
        cols[0].metric("平均专注度 / 100", "—")
        cols[1].metric("专注占比", "—")
        cols[2].metric("走神次数", "—")
        cols[3].metric("发呆次数", "—")
        section_label("VERDICT / 判定结论")
        render_verdict(None)
        section_label("EVENT STREAM / 实时事件流")
        render_stream([])


def _timeline_strip(
    timeline: list[dict[str, Any]], duration: float
) -> None:
    total = max(float(duration or 0), 0.01)
    parts: list[str] = []
    for seg in timeline:
        width = (float(seg.get("end", 0)) - float(seg.get("start", 0))) / total * 100
        if width <= 0:
            continue
        level = seg.get("level", "未知")
        color = LEVEL_COLORS.get(level, LEVEL_COLORS["未知"])
        title = (
            f"{_clock(seg.get('start', 0))}–{_clock(seg.get('end', 0))} · "
            f"专注度 {seg.get('score', 0)} · {level} · {seg.get('reason', '')}"
        )
        parts.append(
            f'<span style="width:{width:.4f}%;background:{color}" '
            f'title="{html.escape(title, quote=True)}"></span>'
        )

    legend = "".join(
        f'<span class="fm-legend-item"><i style="background:{LEVEL_COLORS[level]}"></i>'
        f"{level}</span>"
        for level in LEVEL_LABELS
    )
    if not parts:
        st.caption("还没有足够的采样，时间条会随录制逐步出现。")
        return
    st.markdown(
        f"""
        <div class="fm-timeline-wrap">
          <div class="fm-timeline">{''.join(parts)}</div>
          <div class="fm-timeline-legend">{legend}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def _chart_frame(timeline: list[dict[str, Any]]) -> pd.DataFrame:
    rows: list[dict[str, Any]] = []
    for seg in timeline:
        try:
            start = datetime.fromisoformat(str(seg.get("start_at", "")))
            end = datetime.fromisoformat(str(seg.get("end_at", "")))
        except (TypeError, ValueError):
            continue
        rows.append(
            {
                "start": start,
                "end": end,
                "score": int(seg.get("score", 0)),
                "level": str(seg.get("level", "未知")),
                "away_ratio": float(seg.get("away_ratio", 0)),
                "reason": str(seg.get("reason", "")),
            }
        )
    return pd.DataFrame(rows)


def _event_band_frame(events: list[dict[str, Any]]) -> pd.DataFrame:
    rows: list[dict[str, Any]] = []
    for event in events:
        try:
            start = datetime.fromisoformat(str(event.get("start_at", "")))
            end = datetime.fromisoformat(str(event.get("end_at", "")))
        except (TypeError, ValueError):
            continue
        rows.append(
            {
                "start": start,
                "end": end,
                "kind": _kind(event),
                "reason": str(event.get("detail") or event.get("reason") or ""),
            }
        )
    return pd.DataFrame(rows)


def _timeline_chart(
    timeline: list[dict[str, Any]],
    events: list[dict[str, Any]],
    *,
    height: int = 260,
) -> None:
    df = _chart_frame(timeline)
    if df.empty:
        st.caption("时间线曲线会在积累 2 秒采样后出现。")
        return

    x = alt.X(
        "start:T",
        title="时间",
        axis=alt.Axis(format="%H:%M:%S", labelAngle=-30, tickCount=6),
    )
    y = alt.Y(
        "score:Q",
        title="专注度",
        scale=alt.Scale(domain=[0, 100]),
        axis=alt.Axis(values=[0, 40, 60, 80, 100]),
    )
    color = alt.Color(
        "level:N",
        scale=alt.Scale(
            domain=list(LEVEL_COLORS.keys()),
            range=[LEVEL_COLORS[k] for k in LEVEL_COLORS],
        ),
        legend=None,
    )
    tooltip = [
        alt.Tooltip("start:T", title="开始", format="%H:%M:%S"),
        alt.Tooltip("end:T", title="结束", format="%H:%M:%S"),
        alt.Tooltip("score:Q", title="专注度"),
        alt.Tooltip("level:N", title="状态"),
        alt.Tooltip("reason:N", title="判定依据"),
    ]

    base = alt.Chart(df)
    area = base.mark_area(color="#10B981", opacity=0.1, line=False).encode(x=x, y=y)
    line = base.mark_line(color="#10B981", strokeWidth=2).encode(x=x, y=y)
    points = base.mark_circle(size=38, opacity=0.95).encode(
        x=x, y=y, color=color, tooltip=tooltip
    )

    layers: list[alt.Chart] = []
    bands_df = _event_band_frame(events)
    if not bands_df.empty:
        bands = (
            alt.Chart(bands_df)
            .mark_rect(opacity=0.16)
            .encode(
                x=alt.X("start:T", title="时间"),
                x2=alt.X2("end:T"),
                color=alt.Color(
                    "kind:N",
                    scale=alt.Scale(
                        domain=list(EVENT_COLORS.keys()),
                        range=list(EVENT_COLORS.values()),
                    ),
                    legend=None,
                ),
                tooltip=[
                    alt.Tooltip("kind:N", title="类型"),
                    alt.Tooltip("start:T", title="开始", format="%H:%M:%S"),
                    alt.Tooltip("end:T", title="结束", format="%H:%M:%S"),
                    alt.Tooltip("reason:N", title="原因"),
                ],
            )
        )
        layers.append(bands)

    guides = (
        alt.Chart(pd.DataFrame({"y": [40, 60, 80]}))
        .mark_rule(color="#E5EFE9", strokeDash=[3, 4])
        .encode(y="y:Q")
    )
    layers.extend([area, line, points, guides])
    chart = (
        alt.layer(*layers)
        .properties(height=height, background="#FFFFFF")
        .configure_view(strokeWidth=0)
        .configure_axis(
            gridColor="#EEF4F0",
            labelColor="#9CA3AF",
            titleColor="#9CA3AF",
            domainColor="#DCE9E2",
            tickColor="#DCE9E2",
            labelFont="JetBrains Mono",
            titleFont="Noto Sans SC",
            labelFontSize=11,
            titleFontSize=11,
        )
        .configure_legend(disable=True)
    )
    st.altair_chart(chart, width="stretch")


def _render_events(events: list[dict[str, Any]], *, limit: int = 40) -> None:
    if not events:
        st.success("整段记录没有发现走神、发呆或困倦区间。", icon=":material/check_circle:")
        return
    rows = sorted(events, key=lambda item: item.get("start", 0))[:limit]
    lines = ["| 时间段 | 时长 | 类型与原因 |", "|---|---|---|"]
    for event in rows:
        status = "进行中" if event.get("ongoing") else "已结束"
        kind = _kind(event)
        reason = str(event.get("detail") or event.get("reason") or kind)
        reason = reason.replace("|", "/").replace("\n", " ")[:120]
        lines.append(
            f"| {_clock(event.get('start', 0))}–{_clock(event.get('end', 0))} "
            f"| {float(event.get('duration', 0)):.1f}s "
            f"| **{kind}** · {status} · {html.escape(reason)} |"
        )
    st.markdown("\n".join(lines))
    if len(events) > len(rows):
        st.caption(f"仅显示最早 {len(rows)} 段，共 {len(events)} 段记录。")


def _render_session(session: dict[str, Any]) -> None:
    stats = session.get("stats") or {}
    timeline = session.get("timeline") or []
    events = session.get("events") or []
    duration = float(session.get("duration", 0))

    st.markdown(
        " ".join(
            [
                chip(f"开始 {_time_text(session.get('started_at', ''))}", "ok"),
                chip(f"时长 {_clock(duration)}", "ok"),
                chip(f"平均 {stats.get('avg_score', 0)} 分", _tone(int(stats.get("avg_score", 0)))),
                chip(f"走神 {stats.get('distraction_count', 0)} 次", "bad" if stats.get("distraction_count") else "ok"),
                chip(f"发呆 {stats.get('stare_count', 0)} 次", "warn" if stats.get("stare_count") else "ok"),
            ]
        ),
        unsafe_allow_html=True,
    )

    cols = st.columns(4)
    cols[0].metric("平均专注度", f"{stats.get('avg_score', 0)} / 100")
    cols[1].metric("专注占比", f"{float(stats.get('focus_ratio', 0)) * 100:.0f}%")
    cols[2].metric("走神次数", int(stats.get("distraction_count", 0)))
    cols[3].metric("发呆次数", int(stats.get("stare_count", 0)))

    st.caption(
        f"走神总时长 {_clock(stats.get('distraction_seconds', 0))} · "
        f"发呆总时长 {_clock(stats.get('stare_seconds', 0))} · "
        f"困倦 {_clock(stats.get('drowsy_seconds', 0))} · "
        f"离屏 {_clock(stats.get('offscreen_seconds', 0))} · "
        f"最长连续专注 {_clock(stats.get('longest_focus_seconds', 0))} · "
        f"眨眼 {stats.get('blink_count', 0)} 次 · "
        f"微睡眠 {stats.get('microsleep_count', 0)} 次 · "
        f"采样 {stats.get('samples', 0)} 帧 · "
        f"来源 {session.get('source', '本机摄像头')}"
    )

    _timeline_strip(timeline, duration)
    _timeline_chart(timeline, events)

    section_label("EVENTS / 走神与发呆区间")
    _render_events(events)


def render_live_panel(snap: dict[str, Any]) -> None:
    """渲染实时面板（由页面的 1 秒 fragment 调用）。"""
    if not snap.get("running"):
        st.caption("录制已结束。")
        return

    stats = snap.get("stats") or {}
    score = int(snap.get("score", 0))
    level = str(snap.get("level", "校准中"))

    render_status_bar(snap)

    with st.expander("特征模块 / 详细信号数据（点击展开）", expanded=False):
        section_label("MODULE OVERVIEW / 特征模块")
        render_overview_cards(snap)
        section_label("SESSION METRICS / 本次会话")
        cols = st.columns(4)
        cols[0].metric("平均专注度 / 100", int(stats.get("avg_score", 0)))
        cols[1].metric("专注占比", f"{float(stats.get('focus_ratio', 0)) * 100:.0f}%")
        cols[2].metric("走神次数", int(stats.get("distraction_count", 0)))
        cols[3].metric("发呆次数", int(stats.get("stare_count", 0)))

    left, right = st.columns([1.08, 1])
    with left:
        section_label("LIVE FEED / 实时画面")
        if snap.get("frame"):
            st.image(
                snap["frame"],
                caption="绿点=面部网格；红圈=虹膜；红点=瞳孔暗像素质心。",
                width="stretch",
            )
        else:
            st.info("摄像头启动中，等待第一帧…")
    with right:
        section_label("VERDICT / 判定结论")
        render_verdict(snap)

    if snap.get("error"):
        st.error(snap["error"])
    debug = snap.get("debug") or {}
    light = debug.get("light")
    if not debug.get("face") and light is not None and float(light) < 45:
        st.warning(
            f"画面偏暗（平均亮度 {float(light):.0f}/255），人脸检测容易失败："
            "请打开台灯或补充光源，并让正脸更靠近镜头。"
        )
    if not snap.get("debug"):
        st.caption(f"当前 {score} 分 · {level} · 判定依据：{snap.get('reason') or '等待画面…'}")

    section_label("TIMELINE / 专注曲线")
    _timeline_strip(snap.get("timeline") or [], float(snap.get("duration", 0)))
    _timeline_chart(
        snap.get("timeline") or [],
        snap.get("events") or [],
        height=220,
    )

    section_label("EVENT STREAM / 实时事件流")
    render_stream(snap.get("events") or [])


def _history_label(session: dict[str, Any]) -> str:
    stats = session.get("stats") or {}
    return (
        f"{_time_text(session.get('started_at', ''))} · "
        f"{_clock(session.get('duration', 0))} · "
        f"平均 {stats.get('avg_score', 0)} 分 · "
        f"走神 {stats.get('distraction_count', 0)} 次 · "
        f"发呆 {stats.get('stare_count', 0)} 次"
    )


def render_history() -> None:
    sessions = list_focus_sessions(limit=12)
    st.markdown('<div class="fm-divider"></div>', unsafe_allow_html=True)
    section_label("TIMELINE ARCHIVE / 时间线记录")

    if not sessions:
        st.info("还没有时间线记录。点击上方「开始实时监测」，结束后会自动保存到这里。")
        return

    ids = [str(item.get("id")) for item in sessions]
    if st.session_state.get("live_history_id") not in ids:
        st.session_state["live_history_id"] = ids[0]
    if len(ids) > 1:
        st.selectbox(
            "选择一段记录",
            ids,
            format_func=lambda sid: _history_label(
                next(item for item in sessions if str(item.get("id")) == sid)
            ),
            key="live_history_id",
            label_visibility="collapsed",
        )
    selected_id = st.session_state.get("live_history_id", ids[0])
    selected = next(
        (item for item in sessions if str(item.get("id")) == selected_id),
        sessions[0],
    )
    _render_session(selected)

    with st.expander("管理时间线记录", expanded=False):
        st.caption("记录只包含专注度数值和走神/发呆区间，不包含视频帧。")
        confirmed = st.checkbox(
            "我确认清空全部时间线记录（不可恢复）",
            key="live_confirm_clear",
        )
        if st.button("清空全部时间线", disabled=not confirmed):
            count = clear_focus_sessions()
            st.session_state.pop("live_history_id", None)
            flash(f"已清空 {count} 段时间线记录")
            st.rerun()
