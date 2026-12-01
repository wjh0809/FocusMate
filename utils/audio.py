"""麦克风录音工具。

云端部署没有声卡，后端录音（PyAudio / sounddevice）会失败；此时用浏览器的
st.audio_input 直接录音，再由 normalize_wav() 转成 16 kHz 单声道交给转写。
后端两条路都不可用时抛出 AudioError，由调用方降级为文本交互，避免崩溃。
"""
from __future__ import annotations

import io
import wave
from typing import Callable

import numpy as np

ProgressCallback = Callable[[float], None]

CLOUD_AUDIO_ERROR = "当前在云端模式，请使用文字输入"


class AudioError(RuntimeError):
    pass


def browser_audio_available() -> bool:
    """当前 Streamlit 版本是否提供浏览器录音组件。"""
    try:
        import streamlit as st

        return hasattr(st, "audio_input")
    except Exception:
        return False


def normalize_wav(data: bytes, rate: int = 16000, channels: int = 1) -> bytes:
    """把浏览器录到的 WAV（任意采样率/声道）转成指定采样率的 16 位 PCM。"""
    if not data:
        raise AudioError("录音为空，请重新录制。")
    try:
        with wave.open(io.BytesIO(data), "rb") as src:
            src_rate = src.getframerate()
            src_channels = src.getnchannels()
            width = src.getsampwidth()
            frames = src.readframes(src.getnframes())
    except Exception as exc:
        raise AudioError(f"无法识别浏览器录音格式：{exc}") from exc
    if width != 2:
        raise AudioError("暂只支持 16 位 PCM 录音，请重新录制。")

    samples = np.frombuffer(frames, dtype=np.int16).astype(np.float32)
    if src_channels > 1:
        samples = samples.reshape(-1, src_channels).mean(axis=1)
    if not len(samples):
        raise AudioError("录音为空，请重新录制。")
    if src_rate != rate:
        count = max(1, int(len(samples) * rate / src_rate))
        samples = np.interp(
            np.linspace(0, len(samples) - 1, count),
            np.arange(len(samples)),
            samples,
        )
    pcm = np.clip(samples, -32768, 32767).astype(np.int16)
    if channels > 1:
        pcm = np.repeat(pcm, channels)
    return _to_wav([pcm.tobytes()], rate, channels)


def _to_wav(pcm_chunks: list[bytes], rate: int, channels: int) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav:
        wav.setnchannels(channels)
        wav.setsampwidth(2)
        wav.setframerate(rate)
        wav.writeframes(b"".join(pcm_chunks))
    return buffer.getvalue()


def _record_pyaudio(
    seconds: float,
    rate: int,
    channels: int,
    chunk: int,
    on_progress: ProgressCallback | None,
) -> bytes:
    try:
        import pyaudio
    except Exception as exc:  # ImportError，或底层驱动/动态库缺失
        raise ImportError("PyAudio 不可用") from exc

    pa = pyaudio.PyAudio()
    stream = None
    try:
        stream = pa.open(
            format=pyaudio.paInt16,
            channels=channels,
            rate=rate,
            input=True,
            frames_per_buffer=chunk,
        )
        total_chunks = max(1, int(rate * seconds / chunk))
        frames: list[bytes] = []
        for index in range(total_chunks):
            frames.append(stream.read(chunk, exception_on_overflow=False))
            if on_progress:
                on_progress((index + 1) / total_chunks)
        return _to_wav(frames, rate, channels)
    finally:
        if stream is not None:
            stream.stop_stream()
            stream.close()
        pa.terminate()


def _record_sounddevice(
    seconds: float,
    rate: int,
    channels: int,
    chunk: int,
    on_progress: ProgressCallback | None,
) -> bytes:
    import sounddevice as sd

    total_frames = max(1, int(rate * seconds))
    frames: list[bytes] = []
    with sd.InputStream(
        samplerate=rate,
        channels=channels,
        dtype="int16",
        blocksize=chunk,
    ) as stream:
        collected = 0
        while collected < total_frames:
            data, _ = stream.read(min(chunk, total_frames - collected))
            pcm = data.copy().tobytes()
            frames.append(pcm)
            collected += len(pcm) // (2 * channels)
            if on_progress:
                on_progress(min(1.0, collected / total_frames))
    return _to_wav(frames, rate, channels)


def record_wav(
    seconds: float = 5.0,
    rate: int = 16000,
    channels: int = 1,
    chunk: int = 1024,
    on_progress: ProgressCallback | None = None,
) -> bytes:
    """录制指定秒数，返回 WAV 字节。

    依次尝试 PyAudio → sounddevice；都不可用时抛出 AudioError。
    """
    try:
        return _record_pyaudio(seconds, rate, channels, chunk, on_progress)
    except ImportError:
        pass
    except Exception:
        pass

    try:
        return _record_sounddevice(seconds, rate, channels, chunk, on_progress)
    except Exception:
        pass

    raise AudioError(CLOUD_AUDIO_ERROR)
