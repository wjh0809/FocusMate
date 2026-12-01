"""下载 MediaPipe face_landmarker.task 模型。"""
from __future__ import annotations

import os
import urllib.request
from pathlib import Path

URL = os.environ.get(
    "FACE_MODEL_URL",
    "https://storage.googleapis.com/mediapipe-models/face_landmarker/"
    "face_landmarker/float16/latest/face_landmarker.task",
).strip()


def _progress(blocks: int, block_size: int, total_size: int) -> None:
    if total_size <= 0:
        return
    percent = min(100.0, blocks * block_size * 100.0 / total_size)
    print(f"\r下载中… {percent:5.1f}%", end="", flush=True)


def main() -> None:
    root = Path(__file__).resolve().parents[1]
    existing = root / "face_landmarker.task"
    if existing.exists() and existing.stat().st_size > 1_000_000:
        print(f"模型已存在：{existing}")
        return

    target = root / "models" / "face_landmarker.task"
    target.parent.mkdir(parents=True, exist_ok=True)
    print(f"下载 {URL}\n→ {target}")
    urllib.request.urlretrieve(URL, target, reporthook=_progress)
    print(f"\n完成：{target}（{target.stat().st_size} bytes）")


if __name__ == "__main__":
    main()
