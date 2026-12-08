"""界面语言：中文 / English。

语言选择保存在当前账号的 settings.json 中，未登录时默认中文。
翻译采用 tr(中文, English) 成对写法，调用处能直接看到两种文案。
"""
from __future__ import annotations

import json
import re

import streamlit as st

from utils.user_context import current_uid, user_file

_LANG_KEY = "_fm_lang"
_SETTINGS_NAME = "settings.json"

LANG_LABELS = {"zh": "中文", "en": "English"}
LABEL_LANGS = {label: code for code, label in LANG_LABELS.items()}
DEFAULT_LANG = "zh"


def _load_saved() -> str:
    try:
        uid = current_uid()
    except Exception:
        uid = ""
    if not uid:
        return DEFAULT_LANG
    try:
        path = user_file(_SETTINGS_NAME)
        if path.is_file():
            data = json.loads(path.read_text("utf-8"))
            lang = str(data.get("lang") or "")
            if lang in LANG_LABELS:
                return lang
    except Exception:
        pass
    return DEFAULT_LANG


def _uid() -> str:
    try:
        return current_uid()
    except Exception:
        return ""


def current_lang() -> str:
    lang = st.session_state.get(_LANG_KEY)
    if lang in LANG_LABELS:
        return lang
    # 登录态尚未恢复时（如 set_page_config 阶段）不要缓存默认值，
    # 否则刷新后会一直沿用中文，而不是该账号保存的语言。
    if not _uid():
        return DEFAULT_LANG
    lang = _load_saved()
    st.session_state[_LANG_KEY] = lang
    return lang


def is_en() -> bool:
    return current_lang() == "en"


def reload_lang() -> str:
    """在切换了账号上下文（如手机扫码页）后重新读取该账号的语言设置。"""
    st.session_state.pop(_LANG_KEY, None)
    return current_lang()


def set_lang(lang: str) -> None:
    if lang not in LANG_LABELS:
        return
    st.session_state[_LANG_KEY] = lang
    try:
        uid = current_uid()
    except Exception:
        uid = ""
    if not uid:
        return
    try:
        path = user_file(_SETTINGS_NAME)
        data: dict = {}
        if path.is_file():
            data = json.loads(path.read_text("utf-8"))
        data["lang"] = lang
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2), "utf-8")
    except Exception:
        pass


def tr(zh: str, en: str) -> str:
    return en if is_en() else zh


def ai_suffix() -> str:
    if is_en():
        return (
            "\n\n[Language] The user's interface language is English. "
            "Write every part of your answer in English, including headings, "
            "explanations and questions. Keep formulas and code unchanged."
        )
    return ""


def with_ai_lang(prompt: str) -> str:
    return f"{prompt}{ai_suffix()}"


LEVEL_EN = {
    "高度专注": "High Focus",
    "专注": "Focused",
    "轻度分心": "Mild Distraction",
    "走神": "Away",
    "发呆": "Zoning Out",
    "困倦": "Drowsy",
    "离屏": "Off-screen",
    "校准中": "Calibrating",
    "未知": "Unknown",
    "画面丢失": "Face Lost",
}


def level_label(level: str) -> str:
    if not is_en():
        return level
    return LEVEL_EN.get(level, level)


def kind_label(kind: str) -> str:
    return level_label(kind)


_EYE_EN = {
    "双眼闭合": "Eyes closed",
    "双眼半闭": "Both eyes half-closed",
    "单眼闭合": "One eye closed",
    "眼睑半闭": "Eyelids half-closed",
    "双眼睁开": "Eyes open",
}

_FATIGUE_EN = {
    "清醒": "Alert",
    "轻度疲劳": "Mildly tired",
    "疲劳": "Tired",
    "困倦": "Drowsy",
}


def eye_label(state: str) -> str:
    return _EYE_EN.get(state, state) if is_en() else state


def fatigue_label(state: str) -> str:
    return _FATIGUE_EN.get(state, state) if is_en() else state


_REASONS: tuple[tuple[re.Pattern[str], str], ...] = tuple(
    (re.compile(pattern), repl)
    for pattern, repl in (
        (r"^尚未检测$", "Not detected yet"),
        (r"^空画面$", "Empty frame"),
        (r"^会话已重置$", "Session reset"),
        (r"^检测器未初始化$", "Detector not initialized"),
        (r"^未检测到人脸（短暂丢失，暂不判离屏）$",
         "No face detected (brief loss, not counted as off-screen)"),
        (r"^未检测到人脸，持续 ([\d.]+) 秒$", r"No face detected for \1 s"),
        (r"^连续闭眼 ([\d.]+) 秒，疑似微睡眠$",
         r"Eyes closed for \1 s, possible microsleep"),
        (r"^PERCLOS (\d+)% 偏高（近 ([\d.]+) 秒）$",
         r"PERCLOS \1% high (last \2 s)"),
        (r"^PERCLOS (\d+)% 偏高，但眼睛已睁开$",
         r"PERCLOS \1% high, but eyes are open"),
        (r"^头部偏离屏幕 (\d+)°，持续 ([\d.]+) 秒$",
         r"Head turned \1° away for \2 s"),
        (r"^视线偏离屏幕，持续 ([\d.]+) 秒$", r"Gaze off screen for \1 s"),
        (r"^长时间注视、眼动明显减少，持续 (\d+) 秒（疑似发呆）$",
         r"Long fixation with fewer eye movements for \1 s (zoning out)"),
        (r"^人脸连续消失 ([\d.]+) 秒以上$", r"Face absent for over \1 s"),
        (r"^正在校准个人头姿/视线基线$",
         "Calibrating your personal pose/gaze baseline"),
        (r"^头部轻微偏转 ([+-]?\d+)°$", r"Slight head turn \1°"),
        (r"^抬头/低头 ([+-]?\d+)°$", r"Head pitch \1°"),
        (r"^视线短暂偏移$", "Brief gaze shift"),
        (r"^眼睑轻度疲劳$", "Eyelids slightly tired"),
        (r"^眼睑疲劳$", "Eyelids tired"),
        (r"^眼睑困倦$", "Eyelids drowsy"),
        (r"^姿态轻微波动$", "Minor posture fluctuation"),
        (r"^姿态稳定 · 眼睑正常$", "Stable posture · normal eyelids"),
        (r"^注意：有眨眼/单眼闭合$", "Note: blink or one eye closed"),
        (r"^短暂看开屏幕，未计入走神$",
         "Brief glance away, not counted as distraction"),
    )
)

_SUFFIX_RE = re.compile(r"（画面偏暗，建议开灯或靠近镜头）$")


def reason_text(reason: str) -> str:
    """把检测器输出的中文判定依据翻译成当前语言（保留数值）。"""
    if not is_en():
        return reason
    text = str(reason or "")
    if not text:
        return ""
    dim = False
    if _SUFFIX_RE.search(text):
        dim = True
        text = _SUFFIX_RE.sub("", text)
    parts = [part.strip() for part in text.split("；") if part.strip()]
    out: list[str] = []
    for part in parts:
        translated = part
        for pattern, repl in _REASONS:
            if pattern.match(part):
                translated = pattern.sub(repl, part)
                break
        out.append(translated)
    result = "; ".join(out)
    if dim:
        result += " (dim image, turn on a light or move closer)"
    return result
