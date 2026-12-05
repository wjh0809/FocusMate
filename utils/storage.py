"""本地 JSON 存储：错题本、艾宾浩斯复习计划、课堂盲区档案。"""
from __future__ import annotations

import hashlib
import io
import json
import os
import re
import threading
import uuid
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from PIL import Image

from config import (
    BASE_DIR,
    EBBINGHAUS_INTERVALS,
)
from utils.user_context import user_dir, user_file

_LOCK = threading.RLock()


# ---------------------------------------------------------------------------
# 基础读写
# ---------------------------------------------------------------------------
def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _today() -> str:
    return date.today().isoformat()


def _read(path: Path, key: str) -> dict[str, Any]:
    if not path.exists():
        return {key: []}
    try:
        with path.open("r", encoding="utf-8") as fh:
            data = json.load(fh)
        if not isinstance(data, dict) or not isinstance(data.get(key), list):
            raise ValueError("schema mismatch")
        return data
    except Exception:
        # 文件损坏时先备份，避免下一次写入把原数据彻底覆盖
        backup = path.with_name(
            f"{path.stem}.corrupt-{datetime.now():%Y%m%d%H%M%S}{path.suffix}"
        )
        try:
            path.replace(backup)
        except OSError:
            pass
        return {key: []}


def _write(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def _save_image(image_bytes: bytes | None, prefix: str, item_id: str) -> str | None:
    if not image_bytes:
        return None
    folder = user_dir("images") if prefix == "mistake" else user_dir("captures")
    try:
        with Image.open(io.BytesIO(image_bytes)) as im:
            fmt = (im.format or "PNG").upper()
        ext = {"JPEG": "jpg", "PNG": "png", "WEBP": "webp", "BMP": "bmp"}.get(fmt, "png")
        dest = folder / f"{prefix}_{item_id}.{ext}"
        dest.write_bytes(image_bytes)
        return str(dest.relative_to(BASE_DIR)).replace("\\", "/")
    except Exception:
        return None


# ---------------------------------------------------------------------------
# 手机端 → 电脑端图片同步
# ---------------------------------------------------------------------------
_MOBILE_EXT = {"JPEG": "jpg", "PNG": "png", "WEBP": "webp", "BMP": "bmp"}


def save_mobile_upload(image_bytes: bytes) -> dict[str, Any] | None:
    """把上传图片复制到共享目录，并写入 latest.json 供其他端轮询。"""
    if not image_bytes:
        return None
    ext = "jpg"
    try:
        with Image.open(io.BytesIO(image_bytes)) as im:
            ext = _MOBILE_EXT.get((im.format or "PNG").upper(), "png")
    except Exception:
        pass

    with _LOCK:
        sync_dir = user_dir("mobile_sync")
        digest = hashlib.sha1(image_bytes).hexdigest()[:10]
        stamp = datetime.now()
        name = f"sync_{stamp:%Y%m%d_%H%M%S}_{digest}.{ext}"
        dest = sync_dir / name
        dest.write_bytes(image_bytes)
        record = {
            "path": str(dest.relative_to(BASE_DIR)).replace("\\", "/"),
            "filename": name,
            "saved_at": stamp.isoformat(timespec="seconds"),
            "size": len(image_bytes),
            "digest": digest,
        }
        _write(sync_dir / "latest.json", {"upload": record})
        return record


def get_latest_mobile_upload() -> dict[str, Any] | None:
    """读取最新的同步图片记录；文件缺失或记录损坏时返回 None。"""
    sync_dir = user_dir("mobile_sync", create=False)
    pointer = sync_dir / "latest.json"
    if not pointer.exists():
        return None
    try:
        with pointer.open("r", encoding="utf-8") as fh:
            data = json.load(fh)
        record = data.get("upload") if isinstance(data, dict) else None
        if not isinstance(record, dict) or not record.get("path"):
            return None
        file_path = (BASE_DIR / record["path"]).resolve()
        if sync_dir.resolve() not in file_path.parents or not file_path.is_file():
            return None
        return record
    except Exception:
        return None


def _clean_markdown(text: str) -> str:
    text = re.sub(r"`([^`]*)`", r"\1", text)
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"[*_>#|]", "", text)
    return re.sub(r"\s+", " ", text).strip()


def _derive_title(markdown_text: str) -> str:
    lines = [ln.strip() for ln in (markdown_text or "").splitlines()]
    for line in lines:
        if not line or line.startswith(("#", "|", "-", "*", ">", "```")):
            continue
        cleaned = _clean_markdown(line)
        if cleaned:
            return cleaned[:28] + ("…" if len(cleaned) > 28 else "")
    for line in lines:
        cleaned = _clean_markdown(line)
        if cleaned:
            return cleaned[:28]
    return "未命名错题"


def _next_review(review_count: int) -> str | None:
    if review_count >= len(EBBINGHAUS_INTERVALS):
        return None
    return (date.today() + timedelta(days=EBBINGHAUS_INTERVALS[review_count])).isoformat()


# ---------------------------------------------------------------------------
# 错题本
# ---------------------------------------------------------------------------
def add_mistake(
    analysis: str,
    *,
    image_bytes: bytes | None = None,
    similar_questions: str = "",
    source: str = "upload",
) -> dict[str, Any]:
    with _LOCK:
        data = _read(user_file("mistakes.json"), "mistakes")
        item_id = uuid.uuid4().hex[:12]
        item: dict[str, Any] = {
            "id": item_id,
            "title": _derive_title(analysis),
            "created_at": _now(),
            "updated_at": _now(),
            "image_path": _save_image(image_bytes, "mistake", item_id),
            "analysis": analysis,
            "similar_questions": similar_questions,
            "review_count": 0,
            "next_review": _next_review(0),
            "review_log": [],
            "source": source,
        }
        data["mistakes"].insert(0, item)
        _write(user_file("mistakes.json"), data)
        return item


def update_mistake(
    mistake_id: str,
    *,
    analysis: str | None = None,
    similar_questions: str | None = None,
    title: str | None = None,
) -> dict[str, Any] | None:
    with _LOCK:
        data = _read(user_file("mistakes.json"), "mistakes")
        for item in data["mistakes"]:
            if item.get("id") != mistake_id:
                continue
            if analysis is not None:
                item["analysis"] = analysis
                item["title"] = title or _derive_title(analysis)
            elif title is not None:
                item["title"] = title
            if similar_questions is not None:
                item["similar_questions"] = similar_questions
            item["updated_at"] = _now()
            _write(user_file("mistakes.json"), data)
            return item
    return None


def list_mistakes() -> list[dict[str, Any]]:
    with _LOCK:
        data = _read(user_file("mistakes.json"), "mistakes")
    items = data.get("mistakes", [])
    return sorted(items, key=lambda x: x.get("created_at", ""), reverse=True)


def get_mistake(mistake_id: str) -> dict[str, Any] | None:
    for item in list_mistakes():
        if item.get("id") == mistake_id:
            return item
    return None


def mark_reviewed(mistake_id: str) -> dict[str, Any] | None:
    with _LOCK:
        data = _read(user_file("mistakes.json"), "mistakes")
        for item in data["mistakes"]:
            if item.get("id") != mistake_id:
                continue
            count = int(item.get("review_count", 0)) + 1
            item["review_count"] = count
            item["next_review"] = _next_review(count)
            item.setdefault("review_log", []).append({"at": _now(), "stage": count})
            item["updated_at"] = _now()
            _write(user_file("mistakes.json"), data)
            return item
    return None


def is_due(item: dict[str, Any]) -> bool:
    next_review = item.get("next_review")
    return bool(next_review) and str(next_review) <= _today()


def due_mistakes() -> list[dict[str, Any]]:
    return [item for item in list_mistakes() if is_due(item)]


def due_count() -> int:
    return len(due_mistakes())


def mistake_stats() -> dict[str, int]:
    items = list_mistakes()
    return {
        "total": len(items),
        "due": sum(1 for item in items if is_due(item)),
        "mastered": sum(1 for item in items if not item.get("next_review")),
    }


# ---------------------------------------------------------------------------
# 课堂盲区档案
# ---------------------------------------------------------------------------
def add_blind_spot(
    analysis: str,
    *,
    transcript: str = "",
    screenshot_bytes: bytes | None = None,
    tag: str = "高危盲区",
) -> dict[str, Any]:
    with _LOCK:
        data = _read(user_file("blind_spots.json"), "blind_spots")
        item_id = uuid.uuid4().hex[:12]
        item = {
            "id": item_id,
            "created_at": _now(),
            "tag": tag,
            "analysis": analysis,
            "transcript": transcript,
            "screenshot_path": _save_image(screenshot_bytes, "capture", item_id),
        }
        data["blind_spots"].insert(0, item)
        _write(user_file("blind_spots.json"), data)
        return item


def list_blind_spots(limit: int | None = None) -> list[dict[str, Any]]:
    with _LOCK:
        data = _read(user_file("blind_spots.json"), "blind_spots")
    items = sorted(
        data.get("blind_spots", []), key=lambda x: x.get("created_at", ""), reverse=True
    )
    return items[:limit] if limit else items


def clear_blind_spots() -> int:
    with _LOCK:
        data = _read(user_file("blind_spots.json"), "blind_spots")
        items = data.get("blind_spots", [])
        for item in items:
            rel = item.get("screenshot_path")
            if not rel:
                continue
            path = (BASE_DIR / rel).resolve()
            try:
                if user_dir("captures", create=False).resolve() in path.parents and path.is_file():
                    path.unlink()
            except OSError:
                pass
        _write(user_file("blind_spots.json"), {"blind_spots": []})
        return len(items)


# ---------------------------------------------------------------------------
# 实时专注时间线
# ---------------------------------------------------------------------------
def add_focus_session(session: dict[str, Any]) -> dict[str, Any]:
    """保存一段实时监测会话；只存数值时间线，不存视频帧。"""
    with _LOCK:
        data = _read(user_file("focus_sessions.json"), "sessions")
        item = dict(session)
        item["id"] = uuid.uuid4().hex[:12]
        item["created_at"] = _now()
        item["timeline"] = list(item.get("timeline") or [])[-3600:]
        item["events"] = list(item.get("events") or [])[-500:]
        if not isinstance(item.get("stats"), dict):
            item["stats"] = {}
        data["sessions"].insert(0, item)
        data["sessions"] = data["sessions"][:12]
        _write(user_file("focus_sessions.json"), data)
        return item


def list_focus_sessions(limit: int | None = 12) -> list[dict[str, Any]]:
    with _LOCK:
        data = _read(user_file("focus_sessions.json"), "sessions")
    items = sorted(
        data.get("sessions", []),
        key=lambda x: x.get("created_at", ""),
        reverse=True,
    )
    return items[:limit] if limit else items


def focus_session_count() -> int:
    return len(list_focus_sessions(limit=None))


def clear_focus_sessions() -> int:
    with _LOCK:
        data = _read(user_file("focus_sessions.json"), "sessions")
        count = len(data.get("sessions", []))
        _write(user_file("focus_sessions.json"), {"sessions": []})
        return count


# ---------------------------------------------------------------------------
# 供大模型使用的上下文
# ---------------------------------------------------------------------------
def _clip(text: str, limit: int) -> str:
    text = (text or "").strip()
    return text if len(text) <= limit else text[:limit].rstrip() + "…"


def build_history_context(max_chars: int = 3200) -> str:
    mistakes = list_mistakes()[:5]
    spots = list_blind_spots(limit=5)
    if not mistakes and not spots:
        return "（暂无历史错题或盲区记录）"

    blocks: list[str] = []
    for item in mistakes:
        blocks.append(
            f"【错题｜{item.get('created_at', '')[:10]}】{item.get('title', '未命名')}\n"
            f"{_clip(item.get('analysis', ''), 800)}"
        )
    for spot in spots:
        blocks.append(
            f"【盲区｜{spot.get('created_at', '')[:10]}｜{spot.get('tag', '高危盲区')}】\n"
            f"{_clip(spot.get('analysis', ''), 500)}"
        )

    text = "\n\n".join(blocks)
    if len(text) > max_chars:
        text = text[:max_chars].rstrip() + "\n…（历史记录已截断）"
    return text
