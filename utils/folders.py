"""学习文件夹：首页「文件」区的分组、笔记、资料与关联档案。"""
from __future__ import annotations

import hashlib
import json
import os
import re
import threading
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

from config import BASE_DIR
from utils.user_context import user_dir, user_file

_LOCK = threading.RLock()
_ACCENTS = ("mint", "sky", "amber", "violet", "teal")
_SAFE_NAME = re.compile(r"[^\w.\-\u4e00-\u9fff]+")


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _folders_file() -> Path:
    return user_file("folders.json")


def _read() -> dict[str, Any]:
    path = _folders_file()
    if not path.exists():
        return {"folders": []}
    try:
        with path.open("r", encoding="utf-8") as fh:
            data = json.load(fh)
        if not isinstance(data, dict) or not isinstance(data.get("folders"), list):
            raise ValueError("schema mismatch")
        return data
    except Exception:
        backup = path.with_name(
            f"{path.stem}.corrupt-{datetime.now():%Y%m%d%H%M%S}{path.suffix}"
        )
        try:
            path.replace(backup)
        except OSError:
            pass
        return {"folders": []}


def _write(data: dict[str, Any]) -> None:
    path = _folders_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def _find(data: dict[str, Any], folder_id: str) -> dict[str, Any] | None:
    return next((f for f in data["folders"] if f.get("id") == folder_id), None)


def list_folders() -> list[dict[str, Any]]:
    with _LOCK:
        data = _read()
    return sorted(data["folders"], key=lambda f: f.get("updated_at", ""), reverse=True)


def get_folder(folder_id: str) -> dict[str, Any] | None:
    with _LOCK:
        data = _read()
    return _find(data, folder_id)


def create_folder(name: str) -> dict[str, Any]:
    name = " ".join((name or "").split())[:30] or "未命名文件夹"
    with _LOCK:
        data = _read()
        item = {
            "id": uuid.uuid4().hex[:12],
            "name": name,
            "accent": _ACCENTS[len(data["folders"]) % len(_ACCENTS)],
            "created_at": _now(),
            "updated_at": _now(),
            "notes": [],
            "files": [],
            "mistake_ids": [],
            "focus_session_ids": [],
        }
        data["folders"].insert(0, item)
        _write(data)
        return item


def ensure_folder(name: str) -> dict[str, Any]:
    """按名称取文件夹，不存在则创建；用于「智能笔记」自动归档。"""
    target = " ".join((name or "").split())[:30] or "笔记"
    for folder in list_folders():
        if folder.get("name") == target:
            return folder
    return create_folder(target)


def add_note(folder_id: str, title: str, content: str) -> dict[str, Any] | None:
    content = (content or "").strip()
    title = " ".join((title or "").split())[:60]
    if not content and not title:
        return None
    if not title:
        first = next((ln.strip("# ").strip() for ln in content.splitlines() if ln.strip()), "")
        title = first[:24] or "随手笔记"
    with _LOCK:
        data = _read()
        folder = _find(data, folder_id)
        if folder is None:
            return None
        note = {
            "id": uuid.uuid4().hex[:12],
            "title": title,
            "content": content,
            "created_at": _now(),
        }
        folder.setdefault("notes", []).insert(0, note)
        folder["updated_at"] = _now()
        _write(data)
        return note


def update_note(
    folder_id: str, note_id: str, *, title: str | None = None, content: str | None = None
) -> dict[str, Any] | None:
    with _LOCK:
        data = _read()
        folder = _find(data, folder_id)
        if folder is None:
            return None
        note = next(
            (n for n in folder.get("notes", []) if n.get("id") == note_id), None
        )
        if note is None:
            return None
        if content is not None:
            note["content"] = content
        if title:
            note["title"] = " ".join(title.split())[:60]
        note["updated_at"] = _now()
        folder["updated_at"] = _now()
        _write(data)
        return note


def _safe_filename(filename: str) -> str:
    base = Path(filename or "资料").name
    cleaned = _SAFE_NAME.sub("_", base).strip("._") or "资料"
    return cleaned[:80]


def add_file(folder_id: str, filename: str, data_bytes: bytes) -> dict[str, Any] | None:
    if not data_bytes:
        return None
    digest = hashlib.sha1(data_bytes).hexdigest()
    with _LOCK:
        data = _read()
        folder = _find(data, folder_id)
        if folder is None:
            return None
        files = folder.setdefault("files", [])
        for item in files:
            if item.get("digest") == digest:
                return item
        safe = _safe_filename(filename)
        dest_dir = user_dir("folder_files") / folder_id
        dest_dir.mkdir(parents=True, exist_ok=True)
        stored = dest_dir / f"{uuid.uuid4().hex[:8]}_{safe}"
        stored.write_bytes(data_bytes)
        item = {
            "id": uuid.uuid4().hex[:12],
            "name": safe,
            "stored_path": str(stored.relative_to(BASE_DIR)).replace("\\", "/"),
            "size": len(data_bytes),
            "digest": digest,
            "created_at": _now(),
        }
        files.insert(0, item)
        folder["updated_at"] = _now()
        _write(data)
        return item


def update_links(
    folder_id: str,
    *,
    mistake_ids: list[str] | None = None,
    focus_session_ids: list[str] | None = None,
) -> dict[str, Any] | None:
    with _LOCK:
        data = _read()
        folder = _find(data, folder_id)
        if folder is None:
            return None
        if mistake_ids is not None:
            folder["mistake_ids"] = list(dict.fromkeys(mistake_ids))
        if focus_session_ids is not None:
            folder["focus_session_ids"] = list(dict.fromkeys(focus_session_ids))
        folder["updated_at"] = _now()
        _write(data)
        return folder


def resolve_file(relative_path: str) -> Path | None:
    """只允许读取 data/folder_files 内的文件。"""
    if not relative_path:
        return None
    path = (BASE_DIR / relative_path).resolve()
    if user_dir("folder_files", create=False).resolve() not in path.parents or not path.is_file():
        return None
    return path
