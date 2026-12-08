"""专注防线：实时摄像头时间线 + 走神取证 + 历史存档。

摄像头画面由浏览器端的 camera-input-live 组件采集：浏览器授权后按固定
间隔把 PNG 帧经普通 HTTPS/WebSocket 回传给脚本（不走 WebRTC P2P），云端
Linux 服务器只做 MediaPipe 推理，再把画好绿点/人脸框的画面用 st.image
展示。不再提供手动拍照入口：实时监测的最新画面就是取证画面。
"""
from __future__ import annotations

import hashlib
import io
from datetime import datetime
from typing import Any

import cv2
import numpy as np
import streamlit as st
from PIL import Image

try:  # 该组件不同版本的导入路径不同，两种都兼容
    from streamlit_camera_input_live import camera_input_live
except ImportError:  # pragma: no cover
    from camera_input_live import camera_input_live

import focus_detector
import realtime_monitor
import timeline_module
from config import AUDIO_SECONDS, NAV_FEYNMAN
from realtime_monitor import MONITOR
from utils.audio import AudioError, normalize_wav
from utils.icons import FOCUS as ICON_FOCUS
from utils.i18n import (
    eye_label,
    fatigue_label,
    is_en,
    level_label,
    tr,
    with_ai_lang,
)
from utils.llm_client import LLMError, has_key, stream_vision, transcribe_audio
from utils.storage import (
    add_blind_spot,
    add_focus_session,
    clear_blind_spots,
    list_blind_spots,
)
from utils.ui import (
    chip,
    collect_stream,
    flash,
    page_header,
    pdf_download,
    section_label,
)

# 浏览器回传帧的间隔：500ms ≈ 2 FPS，跨洋上传与云端推理都留有余量。
CAMERA_DEBOUNCE_MS = 500

FOCUS_PROMPT = """你是一位具备极高学术素养、精通各学科的金牌AI伴学导师。学生因上课走神，错过了截图上的核心内容。请基于截图和以下录音转写，为其提供补课方案。

【录音转写】
{transcript}

请严格按照以下 Markdown 格式输出：
## 模块一： 浓缩笔记（总结）
- 概括核心考点。
- 提取核心公式（使用LaTeX语法，如 $F=ma$）。
- 列出1-2个易错点。

## 模块二： 苏格拉底式引导（启发）
- 绝对禁止在此环节给出原题答案！
- 用亲切的语气，提出一个启发式问题引导思考。
- 给出一个温和的Hint。

## 模块三：例题精讲与知识体系构建（核心高光）
- 构造一道知识点完全一致，但数据不同的同类例题。
- **【破题切入点】**：讲解拿到题的第一反应。
- **【步骤与依据】**：解答步骤中，每一步必须明确指出为什么这么做（依据了什么定理）。
- **【知识网络链接】**：指出该知识点与之前学过的哪个知识点相通。
- **【底层套路提取】**：总结这一类问题的通用解题框架。

## 模块四： 举一反三（实战）
- 布置一道变式练习题（增加一点难度或易错陷阱）。
- 鼓励学生动手解答。

约束：语气像真人老师；逻辑计算必须100%准确，严禁学术幻觉；排版美观，重点加粗。"""


def _clock(seconds: float) -> str:
    total = int(max(0, round(float(seconds or 0))))
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}"


def _capture_screen() -> tuple[bytes | None, str | None]:
    try:
        import pyautogui

        screenshot = pyautogui.screenshot()
        buffer = io.BytesIO()
        screenshot.save(buffer, format="PNG")
        return buffer.getvalue(), None
    except Exception as exc:
        return None, str(exc)[:200]


def _metrics_summary(debug: dict) -> str:
    if not debug.get("face"):
        if is_en():
            base = "No face detected"
            if debug.get("no_face_seconds"):
                base += f" (for {debug.get('no_face_seconds', 0):.1f} s)"
            return base
        return "未检测到人脸" + (
            f"（已持续 {debug.get('no_face_seconds', 0):.1f} 秒）"
            if debug.get("no_face_seconds")
            else ""
        )
    if is_en():
        parts = [
            f"state {level_label(debug.get('signal', '未知'))}",
            f"eyelids {eye_label(debug.get('eye_state', '未知'))}",
            f"EAR {debug.get('ear', 0):.2f} (baseline {debug.get('ear_baseline', 0):.2f})",
            f"fatigue {fatigue_label(debug.get('fatigue_state', '未知'))} "
            f"({debug.get('fatigue_score', 0)} pts)",
            f"PERCLOS {debug.get('perclos', 0) * 100:.0f}% "
            f"({debug.get('perclos_samples', 0)} samples in window)",
            f"head offset {debug.get('pose_dev_yaw', 0):+.0f}° / "
            f"{debug.get('pose_dev_pitch', 0):+.0f}°",
        ]
        if debug.get("gaze_available"):
            parts.append(
                f"gaze offset {debug.get('gaze_dev', 0):.2f} "
                f"(horizontal {debug.get('gaze_dx', 0):+.2f} / vertical {debug.get('gaze_dy', 0):+.2f})"
            )
        if debug.get("fixation_seconds"):
            parts.append(f"fixation for {debug.get('fixation_seconds', 0):.1f} s")
        if debug.get("blink_rate"):
            parts.append(f"blink rate {debug.get('blink_rate', 0):.0f}/min")
        if debug.get("iris_available"):
            parts.append(
                f"pupil dark-pixel ratio {debug.get('pupil_dark', 0):.2f} "
                f"({'visible' if debug.get('pupil_visible') else 'not visible'})"
            )
        if debug.get("closed_seconds", 0) >= 0.5:
            parts.append(
                f"eyes closed for {debug.get('closed_seconds', 0):.1f} s — possible microsleep"
            )
        return "; ".join(parts)
    parts = [
        f"判定 {debug.get('signal', '未知')}",
        f"眼睑 {debug.get('eye_state', '未知')}",
        f"EAR {debug.get('ear', 0):.2f}（基线 {debug.get('ear_baseline', 0):.2f}）",
        f"疲劳 {debug.get('fatigue_state', '未知')}（{debug.get('fatigue_score', 0)} 分）",
        (
            f"PERCLOS {debug.get('perclos', 0) * 100:.0f}%"
            f"（窗口内样本 {debug.get('perclos_samples', 0)}）"
        ),
        (
            f"头姿偏离 {debug.get('pose_dev_yaw', 0):+.0f}° / "
            f"{debug.get('pose_dev_pitch', 0):+.0f}°"
        ),
    ]
    if debug.get("gaze_available"):
        parts.append(
            f"视线偏移 {debug.get('gaze_dev', 0):.2f}"
            f"（水平 {debug.get('gaze_dx', 0):+.2f} / 垂直 {debug.get('gaze_dy', 0):+.2f}）"
        )
    if debug.get("fixation_seconds"):
        parts.append(f"单次注视已持续 {debug.get('fixation_seconds', 0):.1f} 秒")
    if debug.get("blink_rate"):
        parts.append(f"眨眼频率 {debug.get('blink_rate', 0):.0f} 次/分")
    if debug.get("iris_available"):
        parts.append(
            f"瞳孔暗像素比例 {debug.get('pupil_dark', 0):.2f}"
            f"（{'可见' if debug.get('pupil_visible') else '不可见'}）"
        )
    if debug.get("closed_seconds", 0) >= 0.5:
        parts.append(
            f"连续闭眼 {debug.get('closed_seconds', 0):.1f} 秒，疑似微睡眠"
        )
    return "；".join(parts)


def _run_evidence(
    frame_bytes: bytes,
    debug: dict | None,
    audio_bytes: bytes | None,
    kind: str,
    source_note: str,
) -> dict | None:
    transcript = ""
    shot_error: str | None = None
    audio_error: str | None = None
    metrics = _metrics_summary(debug or {})

    status = st.status(
        tr(
            f"「{kind}」取证 · 截屏" + (" + 录音" if audio_bytes else "") + " + Qwen-VL 分析",
            f"{level_label(kind)} evidence · screen capture"
            + (" + audio" if audio_bytes else "") + " + Qwen-VL analysis",
        ),
        expanded=True,
    )
    with status:
        st.write(tr("① 截取当前屏幕 …", "① Capturing the screen …"))
        screenshot, shot_error = _capture_screen()
        if not screenshot:
            st.write(tr("屏幕截图不可用，改用实时摄像头画面作为证据。",
                        "Screen capture unavailable — using the live camera frame instead."))
            screenshot = frame_bytes

        if audio_bytes:
            st.write(tr("② 整理浏览器录音并转写 …", "② Preparing and transcribing browser audio …"))
            try:
                wav = normalize_wav(audio_bytes)
                st.write(tr("③ 用 Qwen-Omni 转写课堂录音 …", "③ Transcribing with Qwen-Omni …"))
                try:
                    transcript = transcribe_audio(wav)
                    st.caption(
                        tr(f"转写摘要：{transcript[:160]}", f"Transcript preview: {transcript[:160]}")
                        + ("…" if len(transcript) > 160 else "")
                    )
                except LLMError as exc:
                    audio_error = str(exc)
                    st.warning(tr(f"录音转写失败，继续仅用截图分析：{exc}",
                                  f"Audio transcription failed; continuing with the screenshot only: {exc}"))
            except AudioError as exc:
                audio_error = str(exc)
                st.warning(tr(f"{exc}（继续仅用截图分析）",
                              f"{exc} (continuing with the screenshot only)"))

        st.write(tr("④ Qwen-VL-Max 生成走神补课方案 …",
                    "④ Qwen-VL-Max is writing the catch-up plan …"))
        prompt = with_ai_lang(
            FOCUS_PROMPT.replace(
                "{transcript}",
                transcript.strip() or ("（无可用转写）" if not is_en() else "(no transcript available)"),
            )
        )
        try:
            report = collect_stream(stream_vision(screenshot, prompt))
        except LLMError as exc:
            status.update(label=tr("取证失败", "Evidence capture failed"), state="error")
            st.error(str(exc))
            return None

        if not report:
            status.update(label=tr("取证失败", "Evidence capture failed"), state="error")
            st.error(tr("模型没有返回内容，请稍后重试。", "The model returned nothing. Try again."))
            return None

        st.write(tr("⑤ 写入盲区档案 …", "⑤ Filing into blind-spot archive …"))
        add_blind_spot(
            report,
            transcript=transcript,
            screenshot_bytes=screenshot,
            tag=f"实时{kind}",
        )
        status.update(label=tr("取证完成 · 报告已存入盲区档案",
                               "Evidence captured · report filed in blind-spot archive"),
                      state="complete")

    return {
        "report": report,
        "transcript": transcript,
        "metrics": metrics,
        "kind": kind,
        "at": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "shot_error": shot_error,
        "audio_error": audio_error,
        "source": source_note,
        "hash": hashlib.md5(report.encode("utf-8")).hexdigest()[:8],
    }


def _render_report(last: dict) -> None:
    st.markdown('<div class="fm-divider"></div>', unsafe_allow_html=True)
    section_label(tr("FOCUS REPORT / 走神补课方案", "FOCUS REPORT / BACKFILL PLAN"))
    kind = str(last.get("kind", "走神"))
    st.markdown(
        chip(tr(f"{kind}取证", f"{level_label(kind)} evidence"), "bad")
        + " "
        + chip(tr(f"检测于 {last.get('at', '')}", f"Detected {last.get('at', '')}"), "warn")
        + " "
        + chip(
            tr(last.get("source", "实时画面"), "Live frame")
            if last.get("source") in ("当前实时画面", "事件画面", "实时画面")
            else last.get("source", ""),
            "ok",
        ),
        unsafe_allow_html=True,
    )
    if last.get("metrics"):
        st.caption(tr(f"取证时视觉监测：{last['metrics']}", f"Vision signals at capture: {last['metrics']}"))
    st.markdown(last["report"])

    if last.get("transcript"):
        with st.expander(tr(":material/mic: 当时的录音转写", ":material/mic: Audio transcript at the time")):
            st.write(last["transcript"])

    if last.get("shot_error"):
        st.caption(tr(f"屏幕截图失败，本次使用摄像头画面：{last['shot_error']}",
                      f"Screen capture failed; used the camera frame: {last['shot_error']}"))

    pdf_download(
        last["report"],
        f"focus_report_{last.get('hash', 'x')}",
        tr("专注防线 · 走神补课报告", "Focus Guard · Distraction Catch-up Report"),
        key=f"focus_{last.get('hash', 'x')}",
    )

    st.markdown('<div class="fm-divider"></div>', unsafe_allow_html=True)
    if st.button(
        tr("去费曼对练讲清楚这个盲区", "Explain this gap in Feynman Drill"),
        width="stretch",
        key=f"focus_to_feynman_{last.get('hash', 'x')}",
    ):
        st.session_state["_pending_page"] = NAV_FEYNMAN
        st.session_state["feynman_pending_topic"] = tr(
            f"专注防线标记的{kind}盲区",
            f"Blind spot marked by Focus Guard: {level_label(kind)}",
        )
        st.rerun()


def _debug_chips(debug: dict) -> None:
    if not debug:
        return
    signal = str(debug.get("signal", "未知"))
    items = [chip(tr(f"判定 {signal}", f"State {level_label(signal)}"), "ok")]
    if debug.get("face"):
        pose_dev = max(
            abs(float(debug.get("pose_dev_yaw") or 0.0)),
            abs(float(debug.get("pose_dev_pitch") or 0.0)),
        )
        items.append(
            chip(
                tr(f"头姿偏离 {pose_dev:.0f}° · {debug.get('pose_off_seconds', 0):.1f}s",
                   f"Head offset {pose_dev:.0f}° · {debug.get('pose_off_seconds', 0):.1f}s"),
                "bad" if signal == "走神" else ("warn" if pose_dev >= 18 else "ok"),
            )
        )
        if debug.get("gaze_available"):
            items.append(
                chip(
                    tr(f"视线偏离 {debug.get('gaze_dev', 0):.2f} · {debug.get('gaze_off_seconds', 0):.1f}s",
                       f"Gaze offset {debug.get('gaze_dev', 0):.2f} · {debug.get('gaze_off_seconds', 0):.1f}s"),
                    "warn" if debug.get("gaze_dev", 0) >= 0.2 else "ok",
                )
            )
        items.append(
            chip(
                tr(f"注视 {debug.get('fixation_seconds', 0):.1f}s",
                   f"Fixation {debug.get('fixation_seconds', 0):.1f}s"),
                "warn" if debug.get("fixation_seconds", 0) >= 5 else "ok",
            )
        )
        items.append(
            chip(
                tr(f"眨眼 {debug.get('blink_rate', 0):.0f}/分 · 微睡眠 {debug.get('microsleep_count', 0)}",
                   f"Blink {debug.get('blink_rate', 0):.0f}/min · microsleep {debug.get('microsleep_count', 0)}"),
                "bad" if debug.get("microsleep_count") else "ok",
            )
        )
        items.append(
            chip(
                tr(f"PERCLOS {float(debug.get('perclos', 0)) * 100:.0f}% · {debug.get('fatigue_state', '')}",
                   f"PERCLOS {float(debug.get('perclos', 0)) * 100:.0f}% · {fatigue_label(debug.get('fatigue_state', ''))}"),
                "warn" if float(debug.get("perclos", 0)) >= 0.15 else "ok",
            )
        )
    else:
        items.append(
            chip(
                tr(f"离屏 {debug.get('no_face_seconds', 0):.1f}s",
                   f"Off-screen {debug.get('no_face_seconds', 0):.1f}s"),
                "bad" if signal == "离屏" else "warn",
            )
        )
    st.markdown(" ".join(items), unsafe_allow_html=True)


def _render_evidence_panel(snap: dict[str, Any]) -> None:
    st.markdown('<div class="fm-divider"></div>', unsafe_allow_html=True)
    section_label(tr("EVIDENCE / 走神取证", "EVIDENCE"))
    qwen_ready = has_key("QWEN_API_KEY")
    st.markdown(
        " ".join(
            [
                chip(
                    tr("Qwen-VL 待命", "Qwen-VL ready") if qwen_ready
                    else tr("未配置 QWEN_API_KEY", "QWEN_API_KEY not configured"),
                    "ok" if qwen_ready else "warn",
                ),
                chip(tr("取证使用时间线实时画面", "Evidence uses the live frame"), "ok"),
                chip(tr("视频帧不落盘", "Video frames are never stored"), "ok"),
            ]
        ),
        unsafe_allow_html=True,
    )

    left, right = st.columns(2)
    auto = left.toggle(
        tr("走神/发呆自动取证", "Auto-capture for distraction/zoning out"),
        value=True,
        disabled=not qwen_ready,
        help=tr(
            "走神或发呆事件结束、且持续 ≥4 秒时，自动用事件画面 + 屏幕截图生成盲区报告；每个事件只取证一次。",
            "When an away or zoning-out event ends and lasted ≥4 s, automatically "
            "generate a blind-spot report from the event frame + screen capture. "
            "Each event is captured once.",
        ),
        key="live_auto_evidence",
    )
    right.caption(
        tr("手动取证前可在视频下方先录一段课堂音频（建议 "
           f"{AUDIO_SECONDS}~15 秒），录音由浏览器麦克风采集，云服务器没有声卡也能用。",
           "Before manual capture you can record a short clip below "
           f"({AUDIO_SECONDS}–15 s) using the browser microphone; no server sound card needed.")
    )
    audio_file = st.session_state.get("live_evidence_audio")
    audio_bytes = audio_file.getvalue() if audio_file else None

    raw = snap.get("raw")
    level = str(snap.get("level", ""))
    kind = level if level in ("走神", "发呆", "困倦") else "走神"
    if st.button(
        tr(f"用当前画面取证（{kind}）", f"Capture from current frame ({level_label(kind)})"),
        type="primary",
        width="stretch",
        disabled=not qwen_ready or not raw,
        key="live_manual_evidence",
    ):
        result = _run_evidence(
            raw, snap.get("debug", {}), audio_bytes, kind,
            tr("当前实时画面", "Current live frame"),
        )
        if result:
            st.session_state["live_last_evidence"] = result

    if auto and qwen_ready:
        last_event = snap.get("last_event") or {}
        frame = last_event.get("frame")
        key = str(last_event.get("key") or "")
        event_kind = str(last_event.get("kind") or "")
        handled = st.session_state.setdefault("live_evidence_handled", [])
        if (
            frame
            and key
            and key not in handled
            and event_kind in ("走神", "发呆", "困倦")
            and float(last_event.get("duration", 0)) >= 4.0
        ):
            handled.append(key)
            st.session_state["live_evidence_handled"] = handled[-20:]
            result = _run_evidence(
                frame,
                last_event.get("debug", {}) or snap.get("debug", {}),
                None,
                event_kind,
                tr("事件画面", "Event frame"),
            )
            if result:
                st.session_state["live_last_evidence"] = result

    last = st.session_state.get("live_last_evidence")
    if last:
        _render_report(last)


def _to_bgr_frame(raw: bytes) -> np.ndarray | None:
    """浏览器回传的 PNG → 镜像后的 BGR numpy 数组。"""
    try:
        image = Image.open(io.BytesIO(raw)).convert("RGB")
    except Exception:
        return None
    array = np.asarray(image)
    if array.size == 0:
        return None
    mirrored = np.ascontiguousarray(array[:, ::-1])
    return cv2.cvtColor(mirrored, cv2.COLOR_RGB2BGR)


def _grab_and_detect(cam_key: str) -> np.ndarray | None:
    """取浏览器最新一帧 → focus_detector 检测 → 时间线聚合。

    返回画好绿点/人脸框的 RGB 图像（供 st.image 展示）；没有新画面时
    返回上一次的结果，页面保持最后一帧而不是闪空。
    """
    raw_file = camera_input_live(
        key=cam_key,
        debounce=CAMERA_DEBOUNCE_MS,
        width=640,
        height=480,
        show_controls=False,
    )
    if raw_file is None:
        return None
    raw = raw_file.getvalue()
    digest = hashlib.md5(raw).hexdigest()
    if digest == st.session_state.get("live_cam_digest"):
        return st.session_state.get("live_cam_shown")
    st.session_state["live_cam_digest"] = digest

    frame = _to_bgr_frame(raw)
    if frame is None:
        return st.session_state.get("live_cam_shown")

    try:
        away, debug, overlay = focus_detector.analyze(frame)
    except Exception as exc:
        MONITOR.note_error(tr(f"视觉推理失败：{exc}", f"Vision inference failed: {exc}"))
        return st.session_state.get("live_cam_shown")

    result = MONITOR.ingest(frame, debug, away)
    elapsed, score, level = result if result else (0.0, 0, "")
    shown_bgr = realtime_monitor.annotate_live(
        overlay if overlay is not None else frame, elapsed, score, level,
        alerts_en=is_en(),
    )
    shown = cv2.cvtColor(shown_bgr, cv2.COLOR_BGR2RGB)
    st.session_state["live_cam_shown"] = shown
    return shown


@st.fragment(run_every=1.0)
def _live_fragment(cam_key: str) -> None:
    snap = MONITOR.snapshot()
    shown = _grab_and_detect(cam_key)
    if shown is not None:
        st.image(shown, channels="RGB")
    elif snap.get("running") and not snap.get("frames"):
        st.info(
            tr("正在等待浏览器摄像头画面：请在浏览器地址栏允许摄像头权限；"
               "如果之前拒绝了权限，刷新页面后重新允许即可。",
               "Waiting for the browser camera: allow camera access in the address bar. "
               "If you denied it before, refresh the page and allow it again.")
        )
    timeline_module.render_live_panel(snap)
    if snap.get("running"):
        section_label(tr("SIGNALS / 实时信号", "SIGNALS"))
        _debug_chips(snap.get("debug") or {})
        _render_evidence_panel(snap)


def _tag_label(tag: str) -> str:
    text = str(tag or "")
    for zh, en in (
        ("实时走神", "Live away"),
        ("实时发呆", "Live zoning out"),
        ("实时困倦", "Live drowsy"),
        ("高危盲区", "High-risk gap"),
    ):
        if text == zh:
            return tr(zh, en)
    return text


def _render_blind_history() -> None:
    spots = list_blind_spots(limit=8)
    st.markdown('<div class="fm-divider"></div>', unsafe_allow_html=True)
    with st.expander(
        tr(f":material/folder_open: 盲区档案 · 最近 {len(spots)} 条",
           f":material/folder_open: Blind-spot archive · latest {len(spots)}"),
        expanded=False,
    ):
        if not spots:
            st.caption(tr("还没有盲区记录。实时监测中触发的走神取证会自动归档。",
                          "No blind spots yet. Evidence captured during monitoring is filed here automatically."))
            return
        for spot in spots:
            st.markdown(
                f"**{(spot.get('created_at') or '').replace('T', ' ')[:16]}**"
                f" · {_tag_label(spot.get('tag', '高危盲区'))}"
            )
            st.markdown(spot.get("analysis", ""))
            if spot.get("transcript"):
                st.caption(tr(f"录音转写：{spot['transcript'][:200]}",
                              f"Audio transcript: {spot['transcript'][:200]}"))
            st.markdown('<div class="fm-divider"></div>', unsafe_allow_html=True)

        confirmed = st.checkbox(
            tr("我确认清空全部盲区记录（含本地截图，不可恢复）",
               "I understand: clear all blind spots (including local screenshots, irreversible)"),
            key="focus_confirm_clear",
        )
        if st.button(tr("清空盲区档案", "Clear blind-spot archive"), disabled=not confirmed):
            count = clear_blind_spots()
            st.session_state.pop("live_last_evidence", None)
            flash(tr(f"已清空 {count} 条盲区记录", f"Cleared {count} blind-spot entries"))
            st.rerun()


def _algorithm_notes() -> None:
    with st.expander(tr("判定规则 / 文献依据 / 隐私边界",
                        "Detection rules / references / privacy"), expanded=False):
        st.markdown(
            tr(
                f"""
1. **先校准再判定**：前约 2–3 秒用个人中位数校准头姿与视线基线，之后只比较
   “相对自己的偏移”，不同坐姿和镜头角度不会一上来就报警。
2. **走神 = 持续证据**：头姿或视线偏离基线 **≥2 秒**、或人脸连续消失 **≥1.5 秒**
   才记走神/离屏。短暂挠头、转头看笔记、快速眨眼只扣专注度，不记事件。
   2 秒参考了 NHTSA 对单次视线离开前方道路的建议阈值，不是驾驶安全结论。
3. **发呆 = 静止注视**：双眼睁开、头姿稳定、注视点在约 10 秒内几乎不移动，
   视为“眼神发直、屏幕内容不再被加工”。阅读时的频繁眼跳会不断打断计时。
4. **困倦 = 闭眼时长**：连续闭眼 **≥0.5 秒**（微睡眠）或 PERCLOS ≥30%；
   普通眨眼约 50–500 ms，不会触发。半闭眼需持续 0.8 秒才升级为疲劳。
5. 浏览器画面每 **{CAMERA_DEBOUNCE_MS} ms**（约 {1000 // CAMERA_DEBOUNCE_MS} FPS）
   回传一帧做推理，640×480 分辨率；虹膜视线只能做粗粒度判断，强反光、
   眼镜、眼妆、低分辨率会导致视线不可用，此时主要依赖头姿与眼睑。
6. 画面由访问网页的浏览器经普通 HTTPS / WebSocket 通道送到运行 Streamlit
   的服务器做推理（不使用 WebRTC 点对点连接，跨洋网络也能建立），
   **视频帧只在内存中转、不保存**；取证使用最新一帧 + 屏幕截图。
   调用 Qwen 时截图/录音转写会发送到阿里云百炼，文本发送到 DeepSeek。
                """,
                f"""
1. **Calibrate first**: the first ~2–3 s establish a personal median baseline for
   head pose and gaze. After that, only deviation from your own baseline matters,
   so posture and camera angle don't trigger alarms immediately.
2. **Away = sustained evidence**: head pose or gaze must deviate for **≥2 s**, or
   the face must be absent for **≥1.5 s**, before an away/off-screen event is
   recorded. Scratching your head, glancing at notes or blinking only lowers the
   score slightly. The 2 s figure follows NHTSA's guidance for single glances away
   from the road; it is not a driving-safety conclusion.
3. **Zoning out = motionless fixation**: eyes open, stable head pose, and the gaze
   point barely moves for ~10 s. Frequent saccades while reading keep resetting
   the timer.
4. **Drowsy = closed-eye duration**: eyes closed continuously for **≥0.5 s**
   (microsleep) or PERCLOS ≥30%. Normal blinks (~50–500 ms) do not trigger it;
   half-closed eyes must persist 0.8 s to escalate.
5. The browser sends one frame every **{CAMERA_DEBOUNCE_MS} ms**
   (~{1000 // CAMERA_DEBOUNCE_MS} FPS) at 640×480. Iris-based gaze is coarse:
   glare, glasses, eye makeup or low resolution can make it unavailable, in which
   case head pose and eyelids dominate.
6. Frames travel from the browser over plain HTTPS / WebSocket to the Streamlit
   server for inference (no WebRTC peer-to-peer, so it works across continents).
   **Frames stay in memory and are never saved**; evidence uses the latest frame
   plus a screen capture. Screenshots/transcripts go to Alibaba Cloud Bailian for
   Qwen, and text goes to DeepSeek.
                """,
            )
        )
        st.markdown(
            tr(
                """
**文献依据**
- 眼睑：Soukupová & Čech (2016) EAR；Dinges & Grace (1998)、Abe et al. (2023) PERCLOS；
  Wang et al. (2011) 眨眼时长与微睡眠。
- 虹膜/视线：Daugman (2004) 虹膜定位；Google MediaPipe Iris（478 点，虹膜中心）；
  Smallwood et al. (2011) 走神时瞳孔与外部知觉解耦（仅作辅助）。
- 人脸/头姿：NHTSA 79 FR 55530 (2014) 单次视线离开 ≤2 秒；
  在线学习头姿注意力研究（2022）把 yaw/pitch 作为注意力特征。
- 发呆/走神：Reichle et al. (2010) 走神时注视变长、注视次数减少；
  Franklin et al. (2011) 实时行为指标检测走神；Bixler & D'Mello (2016) 注视特征检测走神；
  Hollander et al. (2022) 眨眼频率/时长与走神相关。
                """,
                """
**References**
- Eyelids: Soukupová & Čech (2016) EAR; Dinges & Grace (1998) and Abe et al.
  (2023) PERCLOS; Wang et al. (2011) on blink duration and microsleep.
- Iris/gaze: Daugman (2004) iris localization; Google MediaPipe Iris (478
  landmarks, iris center); Smallwood et al. (2011) on pupil decoupling during
  mind wandering (auxiliary signal only).
- Face/pose: NHTSA 79 FR 55530 (2014) — glances away ≤2 s; online-learning
  studies (2022) using yaw/pitch as attention features.
- Zoning out/mind wandering: Reichle et al. (2010) — longer fixations, fewer of
  them; Franklin et al. (2011) real-time behavioral detection; Bixler & D'Mello
  (2016) gaze features; Hollander et al. (2022) blink rate/duration correlations.
                """,
            )
        )
        st.caption(
            tr("摄像头由访问网页的浏览器授权并采集（getUserMedia，camera-input-live），"
               "画面只用于服务器端推理，不保存视频；因此项目部署到云端（没有物理摄像头）"
               "也能正常使用，且不依赖 WebRTC P2P 连接。",
               "The camera is authorized and captured by the browser (getUserMedia via "
               "camera-input-live). Frames are used only for server-side inference and "
               "never saved, so the app works on cloud servers without a physical camera "
               "and needs no WebRTC P2P connection.")
        )
        st.caption(
            tr("本项目只做学习状态提示，不构成医学诊断。走神/发呆判定是启发式，"
               "受光线、眼镜、坐姿与摄像头分辨率影响。",
               "This module only gives study-state hints, not a medical diagnosis. "
               "Away/zoning-out detection is heuristic and affected by lighting, "
               "glasses, posture and camera resolution.")
        )


def _save_session(session: dict[str, Any]) -> None:
    try:
        saved = add_focus_session(session)
        st.session_state["live_history_id"] = saved.get("id")
        flash(tr(f"已保存 {_clock(session.get('duration', 0))} 的专注时间线",
                 f"Saved a {_clock(session.get('duration', 0))} focus timeline"))
    except Exception as exc:
        st.error(tr(f"时间线保存失败：{exc}", f"Failed to save timeline: {exc}"))


def render() -> None:
    page_header(
        ICON_FOCUS,
        tr("专注防线", "Focus Guard"),
        tr("浏览器摄像头持续监测：走神、发呆、困倦自动整理成时间线，并对走神画面一键取证。",
           "Continuous browser-camera monitoring: away, zoning-out and drowsy states "
           "become a timeline, with one-click evidence capture."),
        "MODULE 01 / FOCUS GUARD",
        meta=" ".join(
            [
                chip(tr("浏览器摄像头 · 免 WebRTC", "Browser camera · no WebRTC"), "ok"),
                chip(tr(f"约 {1000 // CAMERA_DEBOUNCE_MS} FPS 推理",
                        f"~{1000 // CAMERA_DEBOUNCE_MS} FPS inference"), "ok"),
                chip(tr("偏离持续 2 秒才算走神", "Away only after 2 s of deviation"), "ok"),
                chip(tr("静止注视 10 秒判发呆", "Zoning out after 10 s of fixation"), "ok"),
                chip(tr("不保存视频帧", "Frames never stored"), "ok"),
            ]
        ),
    )
    _algorithm_notes()

    try:
        focus_detector.ensure_ready()
        detector_error = None
    except Exception as exc:
        detector_error = str(exc)

    if detector_error:
        st.warning(tr(f"视觉检测器未就绪：{detector_error}",
                      f"Vision detector not ready: {detector_error}"))
        if "模型" in detector_error:
            st.caption(
                tr("把 face_landmarker.task 放到项目根目录即可；也可设置环境变量 FACE_MODEL_URL "
                   "指向可访问的模型下载地址后重启应用。",
                   "Place face_landmarker.task in the project root, or set FACE_MODEL_URL "
                   "to a reachable download URL and restart the app.")
            )
        st.code("python scripts/download_model.py", language="bash")
        timeline_module.render_idle_overview()
        timeline_module.render_history()
        _render_blind_history()
        return

    section_label(tr("LIVE CAMERA / 浏览器摄像头", "LIVE CAMERA"))
    # 离开页面时 app.py 会调用 stop_if_running()，这里把残留的界面状态复位。
    if not MONITOR.running and st.session_state.get("live_active"):
        st.session_state["live_active"] = False
    active = bool(st.session_state.get("live_active"))

    if not active:
        st.caption(
            tr("点击下方按钮开始监测：浏览器会请求摄像头权限，画面帧直接回传到"
               "服务器做推理（普通 HTTPS / WebSocket 通道，不依赖 WebRTC 点对点连接）。",
               "Click below to start: the browser asks for camera permission and sends "
               "frames to the server for inference over plain HTTPS / WebSocket (no WebRTC).")
        )
        st.caption(
            tr("看不到画面或一直黑屏时：确认浏览器地址栏的摄像头权限已允许，"
               "并关闭占用摄像头的其他网页 / 会议软件；云端部署建议配置 HTTPS。",
               "If the video is missing or black: allow camera permission in the address bar "
               "and close other pages/meeting apps using the camera. HTTPS is recommended "
               "for cloud deployments.")
        )
        if st.button(
            tr("开始实时监测", "Start live monitoring"),
            type="primary",
            width="stretch",
            key="live_start",
        ):
            ok, message = MONITOR.begin()
            if ok:
                session_state = st.session_state
                session_state["live_active"] = True
                session_state["live_cam_seq"] = (
                    int(session_state.get("live_cam_seq", 0)) + 1
                )
                session_state.pop("live_cam_digest", None)
                session_state.pop("live_cam_shown", None)
                source = message.replace("浏览器摄像头", "browser camera").replace(
                    "（镜像）", " (mirrored)"
                )
                flash(tr(f"实时监测已启动 · {message}",
                         f"Live monitoring started · {source}"))
                st.rerun()
            else:
                if "已在运行" in message:
                    st.error(tr(message, "Live monitoring is already running"))
                else:
                    st.error(tr(message, "Visual detector not ready: "
                                          + message.split("：", 1)[-1]))

        st.markdown('<div class="fm-divider"></div>', unsafe_allow_html=True)
        timeline_module.render_idle_overview()

        last = st.session_state.get("live_last_evidence")
        if last:
            st.markdown('<div class="fm-divider"></div>', unsafe_allow_html=True)
            section_label(tr("LAST EVIDENCE / 最近一次取证", "LAST EVIDENCE"))
            _render_report(last)
    else:
        info_col, stop_col = st.columns([2.2, 1])
        info_col.caption(
            tr("正在监测：浏览器画面按固定间隔回传做推理，检测结果实时叠加在画面上。"
               "点击右侧按钮结束，离开本页也会自动结束并保存。",
               "Monitoring: the browser sends frames at a fixed interval and results are "
               "overlaid live. Click the button to stop; leaving the page also stops and saves.")
        )
        if stop_col.button(
            tr("结束监测并保存", "Stop & save"),
            width="stretch",
            key="live_stop",
        ):
            st.session_state["live_active"] = False
            for key in ("live_cam_digest", "live_cam_shown"):
                st.session_state.pop(key, None)
            session = MONITOR.finish()
            if session:
                _save_session(session)
            st.rerun()
        with st.expander(tr(":material/mic: 取证录音（可选）", ":material/mic: Evidence audio (optional)"),
                         expanded=False):
            st.caption(
                tr("先录音，再点页面下方「用当前画面取证」。录音只用于本次转写，不保存音频文件。",
                   "Record first, then click “Capture from current frame” below. Audio is used "
                   "only for transcription and is not saved.")
            )
            st.audio_input(
                tr("浏览器录音", "Browser recording"),
                sample_rate=16000,
                key="live_evidence_audio",
                help=tr("由浏览器麦克风采集，不依赖服务器声卡。",
                        "Captured by the browser microphone; no server sound card needed."),
            )
        cam_key = f"live_cam_{int(st.session_state.get('live_cam_seq', 0))}"
        _live_fragment(cam_key)

    timeline_module.render_history()
    _render_blind_history()
