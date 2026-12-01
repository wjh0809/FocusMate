"""浏览器端摄像头：streamlit-webrtc 采集画面，后端逐帧做专注度推理。

后端不再打开任何 cv2.VideoCapture 设备，因此 Streamlit 云端等无摄像头
的服务器也能用：用户浏览器授权摄像头后，WebRTC 把视频帧推到服务器，
FocusVideoProcessor.recv() 里调用 focus_detector.analyze() 并交给
realtime_monitor.MONITOR 聚合时间线；走神/发呆时画面顶部实时叠红字。
"""
from __future__ import annotations

import os
import time
from typing import Any

import av
import numpy as np
import streamlit as st
from streamlit_webrtc import (
    RTCConfiguration,
    VideoProcessorBase,
    WebRtcMode,
    webrtc_streamer,
)

import focus_detector
import realtime_monitor
from realtime_monitor import MONITOR, TARGET_FPS


def _rtc_configuration() -> RTCConfiguration:
    servers: list[dict[str, Any]] = [{"urls": ["stun:stun.l.google.com:19302"]}]
    turn_url = os.environ.get("WEBRTC_TURN_URL", "").strip()
    if turn_url:
        servers.append(
            {
                "urls": [turn_url],
                "username": os.environ.get("WEBRTC_TURN_USERNAME", "").strip(),
                "credential": os.environ.get("WEBRTC_TURN_CREDENTIAL", "").strip(),
            }
        )
    return RTCConfiguration({"iceServers": servers})


class FocusVideoProcessor(VideoProcessorBase):
    """每帧：镜像 → 限频分析 → 聚合时间线 → 叠加红字提示。"""

    def __init__(self) -> None:
        self._interval = 1.0 / TARGET_FPS
        self._last_run: float | None = None
        self._elapsed = 0.0
        self._score = 0
        self._level = ""

    def recv(self, frame: av.VideoFrame) -> av.VideoFrame:
        try:
            image = frame.to_ndarray(format="bgr24")
        except Exception:
            return frame
        image = np.ascontiguousarray(image[:, ::-1])
        if not MONITOR.running:
            return av.VideoFrame.from_ndarray(image, format="bgr24")

        now = time.monotonic()
        base = image
        if self._last_run is None or now - self._last_run >= self._interval:
            self._last_run = now
            try:
                away, debug, overlay = focus_detector.analyze(image)
            except Exception as exc:
                MONITOR.note_error(f"视觉推理失败：{exc}")
                away, debug, overlay = False, {}, None
            result = MONITOR.ingest(image, debug, away)
            if result is not None:
                self._elapsed, self._score, self._level = result
            if overlay is not None:
                base = overlay

        out = realtime_monitor.annotate_live(
            base, self._elapsed, self._score, self._level
        )
        return av.VideoFrame.from_ndarray(out, format="bgr24")


def render_stream(force_stop: bool = False) -> bool:
    """渲染摄像头组件，返回当前是否正在播放。"""
    ctx = webrtc_streamer(
        key="focus_browser_camera",
        mode=WebRtcMode.SENDRECV,
        video_processor_factory=FocusVideoProcessor,
        rtc_configuration=_rtc_configuration(),
        media_stream_constraints={
            "video": {"width": 640, "height": 480, "frameRate": 15},
            "audio": False,
        },
        async_processing=True,
        desired_playing_state=False if force_stop else None,
    )
    return bool(ctx.state.playing)
