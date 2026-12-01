"""专注防线：实时摄像头时间线 + 走神取证 + 历史存档。

不再提供手动拍照入口：实时监测的最新画面就是取证画面。
"""
from __future__ import annotations

import hashlib
import io
from datetime import datetime
from typing import Any

import streamlit as st

import focus_detector
import timeline_module
from config import AUDIO_SECONDS, NAV_FEYNMAN
from realtime_monitor import MONITOR, TARGET_FPS
from utils.audio import AudioError, record_wav
from utils.icons import FOCUS as ICON_FOCUS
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
        return "未检测到人脸" + (
            f"（已持续 {debug.get('no_face_seconds', 0):.1f} 秒）"
            if debug.get("no_face_seconds")
            else ""
        )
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
    record_audio: bool,
    kind: str,
    source_note: str,
) -> dict | None:
    transcript = ""
    shot_error: str | None = None
    audio_error: str | None = None
    metrics = _metrics_summary(debug or {})

    status = st.status(
        f"「{kind}」取证 · 截屏" + (" + 录音" if record_audio else "") + " + Qwen-VL 分析",
        expanded=True,
    )
    with status:
        st.write("① 截取当前屏幕 …")
        screenshot, shot_error = _capture_screen()
        if not screenshot:
            st.write("屏幕截图不可用，改用实时摄像头画面作为证据。")
            screenshot = frame_bytes

        if record_audio:
            st.write(f"② 录制 {AUDIO_SECONDS} 秒麦克风音频 …")
            progress = st.progress(0.0, text=f"录音中 0/{AUDIO_SECONDS}s")
            try:
                wav = record_wav(
                    seconds=AUDIO_SECONDS,
                    on_progress=lambda value: progress.progress(
                        value,
                        text=f"录音中 {int(value * AUDIO_SECONDS)}/{AUDIO_SECONDS}s",
                    ),
                )
                progress.progress(1.0, text="录音完成")
                st.write("③ 用 Qwen-Omni 转写课堂录音 …")
                try:
                    transcript = transcribe_audio(wav)
                    st.caption(
                        f"转写摘要：{transcript[:160]}"
                        + ("…" if len(transcript) > 160 else "")
                    )
                except LLMError as exc:
                    audio_error = str(exc)
                    st.warning(f"录音转写失败，继续仅用截图分析：{exc}")
            except AudioError as exc:
                audio_error = str(exc)
                st.warning(f"{exc}（继续仅用截图分析）")

        st.write("④ Qwen-VL-Max 生成走神补课方案 …")
        prompt = FOCUS_PROMPT.replace(
            "{transcript}", transcript.strip() or "（无可用转写）"
        )
        try:
            report = collect_stream(stream_vision(screenshot, prompt))
        except LLMError as exc:
            status.update(label="取证失败", state="error")
            st.error(str(exc))
            return None

        if not report:
            status.update(label="取证失败", state="error")
            st.error("模型没有返回内容，请稍后重试。")
            return None

        st.write("⑤ 写入盲区档案 …")
        add_blind_spot(
            report,
            transcript=transcript,
            screenshot_bytes=screenshot,
            tag=f"实时{kind}",
        )
        status.update(label="取证完成 · 报告已存入盲区档案", state="complete")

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
    section_label("FOCUS REPORT / 走神补课方案")
    st.markdown(
        chip(f"{last.get('kind', '走神')}取证", "bad")
        + " "
        + chip(f"检测于 {last.get('at', '')}", "warn")
        + " "
        + chip(last.get("source", "实时画面"), "ok"),
        unsafe_allow_html=True,
    )
    if last.get("metrics"):
        st.caption(f"取证时视觉监测：{last['metrics']}")
    st.markdown(last["report"])

    if last.get("transcript"):
        with st.expander(":material/mic: 当时的录音转写"):
            st.write(last["transcript"])

    if last.get("shot_error"):
        st.caption(f"屏幕截图失败，本次使用摄像头画面：{last['shot_error']}")

    pdf_download(
        last["report"],
        f"focus_report_{last.get('hash', 'x')}",
        "专注防线 · 走神补课报告",
        key=f"focus_{last.get('hash', 'x')}",
    )

    st.markdown('<div class="fm-divider"></div>', unsafe_allow_html=True)
    if st.button(
        "去费曼对练讲清楚这个盲区",
        width="stretch",
        key=f"focus_to_feynman_{last.get('hash', 'x')}",
    ):
        st.session_state["_pending_page"] = NAV_FEYNMAN
        st.session_state["feynman_pending_topic"] = f"专注防线标记的{last.get('kind', '走神')}盲区"
        st.rerun()


def _debug_chips(debug: dict) -> None:
    if not debug:
        return
    items = [chip(f"判定 {debug.get('signal', '未知')}", "ok")]
    if debug.get("face"):
        pose_dev = max(
            abs(float(debug.get("pose_dev_yaw") or 0.0)),
            abs(float(debug.get("pose_dev_pitch") or 0.0)),
        )
        items.append(
            chip(
                f"头姿偏离 {pose_dev:.0f}° · {debug.get('pose_off_seconds', 0):.1f}s",
                "bad" if debug.get("signal") == "走神" else ("warn" if pose_dev >= 18 else "ok"),
            )
        )
        if debug.get("gaze_available"):
            items.append(
                chip(
                    f"视线偏离 {debug.get('gaze_dev', 0):.2f} · {debug.get('gaze_off_seconds', 0):.1f}s",
                    "warn" if debug.get("gaze_dev", 0) >= 0.2 else "ok",
                )
            )
        items.append(
            chip(
                f"注视 {debug.get('fixation_seconds', 0):.1f}s",
                "warn" if debug.get("fixation_seconds", 0) >= 5 else "ok",
            )
        )
        items.append(
            chip(
                f"眨眼 {debug.get('blink_rate', 0):.0f}/分 · 微睡眠 {debug.get('microsleep_count', 0)}",
                "bad" if debug.get("microsleep_count") else "ok",
            )
        )
        items.append(
            chip(
                f"PERCLOS {float(debug.get('perclos', 0)) * 100:.0f}% · {debug.get('fatigue_state', '')}",
                "warn" if float(debug.get("perclos", 0)) >= 0.15 else "ok",
            )
        )
    else:
        items.append(
            chip(
                f"离屏 {debug.get('no_face_seconds', 0):.1f}s",
                "bad" if debug.get("signal") == "离屏" else "warn",
            )
        )
    st.markdown(" ".join(items), unsafe_allow_html=True)


def _render_evidence_panel(snap: dict[str, Any]) -> None:
    st.markdown('<div class="fm-divider"></div>', unsafe_allow_html=True)
    section_label("EVIDENCE / 走神取证")
    qwen_ready = has_key("QWEN_API_KEY")
    st.markdown(
        " ".join(
            [
                chip(
                    "Qwen-VL 待命" if qwen_ready else "未配置 QWEN_API_KEY",
                    "ok" if qwen_ready else "warn",
                ),
                chip("取证使用时间线实时画面", "ok"),
                chip("视频帧不落盘", "ok"),
            ]
        ),
        unsafe_allow_html=True,
    )

    left, right = st.columns(2)
    auto = left.toggle(
        "走神/发呆自动取证",
        value=True,
        disabled=not qwen_ready,
        help="走神或发呆事件结束、且持续 ≥4 秒时，自动用事件画面 + 屏幕截图生成盲区报告；每个事件只取证一次。",
        key="live_auto_evidence",
    )
    record_audio = right.toggle(
        f"手动取证时录 {AUDIO_SECONDS} 秒音频",
        value=False,
        disabled=not qwen_ready,
        help="自动取证不录音，避免打断监测；手动取证可选择录音，失败时自动降级为仅截图。",
        key="live_evidence_audio",
    )

    raw = snap.get("raw")
    level = str(snap.get("level", ""))
    kind = level if level in ("走神", "发呆", "困倦") else "走神"
    if st.button(
        f"用当前画面取证（{kind}）",
        type="primary",
        width="stretch",
        disabled=not qwen_ready or not raw,
        key="live_manual_evidence",
    ):
        result = _run_evidence(
            raw, snap.get("debug", {}), record_audio, kind, "当前实时画面"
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
                False,
                event_kind,
                "事件画面",
            )
            if result:
                st.session_state["live_last_evidence"] = result

    last = st.session_state.get("live_last_evidence")
    if last:
        _render_report(last)


@st.fragment(run_every=1.0)
def _live_fragment() -> None:
    snap = MONITOR.snapshot()
    timeline_module.render_live_panel(snap)
    if snap.get("running"):
        section_label("SIGNALS / 实时信号")
        _debug_chips(snap.get("debug") or {})
        _render_evidence_panel(snap)


def _render_blind_history() -> None:
    spots = list_blind_spots(limit=8)
    st.markdown('<div class="fm-divider"></div>', unsafe_allow_html=True)
    with st.expander(f":material/folder_open: 盲区档案 · 最近 {len(spots)} 条", expanded=False):
        if not spots:
            st.caption("还没有盲区记录。实时监测中触发的走神取证会自动归档。")
            return
        for spot in spots:
            st.markdown(
                f"**{(spot.get('created_at') or '').replace('T', ' ')[:16]}**"
                f" · {spot.get('tag', '高危盲区')}"
            )
            st.markdown(spot.get("analysis", ""))
            if spot.get("transcript"):
                st.caption(f"录音转写：{spot['transcript'][:200]}")
            st.markdown('<div class="fm-divider"></div>', unsafe_allow_html=True)

        confirmed = st.checkbox(
            "我确认清空全部盲区记录（含本地截图，不可恢复）",
            key="focus_confirm_clear",
        )
        if st.button("清空盲区档案", disabled=not confirmed):
            count = clear_blind_spots()
            st.session_state.pop("live_last_evidence", None)
            flash(f"已清空 {count} 条盲区记录")
            st.rerun()


def _algorithm_notes() -> None:
    with st.expander("判定规则 / 文献依据 / 隐私边界", expanded=False):
        st.markdown(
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
5. 摄像头约 **{TARGET_FPS:.0f} FPS**、640×480，虹膜视线只能做粗粒度判断；
   强反光、眼镜、眼妆、低分辨率会导致视线不可用，此时主要依赖头姿与眼睑。
6. 取证使用实时监测的最新一帧 + 屏幕截图；**视频帧只在本机内存预览，不保存**。
   调用 Qwen 时截图/录音转写会发送到阿里云百炼，文本发送到 DeepSeek。
            """
        )
        st.markdown(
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
            """
        )
        st.caption(
            "注意：这是桌面端本地应用，摄像头由运行 Streamlit 的这台电脑读取；"
            "若部署到远程服务器，读取的会是服务器摄像头，而不是访客的浏览器摄像头。"
        )
        st.caption(
            "本项目只做学习状态提示，不构成医学诊断。走神/发呆判定是启发式，"
            "受光线、眼镜、坐姿与摄像头分辨率影响。"
        )


def render() -> None:
    page_header(
        ICON_FOCUS,
        "专注防线",
        "本机摄像头连续监测：走神、发呆、困倦自动整理成时间线，并对走神画面一键取证。",
        "MODULE 01 / FOCUS GUARD",
        meta=" ".join(
            [
                chip("本机摄像头", "ok"),
                chip(f"约 {TARGET_FPS:.0f} FPS 连续推理", "ok"),
                chip("偏离持续 2 秒才算走神", "ok"),
                chip("静止注视 10 秒判发呆", "ok"),
                chip("不保存视频帧", "ok"),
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
        st.warning(f"视觉检测器未就绪：{detector_error}")
        if "模型" in detector_error:
            st.caption(
                "把 face_landmarker.task 放到项目根目录即可；也可设置环境变量 FACE_MODEL_URL "
                "指向可访问的模型下载地址后重启应用。"
            )
        st.code("python scripts/download_model.py", language="bash")

    running = MONITOR.running

    if running:
        info_col, stop_col = st.columns([2.2, 1])
        info_col.caption(
            "正在录制。离开本页会自动结束并保存；走神/发呆事件结束后可按上方设置自动取证。"
        )
        if stop_col.button(
            "结束录制并保存",
            width="stretch",
            key="live_stop",
        ):
            session = MONITOR.stop()
            if not session:
                st.warning("没有拿到本次会话数据，可能已经结束。")
            else:
                try:
                    saved = add_focus_session(session)
                    st.session_state["live_history_id"] = saved["id"]
                    flash(f"已保存 {_clock(saved.get('duration', 0))} 的专注时间线")
                except Exception as exc:
                    st.error(f"时间线保存失败：{exc}")
            st.rerun()
        _live_fragment()
    else:
        left, right = st.columns([1, 1.7])
        camera_index = left.selectbox(
            "摄像头编号",
            options=[0, 1, 2],
            format_func=lambda idx: f"摄像头 #{idx}",
            disabled=detector_error is not None,
            help="笔记本内置摄像头通常是 0；外接摄像头可尝试 1 或 2。",
            key="live_camera_index",
        )
        start_clicked = right.button(
            "开始实时监测",
            type="primary",
            width="stretch",
            disabled=detector_error is not None,
            key="live_start",
        )
        if start_clicked:
            ok, message = MONITOR.start(camera_index)
            if ok:
                st.session_state.pop("live_start_error", None)
                flash(f"实时监测已启动 · {message}")
                st.rerun()
            else:
                st.session_state["live_start_error"] = message
        if st.session_state.get("live_start_error"):
            st.error(st.session_state["live_start_error"])
        st.caption(
            "开始后请正脸面对镜头。实时画面会直接用于走神取证，不再需要手动拍照；"
            "离开本页会自动结束并保存本次时间线。"
        )
        st.caption(
            "识别不到人脸、画面全黑或只显示纯色占位帧时：先确认摄像头物理挡板已打开，"
            "并在 Windows「隐私和安全性 → 相机」允许桌面应用访问；关闭相机 App / 会议软件后重试；"
            "仍失败可在设备管理器禁用再启用摄像头，或重启电脑后再试。"
        )

        st.markdown('<div class="fm-divider"></div>', unsafe_allow_html=True)
        timeline_module.render_idle_overview()

        last = st.session_state.get("live_last_evidence")
        if last:
            st.markdown('<div class="fm-divider"></div>', unsafe_allow_html=True)
            section_label("LAST EVIDENCE / 最近一次取证")
            _render_report(last)

    timeline_module.render_history()
    _render_blind_history()
