"""FocusMate · AI 伴学 主入口。"""
from __future__ import annotations

import html
import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")

import streamlit as st

from config import (
    APP_NAME,
    NAV_FOCUS,
    NAV_HOME,
    NAV_ITEMS,
    NAV_MISTAKE,
    NAV_NOTES,
    NAV_FEYNMAN,
    NAV_QA,
    VERSION,
)
from utils.storage import (
    due_count,
    focus_session_count,
    get_latest_mobile_upload,
    list_blind_spots,
    list_focus_sessions,
    list_mistakes,
    mistake_stats,
)
from utils import auth
from utils.i18n import is_en, tr
from utils.ui import flash, show_flash

import feynman_module
import focus_module
import home_module
import mistake_module
import mobile_module
import note_module
import qa_module
import realtime_monitor

CSS = """
<style>
:root {
  /* 兜底：若部署环境没有读到 .streamlit/config.toml，主题变量也保持暖浅色 */
  --primary-color: #10B981;
  --background-color: #F7FAF8;
  --secondary-background-color: #FFFFFF;
  --text-color: #374151;
  --fm-cream: #F7FAF8;
  --fm-card: #FFFFFF;
  --fm-card-soft: #FBFDFC;
  --fm-mint: #ECFDF5;
  --fm-mint-2: #F3FBF6;
  --fm-accent: #10B981;
  --fm-accent-2: #34D399;
  --fm-accent-deep: #059669;
  --fm-accent-soft: #D1FAE5;
  --fm-accent-line: #A7F3D0;
  --fm-ink: #064E3B;
  --fm-text: #374151;
  --fm-text-2: #4B5563;
  --fm-text-3: #6B7280;
  --fm-text-4: #9CA3AF;
  --fm-line: #EDF4F0;
  --fm-line-2: #E0EBE5;
  --fm-warn: #92400E;
  --fm-warn-soft: #FEF3C7;
  --fm-warn-line: #FDE68A;
  --fm-danger: #B91C1C;
  --fm-danger-soft: #FEE2E2;
  --fm-danger-line: #FECACA;
  --fm-info: #2563EB;
  --fm-info-soft: #EFF6FF;
  --fm-purple: #7C3AED;
  --fm-purple-soft: #F5F3FF;
  --fm-shadow: 0 8px 24px rgba(149, 157, 165, 0.10);
  --fm-shadow-soft: 0 4px 16px rgba(149, 157, 165, 0.08);
  --fm-shadow-hover: 0 14px 30px rgba(16, 185, 129, 0.22);
  --fm-radius: 20px;
  --fm-mono: "JetBrains Mono", "SFMono-Regular", Consolas, monospace;
  --fm-icon-home: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='%23000' stroke-width='1.8' stroke-linecap='round' stroke-linejoin='round'%3E%3Cpath d='M3.5 10.5 12 3.5l8.5 7V20a1.5 1.5 0 0 1-1.5 1.5H5A1.5 1.5 0 0 1 3.5 20z'/%3E%3Cpath d='M9.5 21v-6h5v6'/%3E%3C/svg%3E");
  --fm-icon-focus: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='%23000' stroke-width='1.8' stroke-linecap='round' stroke-linejoin='round'%3E%3Ccircle cx='12' cy='12' r='8'/%3E%3Cpath d='M12 2v4M12 18v4M2 12h4M18 12h4'/%3E%3Ccircle cx='12' cy='12' r='1.6' fill='%23000'/%3E%3C/svg%3E");
  --fm-icon-mistake: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='%23000' stroke-width='1.8' stroke-linecap='round' stroke-linejoin='round'%3E%3Cpath d='M23 7l-7 5 7 5V7z'/%3E%3Crect x='1' y='5' width='15' height='14' rx='2'/%3E%3C/svg%3E");
  --fm-icon-notes: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='%23000' stroke-width='1.8' stroke-linecap='round' stroke-linejoin='round'%3E%3Cpath d='M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z'/%3E%3Cpath d='M14 2v6h6'/%3E%3Cpath d='M9 13h6M9 17h4'/%3E%3C/svg%3E");
  --fm-icon-feynman: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='%23000' stroke-width='1.8' stroke-linecap='round' stroke-linejoin='round'%3E%3Cpath d='M3 12h3l3-8 4 16 3-8h5'/%3E%3C/svg%3E");
  --fm-icon-qa: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='%23000' stroke-width='1.8' stroke-linecap='round' stroke-linejoin='round'%3E%3Cpath d='M21 11.5a8.4 8.4 0 0 1-8.5 8.3 9 9 0 0 1-3.8-.8L3 21l1.9-5.1a8.1 8.1 0 0 1-.9-3.8A8.4 8.4 0 0 1 12.5 3 8.4 8.4 0 0 1 21 11.5Z'/%3E%3Cpath d='M8.5 12h.01M12 12h.01M15.5 12h.01'/%3E%3C/svg%3E");
}

html, body, [class*="css"], .stApp {
  font-family: "Noto Sans SC", -apple-system, BlinkMacSystemFont, "PingFang SC",
    "Microsoft YaHei", "Segoe UI", sans-serif;
  color: var(--fm-text);
  -webkit-font-smoothing: antialiased;
}
.stApp {
  background:
    radial-gradient(900px 420px at 12% -10%, #E9F9F0 0%, rgba(233, 249, 240, 0) 62%),
    radial-gradient(720px 380px at 105% -4%, #FDF6E9 0%, rgba(253, 246, 233, 0) 58%),
    var(--fm-cream);
  font-size: 14px;
  line-height: 1.55;
}

header[data-testid="stHeader"] {
  background: transparent;
}
[data-testid="stToolbar"],
[data-testid="stToolbarActions"],
[data-testid="stAppDeployButton"],
[data-testid="stMainMenuButton"],
[data-testid="stDecoration"],
#MainMenu,
footer {
  visibility: hidden;
}

.block-container {
  max-width: 1180px;
  padding-top: 1.9rem;
  padding-bottom: 6.5rem;
}
[data-testid="stBottom"] > div {
  background: var(--fm-cream);
}
[data-testid="stBottomBlockContainer"] {
  max-width: 1180px;
}

/* ---- sidebar ---- */
[data-testid="stSidebar"] {
  background: #FFFFFF;
  border-right: 1px solid var(--fm-line);
  box-shadow: 1px 0 24px rgba(149, 157, 165, 0.10);
}
[data-testid="stSidebar"] > div:first-child {
  padding: 22px 16px 20px;
}
[data-testid="stExpandSidebarButton"] {
  background: #FFFFFF !important;
  border: 1px solid var(--fm-line-2) !important;
  border-radius: 12px !important;
  color: var(--fm-accent-deep) !important;
  box-shadow: var(--fm-shadow-soft) !important;
}
[data-testid="stExpandSidebarButton"]:hover {
  background: var(--fm-mint-2) !important;
  border-color: var(--fm-accent-line) !important;
}
/* 云端/嵌入预览里侧栏被折叠后，展开按钮可能被工具栏的隐藏规则带走 */
[data-testid="stExpandSidebarButton"],
[data-testid="stSidebarCollapsedControl"],
[data-testid="collapsedControl"],
[data-testid="stSidebarCollapseButton"] {
  visibility: visible !important;
  opacity: 1 !important;
}
/* 宽屏下强制保留左侧导航：误折叠或窗口尺寸变化后也不会“消失” */
@media (min-width: 900px) {
  [data-testid="stSidebar"][data-collapsed="true"] {
    max-width: none !important;
    transform: none !important;
    visibility: visible !important;
    opacity: 1 !important;
  }
}

.fm-brand {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 2px 6px 22px;
}
.fm-logo {
  width: 40px;
  height: 40px;
  flex-shrink: 0;
  border-radius: 12px;
  display: grid;
  place-items: center;
  background: linear-gradient(135deg, #ECFDF5, #D1FAE5);
  border: 1px solid var(--fm-accent-line);
  color: var(--fm-accent-deep);
  box-shadow: 0 6px 16px rgba(16, 185, 129, 0.14);
}
.fm-logo svg { width: 21px; height: 21px; display: block; }
.fm-brand-name {
  font-size: 16px;
  font-weight: 700;
  letter-spacing: 0.2px;
  color: var(--fm-ink);
  line-height: 1.25;
}
.fm-brand-sub {
  margin-top: 2px;
  font-family: var(--fm-mono);
  font-size: 10.5px;
  font-weight: 400;
  letter-spacing: 1.6px;
  color: var(--fm-text-4);
}

[data-testid="stSidebar"] div[role="radiogroup"] { gap: 6px; }
[data-testid="stSidebar"] div[role="radiogroup"] > div { margin: 0; }
[data-testid="stSidebar"] label[data-testid="stRadioOption"] {
  background: transparent;
  border: 1px solid transparent;
  border-radius: 12px;
  padding: 10px 12px;
  margin: 0;
  color: var(--fm-text-2);
  box-shadow: none;
  cursor: pointer;
}
[data-testid="stSidebar"] label[data-testid="stRadioOption"]:hover {
  background: var(--fm-mint-2);
  border-color: transparent;
  color: var(--fm-accent-deep);
}
[data-testid="stSidebar"] label[data-testid="stRadioOption"]:has(input:checked),
[data-testid="stSidebar"] label[data-testid="stRadioOption"][data-selected="true"] {
  background: var(--fm-accent-soft);
  border-color: var(--fm-accent-line);
  box-shadow: inset 3px 0 0 var(--fm-accent);
  color: var(--fm-ink);
}
[data-testid="stSidebar"] label[data-testid="stRadioOption"] > div {
  gap: 12px;
  align-items: center;
}
[data-testid="stSidebar"] label[data-testid="stRadioOption"] > div > div:first-child {
  display: none;
}
[data-testid="stSidebar"] label[data-testid="stRadioOption"] > div::before {
  content: "";
  flex: 0 0 18px;
  width: 18px;
  height: 18px;
  background-color: currentColor;
  -webkit-mask-repeat: no-repeat;
  -webkit-mask-position: center;
  -webkit-mask-size: contain;
  mask-repeat: no-repeat;
  mask-position: center;
  mask-size: contain;
}
[data-testid="stSidebar"] div[role="radiogroup"] > div:nth-child(1) label[data-testid="stRadioOption"] > div::before {
  -webkit-mask-image: var(--fm-icon-home);
  mask-image: var(--fm-icon-home);
}
[data-testid="stSidebar"] div[role="radiogroup"] > div:nth-child(2) label[data-testid="stRadioOption"] > div::before {
  -webkit-mask-image: var(--fm-icon-focus);
  mask-image: var(--fm-icon-focus);
}
[data-testid="stSidebar"] div[role="radiogroup"] > div:nth-child(3) label[data-testid="stRadioOption"] > div::before {
  -webkit-mask-image: var(--fm-icon-mistake);
  mask-image: var(--fm-icon-mistake);
}
[data-testid="stSidebar"] div[role="radiogroup"] > div:nth-child(4) label[data-testid="stRadioOption"] > div::before {
  -webkit-mask-image: var(--fm-icon-notes);
  mask-image: var(--fm-icon-notes);
}
[data-testid="stSidebar"] div[role="radiogroup"] > div:nth-child(5) label[data-testid="stRadioOption"] > div::before {
  -webkit-mask-image: var(--fm-icon-feynman);
  mask-image: var(--fm-icon-feynman);
}
[data-testid="stSidebar"] div[role="radiogroup"] > div:nth-child(6) label[data-testid="stRadioOption"] > div::before {
  -webkit-mask-image: var(--fm-icon-qa);
  mask-image: var(--fm-icon-qa);
}
[data-testid="stSidebar"] label[data-testid="stRadioOption"] p {
  color: inherit;
  font-size: 14px;
  font-weight: 500;
  line-height: 1.4;
}
[data-testid="stSidebar"] label[data-testid="stRadioOption"]:has(input:checked) p {
  color: var(--fm-ink);
  font-weight: 600;
}

.fm-side-card {
  margin: 10px 0;
  padding: 14px 16px;
  border: 1px solid var(--fm-line);
  border-radius: 16px;
  background: var(--fm-card);
  box-shadow: var(--fm-shadow-soft);
}
.fm-side-title {
  margin-bottom: 8px;
  font-family: var(--fm-mono);
  font-size: 10.5px;
  font-weight: 500;
  letter-spacing: 1.4px;
  color: var(--fm-text-4);
}
.fm-side-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin: 7px 0;
  font-size: 12.5px;
  color: var(--fm-text-3);
}
.fm-side-row b {
  color: var(--fm-text);
  font-family: var(--fm-mono);
  font-size: 11.5px;
  font-weight: 600;
}
.fm-profile {
  display: flex;
  align-items: center;
  gap: 11px;
  margin: 14px 0 2px;
  padding: 10px 12px;
  border: 1px solid var(--fm-line);
  border-radius: 16px;
  background: linear-gradient(135deg, #F2FBF6 0%, #FFFFFF 100%);
}
.fm-avatar {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 38px;
  height: 38px;
  flex: 0 0 38px;
  border-radius: 50%;
  background: linear-gradient(135deg, #6EE7B7, #10B981);
  color: #FFFFFF;
  font-size: 15px;
  font-weight: 700;
}
.fm-profile-name { font-size: 13px; font-weight: 600; color: var(--fm-ink); }
.fm-profile-sub {
  margin-top: 1px;
  font-family: var(--fm-mono);
  font-size: 10.5px;
  color: var(--fm-text-4);
}
.fm-dot {
  display: inline-block;
  width: 7px;
  height: 7px;
  border-radius: 50%;
  margin-right: 6px;
  background: #C7D2CB;
  box-shadow: none;
}
.fm-dot.ok { background: var(--fm-accent); box-shadow: 0 0 0 3px rgba(16, 185, 129, 0.15); }
.fm-dot.warn { background: #F59E0B; box-shadow: 0 0 0 3px rgba(245, 158, 11, 0.15); }
[data-testid="stSidebar"] [data-testid="stCaptionContainer"] {
  font-size: 11px;
  line-height: 1.6;
  color: var(--fm-text-4);
}

/* ---- page header ---- */
.fm-hero {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 20px;
  margin: 0 0 22px;
  padding: 0 0 18px;
  border: 0;
  border-bottom: 1px solid var(--fm-line-2);
  border-radius: 0;
  background: transparent;
}
.fm-hero::after { content: none; }
.fm-hero-main { min-width: 0; }
.fm-hero-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  justify-content: flex-end;
  padding-top: 2px;
}
.fm-qr-card {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 6px;
  padding: 8px 10px 9px;
  border-radius: 16px;
  background: #fff;
  border: 1px solid var(--fm-line-2);
  box-shadow: 0 8px 24px rgba(149, 157, 165, 0.12);
  text-decoration: none;
  transition: transform 0.18s ease, box-shadow 0.18s ease;
}
.fm-qr-card:hover {
  transform: translateY(-2px);
  box-shadow: 0 12px 28px rgba(149, 157, 165, 0.18);
}
.fm-qr-card img {
  width: 104px;
  height: 104px;
  display: block;
  border-radius: 8px;
  image-rendering: pixelated;
}
.fm-qr-card span {
  font-size: 11px;
  letter-spacing: 0.02em;
  color: var(--fm-text-3);
}
.fm-qr-fallback { max-width: 200px; padding: 10px 12px; }
.fm-qr-fallback b {
  font-size: 11px;
  font-weight: 600;
  word-break: break-all;
  color: var(--fm-text-2);
}
.fm-hero-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  color: var(--fm-accent);
}
.fm-hero-icon svg { width: 19px; height: 19px; display: block; }
.fm-eyebrow {
  font-family: var(--fm-mono);
  font-size: 11px;
  font-weight: 600;
  letter-spacing: 1.6px;
  text-transform: uppercase;
  color: var(--fm-accent-deep);
}
.fm-hero h1 {
  display: flex;
  align-items: center;
  gap: 10px;
  margin: 7px 0 6px;
  font-size: 22px;
  line-height: 1.3;
  font-weight: 700;
  letter-spacing: 0;
  color: var(--fm-ink);
}
.fm-hero p {
  max-width: 900px;
  margin: 0;
  color: var(--fm-text-3);
  font-size: 12.5px;
  line-height: 1.7;
}

.fm-section-label {
  margin: 22px 0 12px;
  font-family: var(--fm-mono);
  font-size: 10.5px;
  font-weight: 600;
  letter-spacing: 1.6px;
  text-transform: uppercase;
  color: var(--fm-accent-deep);
}
.fm-divider {
  height: 1px;
  margin: 20px 0;
  background: var(--fm-line);
}

.fm-chip {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 4px 11px;
  border-radius: 999px;
  border: 1px solid var(--fm-accent-line);
  background: var(--fm-accent-soft);
  color: #047857;
  font-family: "Noto Sans SC", var(--fm-mono);
  font-size: 12px;
  font-weight: 500;
  letter-spacing: 0;
  white-space: nowrap;
}
.fm-chip.warn {
  color: var(--fm-warn);
  border-color: var(--fm-warn-line);
  background: var(--fm-warn-soft);
}
.fm-chip.bad {
  color: var(--fm-danger);
  border-color: var(--fm-danger-line);
  background: var(--fm-danger-soft);
}

/* ---- live status bar ---- */
.fm-livebar {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
  margin: 2px 0 16px;
}
.fm-status-pill {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  padding: 6px 13px;
  border: 1px solid var(--fm-line-2);
  border-radius: 999px;
  background: var(--fm-card);
  color: var(--fm-text-3);
  font-family: var(--fm-mono);
  font-size: 12px;
  font-weight: 500;
  letter-spacing: 0;
  box-shadow: var(--fm-shadow-soft);
}
.fm-status-pill .dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: currentColor;
}
.fm-status-pill.ok {
  color: var(--fm-accent-deep);
  border-color: var(--fm-accent-line);
  background: var(--fm-mint);
}
.fm-status-pill.ok .dot { background: var(--fm-accent); box-shadow: 0 0 0 3px rgba(16, 185, 129, 0.16); }
.fm-status-pill.warn {
  color: var(--fm-warn);
  border-color: var(--fm-warn-line);
  background: #FFFBEB;
}
.fm-status-pill.warn .dot { background: #F59E0B; box-shadow: 0 0 0 3px rgba(245, 158, 11, 0.16); }
.fm-status-pill.bad {
  color: var(--fm-danger);
  border-color: var(--fm-danger-line);
  background: #FEF2F2;
}
.fm-status-pill.bad .dot { background: #EF4444; box-shadow: 0 0 0 3px rgba(239, 68, 68, 0.16); }
.fm-livebar-meta {
  display: flex;
  gap: 24px;
  margin-left: auto;
}
.fm-livebar-meta div {
  font-family: var(--fm-mono);
  font-size: 10.5px;
  letter-spacing: 0.6px;
  color: var(--fm-text-4);
}
.fm-livebar-meta b {
  display: block;
  margin-top: 3px;
  font-size: 12.5px;
  font-weight: 600;
  letter-spacing: 0;
  color: var(--fm-text);
}

/* ---- module / feature cards ---- */
.fm-feature {
  display: flex;
  flex-direction: column;
  height: 100%;
  min-height: 212px;
  padding: 20px;
  border: 1px solid var(--fm-line);
  border-radius: var(--fm-radius);
  background: var(--fm-card);
  box-shadow: var(--fm-shadow);
}
.fm-feature-top {
  display: flex;
  align-items: flex-start;
  gap: 12px;
}
.fm-feature-icon {
  display: grid;
  place-items: center;
  width: 46px;
  height: 46px;
  flex-shrink: 0;
  border: 1px solid var(--fm-accent-line);
  border-radius: 14px;
  background: var(--fm-mint);
  color: var(--fm-accent-deep);
  font-size: 20px;
}
.fm-feature-icon svg { width: 22px; height: 22px; }
.fm-feature-icon.info {
  color: var(--fm-info);
  background: var(--fm-info-soft);
  border-color: #DBEAFE;
}
.fm-feature-icon.purple {
  color: var(--fm-purple);
  background: var(--fm-purple-soft);
  border-color: #EDE9FE;
}
.fm-feature-kicker {
  font-family: var(--fm-mono);
  font-size: 10.5px;
  font-weight: 500;
  letter-spacing: 1.2px;
  color: var(--fm-text-4);
}
.fm-feature-title {
  margin-top: 4px;
  color: #1F2937;
  font-size: 15px;
  font-weight: 600;
  line-height: 1.35;
}
.fm-feature-pill {
  margin-left: auto;
  padding: 4px 10px;
  border: 1px solid var(--fm-accent-line);
  border-radius: 999px;
  background: var(--fm-accent-soft);
  color: #047857;
  font-size: 12px;
  font-weight: 500;
  white-space: nowrap;
}
.fm-feature-pill.off {
  color: var(--fm-text-3);
  border-color: var(--fm-line-2);
  background: #F3F4F6;
}
.fm-feature-value {
  display: flex;
  align-items: baseline;
  gap: 4px;
  margin: 16px 0 4px;
  color: var(--fm-accent-deep);
  font-family: var(--fm-mono);
  font-size: 30px;
  font-weight: 600;
  letter-spacing: -0.5px;
  font-variant-numeric: tabular-nums;
}
.fm-feature-value span {
  font-family: "Noto Sans SC", sans-serif;
  font-size: 13px;
  font-weight: 400;
  color: var(--fm-text-4);
}
.fm-feature-rows {
  display: grid;
  gap: 10px;
  margin-top: auto;
  padding-top: 14px;
  border-top: 1px solid var(--fm-line);
}
.fm-feature-row {
  display: flex;
  justify-content: space-between;
  gap: 8px;
  font-size: 13px;
  color: var(--fm-text-3);
}
.fm-feature-row b {
  color: var(--fm-text);
  font-family: var(--fm-mono);
  font-size: 13px;
  font-weight: 600;
}

/* ---- verdict card ---- */
.fm-card {
  padding: 20px;
  border: 1px solid var(--fm-line);
  border-radius: var(--fm-radius);
  background: var(--fm-card);
  box-shadow: var(--fm-shadow);
}
.fm-card-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
  margin-bottom: 16px;
}
.fm-card-head-main {
  display: flex;
  align-items: flex-start;
  gap: 10px;
}
.fm-card-icon {
  display: inline-flex;
  color: var(--fm-accent);
  padding-top: 2px;
}
.fm-card-icon svg { width: 18px; height: 18px; }
.fm-card-kicker {
  font-family: var(--fm-mono);
  font-size: 10.5px;
  font-weight: 500;
  letter-spacing: 1.4px;
  color: var(--fm-text-4);
}
.fm-card-title {
  margin-top: 4px;
  color: #1F2937;
  font-size: 15px;
  font-weight: 600;
  line-height: 1.35;
}
.fm-verdict-score {
  display: flex;
  align-items: baseline;
  gap: 6px;
  margin-top: 12px;
  color: var(--fm-accent-deep);
  font-family: var(--fm-mono);
  font-size: 30px;
  font-weight: 600;
  letter-spacing: -0.5px;
  font-variant-numeric: tabular-nums;
}
.fm-verdict-score span {
  color: var(--fm-text-4);
  font-family: "Noto Sans SC", sans-serif;
  font-size: 13px;
  font-weight: 400;
}
.fm-bar {
  height: 8px;
  margin: 10px 0 7px;
  border-radius: 999px;
  background: #E9F3EE;
  overflow: hidden;
}
.fm-bar i {
  display: block;
  height: 100%;
  border-radius: 999px;
  background: linear-gradient(90deg, var(--fm-accent-2), var(--fm-accent));
}
.fm-bar-note {
  display: flex;
  justify-content: space-between;
  font-family: var(--fm-mono);
  font-size: 11px;
  color: var(--fm-text-4);
}
.fm-verify {
  margin-top: 16px;
  padding: 16px;
  border: 1px solid var(--fm-accent-line);
  border-radius: 14px;
  background: var(--fm-mint);
}
.fm-verify-head {
  display: flex;
  align-items: center;
  gap: 12px;
  color: #047857;
  font-size: 17px;
  font-weight: 700;
  line-height: 1.35;
}
.fm-verify-check {
  display: grid;
  place-items: center;
  width: 30px;
  height: 30px;
  flex-shrink: 0;
  border: 1px solid #6EE7B7;
  border-radius: 50%;
  background: #FFFFFF;
  color: var(--fm-accent-deep);
  font-size: 14px;
  font-weight: 600;
}
.fm-verify p {
  margin: 8px 0 0;
  color: var(--fm-text-2);
  font-size: 12px;
  line-height: 1.6;
}
.fm-verify.warn {
  border-color: var(--fm-warn-line);
  background: #FFFBEB;
}
.fm-verify.warn .fm-verify-head { color: var(--fm-warn); }
.fm-verify.warn .fm-verify-check {
  border-color: #FCD34D;
  background: #FFFFFF;
  color: var(--fm-warn);
}
.fm-verify.idle {
  border-color: var(--fm-line-2);
  background: #F7FAF8;
}
.fm-verify.idle .fm-verify-head { color: var(--fm-text-3); }
.fm-verify.idle .fm-verify-check {
  border-color: var(--fm-line-2);
  background: #FFFFFF;
  color: var(--fm-text-4);
}
.fm-tags {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 12px;
}
.fm-tag {
  padding: 4px 10px;
  border: 1px solid transparent;
  border-radius: 999px;
  background: #F3F4F6;
  color: var(--fm-text-3);
  font-size: 12px;
  font-weight: 500;
}
.fm-verify .fm-tag {
  border-color: var(--fm-accent-line);
  background: #FFFFFF;
  color: #047857;
}

/* ---- event stream ---- */
.fm-stream {
  overflow: hidden;
  border: 1px solid var(--fm-line);
  border-radius: var(--fm-radius);
  background: var(--fm-card);
  box-shadow: var(--fm-shadow);
}
.fm-stream-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 18px 20px 14px;
  border-bottom: 1px solid var(--fm-line);
  color: var(--fm-ink);
}
.fm-stream-title {
  display: flex;
  align-items: center;
  gap: 10px;
  font-size: 15px;
  font-weight: 600;
}
.fm-stream-title svg { width: 18px; height: 18px; color: var(--fm-accent); }
.fm-stream-head span:last-child {
  font-family: var(--fm-mono);
  font-size: 10.5px;
  font-weight: 500;
  letter-spacing: 1.2px;
  color: var(--fm-text-4);
}
.fm-stream-row {
  display: grid;
  grid-template-columns: 72px 72px minmax(0, 1fr) auto;
  gap: 14px;
  align-items: center;
  padding: 12px 20px;
  border-bottom: 1px solid var(--fm-line);
  font-size: 13px;
}
.fm-stream-row:last-child { border-bottom: 0; }
.fm-stream-time {
  color: var(--fm-text-4);
  font-family: var(--fm-mono);
  font-size: 12px;
}
.fm-stream-kind {
  justify-self: start;
  padding: 4px 9px;
  border: 1px solid transparent;
  border-radius: 999px;
  background: #F3F4F6;
  color: var(--fm-text-3);
  font-size: 12px;
  font-weight: 500;
}
.fm-stream-kind.bad {
  color: var(--fm-danger);
  background: var(--fm-danger-soft);
}
.fm-stream-kind.warn {
  color: var(--fm-warn);
  background: var(--fm-warn-soft);
}
.fm-stream-kind.info {
  color: #6D28D9;
  background: var(--fm-purple-soft);
}
.fm-stream-desc {
  overflow: hidden;
  color: var(--fm-text-2);
  text-overflow: ellipsis;
  white-space: nowrap;
}
.fm-stream-dur {
  color: var(--fm-text-4);
  font-family: var(--fm-mono);
  font-size: 12px;
}
.fm-stream-empty {
  padding: 22px 20px;
  color: var(--fm-text-4);
  font-size: 13px;
}

/* ---- timeline strip ---- */
.fm-timeline {
  display: flex;
  height: 14px;
  border-radius: 6px;
  overflow: hidden;
  background: #EDF4F0;
  border: 1px solid var(--fm-line-2);
}
.fm-timeline span {
  display: block;
  height: 100%;
  min-width: 1px;
  transition: opacity 0.15s ease;
}
.fm-timeline span:hover { opacity: 0.75; }
.fm-timeline-legend {
  display: flex;
  flex-wrap: wrap;
  gap: 10px 18px;
  margin-top: 10px;
}
.fm-legend-item {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  color: var(--fm-text-3);
  font-size: 11.5px;
  font-family: "Noto Sans SC", var(--fm-mono);
}
.fm-legend-item i {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  display: inline-block;
}

/* ---- controls ---- */
.stButton > button,
.stDownloadButton > button,
[data-testid="stPopoverButton"],
[data-testid="stBaseButton-secondary"],
[data-testid="stBaseButton-primary"],
[data-testid="stBaseButton-secondaryFormSubmit"],
[data-testid="stBaseButton-primaryFormSubmit"] {
  min-height: 42px;
  padding: 0.55rem 1.15rem;
  border-radius: 12px;
  border: 1px solid var(--fm-line-2);
  background: #FFFFFF;
  color: var(--fm-text);
  font-size: 13.5px;
  font-weight: 600;
  box-shadow: var(--fm-shadow-soft);
  transition: transform 0.18s ease, box-shadow 0.18s ease, background 0.18s ease,
    border-color 0.18s ease, color 0.18s ease;
}
.stButton > button p,
.stDownloadButton > button p {
  font-size: 13.5px;
  font-weight: 600;
}
.stButton > button:hover,
.stDownloadButton > button:hover,
[data-testid="stPopoverButton"]:hover,
[data-testid="stBaseButton-secondary"]:hover,
[data-testid="stBaseButton-secondaryFormSubmit"]:hover {
  transform: translateY(-2px) scale(1.01);
  border-color: var(--fm-accent-line);
  background: var(--fm-mint-2);
  color: #047857;
  box-shadow: var(--fm-shadow-hover);
}
button[kind="primary"],
button[kind="primaryFormSubmit"],
[data-testid="stBaseButton-primary"],
[data-testid="stBaseButton-primaryFormSubmit"] {
  background: linear-gradient(135deg, #34D399, #10B981) !important;
  color: #FFFFFF !important;
  border: 1px solid transparent !important;
  box-shadow: 0 6px 18px rgba(16, 185, 129, 0.28) !important;
}
button[kind="primary"] p,
button[kind="primaryFormSubmit"] p,
[data-testid="stBaseButton-primary"] p,
[data-testid="stBaseButton-primaryFormSubmit"] p {
  color: #FFFFFF !important;
  font-weight: 600;
}
button[kind="primary"]:hover,
button[kind="primaryFormSubmit"]:hover,
[data-testid="stBaseButton-primary"]:hover,
[data-testid="stBaseButton-primaryFormSubmit"]:hover {
  background: linear-gradient(135deg, #3EE4A6, #12C58A) !important;
  transform: translateY(-2px) scale(1.02);
  box-shadow: 0 14px 30px rgba(16, 185, 129, 0.38) !important;
}

[data-baseweb="input"],
[data-testid="stTextInput"] > div > div,
[data-testid="stNumberInput"] > div > div {
  background-color: #FFFFFF !important;
  border: 1px solid var(--fm-line-2) !important;
  border-radius: 999px !important;
  box-shadow: none;
  transition: border-color 0.16s ease, box-shadow 0.16s ease;
}
[data-baseweb="input"]:focus-within,
[data-testid="stTextInput"] > div > div:focus-within,
[data-testid="stNumberInput"] > div > div:focus-within {
  border-color: #6EE7B7 !important;
  box-shadow: 0 0 0 4px rgba(16, 185, 129, 0.14) !important;
}
[data-baseweb="textarea"],
[data-baseweb="select"] > div {
  background-color: #FFFFFF !important;
  border: 1px solid var(--fm-line-2) !important;
  border-radius: 16px !important;
  transition: border-color 0.16s ease, box-shadow 0.16s ease;
}
[data-baseweb="textarea"]:focus-within,
[data-baseweb="select"] > div:focus-within {
  border-color: #6EE7B7 !important;
  box-shadow: 0 0 0 4px rgba(16, 185, 129, 0.14) !important;
}
[data-baseweb="input"] input,
[data-baseweb="textarea"] textarea,
[data-testid="stTextInput"] input {
  color: var(--fm-text) !important;
  font-size: 13.5px !important;
  background: transparent !important;
}
[data-baseweb="popover"],
[data-baseweb="menu"] {
  background: #FFFFFF !important;
  border: 1px solid var(--fm-line) !important;
  border-radius: 14px !important;
  box-shadow: var(--fm-shadow) !important;
}

[data-testid="stFileUploaderDropzone"] {
  background: var(--fm-card-soft);
  border: 1.5px dashed #CBE6D9;
  border-radius: var(--fm-radius);
  padding: 1.3rem 1rem;
  box-shadow: var(--fm-shadow-soft);
  transition: border-color 0.16s ease, background 0.16s ease;
}
[data-testid="stFileUploaderDropzone"]:hover {
  border-color: #6EE7B7;
  background: var(--fm-mint-2);
}
[data-testid="stFileUploaderDropzoneInstructions"] div {
  color: var(--fm-text-3);
}
[data-testid="stImage"] img {
  border-radius: 16px;
  border: 1px solid var(--fm-line);
  box-shadow: var(--fm-shadow-soft);
}

/* ---- metrics ---- */
[data-testid="stMetric"] {
  background: var(--fm-card);
  border: 1px solid var(--fm-line);
  border-radius: var(--fm-radius);
  padding: 20px;
  box-shadow: var(--fm-shadow);
}
[data-testid="stMetricLabel"] {
  color: var(--fm-text-3);
  font-size: 12.5px;
  font-weight: 500;
}
[data-testid="stMetricValue"] {
  color: var(--fm-accent-deep);
  font-family: var(--fm-mono);
  font-size: 32px;
  font-weight: 700;
  letter-spacing: -0.5px;
  font-variant-numeric: tabular-nums;
}
[data-testid="stMetricDelta"] {
  color: var(--fm-text-4);
  font-family: var(--fm-mono);
  font-size: 12px;
}

/* ---- charts ---- */
[data-testid="stVegaLiteChart"],
[data-testid="stArrowVegaLiteChart"],
[data-testid="stAltairChart"] {
  background: var(--fm-card);
  border: 1px solid var(--fm-line);
  border-radius: var(--fm-radius);
  padding: 14px 16px 8px;
  box-shadow: var(--fm-shadow);
}

/* ---- chat ---- */
[data-testid="stChatMessage"] {
  background: var(--fm-card);
  border: 1px solid var(--fm-line);
  border-radius: var(--fm-radius);
  padding: 18px 20px;
  margin-bottom: 12px;
  box-shadow: var(--fm-shadow-soft);
}
[data-testid="stChatMessage"] p {
  color: var(--fm-text);
  font-size: 14px;
  line-height: 1.7;
}
[data-testid="stChatInput"] {
  background: #FFFFFF;
  border: 1px solid var(--fm-line-2);
  border-radius: 999px;
  box-shadow: var(--fm-shadow-soft);
  padding-left: 8px;
  transition: border-color 0.16s ease, box-shadow 0.16s ease;
}
[data-testid="stChatInput"]:focus-within {
  border-color: #6EE7B7;
  box-shadow: 0 0 0 4px rgba(16, 185, 129, 0.14), var(--fm-shadow-soft);
}
[data-testid="stChatInput"] textarea {
  color: var(--fm-text) !important;
  background: transparent !important;
  font-size: 14px !important;
}
/* 新版 Streamlit 的 chat/select 是 React Aria 组件，不认 data-baseweb，
   且会跟随用户开关的深色主题变黑；这里统一强制成暖浅色。 */
[data-testid="stChatInput"] > div {
  background-color: #FFFFFF !important;
}
[data-testid="stChatInput"] textarea::placeholder {
  color: #9CA3AF !important;
}
[data-testid="stChatInputSubmitButton"] {
  background: #E7F7F0 !important;
  color: #059669 !important;
}
[data-testid="stChatInputSubmitButton"]:hover:not(:disabled) {
  background: #D3F2E4 !important;
}
[data-testid="stChatInputSubmitButton"]:disabled {
  opacity: 0.55;
}
[data-testid="stSelectbox"] [role="group"] {
  background-color: #FFFFFF !important;
  border: 1px solid var(--fm-line-2) !important;
  border-radius: 12px !important;
  transition: border-color 0.16s ease, box-shadow 0.16s ease;
}
[data-testid="stSelectbox"] [role="group"]:focus-within {
  border-color: #6EE7B7 !important;
  box-shadow: 0 0 0 4px rgba(16, 185, 129, 0.14) !important;
}
[data-testid="stSelectbox"] input[role="combobox"] {
  color: var(--fm-text) !important;
}
[data-testid="stSelectbox"] input[role="combobox"]::placeholder {
  color: #9CA3AF !important;
}
[data-testid="stSelectbox"] button {
  color: #6B7280 !important;
  background: transparent !important;
}
[data-testid="stSelectboxVirtualDropdown"] {
  background: #FFFFFF !important;
  border: 1px solid var(--fm-line) !important;
  border-radius: 12px !important;
  box-shadow: var(--fm-shadow) !important;
}
[data-testid="stSelectboxVirtualDropdown"] [role="option"] {
  color: var(--fm-text) !important;
}
[data-testid="stSelectboxVirtualDropdown"] [role="option"]:hover,
[data-testid="stSelectboxVirtualDropdown"] [role="option"][data-focused],
[data-testid="stSelectboxVirtualDropdown"] [role="option"][data-selected] {
  background: var(--fm-mint-2) !important;
  color: #047857 !important;
}

/* ---- expander ---- */
[data-testid="stExpander"] details {
  background: var(--fm-card);
  border: 1px solid var(--fm-line);
  border-radius: 16px;
  box-shadow: var(--fm-shadow-soft);
}
[data-testid="stExpander"] summary {
  color: var(--fm-text);
  font-size: 14px;
  font-weight: 500;
}
[data-testid="stExpander"] summary:hover { color: #047857; }
[data-testid="stExpander"] summary svg { color: var(--fm-accent); }
[data-testid="stExpander"] [data-testid="stExpanderDetails"] {
  border-top: 1px solid var(--fm-line);
}

/* ---- alerts / status ---- */
[data-testid="stAlert"] {
  background: var(--fm-card);
  border: 1px solid var(--fm-line);
  border-radius: 14px;
  color: var(--fm-text);
}
[data-testid="stAlertContainer"] {
  background: #FFFFFF !important;
  border: 1px solid var(--fm-line-2) !important;
  border-radius: 14px !important;
  box-shadow: var(--fm-shadow-soft);
}
[data-testid="stAlertContainer"] [data-testid="stMarkdownContainer"] p {
  font-size: 13px;
}
[data-testid="stAlertContainer"]:has([data-testid="stAlertContentWarning"]) {
  background: #FFFBEB !important;
  border-color: var(--fm-warn-line) !important;
}
[data-testid="stAlertContainer"]:has([data-testid="stAlertContentWarning"]) [data-testid="stMarkdownContainer"] p {
  color: var(--fm-warn) !important;
}
[data-testid="stAlertContainer"]:has([data-testid="stAlertContentWarning"]) svg {
  color: #D97706 !important;
}
[data-testid="stAlertContainer"]:has([data-testid="stAlertContentInfo"]) {
  background: var(--fm-mint) !important;
  border-color: var(--fm-accent-line) !important;
}
[data-testid="stAlertContainer"]:has([data-testid="stAlertContentInfo"]) [data-testid="stMarkdownContainer"] p {
  color: #047857 !important;
}
[data-testid="stAlertContainer"]:has([data-testid="stAlertContentInfo"]) svg {
  color: var(--fm-accent-deep) !important;
}
[data-testid="stAlertContainer"]:has([data-testid="stAlertContentSuccess"]) {
  background: var(--fm-mint) !important;
  border-color: var(--fm-accent-line) !important;
}
[data-testid="stAlertContainer"]:has([data-testid="stAlertContentSuccess"]) [data-testid="stMarkdownContainer"] p {
  color: #047857 !important;
}
[data-testid="stAlertContainer"]:has([data-testid="stAlertContentError"]) {
  background: #FEF2F2 !important;
  border-color: var(--fm-danger-line) !important;
}
[data-testid="stAlertContainer"]:has([data-testid="stAlertContentError"]) [data-testid="stMarkdownContainer"] p {
  color: var(--fm-danger) !important;
}
[data-testid="stStatusWidget"] {
  background: var(--fm-card);
  border: 1px solid var(--fm-line);
  border-radius: 16px;
  box-shadow: var(--fm-shadow-soft);
}
[data-testid="stProgress"] > div > div > div {
  background: linear-gradient(90deg, var(--fm-accent-2), var(--fm-accent));
}

/* ---- widget labels ---- */
[data-testid="stWidgetLabel"] p,
[data-testid="stToggle"] label p,
[data-testid="stSelectbox"] label p,
[data-testid="stFileUploader"] label p,
[data-testid="stCameraInput"] label p {
  color: var(--fm-text-2);
  font-size: 13px;
  font-weight: 500;
}

/* ---- markdown content ---- */
.stMarkdown :where(p, li) {
  color: var(--fm-text);
  font-size: 14px;
  line-height: 1.7;
}
.stMarkdown h1,
.stMarkdown h2,
.stMarkdown h3 {
  color: var(--fm-ink);
  font-weight: 700;
  letter-spacing: 0;
}
.stMarkdown h1 { font-size: 21px; }
.stMarkdown h2 { font-size: 18px; margin-top: 18px; }
.stMarkdown h3 { font-size: 15.5px; }
.stMarkdown a { color: var(--fm-accent-deep); }
.stMarkdown strong { color: #1F2937; }
.stMarkdown code {
  color: #047857 !important;
  background: var(--fm-mint) !important;
  border: 1px solid var(--fm-accent-line);
  border-radius: 6px;
  padding: 0.08rem 0.32rem;
  font-size: 12.5px;
}
.stMarkdown pre {
  background: #F8FBF9 !important;
  border: 1px solid var(--fm-line-2);
  border-radius: 14px;
}
.stMarkdown pre code {
  border: 0;
  background: transparent !important;
}
.stMarkdown blockquote {
  border-left: 3px solid var(--fm-accent-line);
  background: var(--fm-mint-2);
  border-radius: 0 12px 12px 0;
}
.stMarkdown table {
  width: 100%;
  display: table;
  border-collapse: separate;
  border-spacing: 0;
  overflow: hidden;
  background: var(--fm-card);
  border: 1px solid var(--fm-line);
  border-radius: 14px;
  box-shadow: var(--fm-shadow-soft);
  font-size: 13px;
}
.stMarkdown thead tr { background: #F3F8F5; }
.stMarkdown th {
  padding: 10px 12px;
  border-bottom: 1px solid var(--fm-line);
  color: var(--fm-text-3);
  font-size: 12px;
  font-weight: 600;
  text-align: left;
  letter-spacing: 0;
}
.stMarkdown td {
  padding: 12px;
  border-bottom: 1px solid var(--fm-line);
  color: var(--fm-text);
  font-family: var(--fm-mono);
  font-size: 12.5px;
  vertical-align: top;
}
.stMarkdown td:first-child { font-family: "Noto Sans SC", sans-serif; }
.stMarkdown tbody tr:last-child td { border-bottom: 0; }
.stMarkdown tbody tr:hover { background: #F7FCF9; }
[data-testid="stCaptionContainer"] {
  color: var(--fm-text-4);
  font-size: 12px;
}

::-webkit-scrollbar { width: 10px; height: 10px; }
::-webkit-scrollbar-track { background: transparent; }
::-webkit-scrollbar-thumb {
  background: #D3E4DB;
  border-radius: 8px;
  border: 2px solid transparent;
  background-clip: content-box;
}
::-webkit-scrollbar-thumb:hover { background: #B7D6C8; background-clip: content-box; }

/* ---- home ---- */
.fm-home-hello {
  font-size: 25px;
  font-weight: 800;
  letter-spacing: -0.2px;
  color: var(--fm-ink);
  line-height: 1.3;
}
.fm-home-sub { margin-top: 3px; font-size: 13px; color: var(--fm-text-3); }
.st-key-fm_hero {
  position: relative;
  margin-top: 16px;
  padding: 30px 34px;
  border: 1px solid #DCF2E6;
  border-radius: 26px;
  background: linear-gradient(118deg, #E7F9F0 0%, #F2FBF6 52%, #FDF9EE 100%);
  box-shadow: var(--fm-shadow-soft);
  overflow: hidden;
}
.st-key-fm_hero > div { position: relative; z-index: 1; }
.st-key-fm_hero::before {
  content: "";
  position: absolute;
  top: 50%;
  left: -70px;
  width: 210px;
  height: 210px;
  border-radius: 50%;
  background: rgba(251, 191, 36, 0.12);
  transform: translateY(-50%);
}
.fm-home-badge {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  padding: 6px 12px;
  border: 1px solid #D6F2E4;
  border-radius: 999px;
  background: #FFFFFF;
  font-size: 12px;
  font-weight: 500;
  color: var(--fm-accent-deep);
  box-shadow: 0 2px 8px rgba(16, 185, 129, 0.08);
}
.fm-home-badge svg { width: 14px; height: 14px; }
.fm-home-title {
  margin: 14px 0 10px;
  font-size: 30px;
  font-weight: 800;
  line-height: 1.38;
  letter-spacing: -0.3px;
  color: var(--fm-ink);
}
.fm-home-title span { color: var(--fm-accent); }
.fm-home-desc {
  max-width: 440px;
  margin-bottom: 16px;
  font-size: 13.5px;
  line-height: 1.75;
  color: var(--fm-text-2);
}
.st-key-fm_hero .stButton button {
  width: auto;
  padding: 0.6rem 1.5rem;
  border-radius: 999px;
  font-size: 13.5px;
}
.fm-home-art svg { display: block; width: 100%; max-width: 228px; margin: 0 auto; }
.fm-bot { animation: fmFloat 5s ease-in-out infinite; }
.fm-sparkle { animation: fmPulse 3.8s ease-in-out infinite; }
@keyframes fmFloat {
  0%, 100% { transform: translateY(0); }
  50% { transform: translateY(-6px); }
}
@keyframes fmPulse {
  0%, 100% { opacity: 1; }
  50% { opacity: 0.5; }
}
.st-key-fm_files_window {
  margin-top: 18px;
  padding: 22px 22px 16px;
  border: 1px solid var(--fm-line);
  border-radius: 24px;
  background: var(--fm-card);
  box-shadow: var(--fm-shadow);
}
.fm-files-head { padding-bottom: 4px; }
.fm-files-title { font-size: 20px; font-weight: 800; color: var(--fm-ink); line-height: 1.3; }
.fm-files-sub {
  margin-top: 4px;
  font-size: 12.5px;
  line-height: 1.6;
  color: var(--fm-text-3);
}
.st-key-fm_files_window [data-testid="stPopover"] button {
  border-radius: 999px;
  font-size: 12.5px;
}
[class*="st-key-fm_fcard_"] {
  padding: 16px 16px 12px;
  margin-bottom: 14px;
  border: 1px solid var(--fm-line);
  border-radius: 20px;
  background: var(--fm-card-soft);
  box-shadow: var(--fm-shadow-soft);
}
.fm-folder-top { display: flex; align-items: flex-start; gap: 12px; }
.fm-folder-badge {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 44px;
  height: 44px;
  flex: 0 0 44px;
  border-radius: 14px;
}
.fm-folder-icon svg { display: block; width: 21px; height: 21px; }
.fm-folder-name {
  font-size: 15px;
  font-weight: 700;
  line-height: 1.45;
  color: var(--fm-ink);
  word-break: break-all;
}
.fm-folder-meta { margin-top: 3px; font-size: 11.5px; line-height: 1.5; color: var(--fm-text-3); }
.fm-folder-note {
  display: flex;
  align-items: center;
  min-height: 40px;
  margin: 12px 0 10px;
  padding: 9px 12px;
  border-radius: 12px;
  background: #F2F8F5;
  font-size: 12px;
  line-height: 1.5;
  color: var(--fm-text-2);
}
[class*="st-key-fm_fcard_"] .stButton button {
  padding: 0.42rem 0;
  border-radius: 10px;
  font-size: 12.5px;
}
.fm-empty-files {
  margin-top: 10px;
  padding: 34px 20px;
  border: 1px dashed #CDE8DA;
  border-radius: 20px;
  background: var(--fm-card-soft);
  text-align: center;
}
.fm-empty-icon svg { width: 34px; height: 34px; color: var(--fm-accent); }
.fm-empty-title { margin-top: 10px; font-size: 14px; font-weight: 600; color: var(--fm-text); }
.fm-empty-sub { margin-top: 4px; font-size: 12.5px; color: var(--fm-text-3); }
.st-key-fm_folder_page {
  margin-top: 8px;
  padding: 18px 20px 12px;
  border: 1px solid var(--fm-line);
  border-radius: 24px;
  background: var(--fm-card);
  box-shadow: var(--fm-shadow);
}
.fm-folder-detail-head { display: flex; align-items: center; gap: 14px; margin: 16px 0 6px; }
.fm-folder-detail-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 48px;
  height: 48px;
  flex: 0 0 48px;
  border-radius: 15px;
  background: var(--fm-mint);
  border: 1px solid #D6F2E4;
}
.fm-folder-detail-icon svg { width: 23px; height: 23px; }
.fm-folder-detail-title { font-size: 20px; font-weight: 800; color: var(--fm-ink); line-height: 1.35; }
.fm-folder-detail-sub { margin-top: 3px; font-size: 12px; color: var(--fm-text-3); }
.fm-file-row { display: flex; flex-direction: column; gap: 2px; padding: 6px 2px; }
.fm-file-name { font-size: 13px; font-weight: 600; color: var(--fm-text); word-break: break-all; }
.fm-file-meta { font-size: 11.5px; color: var(--fm-text-4); }
[data-baseweb="tab-list"] {
  gap: 4px;
  padding: 4px;
  border-radius: 12px;
  background: #F2F8F5;
}
[data-baseweb="tab"] {
  padding: 6px 14px;
  border-radius: 9px;
  font-size: 13px;
}
[data-baseweb="tab"][aria-selected="true"] {
  background: #FFFFFF;
  box-shadow: 0 2px 8px rgba(149, 157, 165, 0.12);
}
[data-baseweb="tab-highlight"],
[data-baseweb="tab-border"] { display: none; }

@media (max-width: 720px) {
  .block-container { padding: 2.8rem 0.9rem 6rem; }
  .st-key-fm_hero { padding: 22px 20px; border-radius: 22px; }
  .fm-home-title { font-size: 23px; }
  .fm-home-art { margin-top: 6px; }
  .fm-home-art svg { max-width: 178px; }
  .fm-hero {
    flex-direction: column;
    gap: 12px;
    padding: 0 0 16px;
  }
  .fm-hero-meta { justify-content: flex-start; }
  .fm-qr-card { display: none; }
  .fm-hero h1 { font-size: 19px; }
  .fm-feature { min-height: 0; padding: 16px; }
  .fm-card, .fm-stream-head, .fm-stream-row { padding-left: 16px; padding-right: 16px; }
  .fm-stream-row {
    grid-template-columns: 62px 66px minmax(0, 1fr) auto;
    gap: 10px;
    font-size: 12px;
  }
  [data-testid="stVegaLiteChart"],
  [data-testid="stArrowVegaLiteChart"],
  [data-testid="stAltairChart"] { padding: 8px 8px 4px; }
}
</style>
"""


st.set_page_config(
    page_title=f"FocusMate · {tr('AI 伴学', 'AI Study')}",
    page_icon=str(BASE_DIR / "favicon.png"),
    layout="centered",
    initial_sidebar_state="expanded",
)

st.markdown(CSS, unsafe_allow_html=True)


NAV_LABELS_EN = {
    NAV_HOME: "Home",
    NAV_FOCUS: "Focus Guard",
    NAV_MISTAKE: "Mistake Rebuild",
    NAV_NOTES: "Smart Notes",
    NAV_FEYNMAN: "Feynman Drill",
    NAV_QA: "Free Q&A",
}


def _profile_markup() -> str:
    name = str(st.session_state.get("fm_user_name") or tr("同学", "there")).strip() or tr(
        "同学", "there"
    )
    active_days = {
        str(session.get("created_at", ""))[:10] for session in list_focus_sessions(limit=None)
    }
    active_days |= {str(item.get("created_at", ""))[:10] for item in list_mistakes()}
    active_days.discard("")
    if active_days:
        streak = tr(f"坚持 {len(active_days)} 天", f"{len(active_days)}-day streak")
    else:
        streak = tr("今天开始", "Start today")
    level = 1 + (mistake_stats()["total"] + focus_session_count()) // 5
    initial = html.escape(name[:1] or tr("学", "S"))
    return f"""
    <div class="fm-profile">
      <div class="fm-avatar">{initial}</div>
      <div>
        <div class="fm-profile-name">{html.escape(name)}</div>
        <div class="fm-profile-sub">LV.{level} · {html.escape(streak)}</div>
      </div>
    </div>
    """


def _sync_mobile_upload() -> None:
    latest = get_latest_mobile_upload()
    stamp = (latest or {}).get("saved_at", "")
    seen = st.session_state.get("_mobile_sync_seen")
    if seen is None:
        st.session_state["_mobile_sync_seen"] = stamp
        return
    if not latest or not stamp or stamp == seen:
        return
    st.session_state["_mobile_sync_seen"] = stamp
    st.session_state["_mobile_sync_pending"] = latest
    st.session_state["_mobile_sync_toast"] = True
    st.session_state["_pending_page"] = NAV_MISTAKE
    st.rerun(scope="app")


@st.fragment(run_every=3.0)
def _mobile_sync_watcher() -> None:
    # 用 fragment 轮询手机上传，避免整页定时重跑打断流式回答
    _sync_mobile_upload()


def _sidebar() -> str:
    with st.sidebar:
        st.markdown(
            """
            <div class="fm-brand">
              <div class="fm-logo">
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
                  <circle cx="12" cy="12" r="3.2"/>
                  <circle cx="12" cy="12" r="7.5" opacity=".5"/>
                  <path d="M12 1.5v3M12 19.5v3M1.5 12h3M19.5 12h3"/>
                </svg>
              </div>
              <div>
                <div class="fm-brand-name">FocusMate</div>
                <div class="fm-brand-sub">AI STUDY GUARD</div>
              </div>
            </div>
            """,
            unsafe_allow_html=True,
        )
        st.markdown(_profile_markup(), unsafe_allow_html=True)

        pending = st.session_state.pop("_pending_page", None)
        if pending in NAV_ITEMS:
            st.session_state["nav"] = pending

        nav = st.radio(
            tr("导航", "Navigation"),
            NAV_ITEMS,
            key="nav",
            label_visibility="collapsed",
            format_func=lambda item: NAV_LABELS_EN.get(item, item) if is_en() else item,
        )

        stats = mistake_stats()
        blind_spots = len(list_blind_spots())
        qwen_ready = bool(os.environ.get("QWEN_API_KEY", "").strip())
        deep_ready = bool(os.environ.get("DEEPSEEK_API_KEY", "").strip())

        st.markdown(
            f"""
            <div class="fm-side-card">
              <div class="fm-side-title">STUDY DATA</div>
              <div class="fm-side-row"><span>{tr("错题总数", "Mistakes")}</span><b>{stats['total']}</b></div>
              <div class="fm-side-row"><span>{tr("今日待复习", "Due today")}</span><b>{due_count()}</b></div>
              <div class="fm-side-row"><span>{tr("盲区档案", "Blind spots")}</span><b>{blind_spots}</b></div>
              <div class="fm-side-row"><span>{tr("专注记录", "Focus sessions")}</span><b>{focus_session_count()}</b></div>
            </div>
            <div class="fm-side-card">
              <div class="fm-side-title">SYSTEM STATUS</div>
              <div class="fm-side-row">
                <span><span class="fm-dot {'ok' if qwen_ready else 'warn'}"></span>Qwen-VL-Max</span>
                <b>{'READY' if qwen_ready else 'NO KEY'}</b>
              </div>
              <div class="fm-side-row">
                <span><span class="fm-dot {'ok' if deep_ready else 'warn'}"></span>DeepSeek</span>
                <b>{'READY' if deep_ready else 'NO KEY'}</b>
              </div>
              <div class="fm-side-row">
                <span><span class="fm-dot ok"></span>Local Storage</span>
                <b>DATA/USERS</b>
              </div>
            </div>
            """,
            unsafe_allow_html=True,
        )

        if st.button(
            tr("退出登录", "Log out"),
            icon=":material/logout:",
            use_container_width=True,
            key="fm_logout",
        ):
            auth.logout()
            st.rerun()

        st.caption(tr("数据按账号隔离，保存在本机 data/users/ 中。",
                      "Data is isolated per account under local data/users/."))
        st.caption(tr(f"{APP_NAME} v{VERSION} · 为专注而战",
                      f"{APP_NAME} v{VERSION} · built for deep focus"))
    return nav


def main() -> None:
    if st.query_params.get("mobile"):
        mobile_module.render()
        return
    if not auth.ensure_authenticated():
        return
    # 桌面端一律按登录账号取数据，清掉手机页可能残留的覆盖值
    from utils.user_context import set_user_override

    set_user_override("")
    _mobile_sync_watcher()
    nav = _sidebar()
    if nav != NAV_FOCUS:
        ended = realtime_monitor.stop_if_running()
        if ended and ended.get("save_error"):
            st.sidebar.error(tr(f"时间线保存失败：{ended['save_error']}",
                                f"Failed to save timeline: {ended['save_error']}"))
        elif ended:
            flash(tr("实时监测已结束并自动保存 · 记录可在「专注防线」查看",
                     "Monitoring stopped and saved · view it in Focus Guard"))
    show_flash()
    if st.session_state.pop("_mobile_sync_toast", False):
        st.toast(tr("📱 检测到手机端新上传错题！", "📱 New mistake uploaded from your phone!"))

    renderers = {
        NAV_HOME: home_module.render,
        NAV_FOCUS: focus_module.render,
        NAV_MISTAKE: mistake_module.render,
        NAV_NOTES: note_module.render,
        NAV_FEYNMAN: feynman_module.render,
        NAV_QA: qa_module.render,
    }
    renderers[nav]()


if __name__ == "__main__":
    main()
