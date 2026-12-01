"""大模型接入层。

- 通义千问 Qwen-VL-Max：错题识图、屏幕画面理解（OpenAI 兼容模式）
- 通义千问 Qwen-Omni：5 秒课堂录音转写（Qwen-VL 本身不支持音频）
- DeepSeek：文本对话、费曼提问、同源题生成
"""
from __future__ import annotations

import base64
import io
import os
from typing import Any, Iterator, Sequence

from config import (
    DEEPSEEK_BASE_URL,
    DEEPSEEK_MODEL,
    QWEN_AUDIO_MODEL,
    QWEN_BASE_URL,
    QWEN_VL_MODEL,
)


class LLMError(RuntimeError):
    """可直接展示给用户的大模型调用错误。"""


def has_key(env_name: str) -> bool:
    return bool(os.environ.get(env_name, "").strip())


def _make_client(kind: str):
    try:
        from openai import OpenAI
    except Exception as exc:  # pragma: no cover - 依赖缺失时给出可操作提示
        raise LLMError("缺少 openai 依赖，请先运行：pip install -r requirements.txt") from exc

    if kind == "qwen":
        key = os.environ.get("QWEN_API_KEY", "").strip()
        if not key:
            raise LLMError("未配置 QWEN_API_KEY。请复制 .env.example 为 .env 并填写后重启应用。")
        return OpenAI(api_key=key, base_url=QWEN_BASE_URL, timeout=180.0, max_retries=1)

    key = os.environ.get("DEEPSEEK_API_KEY", "").strip()
    if not key:
        raise LLMError("未配置 DEEPSEEK_API_KEY。请复制 .env.example 为 .env 并填写后重启应用。")
    return OpenAI(api_key=key, base_url=DEEPSEEK_BASE_URL, timeout=120.0, max_retries=1)


def _friendly_error(exc: Exception) -> str:
    status = getattr(exc, "status_code", None)
    message = str(exc)
    lower = message.lower()
    if status == 401 or "invalid api key" in lower or "unauthorized" in lower:
        return "API Key 无效或已过期，请检查 .env 配置。"
    if status == 403:
        return "API Key 没有该模型的访问权限（403）。"
    if status == 429:
        return "请求过于频繁或账户额度不足（429），请稍后再试。"
    if "timeout" in lower or "timed out" in lower:
        return "请求超时，请检查网络或稍后重试。"
    if "model" in lower and ("not found" in lower or "does not exist" in lower):
        return f"模型不可用：{message[:200]}"
    return f"大模型调用失败：{message[:300]}"


def _delta_text(delta: Any) -> str:
    content = getattr(delta, "content", None)
    if not content:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for part in content:
            if isinstance(part, dict):
                parts.append(str(part.get("text") or part.get("content") or ""))
            else:
                parts.append(str(getattr(part, "text", "") or ""))
        return "".join(parts)
    return str(content)


def _iter_stream(client: Any, kwargs: dict[str, Any]) -> Iterator[str]:
    try:
        stream = client.chat.completions.create(**kwargs)
    except Exception as exc:
        raise LLMError(_friendly_error(exc)) from exc

    try:
        for chunk in stream:
            choices = getattr(chunk, "choices", None) or []
            if not choices:
                continue
            text = _delta_text(choices[0].delta)
            if text:
                yield text
    except Exception as exc:
        raise LLMError(_friendly_error(exc)) from exc


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def guess_image_mime(data: bytes) -> str:
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8"):
        return "image/jpeg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return "image/jpeg"


def prepare_image(image_bytes: bytes, max_side: int = 1600) -> tuple[bytes, str]:
    """压缩并统一为 JPEG，降低视觉模型的 token 消耗与超时概率。"""
    try:
        from PIL import Image

        with Image.open(io.BytesIO(image_bytes)) as im:
            im = im.convert("RGB")
            im.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
            buf = io.BytesIO()
            im.save(buf, format="JPEG", quality=88, optimize=True)
            return buf.getvalue(), "image/jpeg"
    except Exception:
        return image_bytes, guess_image_mime(image_bytes)


def stream_vision(
    image_bytes: bytes,
    prompt: str,
    *,
    model: str | None = None,
    max_side: int = 1600,
) -> Iterator[str]:
    """Qwen-VL-Max 流式识图。"""
    client = _make_client("qwen")
    image, mime = prepare_image(image_bytes, max_side=max_side)
    data_url = f"data:{mime};base64,{_b64(image)}"
    messages = [
        {
            "role": "user",
            "content": [
                {"type": "image_url", "image_url": {"url": data_url}},
                {"type": "text", "text": prompt},
            ],
        }
    ]
    kwargs = {
        "model": model or QWEN_VL_MODEL,
        "messages": messages,
        "stream": True,
    }
    yield from _iter_stream(client, kwargs)


def stream_chat(
    messages: Sequence[dict[str, str]],
    *,
    model: str | None = None,
    temperature: float = 0.7,
    max_tokens: int | None = None,
) -> Iterator[str]:
    """DeepSeek 流式文本对话。"""
    client = _make_client("deepseek")
    kwargs: dict[str, Any] = {
        "model": model or DEEPSEEK_MODEL,
        "messages": list(messages),
        "stream": True,
        "temperature": temperature,
    }
    if max_tokens:
        kwargs["max_tokens"] = max_tokens
    yield from _iter_stream(client, kwargs)


def transcribe_audio(wav_bytes: bytes, *, model: str | None = None) -> str:
    """课堂环境录音转写。

    Qwen-VL-Max 只接受视觉输入，因此音频交给同生态的 Qwen-Omni 处理，
    转写文本随后会和截图一起送入 Qwen-VL-Max。
    """
    client = _make_client("qwen")
    data_url = f"data:audio/wav;base64,{_b64(wav_bytes)}"
    content = [
        {"type": "input_audio", "input_audio": {"data": data_url, "format": "wav"}},
        {
            "type": "text",
            "text": (
                "请把这段 5 秒课堂环境录音逐字转写为中文。"
                "只需输出听到的人声内容；如果只有噪声或无法辨识，输出：[无可辨识语音]。"
            ),
        },
    ]
    base_kwargs: dict[str, Any] = {
        "model": model or QWEN_AUDIO_MODEL,
        "messages": [{"role": "user", "content": content}],
        "stream": True,
    }

    errors: list[str] = []
    # 不同区域的 Qwen-Omni 版本对 modalities 参数支持不一致，失败时自动降级重试。
    for with_modalities in (True, False):
        kwargs = dict(base_kwargs)
        if with_modalities:
            kwargs["modalities"] = ["text"]
        try:
            text = "".join(_iter_stream(client, kwargs)).strip()
            if text:
                return text
            errors.append("模型返回为空")
        except LLMError as exc:
            errors.append(str(exc))

    unique_errors = list(dict.fromkeys(errors))
    raise LLMError("录音转写失败：" + "；".join(unique_errors)[-400:])
