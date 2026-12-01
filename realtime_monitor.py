"""后台实时摄像头监测：连续推理 → 专注度 → 走神/发呆区间 → 会话时间线。

设计说明：
- 使用本机摄像头（OpenCV VideoCapture），
  因此不需要每次点击拍照，页面刷新也不会中断录制。
- 5 FPS 采样，每 2 秒聚合一个时间线段；走神/发呆/困倦事件按真实起止
  时间单独记录，用于绘制彩色区间。
- 走神必须由检测器给出“持续证据”（头姿/视线偏离 >=2 秒、离屏 >=1.5 秒），
  分数本身不会把轻度波动升级成走神；发呆需要 >=10 秒的静止注视。
- 默认不保存视频帧，只在内存中保留最新一帧用于预览、并暂存最近一次
  走神事件的帧用于取证；会话结束时只持久化数值时间线。
"""
from __future__ import annotations

import os
import threading
import time
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import cv2

import focus_detector

SEGMENT_SECONDS = 2.0
TARGET_FPS = 5.0
MIN_EVENT_SECONDS = 0.5
EVENT_END_GRACE = 1.0

LEVELS = ("高度专注", "专注", "轻度分心", "走神", "发呆", "困倦", "离屏", "校准中")
BAD_LEVELS = {"走神", "发呆", "困倦", "离屏"}
FOCUS_LEVELS = {"高度专注", "专注"}
_LEVEL_EN = {
    "高度专注": "HIGH",
    "专注": "FOCUS",
    "轻度分心": "MILD",
    "走神": "AWAY",
    "发呆": "STARE",
    "困倦": "DROWSY",
    "离屏": "NO FACE",
    "校准中": "CALIB",
}
_LEVEL_EDGE = {
    "走神": (60, 60, 255),
    "发呆": (255, 130, 255),
    "困倦": (0, 110, 255),
    "离屏": (130, 130, 130),
    "校准中": (200, 160, 60),
}


def _iso_after(started_at: datetime | None, seconds: float) -> str:
    if started_at is None:
        return ""
    return (started_at + timedelta(seconds=float(seconds))).isoformat(
        timespec="seconds"
    )


def focus_score(debug: dict[str, Any]) -> tuple[int, str]:
    """把视觉指标折算为 0–100 的专注度与基础状态。

    只有检测器给出的持续信号（走神/发呆/困倦/离屏）才会把状态升级为
    事件；单纯分数偏低最多显示“轻度分心”。
    """
    signal = str(debug.get("signal") or "校准中")
    if signal == "校准中":
        return 60, "校准中"
    if not debug.get("face"):
        if signal == "离屏":
            return 0, "离屏"
        return 50, "轻度分心"

    score = 100.0
    pose_dev = max(
        abs(float(debug.get("pose_dev_yaw") or 0.0)),
        abs(float(debug.get("pose_dev_pitch") or 0.0)),
    )
    if pose_dev >= 30.0:
        score -= 45.0
    elif pose_dev >= 15.0:
        score -= min(18.0, (pose_dev - 15.0) * 1.2)

    gaze_ratio = max(
        abs(float(debug.get("gaze_dx") or 0.0)) / 0.30,
        abs(float(debug.get("gaze_dy") or 0.0)) / 0.35,
    )
    if debug.get("gaze_available"):
        if gaze_ratio >= 1.0:
            score -= 35.0
        elif gaze_ratio >= 0.5:
            score -= min(12.0, (gaze_ratio - 0.5) * 25.0)

    eye_state = str(debug.get("eye_state", "双眼睁开"))
    if "双眼闭合" in eye_state:
        score -= 55.0
    elif "双眼半闭" in eye_state:
        score -= 25.0
    elif "单眼闭合" in eye_state:
        score -= 12.0
    elif "眼睑半闭" in eye_state:
        score -= 10.0

    fatigue = str(debug.get("fatigue_state", "清醒"))
    if fatigue == "疲劳":
        score = min(score, 55.0)
    elif fatigue == "轻度疲劳":
        score -= 6.0

    if signal == "困倦":
        score = min(score, 25.0)
    elif signal == "走神":
        score = min(score, 40.0)
    elif signal == "发呆":
        score = min(score, 50.0)
    elif signal == "轻度分心":
        score = min(score, 70.0)

    score = int(round(max(0.0, min(100.0, score))))
    if signal in ("走神", "发呆", "困倦", "离屏"):
        return score, signal
    return score, ""


def level_for_score(score: int, previous: str) -> str:
    """带迟滞的分数分档，避免在阈值附近来回跳。"""
    if previous == "高度专注":
        high, mid = 77, 62
    elif previous == "专注":
        high, mid = 83, 62
    else:
        high, mid = 80, 65
    if score >= high:
        return "高度专注"
    if score >= mid:
        return "专注"
    return "轻度分心"


def _clock(seconds: float) -> str:
    total = int(max(0, round(seconds)))
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}"


def _encode_jpeg(frame: Any, quality: int = 82) -> bytes | None:
    ok, buffer = cv2.imencode(
        ".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), int(quality)]
    )
    return buffer.tobytes() if ok else None


def _annotate_live(base: Any, elapsed: float, score: int, level: str) -> Any:
    frame = base.copy()
    height, width = frame.shape[:2]
    edge = _LEVEL_EDGE.get(
        level, (0, 230, 90) if score >= 60 else ((0, 200, 255) if score >= 45 else (0, 0, 255))
    )
    cv2.rectangle(frame, (0, 0), (width - 1, height - 1), edge, 3)

    rec_x = max(14, width - 126)
    cv2.circle(frame, (rec_x - 10, 24), 6, (0, 0, 255), -1, cv2.LINE_AA)
    rec = f"REC {_clock(elapsed)}"
    for thickness, color in ((3, (0, 0, 0)), (1, (0, 0, 255))):
        cv2.putText(
            frame, rec, (rec_x, 31), cv2.FONT_HERSHEY_SIMPLEX,
            0.55, color, thickness, cv2.LINE_AA
        )

    focus = f"FOCUS {score}  {_LEVEL_EN.get(level, level)}"
    for thickness, ink in ((3, (0, 0, 0)), (2, edge)):
        cv2.putText(
            frame, focus, (12, height - 14), cv2.FONT_HERSHEY_SIMPLEX,
            0.62, ink, thickness, cv2.LINE_AA
        )
    return frame


class LiveMonitor:
    def __init__(
        self,
        *,
        segment_seconds: float = SEGMENT_SECONDS,
        target_fps: float = TARGET_FPS,
    ) -> None:
        self.segment_seconds = max(0.5, float(segment_seconds))
        self.target_fps = max(1.0, min(15.0, float(target_fps)))
        self._lock = threading.RLock()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._cap: cv2.VideoCapture | None = None
        self._running = False
        self._error: str | None = None
        self._started_at: datetime | None = None
        self._ended_at: datetime | None = None
        self._start_mono = 0.0
        self._end_mono = 0.0
        self._source = ""
        self._source_value: str | int | None = None
        self._mirror = True
        self._latest_jpeg: bytes | None = None
        self._latest_raw_jpeg: bytes | None = None
        self._latest_debug: dict[str, Any] = {}
        self._latest_score = 0
        self._latest_level = "校准中"
        self._latest_away = False
        self._latest_at: str | None = None
        self._frame_count = 0
        self._timeline: list[dict[str, Any]] = []
        self._events: list[dict[str, Any]] = []
        self._open_event: dict[str, Any] | None = None
        self._event_frame: bytes | None = None
        self._last_event: dict[str, Any] | None = None
        self._good_since: float | None = None
        self._bucket: dict[str, Any] | None = None
        self._score_sum = 0.0
        self._sample_count = 0
        self._focus_samples = 0
        self._away_samples = 0
        self._level_counts: Counter[str] = Counter()
        self._last_sample_mono = 0.0
        self._score_ema: float | None = None
        self._session: dict[str, Any] | None = None

    @property
    def running(self) -> bool:
        with self._lock:
            return self._running

    # ------------------------------------------------------------------
    def start(
        self,
        camera_index: int = 0,
        *,
        source: str | int | None = None,
        mirror: bool = True,
    ) -> tuple[bool, str]:
        with self._lock:
            if self._running:
                return False, "实时监测已在运行"
            if self._thread is not None and self._thread.is_alive():
                return False, "上一段监测正在结束，请稍后重试"

        try:
            focus_detector.ensure_ready()
        except Exception as exc:
            return False, f"视觉检测器未就绪：{exc}"

        if source is None:
            source = os.environ.get("FOCUSMATE_CAMERA_SOURCE") or camera_index
        cap, source_desc, detail = self._open_capture(source)
        if cap is None:
            return False, detail or f"无法打开{source_desc}。请检查摄像头是否被其他程序占用，或换一个摄像头编号。"

        focus_detector.reset_monitor()
        with self._lock:
            self._reset_state_locked()
            self._cap = cap
            self._source = source_desc
            self._source_value = source
            self._mirror = bool(mirror)
            self._started_at = datetime.now()
            self._start_mono = time.monotonic()
            self._last_sample_mono = self._start_mono
            self._running = True
            self._thread = threading.Thread(
                target=self._loop, name="focus-live-monitor", daemon=True
            )
            self._thread.start()
        return True, source_desc

    @staticmethod
    def _probe_capture(cap: cv2.VideoCapture, attempts: int = 10) -> tuple[str, float]:
        """读取几帧做体检：区分正常、全黑、纯色占位（设备无真实图像）。"""
        best = 0.0
        saw_gray = False
        for _ in range(attempts):
            try:
                ok, frame = cap.read()
            except Exception:
                ok, frame = False, None
            if ok and frame is not None and getattr(frame, "size", 0):
                mean = float(frame.mean())
                best = max(best, mean)
                if float(frame.std()) >= 1.5:
                    if mean >= 2.0:
                        return "ok", mean
                elif mean >= 2.0:
                    saw_gray = True
            time.sleep(0.05)
        return ("gray" if saw_gray else "black"), best

    @staticmethod
    def _open_capture(source: str | int) -> tuple[cv2.VideoCapture | None, str, str]:
        if isinstance(source, str) and not source.strip().isdigit():
            path = Path(source).expanduser()
            desc = f"视频源 {path.name}"
            cap = cv2.VideoCapture(str(path))
            if not cap.isOpened():
                cap.release()
                return None, desc, f"无法打开{desc}，请确认文件存在且格式受支持。"
            cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
            return cap, desc, ""

        index = int(source)
        desc = f"摄像头 #{index}"
        if os.name == "nt":
            backends = (
                ("DirectShow", cv2.CAP_DSHOW),
                ("Media Foundation", cv2.CAP_MSMF),
                ("默认后端", cv2.CAP_ANY),
            )
        else:
            backends = (("默认后端", cv2.CAP_ANY),)

        attempts: list[str] = []
        for label, backend in backends:
            cap = cv2.VideoCapture(index, backend)
            if not cap.isOpened():
                cap.release()
                attempts.append(f"{label} 打不开")
                continue
            cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
            cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
            try:
                cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
            except Exception:
                pass
            valid, brightness = LiveMonitor._probe_capture(cap)
            if valid == "ok":
                return cap, f"{desc}（{label}）", ""
            cap.release()
            if valid == "gray":
                attempts.append(
                    f"{label} 仅返回纯色占位画面（无摄像头图像，亮度 {brightness:.0f}）"
                )
            else:
                attempts.append(f"{label} 仅返回全黑画面（亮度 {brightness:.1f}）")

        detail = (
            f"无法从{desc}获取有效画面：{'；'.join(attempts)}。"
            "请依次检查：① 笔记本摄像头物理挡板是否打开，联想机型可留意相机开关键/热键；"
            "② Windows 设置 → 隐私和安全性 → 相机，允许桌面应用访问；"
            "③ 关闭会议软件、相机 App 等占用摄像头的程序；"
            "④ 在设备管理器里禁用再启用摄像头，或重启电脑后再试；⑤ 换一个摄像头编号。"
        )
        return None, desc, detail

    def _reconnect_capture(self) -> None:
        """读取连续失败时释放并重开摄像头；成功则接着录，失败只记录错误、下次再试。"""
        with self._lock:
            old = self._cap
            source = self._source_value
            if source is None:
                return
        if old is not None:
            try:
                old.release()
            except Exception:
                pass
        cap, _desc, detail = LiveMonitor._open_capture(source)
        with self._lock:
            if cap is not None and self._running:
                self._cap = cap
                self._error = "摄像头已自动重连，继续监测…"
                return
        if cap is not None:
            try:
                cap.release()
            except Exception:
                pass
        with self._lock:
            if self._running:
                self._error = f"摄像头断流，自动重连失败（稍后继续重试）：{detail[:120]}"

    def _reset_state_locked(self) -> None:
        self._stop_event.clear()
        self._error = None
        self._ended_at = None
        self._end_mono = 0.0
        self._latest_jpeg = None
        self._latest_raw_jpeg = None
        self._latest_debug = {}
        self._latest_score = 0
        self._latest_level = "校准中"
        self._latest_away = False
        self._latest_at = None
        self._frame_count = 0
        self._timeline = []
        self._events = []
        self._open_event = None
        self._event_frame = None
        self._last_event = None
        self._good_since = None
        self._bucket = self._new_bucket(0.0)
        self._score_sum = 0.0
        self._sample_count = 0
        self._focus_samples = 0
        self._away_samples = 0
        self._level_counts = Counter()
        self._score_ema = None
        self._session = None

    # ------------------------------------------------------------------
    def _loop(self) -> None:
        read_errors = 0
        dark_frames = 0
        flat_frames = 0
        while not self._stop_event.is_set():
            with self._lock:
                if not self._running:
                    break
                cap = self._cap
            if cap is None:
                break

            loop_start = time.monotonic()
            try:
                ok, frame = cap.read()
            except Exception:
                ok, frame = False, None
            if not ok or frame is None or getattr(frame, "size", 0) == 0:
                read_errors += 1
                with self._lock:
                    self._error = (
                        "摄像头读取中断，正在尝试自动重连…"
                        if read_errors >= 10
                        else f"摄像头读取失败，正在重试…（{read_errors}/10）"
                    )
                if read_errors >= 10 and read_errors % 10 == 0:
                    self._reconnect_capture()
                self._stop_event.wait(0.3)
                continue
            read_errors = 0
            frame_mean = float(frame.mean())
            # 驱动异常/隐私开关关闭时，设备会给出恒定纯色占位帧（方差≈0）。
            frame_flat = float(frame[::4, ::4].std()) < 1.5
            usable_frame = frame_mean >= 2.0 and not frame_flat
            if usable_frame:
                dark_frames = 0
                flat_frames = 0
            elif frame_flat:
                flat_frames += 1
                dark_frames = 0
                if flat_frames >= 20:
                    with self._lock:
                        self._error = (
                            "摄像头只返回纯色占位画面（没有真实图像）：请检查镜头挡板、"
                            "相机隐私开关/热键，或到设备管理器禁用再启用摄像头后重新开始。"
                        )
            else:
                dark_frames += 1
                flat_frames = 0
                if dark_frames >= 20:
                    with self._lock:
                        self._error = (
                            "摄像头画面持续全黑：请检查镜头挡板、Windows 相机权限，"
                            "关闭其他占用摄像头的程序后重新开始。"
                        )

            if self._mirror:
                frame = cv2.flip(frame, 1)
            raw_jpeg = _encode_jpeg(frame, 80)

            try:
                away, debug, overlay = focus_detector.analyze(frame)
            except Exception as exc:
                with self._lock:
                    self._error = f"视觉推理失败：{exc}"
                self._stop_event.wait(0.3)
                continue

            now = time.monotonic()
            with self._lock:
                if not self._running:
                    break
                elapsed = max(0.0, now - self._start_mono)
                score, signal_level = focus_score(debug)
                if self._score_ema is None:
                    self._score_ema = float(score)
                else:
                    self._score_ema += 0.3 * (score - self._score_ema)
                smooth_score = int(round(self._score_ema))
                if signal_level:
                    level = signal_level
                else:
                    level = level_for_score(smooth_score, self._latest_level)
                self._record_locked(
                    now, elapsed, debug, smooth_score, level, raw_jpeg
                )
                self._latest_debug = dict(debug)
                self._latest_score = smooth_score
                self._latest_level = level
                self._latest_away = bool(away)
                self._latest_at = _iso_after(self._started_at, elapsed)
                self._latest_raw_jpeg = raw_jpeg
                self._frame_count += 1
                if usable_frame:
                    self._error = None

            base = overlay if overlay is not None else frame
            jpeg = _encode_jpeg(_annotate_live(base, elapsed, smooth_score, level))
            with self._lock:
                if jpeg:
                    self._latest_jpeg = jpeg

            delay = (1.0 / self.target_fps) - (time.monotonic() - loop_start)
            if delay > 0:
                self._stop_event.wait(delay)

    # ------------------------------------------------------------------
    def _new_bucket(self, start: float) -> dict[str, Any]:
        return {
            "start": float(start),
            "scores": [],
            "levels": [],
            "bad": [],
            "reason": "",
            "reason_bad": "",
            "bad_kind": "",
        }

    def _record_locked(
        self,
        now: float,
        elapsed: float,
        debug: dict[str, Any],
        score: int,
        level: str,
        raw_jpeg: bytes | None,
    ) -> None:
        is_bad = level in BAD_LEVELS
        self._score_sum += float(score)
        self._sample_count += 1
        self._level_counts[level] += 1
        if is_bad:
            self._away_samples += 1
        elif level in FOCUS_LEVELS:
            self._focus_samples += 1

        self._update_event_locked(elapsed, level, debug, raw_jpeg)

        bucket = self._bucket
        if bucket is None:
            bucket = self._new_bucket(elapsed)
            self._bucket = bucket
        bucket["scores"].append(score)
        bucket["levels"].append(level)
        bucket["bad"].append(1 if is_bad else 0)
        if debug.get("reason"):
            bucket["reason"] = str(debug["reason"])
            if is_bad:
                bucket["reason_bad"] = str(debug["reason"])
                bucket["bad_kind"] = level

        if elapsed - float(bucket["start"]) >= self.segment_seconds:
            self._timeline.append(self._segment_locked(bucket, elapsed))
            self._bucket = self._new_bucket(elapsed)
        self._last_sample_mono = now

    def _update_event_locked(
        self,
        elapsed: float,
        level: str,
        debug: dict[str, Any],
        raw_jpeg: bytes | None,
    ) -> None:
        event = self._open_event
        if level in BAD_LEVELS:
            self._good_since = None
            if event is None or event.get("kind") != level:
                if event is not None:
                    self._close_event_locked(elapsed)
                detail = str(debug.get("reason") or level)
                self._open_event = {
                    "start": elapsed,
                    "start_at": _iso_after(self._started_at, elapsed),
                    "kind": level,
                    "reason": detail,
                    "detail": detail,
                    "debug": dict(debug),
                }
                self._event_frame = raw_jpeg
            else:
                event["end"] = elapsed
                event["duration"] = elapsed - float(event["start"])
                event["detail"] = str(debug.get("reason") or event.get("detail", ""))
        elif event is not None:
            if self._good_since is None:
                self._good_since = elapsed
            elif elapsed - self._good_since >= EVENT_END_GRACE:
                self._close_event_locked(self._good_since)
        else:
            self._good_since = None

    def _close_event_locked(self, end: float) -> None:
        event = self._open_event
        if event is None:
            return
        duration = max(0.0, end - float(event["start"]))
        if duration >= MIN_EVENT_SECONDS:
            closed = {
                "kind": event["kind"],
                "start": round(float(event["start"]), 2),
                "end": round(end, 2),
                "start_at": event["start_at"],
                "end_at": _iso_after(self._started_at, end),
                "duration": round(duration, 2),
                "reason": event.get("reason", event["kind"]),
                "detail": event.get("detail", ""),
            }
            self._events.append(closed)
            self._last_event = {
                **closed,
                "key": f"{closed['kind']}@{closed['start_at']}",
                "frame": self._event_frame,
                "debug": dict(event.get("debug") or {}),
            }
        self._open_event = None
        self._event_frame = None
        self._good_since = None

    def _segment_locked(self, bucket: dict[str, Any], end: float) -> dict[str, Any]:
        scores = bucket["scores"]
        levels = bucket["levels"]
        bad_flags = bucket["bad"]
        bad_ratio = sum(bad_flags) / len(bad_flags) if bad_flags else 0.0
        level = Counter(levels).most_common(1)[0][0] if levels else "未知"
        reason = bucket.get("reason", "")
        if bad_ratio >= 0.5:
            bad_levels = Counter(
                level_name
                for level_name, flag in zip(levels, bad_flags)
                if flag
            )
            if bad_levels:
                level = bad_levels.most_common(1)[0][0]
            reason = bucket.get("reason_bad") or reason
        return {
            "start": round(float(bucket["start"]), 2),
            "end": round(max(end, float(bucket["start"])), 2),
            "start_at": _iso_after(self._started_at, float(bucket["start"])),
            "end_at": _iso_after(self._started_at, end),
            "score": int(round(sum(scores) / len(scores))) if scores else 0,
            "away_ratio": round(bad_ratio, 3),
            "level": level,
            "reason": reason,
        }

    def _event_view(
        self, event: dict[str, Any], end: float, *, ongoing: bool
    ) -> dict[str, Any]:
        duration = max(0.0, end - float(event["start"]))
        return {
            "kind": event.get("kind", "走神"),
            "start": round(float(event["start"]), 2),
            "end": round(end, 2),
            "start_at": event.get("start_at", ""),
            "end_at": _iso_after(self._started_at, end),
            "duration": round(duration, 2),
            "reason": event.get("reason", "走神"),
            "detail": event.get("detail", ""),
            "ongoing": ongoing,
        }

    def _stats_locked(
        self, duration: float, events: list[dict[str, Any]]
    ) -> dict[str, Any]:
        avg = round(self._score_sum / self._sample_count) if self._sample_count else 0
        focus_ratio = (
            round(self._focus_samples / self._sample_count, 3)
            if self._sample_count
            else 0.0
        )

        def total(kind: str) -> tuple[int, float]:
            rows = [ev for ev in events if ev.get("kind") == kind]
            return len(rows), round(sum(float(ev.get("duration", 0)) for ev in rows), 1)

        distraction_count, distraction_seconds = total("走神")
        stare_count, stare_seconds = total("发呆")
        drowsy_count, drowsy_seconds = total("困倦")
        offscreen_count, offscreen_seconds = total("离屏")
        bad_seconds = round(
            sum(float(ev.get("duration", 0)) for ev in events), 1
        )

        cursor = 0.0
        longest_focus = 0.0
        for event in sorted(events, key=lambda item: item.get("start", 0)):
            if event.get("kind") not in BAD_LEVELS:
                continue
            longest_focus = max(longest_focus, float(event.get("start", 0)) - cursor)
            cursor = max(cursor, float(event.get("end", 0)))
        longest_focus = max(longest_focus, duration - cursor)

        dominant = (
            self._level_counts.most_common(1)[0][0] if self._level_counts else "未知"
        )
        return {
            "avg_score": avg,
            "focus_ratio": focus_ratio,
            "distraction_count": distraction_count,
            "distraction_seconds": distraction_seconds,
            "stare_count": stare_count,
            "stare_seconds": stare_seconds,
            "drowsy_count": drowsy_count,
            "drowsy_seconds": drowsy_seconds,
            "offscreen_count": offscreen_count,
            "offscreen_seconds": offscreen_seconds,
            "bad_seconds": bad_seconds,
            "longest_focus_seconds": round(max(0.0, longest_focus), 1),
            "dominant_level": dominant,
            "samples": self._sample_count,
            "away_samples": self._away_samples,
            "blink_count": int(self._latest_debug.get("blink_count") or 0),
            "blink_rate": float(self._latest_debug.get("blink_rate") or 0.0),
            "microsleep_count": int(self._latest_debug.get("microsleep_count") or 0),
        }

    # ------------------------------------------------------------------
    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            running = self._running
            if self._started_at is None:
                return {
                    "running": False,
                    "started_at": "",
                    "ended_at": "",
                    "duration": 0.0,
                    "timeline": [],
                    "events": [],
                    "stats": self._stats_locked(0.0, []),
                    "error": self._error,
                    "frame": None,
                    "raw": None,
                    "last_event": None,
                    "score": 0,
                    "level": "等待中",
                    "away": False,
                    "reason": "",
                    "debug": {},
                    "source": self._source,
                    "frames": 0,
                }
            end_mono = self._end_mono if not running and self._end_mono else time.monotonic()
            duration = max(0.0, end_mono - self._start_mono)
            timeline = list(self._timeline)
            if self._bucket and self._bucket["scores"]:
                timeline.append(self._segment_locked(self._bucket, duration))
            events = list(self._events)
            if self._open_event is not None:
                events.append(self._event_view(self._open_event, duration, ongoing=True))
            return {
                "running": running,
                "started_at": self._started_at.isoformat(timespec="seconds"),
                "ended_at": (
                    self._ended_at.isoformat(timespec="seconds")
                    if self._ended_at
                    else ""
                ),
                "duration": round(duration, 1),
                "timeline": timeline,
                "events": events,
                "stats": self._stats_locked(duration, events),
                "error": self._error,
                "frame": self._latest_jpeg,
                "raw": self._latest_raw_jpeg,
                "last_event": self._last_event,
                "score": self._latest_score,
                "level": self._latest_level,
                "away": self._latest_away,
                "reason": str(self._latest_debug.get("reason") or ""),
                "debug": dict(self._latest_debug),
                "source": self._source,
                "frames": self._frame_count,
            }

    def stop(self, timeout: float = 5.0) -> dict[str, Any] | None:
        with self._lock:
            if not self._running:
                return None
            self._end_mono = time.monotonic()
            self._ended_at = datetime.now()
            self._running = False
            self._stop_event.set()
            thread = self._thread
            cap = self._cap
            self._cap = None

        if thread is not None and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout)
        if cap is not None:
            try:
                cap.release()
            except Exception:
                pass

        with self._lock:
            self._thread = None
            self._stop_event.clear()
            self._finalize_locked()
            return self._session

    def _finalize_locked(self) -> None:
        if self._started_at is None:
            return
        duration = max(
            0.0,
            (self._end_mono if self._end_mono else self._last_sample_mono)
            - self._start_mono,
        )
        self._close_event_locked(duration)
        if self._bucket and self._bucket["scores"]:
            self._timeline.append(self._segment_locked(self._bucket, duration))
        self._bucket = self._new_bucket(duration)
        events = list(self._events)
        self._session = {
            "started_at": self._started_at.isoformat(timespec="seconds"),
            "ended_at": (
                self._ended_at.isoformat(timespec="seconds")
                if self._ended_at
                else datetime.now().isoformat(timespec="seconds")
            ),
            "duration": round(duration, 1),
            "source": self._source,
            "timeline": [dict(seg) for seg in self._timeline],
            "events": [dict(ev) for ev in events],
            "stats": self._stats_locked(duration, events),
        }

    def close(self) -> None:
        self.stop()


MONITOR = LiveMonitor()


def stop_if_running() -> dict[str, Any] | None:
    """导航离开实时页时调用：结束当前会话并落盘。"""
    session = MONITOR.stop()
    if not session:
        return None
    from utils.storage import add_focus_session

    try:
        return add_focus_session(session)
    except Exception as exc:
        return {**session, "save_error": str(exc)}
