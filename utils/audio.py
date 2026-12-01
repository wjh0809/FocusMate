"""麦克风录音工具。

优先使用 PyAudio；导入/录音失败时自动回退到 sounddevice；
两者都不可用（例如云端 Linux 容器没有声卡）时抛出 AudioError，
由调用方降级为纯文本 / 截图交互，避免页面崩溃。
"""
from __future__ import annotations

import io
import wave
from typing import Callable

ProgressCallback = Callable[[float], None]

CLOUD_AUDIO_ERROR = "云端环境暂不支持麦克风录音，请使用文本交互"


class AudioError(RuntimeError):
    pass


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
