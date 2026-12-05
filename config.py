"""FocusMate 全局配置。

API Key 一律从环境变量读取，禁止硬编码。
"""
from __future__ import annotations

import os
import tempfile
from pathlib import Path

APP_NAME = "FocusMate"
VERSION = "1.0.0"

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
# 账号文件与每个账号的独立数据目录（错题、笔记、文件夹、截图等都在自己的目录里）
ACCOUNTS_FILE = DATA_DIR / "accounts.json"
SECRET_FILE = DATA_DIR / "secret.key"
USERS_DIR = DATA_DIR / "users"
PDF_OUTPUT_DIR = Path(tempfile.gettempdir()) / "focusmate" / "pdfs"

USER_DATA_FILES = ("folders.json", "mistakes.json", "blind_spots.json", "focus_sessions.json")
USER_DATA_DIRS = ("images", "captures", "mobile_sync", "folder_files")

# 兼容两种模型放置方式：工程根目录或 models/
_MODEL_CANDIDATES = (
    BASE_DIR / "face_landmarker.task",
    BASE_DIR / "models" / "face_landmarker.task",
)
FACE_MODEL_PATH = next((p for p in _MODEL_CANDIDATES if p.exists()), _MODEL_CANDIDATES[-1])
# 云端部署时可用 FACE_MODEL_URL 指定镜像地址；留空则使用媒体管道官方地址。
FACE_MODEL_URL = os.environ.get("FACE_MODEL_URL", "").strip()

QWEN_BASE_URL = os.environ.get(
    "QWEN_BASE_URL", "https://dashscope.aliyuncs.com/compatible-mode/v1"
)
DEEPSEEK_BASE_URL = os.environ.get("DEEPSEEK_BASE_URL", "https://api.deepseek.com")
QWEN_VL_MODEL = os.environ.get("QWEN_VL_MODEL", "qwen-vl-max")
QWEN_AUDIO_MODEL = os.environ.get("QWEN_AUDIO_MODEL", "qwen-omni-turbo")
DEEPSEEK_MODEL = os.environ.get("DEEPSEEK_MODEL", "deepseek-chat")

# 导航文案集中管理，模块间跳转时复用
NAV_HOME = "学习首页"
NAV_FOCUS = "专注防线"
NAV_MISTAKE = "错题重构"
NAV_NOTES = "智能笔记"
NAV_FEYNMAN = "费曼对练"
NAV_QA = "自由答疑"
NAV_ITEMS = (NAV_HOME, NAV_FOCUS, NAV_MISTAKE, NAV_NOTES, NAV_FEYNMAN, NAV_QA)

# 艾宾浩斯复习节点（天）
EBBINGHAUS_INTERVALS = (1, 2, 4, 7, 15, 30)
AUDIO_SECONDS = 5

for _folder in (
    DATA_DIR,
    USERS_DIR,
    PDF_OUTPUT_DIR,
):
    _folder.mkdir(parents=True, exist_ok=True)
