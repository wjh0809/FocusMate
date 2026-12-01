"""FocusMate 视觉检测器：面部网格 + 眼睑疲劳 + 虹膜/瞳孔 + 走神/发呆时序判定。

对外契约：
    ensure_ready() -> None
    detect_distraction(frame_bgr) -> bool          # True = 走神 / 发呆 / 困倦 / 离屏
    analyze(frame_bgr) -> (bool, dict, overlay)    # 原子地返回判定/指标/标注帧
        overlay 是已画好绿色关键点、绿色人脸框、虹膜/瞳孔红点的 BGR
        numpy 数组，可直接交给 st.image 或作为取证画面。
    get_last_debug() -> dict
    get_last_overlay() -> np.ndarray | None        # 带绿点/红点的标注画面
    reset_monitor() -> None                        # 清空会话内的时序统计

判定原则（刻意设置“持续证据”，避免把正常小动作当成走神）：
- 走神 / 离屏：头姿或视线偏离个人基线持续 >=2 秒（借鉴 NHTSA 对单次
  视线离开道路 <=2 秒的阈值），或人脸连续消失 >=1.5 秒。短暂的挠头、
  转头看笔记、快速眨眼只扣分，不记走神。
- 发呆：双眼睁开、头姿稳定、注视点连续 10 秒几乎不移动。对应“眼神发直、
  屏幕内容不再被加工”的状态；阅读时的频繁眼跳会不断打断这个计时。
- 困倦：连续闭眼 >=0.5 秒（微睡眠）或 PERCLOS >=30%；普通眨眼（约
  50–500 ms）不会触发。

算法依据：
[1] Soukupová & Čech, "Real-Time Eye Blink Detection using Facial Landmarks",
    CVWW 2016. EAR = (|p2-p6| + |p3-p5|) / (2|p1-p4|).
[2] Dinges & Grace, "PERCLOS: A Valid Psychophysiological Measure of Alertness",
    NHTSA TechBrief, 1998；Abe et al., "PERCLOS-based technologies for detecting
    drowsiness", Sleep Advances, 2023. P80 = 眼睑闭合超过 80% 的时间占比。
[3] Wang et al., "Blink Frequency and Duration during Perimetry", IOVS 2011：
    眨眼约 50–500 ms，超过 500 ms 的持续闭眼视为微睡眠风险。
[4] Google MediaPipe Face Landmarker / Iris：478 个关键点，468–472 为左虹膜，
    473–477 为右虹膜（中心 + 四个边缘点）；虹膜中心相对眼角的位移用于估计
    视线方向，精度适合粗粒度可用性判断，不等同于眼动仪。
[5] Daugman, "How Iris Recognition Works", IEEE TCSVT 2004：虹膜/瞳孔定位的
    经典积分微分算子思想；本实现直接使用 MediaPipe 虹膜点，并用暗像素质心
    细化瞳孔中心，避免 Hough/IDO 的高计算量。
[6] Reichle, Reineberg & Schooler, "Eye movements during mindless reading",
    Psychological Science, 2010：走神时注视时间变长、注视次数减少。
[7] Franklin, Smallwood & Schooler, "Catching the mind in flight: Using
    behavioral indices to detect mindless reading in real time",
    Psychonomic Bulletin & Review, 2011：注视时长等指标可用于实时检测走神。
[8] Bixler & D'Mello, "Automatic gaze-based user-independent detection of mind
    wandering during computerized reading", UMUAI, 2016：注视特征可跨用户
    检测走神；单一指标不稳定，需要组合多个信号。
[9] Smallwood et al., "Pupillometric evidence for the decoupling of attention
    from perceptual input during offline thought", PLoS ONE, 2011：走神时
    瞳孔与外部知觉输入解耦，瞳孔指标仅作辅助，本实现不单独用它判定。
[10] NHTSA, "Visual-Manual NHTSA Driver Distraction Guidelines for In-Vehicle
    Electronic Devices", 79 FR 55530, 2014：单次视线离开前方道路建议不超过
    2 秒；本项目借用为“持续偏离”阈值，而不是驾驶安全结论。
[11] Hollander et al., "Extracting blinks from continuous eye-tracking data in
    a mind wandering paradigm", NeuroImage, 2022；Riby et al., 2025：眨眼
    频率/时长与走神相关，但个体差异大；本项目只把它作为辅助指标展示，
    不单独触发判定。

免责声明：本模块只用于学习状态提示，不构成医学诊断；连续监测仍受光线、
眼镜反光、眯眼、眼妆和摄像头分辨率影响。
"""
from __future__ import annotations

import math
import os
import threading
import time
import urllib.request
from collections import deque
from pathlib import Path
from typing import Any

import numpy as np

from config import FACE_MODEL_PATH, FACE_MODEL_URL

_DEFAULT_MODEL_URL = (
    "https://storage.googleapis.com/mediapipe-models/face_landmarker/"
    "face_landmarker/float16/latest/face_landmarker.task"
)
# 小于该体积基本可以判定为缺失、Git LFS 指针或下载不完整。
_MODEL_MIN_BYTES = 1_000_000

_LEFT_EYE = [33, 160, 158, 133, 153, 144]
_RIGHT_EYE = [362, 385, 387, 263, 373, 380]
_EYE_CONTOURS = (_LEFT_EYE, _RIGHT_EYE)
_NOSE = 1
_EYE_L = (33, 133)
_EYE_R = (263, 362)
_IRIS = {"L": (468, (469, 470, 471, 472)), "R": (473, (474, 475, 476, 477))}
_EYE_LEVEL = {"open": 0.0, "half": 0.5, "closed": 1.0}
_EYE_LABEL = {"open": "睁开", "half": "半闭", "closed": "闭合"}
_STATE_EN = {"open": "OPEN", "half": "HALF", "closed": "CLOSED"}
_FATIGUE_EN = {"清醒": "ALERT", "轻度疲劳": "MILD TIRED", "疲劳": "TIRED", "困倦": "DROWSY"}
_SIGNAL_EN = {
    "校准中": "CALIBRATING",
    "专注": "FOCUS",
    "轻度分心": "MILD",
    "走神": "DISTRACTED",
    "发呆": "STARE",
    "困倦": "DROWSY",
    "离屏": "AWAY",
    "画面丢失": "NO FACE",
}

# 文献阈值（可在 FocusDetector 构造函数中覆盖）
_PERCLOS_WINDOW = 60.0
_PERCLOS_FATIGUE = 0.15
_PERCLOS_DROWSY = 0.30
_DROWSY_SCORE = 75
_TIRED_SCORE = 45
# 眨眼通常 50–500 ms；持续闭合超过该阈值才计入微睡眠。
_MICROSLEEP_SECONDS = 0.5
# 半闭眼持续不足 0.8 秒只算轻度疲劳，避免一次眯眼就报“疲劳”。
_HALF_FATIGUE_SECONDS = 0.8
# 个人基线校准样本数（约 2–3 秒 @5 FPS）。
_CALIBRATION_SAMPLES = 12
# 连续偏离多久才算走神；参考 NHTSA 单次视线离开 <=2 秒的准则。
_DISTRACTION_HOLD = 2.0
# 人脸短暂丢失的宽限时间，避免低头捡笔/遮挡一下就记“离屏”。
_NO_FACE_HOLD = 1.5
# 注视点停留在该半径内、头姿波动小于 3° 视为一个“注视”。
_FIXATION_RADIUS = 0.07
# 一次注视持续多久算“发呆”（明显长于阅读/看视频的正常注视）。
_STARE_SECONDS = 10.0
_HEAD_STILL_DEGREES = 3.0
# 头姿/视线 EMA 平滑系数（5 FPS 时约 0.5–1 秒时间常数）。
_POSE_EMA = 0.35
_GAZE_EMA = 0.4
_BLINK_RATE_WINDOW = 60.0


class FocusDetectorError(RuntimeError):
    pass


def _ensure_model_file(path: Path) -> None:
    """确保人脸模型存在且完整；缺失或疑似不完整时自动下载。"""
    if path.exists() and path.stat().st_size > _MODEL_MIN_BYTES:
        return

    urls = [u for u in (FACE_MODEL_URL, _DEFAULT_MODEL_URL) if u]
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
    except OSError:
        pass

    errors: list[str] = []
    for url in urls:
        tmp = path.with_name(path.name + ".download")
        try:
            with urllib.request.urlopen(url, timeout=90) as resp, open(tmp, "wb") as fh:
                while True:
                    block = resp.read(1 << 16)
                    if not block:
                        break
                    fh.write(block)
            if tmp.stat().st_size <= _MODEL_MIN_BYTES:
                raise OSError("下载内容不完整")
            tmp.replace(path)
            return
        except Exception as exc:
            errors.append(f"{url} → {str(exc)[:120]}")
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass

    raise FocusDetectorError(
        f"找不到可用的人脸模型：{path}。自动下载失败：{'；'.join(errors)}。"
        "请把 face_landmarker.task 上传到项目根目录，或用环境变量 FACE_MODEL_URL 指定可访问的模型地址。"
    )


class FocusDetector:
    def __init__(
        self,
        model_path: str | Path = FACE_MODEL_PATH,
        *,
        yaw_threshold: float = 30.0,
        pitch_threshold: float = 25.0,
        yaw_ratio_threshold: float = 0.40,
        yaw_warn: float = 18.0,
        pitch_warn: float = 15.0,
        yaw_ratio_warn: float = 0.26,
        gaze_x_threshold: float = 0.30,
        gaze_y_threshold: float = 0.35,
        gaze_x_warn: float = 0.18,
        gaze_y_warn: float = 0.22,
        fixation_radius: float = _FIXATION_RADIUS,
        stare_seconds: float = _STARE_SECONDS,
        distraction_hold: float = _DISTRACTION_HOLD,
        no_face_hold: float = _NO_FACE_HOLD,
        ear_threshold: float = 0.18,
        perclos_window: float = _PERCLOS_WINDOW,
        perclos_fatigue: float = _PERCLOS_FATIGUE,
        perclos_drowsy: float = _PERCLOS_DROWSY,
    ) -> None:
        try:
            import mediapipe as mp
            from mediapipe.tasks import python as mp_python
            from mediapipe.tasks.python import vision as mp_vision
        except Exception as exc:  # pragma: no cover
            raise FocusDetectorError(
                "MediaPipe 加载失败（云端常见原因：缺少 libGL 等图形库，或 numpy 与 MediaPipe 版本不兼容）。"
                f"原始错误：{str(exc)[:300]}"
            ) from exc

        path = Path(model_path)
        _ensure_model_file(path)

        try:
            # 用内存 buffer 加载：MediaPipe 的 C++ 层在 Windows 上无法打开含中文的路径
            model_buffer = path.read_bytes()
            options = mp_vision.FaceLandmarkerOptions(
                base_options=mp_python.BaseOptions(model_asset_buffer=model_buffer),
                running_mode=mp_vision.RunningMode.IMAGE,
                num_faces=1,
                min_face_detection_confidence=0.3,
                min_face_presence_confidence=0.3,
                min_tracking_confidence=0.3,
                output_facial_transformation_matrixes=True,
            )
            self._landmarker = mp_vision.FaceLandmarker.create_from_options(options)
        except Exception as exc:
            raise FocusDetectorError(f"人脸模型加载失败：{exc}") from exc

        self._mp = mp
        self.yaw_threshold = yaw_threshold
        self.pitch_threshold = pitch_threshold
        self.yaw_ratio_threshold = yaw_ratio_threshold
        self.yaw_warn = yaw_warn
        self.pitch_warn = pitch_warn
        self.yaw_ratio_warn = yaw_ratio_warn
        self.gaze_x_threshold = gaze_x_threshold
        self.gaze_y_threshold = gaze_y_threshold
        self.gaze_x_warn = gaze_x_warn
        self.gaze_y_warn = gaze_y_warn
        self.fixation_radius = fixation_radius
        self.stare_seconds = stare_seconds
        self.distraction_hold = distraction_hold
        self.no_face_hold = no_face_hold
        self.ear_threshold = ear_threshold
        self.perclos_window = perclos_window
        self.perclos_fatigue = perclos_fatigue
        self.perclos_drowsy = perclos_drowsy

        self.last_debug: dict[str, Any] = {
            "face": False,
            "away": False,
            "signal": "校准中",
            "reason": "尚未检测",
        }
        self.last_overlay_bgr: np.ndarray | None = None
        self._clahe = None

        self._reset_state()

    # ------------------------------------------------------------------
    def _reset_state(self) -> None:
        # 个人基线
        self._pose_base: tuple[float, float, float] | None = None
        self._gaze_base: tuple[float, float] | None = None
        self._calib_pose: list[tuple[float, float, float]] = []
        self._calib_gaze: list[tuple[float, float]] = []
        self._ema: dict[str, float] = {}
        # 眼睑/疲劳时序
        self._baseline: float | None = None
        self._samples: deque[tuple[float, float]] = deque()
        self._closed_streak = 0
        self._closed_started_at: float | None = None
        self._closed_duration = 0.0
        self._microsleep_logged = False
        self._last_both_closed = False
        self._half_started_at: float | None = None
        self._blink_count = 0
        self._microsleep_count = 0
        self._blink_times: deque[float] = deque()
        # 走神/发呆时序
        self._pose_off_started_at: float | None = None
        self._gaze_off_started_at: float | None = None
        self._no_face_started_at: float | None = None
        self._fix_ref: tuple[float, float, float, float] | None = None
        self._fix_started_at: float | None = None
        # 会话
        self._last_detection_ts: float | None = None
        self._session_started_at: float | None = None

    @staticmethod
    def _ear(landmarks: Any, indices: list[int], width: int, height: int) -> float:
        points = [
            (landmarks[i].x * width, landmarks[i].y * height) for i in indices
        ]
        vertical_1 = math.dist(points[1], points[5])
        vertical_2 = math.dist(points[2], points[4])
        horizontal = math.dist(points[0], points[3])
        return (vertical_1 + vertical_2) / (2.0 * horizontal) if horizontal else 0.0

    @staticmethod
    def _nose_yaw_ratio(landmarks: Any) -> float:
        """鼻尖相对双眼中点的水平偏移（以眼距归一化）。"""
        nose_x = landmarks[_NOSE].x
        left_x = sum(landmarks[i].x for i in _EYE_L) / len(_EYE_L)
        right_x = sum(landmarks[i].x for i in _EYE_R) / len(_EYE_R)
        eye_span = abs(right_x - left_x)
        if eye_span < 1e-6:
            return 0.0
        return (nose_x - (left_x + right_x) / 2.0) / eye_span

    @staticmethod
    def _head_pose(matrices: Any) -> tuple[float, float, float]:
        """从 MediaPipe 面部变换矩阵解算 pitch / yaw / roll（度）。"""
        if not matrices:
            return 0.0, 0.0, 0.0
        rotation = np.asarray(matrices[0], dtype=np.float64)[:3, :3]
        pitch = math.degrees(math.atan2(rotation[2, 1], rotation[2, 2]))
        yaw = math.degrees(
            math.atan2(
                -rotation[2, 0],
                math.hypot(rotation[2, 1], rotation[2, 2]),
            )
        )
        roll = math.degrees(math.atan2(-rotation[1, 0], rotation[0, 0]))
        return pitch, yaw, roll

    @staticmethod
    def _iris_points(
        landmarks: Any, width: int, height: int
    ) -> dict[str, dict[str, Any]]:
        """读取 478 点模型里的虹膜中心/半径；旧 468 点模型返回空。"""
        if len(landmarks) < 478:
            return {}
        result: dict[str, dict[str, Any]] = {}
        for side, (center_idx, ring_idx) in _IRIS.items():
            center = (
                landmarks[center_idx].x * width,
                landmarks[center_idx].y * height,
            )
            ring = [
                (landmarks[i].x * width, landmarks[i].y * height)
                for i in ring_idx
            ]
            radius = sum(math.dist(center, p) for p in ring) / len(ring)
            if radius < 1.5:
                continue
            result[side] = {"center": center, "radius": radius, "ring": ring}
        return result

    @staticmethod
    def _eye_box(landmarks: Any, indices: list[int], width: int, height: int):
        xs = [landmarks[i].x * width for i in indices]
        ys = [landmarks[i].y * height for i in indices]
        return (sum(xs) / len(xs), sum(ys) / len(ys), max(xs) - min(xs), max(ys) - min(ys))

    @staticmethod
    def _pupil(
        gray: np.ndarray,
        center: tuple[float, float],
        radius: float,
        eye_open: bool,
    ) -> dict[str, Any]:
        """在虹膜圆内统计暗像素，用暗像素质心细化瞳孔中心。

        对应“用红点监控黑眼珠像素”：返回暗像素比例、平均亮度、像素数与
        质心；闭眼或质心偏离虹膜中心时判定为不可见，避免睫毛/眼线误检。
        """
        h, w = gray.shape[:2]
        cx, cy = center
        search_r = max(3, int(round(radius * 1.25)))
        x0 = max(0, int(round(cx)) - search_r)
        x1 = min(w, int(round(cx)) + search_r + 1)
        y0 = max(0, int(round(cy)) - search_r)
        y1 = min(h, int(round(cy)) + search_r + 1)
        empty = {
            "visible": False,
            "ratio": 0.0,
            "luma": 0.0,
            "pixels": 0,
            "center": center,
            "offset": 0.0,
        }
        if x1 - x0 < 4 or y1 - y0 < 4:
            return empty

        roi = gray[y0:y1, x0:x1]
        yy, xx = np.ogrid[: roi.shape[0], : roi.shape[1]]
        mask = (xx - (cx - x0)) ** 2 + (yy - (cy - y0)) ** 2 <= search_r**2
        ys, xs = np.nonzero(mask)
        if xs.size < 8:
            return empty
        values = roi[ys, xs].astype(np.float32)

        # 自适应暗阈值：瞳孔通常位于虹膜内最暗的 30% 分位附近。
        threshold = float(np.percentile(values, 30)) - 4.0
        threshold = float(np.clip(threshold, 20.0, 85.0))
        dark = values < threshold
        ratio = float(dark.mean())
        if dark.sum() < max(4, int(0.02 * values.size)):
            return {**empty, "ratio": ratio}

        pupil_x = float(xs[dark].mean()) + x0
        pupil_y = float(ys[dark].mean()) + y0
        offset = math.dist((pupil_x, pupil_y), center) / radius
        visible = bool(eye_open and 0.02 <= ratio <= 0.60 and offset <= 0.85)
        return {
            "visible": visible,
            "ratio": ratio,
            "luma": float(values[dark].mean()),
            "pixels": int(dark.sum()),
            "center": (pupil_x, pupil_y),
            "offset": offset,
        }

    @staticmethod
    def _state(ear: float, closed_thr: float, half_thr: float) -> str:
        if ear < closed_thr:
            return "closed"
        if ear < half_thr:
            return "half"
        return "open"

    def _ema_value(self, key: str, value: float, alpha: float) -> float:
        previous = self._ema.get(key)
        smoothed = value if previous is None else previous + alpha * (value - previous)
        self._ema[key] = smoothed
        return smoothed

    def _sustained(self, attr: str, active: bool, now: float) -> float:
        """返回某个条件已连续持续多少秒；条件消失则归零。"""
        if not active:
            setattr(self, attr, None)
            return 0.0
        started = getattr(self, attr)
        if started is None:
            setattr(self, attr, now)
            return 0.0
        return max(0.0, now - started)

    def _perclos(self, now: float, closure: float) -> tuple[float, int]:
        self._samples.append((now, closure))
        while self._samples and now - self._samples[0][0] > self.perclos_window:
            self._samples.popleft()
        if not self._samples:
            return 0.0, 0
        values = [value for _, value in self._samples]
        return sum(values) / len(values), len(values)

    def _fatigue(
        self,
        closure: float,
        perclos: float,
        samples: int,
        both_closed: bool,
        both_half: bool,
        any_closed: bool,
        any_half: bool,
        closed_seconds: float,
        half_seconds: float,
    ) -> tuple[str, int]:
        # PERCLOS 需要至少约 4 秒的样本，避免刚启动就根据几帧下结论。
        perclos_ready = samples >= 20
        score = 100.0 * (
            0.55 * closure
            + 0.30 * (perclos if perclos_ready else 0.0)
            + 0.15 * min(closed_seconds / 1.0, 1.0)
        )
        if closed_seconds >= _MICROSLEEP_SECONDS or (
            perclos_ready and perclos >= self.perclos_drowsy
        ):
            state = "困倦"
            score = max(score, _DROWSY_SCORE)
        elif half_seconds >= _HALF_FATIGUE_SECONDS or (
            perclos_ready and perclos >= self.perclos_fatigue
        ):
            state = "疲劳"
            score = max(score, _TIRED_SCORE)
        elif any_closed or any_half:
            # 单帧眯眼或一次眨眼：只提示轻度疲劳，不升级为事件。
            state = "轻度疲劳"
            score = max(score, 30)
        else:
            state = "清醒"
        return state, int(round(min(score, 99.0)))

    def _calibrate(
        self,
        yaw: float,
        pitch: float,
        yaw_ratio: float,
        gaze: tuple[float, float] | None,
    ) -> None:
        """用前 12 个有效样本的个人中位数作为姿态/视线基线。"""
        if self._pose_base is None:
            self._calib_pose.append((yaw, pitch, yaw_ratio))
            if gaze is not None:
                self._calib_gaze.append(gaze)
            if len(self._calib_pose) >= _CALIBRATION_SAMPLES:
                pose_array = np.asarray(self._calib_pose, dtype=np.float64)
                self._pose_base = tuple(
                    float(value) for value in np.median(pose_array, axis=0)
                )
                if self._calib_gaze:
                    gaze_array = np.asarray(self._calib_gaze, dtype=np.float64)
                    self._gaze_base = tuple(
                        float(value) for value in np.median(gaze_array, axis=0)
                    )
                self._calib_pose.clear()
                self._calib_gaze.clear()
            return

        base_yaw, base_pitch, base_ratio = self._pose_base
        deviation = max(abs(yaw - base_yaw), abs(pitch - base_pitch))
        gaze_dev = 0.0
        if gaze is not None and self._gaze_base is not None:
            gaze_dev = math.hypot(
                gaze[0] - self._gaze_base[0], gaze[1] - self._gaze_base[1]
            )
        # 只在明显专注的姿态上缓慢适应，避免把“正在转头”学成新基线。
        if deviation < 10.0 and gaze_dev < 0.15:
            alpha = 0.01
            self._pose_base = (
                base_yaw + alpha * (yaw - base_yaw),
                base_pitch + alpha * (pitch - base_pitch),
                base_ratio + alpha * (yaw_ratio - base_ratio),
            )
            if gaze is not None:
                if self._gaze_base is None:
                    self._calib_gaze.append(gaze)
                    if len(self._calib_gaze) >= _CALIBRATION_SAMPLES:
                        gaze_array = np.asarray(self._calib_gaze, dtype=np.float64)
                        self._gaze_base = tuple(
                            float(value) for value in np.median(gaze_array, axis=0)
                        )
                        self._calib_gaze.clear()
                else:
                    self._gaze_base = (
                        self._gaze_base[0] + alpha * (gaze[0] - self._gaze_base[0]),
                        self._gaze_base[1] + alpha * (gaze[1] - self._gaze_base[1]),
                    )

    def _blink_rate(self, now: float) -> float:
        while self._blink_times and now - self._blink_times[0] > _BLINK_RATE_WINDOW:
            self._blink_times.popleft()
        if self._session_started_at is None:
            return 0.0
        span = min(self.perclos_window, now - self._session_started_at)
        if span < 10.0:
            return 0.0
        return len(self._blink_times) * 60.0 / span

    def _draw_overlay(
        self,
        frame: np.ndarray,
        landmarks: Any | None,
        debug: dict[str, Any],
        irises: dict[str, dict[str, Any]] | None = None,
        pupils: dict[str, dict[str, Any]] | None = None,
    ) -> np.ndarray:
        import cv2

        overlay = frame.copy()
        h, w = overlay.shape[:2]
        scale = max(0.45, min(0.72, w / 1200.0))
        thickness = max(1, int(round(scale * 2)))

        if landmarks is None:
            cv2.putText(
                overlay,
                "NO FACE",
                (max(10, w // 2 - 80), h // 2),
                cv2.FONT_HERSHEY_SIMPLEX,
                max(1.0, scale * 2),
                (0, 0, 255),
                thickness + 2,
                cv2.LINE_AA,
            )
            return overlay

        # 绿色面部网格点（虹膜点留给红点）
        dot_radius = max(2, min(5, int(round(max(w, h) / 500.0))))
        for idx, point in enumerate(landmarks):
            if idx >= 468:
                break
            x = int(point.x * w)
            y = int(point.y * h)
            if 0 <= x < w and 0 <= y < h:
                cv2.circle(
                    overlay, (x, y), dot_radius, (0, 230, 90), -1, cv2.LINE_AA
                )

        # 绿色人脸框：取 468 个轮廓点的外接矩形，方便肉眼确认“框住了脸”
        xs = [int(landmarks[i].x * w) for i in range(min(468, len(landmarks)))]
        ys = [int(landmarks[i].y * h) for i in range(min(468, len(landmarks)))]
        if xs and ys:
            pad = max(6, dot_radius * 2)
            cv2.rectangle(
                overlay,
                (max(0, min(xs) - pad), max(0, min(ys) - pad)),
                (min(w - 1, max(xs) + pad), min(h - 1, max(ys) + pad)),
                (0, 230, 90),
                thickness,
                cv2.LINE_AA,
            )

        # 眼睛轮廓：亮绿色
        for indices in _EYE_CONTOURS:
            points = np.array(
                [[int(landmarks[i].x * w), int(landmarks[i].y * h)] for i in indices],
                dtype=np.int32,
            )
            cv2.polylines(overlay, [points], True, (0, 255, 0), thickness, cv2.LINE_AA)

        # 虹膜红圈 + 瞳孔红点
        for side, iris in (irises or {}).items():
            state = debug.get(f"eye_{side.lower()}", "open")
            state_key = {"睁开": "open", "半闭": "half", "闭合": "closed"}.get(state, "open")
            if state_key == "closed":
                continue
            cx, cy = iris["center"]
            radius = int(round(iris["radius"]))
            cv2.circle(
                overlay,
                (int(cx), int(cy)),
                radius,
                (0, 0, 255),
                max(1, thickness - 1),
                cv2.LINE_AA,
            )
            pupil = (pupils or {}).get(side, {})
            if pupil.get("visible"):
                px, py = pupil["center"]
                cv2.circle(
                    overlay, (int(px), int(py)), max(2, thickness + 1), (0, 0, 255), -1, cv2.LINE_AA
                )
                cv2.line(
                    overlay, (int(px) - 5, int(py)), (int(px) + 5, int(py)),
                    (0, 0, 255), 1, cv2.LINE_AA
                )
                cv2.line(
                    overlay, (int(px), int(py) - 5), (int(px), int(py) + 5),
                    (0, 0, 255), 1, cv2.LINE_AA
                )

        # 左上角 HUD（OpenCV 字体不支持中文，使用英文）
        eye_l = _STATE_EN.get(
            {"睁开": "open", "半闭": "half", "闭合": "closed"}.get(debug.get("eye_l", ""), "open"),
            "OPEN",
        )
        eye_r = _STATE_EN.get(
            {"睁开": "open", "半闭": "half", "闭合": "closed"}.get(debug.get("eye_r", ""), "open"),
            "OPEN",
        )
        fatigue_en = _FATIGUE_EN.get(debug.get("fatigue_state", "清醒"), "ALERT")
        signal_en = _SIGNAL_EN.get(debug.get("signal", "校准中"), "FOCUS")
        perclos = float(debug.get("perclos", 0.0))
        samples = int(debug.get("perclos_samples", 0))
        pupil_text = (
            f"{debug.get('pupil_dark', 0):.2f}"
            if debug.get("pupil_visible")
            else "--"
        )
        pose_dev = max(
            abs(float(debug.get("pose_dev_yaw") or 0.0)),
            abs(float(debug.get("pose_dev_pitch") or 0.0)),
        )
        signal_color = {
            "走神": (0, 0, 255),
            "发呆": (255, 120, 255),
            "困倦": (0, 80, 255),
            "离屏": (0, 0, 255),
        }.get(str(debug.get("signal")), (0, 255, 0))
        lines = [
            (
                f"EYES L:{eye_l} R:{eye_r}  EAR {debug.get('ear_l', 0):.2f}/{debug.get('ear_r', 0):.2f}",
                (0, 255, 0) if debug.get("fatigue_state") == "清醒" else (0, 220, 255),
            ),
            (
                f"PERCLOS {perclos * 100:.0f}% ({samples})  FATIGUE {fatigue_en} {debug.get('fatigue_score', 0)}",
                (0, 0, 255) if debug.get("fatigue_state") == "困倦" else (0, 220, 255),
            ),
            (
                f"STATE {signal_en}  POSE DEV {pose_dev:.0f}deg  GAZE DEV {debug.get('gaze_dev', 0):.2f}",
                signal_color,
            ),
            (
                f"FIX {debug.get('fixation_seconds', 0):.1f}s  "
                f"BLINK/MIN {debug.get('blink_rate', 0):.0f}  PUPIL {pupil_text}",
                (0, 255, 0),
            ),
        ]
        y = int(22 * max(1.0, scale / 0.6))
        for text, color in lines:
            cv2.putText(
                overlay, text, (12, y), cv2.FONT_HERSHEY_SIMPLEX, scale,
                (0, 0, 0), thickness + 2, cv2.LINE_AA
            )
            cv2.putText(
                overlay, text, (12, y), cv2.FONT_HERSHEY_SIMPLEX, scale,
                color, thickness, cv2.LINE_AA
            )
            y += int(24 * max(1.0, scale / 0.6))
        return overlay

    # ------------------------------------------------------------------
    def detect(self, frame_bgr: np.ndarray) -> bool:
        import cv2

        now = time.monotonic()
        if self._session_started_at is None:
            self._session_started_at = now

        if frame_bgr is None or getattr(frame_bgr, "size", 0) == 0:
            no_face_seconds = self._sustained("_no_face_started_at", True, now)
            signal = "离屏" if no_face_seconds >= self.no_face_hold else "画面丢失"
            self.last_debug = {
                "face": False,
                "away": signal == "离屏",
                "signal": signal,
                "no_face_seconds": round(no_face_seconds, 2),
                "reason": "空画面",
            }
            self.last_overlay_bgr = None
            return signal == "离屏"

        height, width = frame_bgr.shape[:2]
        light = float(frame_bgr.mean())
        rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
        # 室内光照不足时，MediaPipe 常在偏暗画面上漏检人脸；先做局部对比度增强。
        if light < 70:
            if self._clahe is None:
                self._clahe = cv2.createCLAHE(clipLimit=2.5, tileGridSize=(8, 8))
            lab = cv2.cvtColor(rgb, cv2.COLOR_RGB2LAB)
            l_ch, a_ch, b_ch = cv2.split(lab)
            l_ch = self._clahe.apply(l_ch)
            rgb = cv2.cvtColor(cv2.merge((l_ch, a_ch, b_ch)), cv2.COLOR_LAB2RGB)

        try:
            mp_image = self._mp.Image(
                image_format=self._mp.ImageFormat.SRGB,
                data=np.ascontiguousarray(rgb),
            )
            result = self._landmarker.detect(mp_image)
        except Exception as exc:
            raise FocusDetectorError(f"视觉推理失败：{exc}") from exc

        if not result.face_landmarks:
            no_face_seconds = self._sustained("_no_face_started_at", True, now)
            self._reset_transient()
            signal = "离屏" if no_face_seconds >= self.no_face_hold else "画面丢失"
            away = signal == "离屏"
            reason = (
                f"未检测到人脸，持续 {no_face_seconds:.1f} 秒"
                if away
                else "未检测到人脸（短暂丢失，暂不判离屏）"
            )
            if light < 45:
                reason += "（画面偏暗，建议开灯或靠近镜头）"
            self.last_debug = {
                "face": False,
                "away": away,
                "signal": signal,
                "no_face_seconds": round(no_face_seconds, 2),
                "light": round(light, 1),
                "reason": reason,
            }
            self.last_overlay_bgr = self._draw_overlay(frame_bgr, None, self.last_debug)
            return away

        self._no_face_started_at = None
        # 快照可能间隔很久：超过 5 秒就不再把两次画面视为连续过程。
        if (
            self._last_detection_ts is not None
            and now - self._last_detection_ts > 5.0
        ):
            self._reset_transient()
        self._last_detection_ts = now

        landmarks = result.face_landmarks[0]
        ear_l = self._ear(landmarks, _LEFT_EYE, width, height)
        ear_r = self._ear(landmarks, _RIGHT_EYE, width, height)
        ear = (ear_l + ear_r) / 2.0
        pitch_raw, yaw_raw, roll = self._head_pose(result.facial_transformation_matrixes)
        yaw_ratio = self._nose_yaw_ratio(landmarks)

        gray = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2GRAY)
        irises = self._iris_points(landmarks, width, height)
        pupils_raw: dict[str, dict[str, Any]] = {}
        for side, iris in irises.items():
            eye_ear = ear_l if side == "L" else ear_r
            pupils_raw[side] = self._pupil(
                gray, iris["center"], iris["radius"], eye_ear >= 0.15
            )

        # 用第一张“瞳孔可见”的画面校准个人睁眼 EAR 基线
        if self._baseline is None and ear >= 0.15:
            pupil_signal = any(p["visible"] for p in pupils_raw.values())
            if pupil_signal or not pupils_raw:
                self._baseline = float(np.clip(ear, 0.20, 0.38))
        baseline = self._baseline if self._baseline is not None else 0.28
        closed_thr = max(0.12, min(self.ear_threshold, baseline * 0.66))
        half_thr = max(closed_thr + 0.02, min(0.24, baseline * 0.82))

        state_l = self._state(ear_l, closed_thr, half_thr)
        state_r = self._state(ear_r, closed_thr, half_thr)
        both_closed = state_l == "closed" and state_r == "closed"
        both_half = state_l == "half" and state_r == "half"
        any_closed = state_l == "closed" or state_r == "closed"
        any_half = state_l == "half" or state_r == "half"
        closure = (_EYE_LEVEL[state_l] + _EYE_LEVEL[state_r]) / 2.0

        closed_seconds = 0.0
        if both_closed:
            if self._closed_started_at is None:
                self._closed_started_at = now
                self._microsleep_logged = False
            self._closed_streak += 1
            closed_seconds = max(0.0, now - self._closed_started_at)
            if closed_seconds >= _MICROSLEEP_SECONDS and not self._microsleep_logged:
                self._microsleep_count += 1
                self._microsleep_logged = True
        else:
            if self._closed_started_at is not None:
                duration = max(0.0, now - self._closed_started_at)
                if duration < _MICROSLEEP_SECONDS:
                    self._blink_count += 1
                    self._blink_times.append(now)
            self._closed_streak = 0
            self._closed_started_at = None
            self._microsleep_logged = False
        self._closed_duration = closed_seconds
        self._last_both_closed = both_closed

        half_seconds = self._sustained("_half_started_at", both_half, now)

        # 睁眼时缓慢更新个人基线，适应不同眼型和镜头距离
        if not both_closed and ear >= half_thr:
            pupil_signal = any(p["visible"] for p in pupils_raw.values())
            if pupil_signal or not pupils_raw:
                target = float(np.clip(ear, 0.20, 0.40))
                rate = 0.12 if target > baseline else 0.04
                self._baseline = float(
                    np.clip(baseline + rate * (target - baseline), 0.20, 0.40)
                )

        perclos, samples = self._perclos(now, closure)
        fatigue_state, fatigue_score = self._fatigue(
            closure, perclos, samples, both_closed, both_half, any_closed,
            any_half, closed_seconds, half_seconds
        )

        # 闭眼时虹膜被眼睑遮挡，不显示瞳孔红点
        pupils: dict[str, dict[str, Any]] = {}
        for side, pupil in pupils_raw.items():
            eye_state = state_l if side == "L" else state_r
            pupils[side] = {
                **pupil,
                "visible": bool(pupil["visible"] and eye_state != "closed"),
            }
        visible_eyes = [side for side, p in pupils.items() if p["visible"]]
        pupil_dark = (
            sum(pupils[side]["ratio"] for side in visible_eyes) / len(visible_eyes)
            if visible_eyes
            else 0.0
        )

        gaze_x = gaze_y = 0.0
        if visible_eyes:
            dxs: list[float] = []
            dys: list[float] = []
            for side in visible_eyes:
                eye_indices = _LEFT_EYE if side == "L" else _RIGHT_EYE
                eye_cx, eye_cy, eye_w, eye_h = self._eye_box(
                    landmarks, eye_indices, width, height
                )
                px, py = pupils[side]["center"]
                dxs.append((px - eye_cx) / max(eye_w, 1.0))
                dys.append((py - eye_cy) / max(eye_h, 1.0))
            gaze_x = sum(dxs) / len(dxs)
            gaze_y = sum(dys) / len(dys)

        gaze_raw = (gaze_x, gaze_y) if visible_eyes else None
        self._calibrate(yaw_raw, pitch_raw, yaw_ratio, gaze_raw)
        calibrating = self._pose_base is None

        smooth_yaw = self._ema_value("yaw", yaw_raw, _POSE_EMA)
        smooth_pitch = self._ema_value("pitch", pitch_raw, _POSE_EMA)
        smooth_gaze_x = self._ema_value("gaze_x", gaze_x, _GAZE_EMA)
        smooth_gaze_y = self._ema_value("gaze_y", gaze_y, _GAZE_EMA)

        pose_dev_yaw = pose_dev_pitch = yaw_ratio_dev = 0.0
        if self._pose_base is not None:
            pose_dev_yaw = smooth_yaw - self._pose_base[0]
            pose_dev_pitch = smooth_pitch - self._pose_base[1]
            yaw_ratio_dev = yaw_ratio - self._pose_base[2]

        pose_off = bool(
            self._pose_base is not None
            and (
                abs(pose_dev_yaw) >= self.yaw_threshold
                or abs(pose_dev_pitch) >= self.pitch_threshold
                or abs(yaw_ratio_dev) >= self.yaw_ratio_threshold
            )
        )
        pose_warn = bool(
            self._pose_base is not None
            and not pose_off
            and (
                abs(pose_dev_yaw) >= self.yaw_warn
                or abs(pose_dev_pitch) >= self.pitch_warn
                or abs(yaw_ratio_dev) >= self.yaw_ratio_warn
            )
        )

        gaze_available = bool(
            visible_eyes and self._gaze_base is not None and not both_closed
        )
        gaze_dx = gaze_dy = gaze_dev = 0.0
        gaze_off = gaze_warn = False
        if gaze_available:
            gaze_dx = smooth_gaze_x - self._gaze_base[0]
            gaze_dy = smooth_gaze_y - self._gaze_base[1]
            gaze_dev = math.hypot(gaze_dx, gaze_dy)
            gaze_off = (
                abs(gaze_dx) >= self.gaze_x_threshold
                or abs(gaze_dy) >= self.gaze_y_threshold
            )
            gaze_warn = (
                not gaze_off
                and (
                    abs(gaze_dx) >= self.gaze_x_warn
                    or abs(gaze_dy) >= self.gaze_y_warn
                )
            )

        pose_off_seconds = self._sustained(
            "_pose_off_started_at", pose_off, now
        )
        gaze_off_seconds = self._sustained(
            "_gaze_off_started_at", gaze_off and not both_closed, now
        )

        # 发呆：双眼睁开、头姿稳定、注视点长时间停留在同一位置。
        # 普通眨眼（<0.5 秒）不清零注视计时，否则永远不会达到发呆阈值。
        fixation_seconds = 0.0
        if both_closed:
            if self._fix_started_at is not None:
                fixation_seconds = max(0.0, now - self._fix_started_at)
        elif gaze_available and not pose_off and not gaze_off:
            if self._fix_ref is None:
                self._fix_ref = (smooth_gaze_x, smooth_gaze_y, smooth_yaw, smooth_pitch)
                self._fix_started_at = now
            else:
                ref_x, ref_y, ref_yaw, ref_pitch = self._fix_ref
                gaze_jump = math.hypot(
                    smooth_gaze_x - ref_x, smooth_gaze_y - ref_y
                )
                pose_jump = max(
                    abs(smooth_yaw - ref_yaw), abs(smooth_pitch - ref_pitch)
                )
                if (
                    gaze_jump > self.fixation_radius
                    or pose_jump > _HEAD_STILL_DEGREES
                ):
                    self._fix_ref = (
                        smooth_gaze_x, smooth_gaze_y, smooth_yaw, smooth_pitch
                    )
                    self._fix_started_at = now
            if self._fix_started_at is not None:
                fixation_seconds = max(0.0, now - self._fix_started_at)
        else:
            self._fix_ref = None
            self._fix_started_at = None

        blink_rate = self._blink_rate(now)

        if calibrating:
            signal = "校准中"
        elif closed_seconds >= _MICROSLEEP_SECONDS or (
            fatigue_state == "困倦" and both_closed and closed_seconds >= 0.3
        ):
            # 眼睛睁开后 PERCLOS 仍会滞后，不能把“曾经困过”一直判成困倦。
            signal = "困倦"
        elif (
            pose_off_seconds >= self.distraction_hold
            or gaze_off_seconds >= self.distraction_hold
        ):
            signal = "走神"
        elif fixation_seconds >= self.stare_seconds:
            signal = "发呆"
        elif pose_warn or gaze_warn or fatigue_state in ("疲劳", "轻度疲劳", "困倦"):
            signal = "轻度分心"
        else:
            signal = "专注"

        if both_closed:
            eye_state_text = "双眼闭合"
        elif both_half:
            eye_state_text = "双眼半闭"
        elif any_closed:
            eye_state_text = "单眼闭合"
        elif any_half:
            eye_state_text = "眼睑半闭"
        else:
            eye_state_text = "双眼睁开"

        reasons: list[str] = []
        if signal == "困倦":
            if closed_seconds >= _MICROSLEEP_SECONDS:
                reasons.append(f"连续闭眼 {closed_seconds:.1f} 秒，疑似微睡眠")
            else:
                reasons.append(
                    f"PERCLOS {perclos * 100:.0f}% 偏高（近 {int(self.perclos_window)} 秒）"
                )
        elif signal == "走神":
            if pose_off_seconds >= self.distraction_hold:
                reasons.append(
                    f"头部偏离屏幕 {max(abs(pose_dev_yaw), abs(pose_dev_pitch)):.0f}°，"
                    f"持续 {pose_off_seconds:.1f} 秒"
                )
            if gaze_off_seconds >= self.distraction_hold:
                reasons.append(
                    f"视线偏离屏幕，持续 {gaze_off_seconds:.1f} 秒"
                )
        elif signal == "发呆":
            reasons.append(
                f"长时间注视、眼动明显减少，持续 {fixation_seconds:.0f} 秒（疑似发呆）"
            )
        elif signal == "离屏":
            reasons.append(f"人脸连续消失 {self.no_face_hold:.1f} 秒以上")
        elif signal == "校准中":
            reasons.append("正在校准个人头姿/视线基线")
        elif signal == "轻度分心":
            if abs(pose_dev_yaw) >= self.yaw_warn:
                reasons.append(f"头部轻微偏转 {pose_dev_yaw:+.0f}°")
            if abs(pose_dev_pitch) >= self.pitch_warn:
                reasons.append(f"抬头/低头 {pose_dev_pitch:+.0f}°")
            if gaze_warn:
                reasons.append("视线短暂偏移")
            if fatigue_state in ("疲劳", "轻度疲劳"):
                reasons.append(f"眼睑{fatigue_state}")
            elif fatigue_state == "困倦":
                reasons.append(
                    f"PERCLOS {perclos * 100:.0f}% 偏高，但眼睛已睁开"
                )
            if not reasons:
                reasons.append("姿态轻微波动")
        else:
            reasons.append("姿态稳定 · 眼睑正常")

        if any_closed and signal != "困倦":
            reasons.append("注意：有眨眼/单眼闭合")
        if gaze_off and gaze_off_seconds < self.distraction_hold:
            reasons.append("短暂看开屏幕，未计入走神")

        away = signal in ("走神", "发呆", "困倦", "离屏")

        self.last_debug = {
            "face": True,
            "away": away,
            "signal": signal,
            "calibrating": calibrating,
            "ear": round(ear, 3),
            "ear_l": round(ear_l, 3),
            "ear_r": round(ear_r, 3),
            "ear_baseline": round(float(self._baseline or baseline), 3),
            "eye_l": _EYE_LABEL[state_l],
            "eye_r": _EYE_LABEL[state_r],
            "eye_state": eye_state_text,
            "fatigue_state": fatigue_state,
            "fatigue_score": fatigue_score,
            "perclos": round(perclos, 3),
            "perclos_samples": samples,
            "blink_count": self._blink_count,
            "blink_rate": round(blink_rate, 1),
            "microsleep_count": self._microsleep_count,
            "closed_streak": self._closed_streak,
            "closed_seconds": round(closed_seconds, 2),
            "half_seconds": round(half_seconds, 2),
            "iris_available": bool(irises),
            "pupil_visible": bool(visible_eyes),
            "pupil_dark": round(pupil_dark, 3),
            "pupil_pixels": int(
                sum(pupils[side]["pixels"] for side in visible_eyes)
            ),
            "gaze_available": gaze_available,
            "gaze_x": round(gaze_x, 3),
            "gaze_y": round(gaze_y, 3),
            "gaze_dx": round(gaze_dx, 3),
            "gaze_dy": round(gaze_dy, 3),
            "gaze_dev": round(gaze_dev, 3),
            "yaw": round(yaw_raw, 1),
            "pitch": round(pitch_raw, 1),
            "roll": round(roll, 1),
            "yaw_ratio": round(yaw_ratio, 3),
            "pose_dev_yaw": round(pose_dev_yaw, 1),
            "pose_dev_pitch": round(pose_dev_pitch, 1),
            "yaw_ratio_dev": round(yaw_ratio_dev, 3),
            "pose_off_seconds": round(pose_off_seconds, 2),
            "gaze_off_seconds": round(gaze_off_seconds, 2),
            "no_face_seconds": 0.0,
            "fixation_seconds": round(fixation_seconds, 1),
            "stare_threshold": round(self.stare_seconds, 1),
            "reasons": reasons,
            "reason": "；".join(reasons),
        }
        self.last_overlay_bgr = self._draw_overlay(
            frame_bgr, landmarks, self.last_debug, irises, pupils
        )
        return away

    def _reset_transient(self) -> None:
        """清空时序状态（保留个人基线）。"""
        self._samples.clear()
        self._closed_streak = 0
        self._closed_started_at = None
        self._closed_duration = 0.0
        self._microsleep_logged = False
        self._last_both_closed = False
        self._half_started_at = None
        self._pose_off_started_at = None
        self._gaze_off_started_at = None
        self._fix_ref = None
        self._fix_started_at = None
        self._ema.pop("yaw", None)
        self._ema.pop("pitch", None)
        self._ema.pop("gaze_x", None)
        self._ema.pop("gaze_y", None)

    def reset_monitor(self) -> None:
        self._reset_state()
        self.last_debug = {
            "face": False,
            "away": False,
            "signal": "校准中",
            "reason": "会话已重置",
        }
        self.last_overlay_bgr = None

    def close(self) -> None:
        try:
            self._landmarker.close()
        except Exception:
            pass

    def __del__(self) -> None:  # pragma: no cover
        self.close()


# ---------------------------------------------------------------------------
# 模块级单例：页面与后台线程通过这些函数调用
# ---------------------------------------------------------------------------
_detector: FocusDetector | None = None
_detector_lock = threading.Lock()
# MediaPipe 实例不保证线程安全：页面快照与后台实时监测共用同一个锁。
_detect_lock = threading.RLock()


def get_detector() -> FocusDetector:
    global _detector
    if _detector is None:
        with _detector_lock:
            if _detector is None:
                _detector = FocusDetector(FACE_MODEL_PATH)
    return _detector


def ensure_ready() -> None:
    get_detector()


def detect_distraction(frame_bgr: np.ndarray) -> bool:
    with _detect_lock:
        return get_detector().detect(frame_bgr)


def analyze(
    frame_bgr: np.ndarray,
) -> tuple[bool, dict[str, Any], np.ndarray | None]:
    """一次加锁完成推理、读取指标并复制标注帧，供实时线程使用。"""
    with _detect_lock:
        detector = get_detector()
        away = detector.detect(frame_bgr)
        debug = dict(detector.last_debug)
        overlay = (
            None
            if detector.last_overlay_bgr is None
            else detector.last_overlay_bgr.copy()
        )
        return away, debug, overlay


def get_last_debug() -> dict[str, Any]:
    with _detect_lock:
        detector = _detector
        return (
            dict(detector.last_debug)
            if detector
            else {"face": False, "away": False, "signal": "校准中", "reason": "检测器未初始化"}
        )


def get_last_overlay() -> np.ndarray | None:
    with _detect_lock:
        detector = _detector
        if detector is None or detector.last_overlay_bgr is None:
            return None
        return detector.last_overlay_bgr.copy()


def reset_monitor() -> None:
    with _detect_lock:
        if _detector is not None:
            _detector.reset_monitor()
