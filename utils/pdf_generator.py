"""Markdown → 精美 PDF（ReportLab + 中文字体探测）。

不依赖 wkhtmltopdf，纯 Python 即可运行。会自动探测 Windows/macOS/Linux
常见中文字体；也可以把字体文件放进工程根目录的 fonts/ 目录。
"""
from __future__ import annotations

import html
import re
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    HRFlowable,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
    XPreformatted,
)

from config import PDF_OUTPUT_DIR

_CN_REG = "FocusMateCJK"
_CN_BOLD = "FocusMateCJKBold"
_FONTS_READY = False

_ACCENT = colors.HexColor("#00C98A")
_INK = colors.HexColor("#26303B")
_MUTED = colors.HexColor("#7B8794")
_LINE = colors.HexColor("#D7E9E2")


class PDFError(RuntimeError):
    pass


# ---------------------------------------------------------------------------
# 中文字体
# ---------------------------------------------------------------------------
def _font_candidates() -> list[tuple[Path, Path | None]]:
    here = Path(__file__).resolve().parents[1] / "fonts"
    win = Path("C:/Windows/Fonts")
    return [
        (here / "msyh.ttc", here / "msyhbd.ttc"),
        (win / "msyh.ttc", win / "msyhbd.ttc"),
        (win / "Deng.ttf", win / "Dengb.ttf"),
        (win / "simhei.ttf", None),
        (win / "simsun.ttc", win / "simsunb.ttf"),
        (Path("/System/Library/Fonts/PingFang.ttc"), None),
        (
            Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"),
            Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc"),
        ),
        (
            Path("/usr/share/fonts/truetype/wqy/wqy-microhei.ttc"),
            Path("/usr/share/fonts/truetype/wqy/wqy-microheib.ttc"),
        ),
    ]


def _register(path: Path, name: str) -> None:
    pdfmetrics.registerFont(TTFont(name, str(path), subfontIndex=0))


def _ensure_fonts() -> None:
    global _FONTS_READY
    if _FONTS_READY:
        return

    regular: Path | None = None
    bold: Path | None = None
    for regular_path, bold_path in _font_candidates():
        if not regular_path.exists():
            continue
        try:
            _register(regular_path, _CN_REG)
            regular = regular_path
            bold = bold_path if bold_path and bold_path.exists() else None
            break
        except Exception:
            continue

    if regular is None:
        raise PDFError(
            "未找到可用的中文字体，PDF 可能出现乱码。"
            "请将 msyh.ttc / simhei.ttf / NotoSansCJK-Regular.ttc 放入工程的 fonts/ 目录后重试。"
        )

    try:
        _register(bold or regular, _CN_BOLD)
    except Exception:
        _register(regular, _CN_BOLD)

    pdfmetrics.registerFontFamily(
        _CN_REG,
        normal=_CN_REG,
        bold=_CN_BOLD,
        italic=_CN_REG,
        boldItalic=_CN_BOLD,
    )
    _FONTS_READY = True


# ---------------------------------------------------------------------------
# Markdown 文本清洗
# ---------------------------------------------------------------------------
_EMOJI_RE = re.compile(
    "[\U0001F000-\U0001FAFF\U00002600-\U000027BF"
    "\U0001F1E6-\U0001F1FF\U0000FE0F\U0000200D]+"
)

_LATEX_MAP = {
    "\\times": "×",
    "\\cdot": "·",
    "\\div": "÷",
    "\\pm": "±",
    "\\mp": "∓",
    "\\leq": "≤",
    "\\le": "≤",
    "\\geq": "≥",
    "\\ge": "≥",
    "\\neq": "≠",
    "\\ne": "≠",
    "\\approx": "≈",
    "\\equiv": "≡",
    "\\infty": "∞",
    "\\sum": "Σ",
    "\\prod": "Π",
    "\\int": "∫",
    "\\partial": "∂",
    "\\Delta": "Δ",
    "\\alpha": "α",
    "\\beta": "β",
    "\\gamma": "γ",
    "\\delta": "δ",
    "\\epsilon": "ε",
    "\\theta": "θ",
    "\\lambda": "λ",
    "\\mu": "μ",
    "\\pi": "π",
    "\\sigma": "σ",
    "\\phi": "φ",
    "\\omega": "ω",
    "\\forall": "∀",
    "\\exists": "∃",
    "\\in": "∈",
    "\\notin": "∉",
    "\\subset": "⊂",
    "\\cup": "∪",
    "\\cap": "∩",
    "\\rightarrow": "→",
    "\\to": "→",
    "\\Rightarrow": "⇒",
    "\\leftrightarrow": "↔",
    "\\angle": "∠",
    "\\degree": "°",
    "\\circ": "°",
}


def _latex_to_plain(text: str) -> str:
    for command in sorted(_LATEX_MAP, key=len, reverse=True):
        text = text.replace(command, _LATEX_MAP[command])

    text = re.sub(
        r"\\(?:dfrac|tfrac|frac)\s*\{([^{}]*)\}\s*\{([^{}]*)\}",
        r"(\1)/(\2)",
        text,
    )
    text = re.sub(r"\\sqrt\s*\{([^{}]*)\}", r"√(\1)", text)
    text = re.sub(r"\\(?:text|mathrm|mathbf|mathit)\s*\{([^{}]*)\}", r"\1", text)
    text = re.sub(r"\\(?:left|right|displaystyle|limits)\b", "", text)
    text = re.sub(r"\\[a-zA-Z]+\s*", "", text)
    text = text.replace("\\(", "(").replace("\\)", ")")
    text = text.replace("\\[", "").replace("\\]", "")
    text = text.replace("$$", "").replace("$", "")
    text = text.replace("\\\\", " ").replace("{", "").replace("}", "")
    return text


def _inline(text: str) -> str:
    text = _latex_to_plain(text)
    text = _EMOJI_RE.sub("", text)
    text = html.escape(text, quote=False)
    text = re.sub(r"`([^`]+)`", r'<font color="#007A5E">\1</font>', text)
    text = re.sub(r"~~([^~]+)~~", r"\1", text)
    text = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", text)
    text = re.sub(r"(?<!\*)\*([^*\n]+)\*(?!\*)", r"<i>\1</i>", text)
    text = re.sub(r"!\[([^\]]*)\]\([^)]+\)", r"\1", text)
    text = re.sub(
        r"\[([^\]]+)\]\((https?://[^)]+)\)",
        r'<link href="\2" color="#007A5E">\1</link>',
        text,
    )
    return text


def _plain(text: str) -> str:
    return re.sub(r"[`*_>#|~]", "", _EMOJI_RE.sub("", text)).strip()


def _split_row(line: str) -> list[str]:
    value = line.strip()
    if value.startswith("|"):
        value = value[1:]
    if value.endswith("|"):
        value = value[:-1]
    return [cell.strip() for cell in value.split("|")]


def _is_table_separator(line: str) -> bool:
    if "|" not in line:
        return False
    cells = _split_row(line)
    if not cells:
        return False
    return all(re.fullmatch(r":?-{3,}:?", cell.replace(" ", "")) for cell in cells)


def _is_hr(line: str) -> bool:
    return bool(
        re.fullmatch(r"(?:\*\s*){3,}", line)
        or re.fullmatch(r"(?:-\s*){3,}", line)
        or re.fullmatch(r"(?:_\s*){3,}", line)
    )


# ---------------------------------------------------------------------------
# 样式与页面
# ---------------------------------------------------------------------------
def _styles() -> dict[str, ParagraphStyle]:
    body = ParagraphStyle(
        "fm-body",
        fontName=_CN_REG,
        fontSize=9.6,
        leading=16.2,
        textColor=_INK,
        spaceAfter=4,
        wordWrap="CJK",
    )
    return {
        "brand": ParagraphStyle(
            "fm-brand",
            fontName="Courier-Bold",
            fontSize=7.5,
            leading=11,
            textColor=colors.HexColor("#00FFAA"),
            spaceAfter=3,
        ),
        "title": ParagraphStyle(
            "fm-title",
            fontName=_CN_BOLD,
            fontSize=19,
            leading=25,
            textColor=colors.white,
            spaceAfter=3,
        ),
        "meta": ParagraphStyle(
            "fm-meta",
            fontName=_CN_REG,
            fontSize=8.2,
            leading=11,
            textColor=colors.HexColor("#9AA4B2"),
        ),
        "h1": ParagraphStyle(
            "fm-h1",
            fontName=_CN_BOLD,
            fontSize=15.5,
            leading=21,
            textColor=colors.HexColor("#0B3D2E"),
            spaceBefore=12,
            spaceAfter=6,
            wordWrap="CJK",
        ),
        "h2": ParagraphStyle(
            "fm-h2",
            fontName=_CN_BOLD,
            fontSize=12.8,
            leading=18,
            textColor=colors.HexColor("#0E5A44"),
            spaceBefore=10,
            spaceAfter=5,
            wordWrap="CJK",
        ),
        "h3": ParagraphStyle(
            "fm-h3",
            fontName=_CN_BOLD,
            fontSize=11,
            leading=15,
            textColor=colors.HexColor("#1F2937"),
            spaceBefore=8,
            spaceAfter=4,
            wordWrap="CJK",
        ),
        "body": body,
        "bullet": ParagraphStyle(
            "fm-bullet",
            parent=body,
            leftIndent=14,
            bulletIndent=2,
            bulletFontName=_CN_REG,
            bulletFontSize=9.6,
            spaceAfter=2.5,
        ),
        "quote": ParagraphStyle(
            "fm-quote",
            fontName=_CN_REG,
            fontSize=9.2,
            leading=15,
            textColor=colors.HexColor("#4B5563"),
            wordWrap="CJK",
        ),
        "code": ParagraphStyle(
            "fm-code",
            fontName=_CN_REG,
            fontSize=8.0,
            leading=12.0,
            textColor=colors.HexColor("#143A2F"),
            leftIndent=0,
            wordWrap="CJK",
            splitLongWords=1,
        ),
        "cell": ParagraphStyle(
            "fm-cell",
            fontName=_CN_REG,
            fontSize=8.4,
            leading=12.2,
            textColor=_INK,
            wordWrap="CJK",
        ),
        "cell_head": ParagraphStyle(
            "fm-cell-head",
            fontName=_CN_BOLD,
            fontSize=8.4,
            leading=12.2,
            textColor=colors.HexColor("#0B3D2E"),
            wordWrap="CJK",
        ),
    }


def _banner(title: str, subtitle: str | None, width: float, styles: dict[str, ParagraphStyle], now: datetime) -> Table:
    clean_title = _EMOJI_RE.sub("", title).strip() or "FocusMate 学习报告"
    meta = f"{subtitle or 'AI 伴学 · 学习报告'}  ·  {now:%Y-%m-%d %H:%M}"
    data = [
        [Paragraph("FOCUSMATE / LEARNING REPORT", styles["brand"])],
        [Paragraph(html.escape(clean_title), styles["title"])],
        [Paragraph(html.escape(meta), styles["meta"])],
    ]
    table = Table(data, colWidths=[width])
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#0E1117")),
                ("LEFTPADDING", (0, 0), (-1, -1), 16),
                ("RIGHTPADDING", (0, 0), (-1, -1), 16),
                ("TOPPADDING", (0, 0), (-1, 0), 13),
                ("BOTTOMPADDING", (0, 0), (-1, 0), 0),
                ("TOPPADDING", (0, 1), (-1, 1), 3),
                ("BOTTOMPADDING", (0, 1), (-1, 1), 2),
                ("TOPPADDING", (0, 2), (-1, 2), 0),
                ("BOTTOMPADDING", (0, 2), (-1, 2), 13),
                ("LINEBEFORE", (0, 0), (0, -1), 2.4, colors.HexColor("#00FFAA")),
                ("LINEBELOW", (0, -1), (-1, -1), 1.0, colors.HexColor("#00FFAA")),
            ]
        )
    )
    return table


def _table_flowable(
    rows: list[list[str]], width: float, styles: dict[str, ParagraphStyle]
) -> Table:
    columns = max(len(row) for row in rows)
    rows = [row + [""] * (columns - len(row)) for row in rows]

    weights = []
    for col in range(columns):
        longest = max(len(_plain(row[col])) for row in rows)
        weights.append(max(6, min(longest, 48)))
    total = sum(weights) or columns
    widths = [max(34.0, width * weight / total) for weight in weights]
    scale = width / sum(widths)
    widths = [w * scale for w in widths]

    data = [
        [Paragraph("<b>" + (_inline(cell) or " ") + "</b>", styles["cell_head"]) for cell in rows[0]]
    ]
    for row in rows[1:]:
        data.append([Paragraph(_inline(cell) or " ", styles["cell"]) for cell in row])

    table = Table(data, colWidths=widths, repeatRows=1, hAlign="LEFT")
    style = [
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#E9FBF4")),
        ("GRID", (0, 0), (-1, -1), 0.4, _LINE),
        ("LINEBELOW", (0, 0), (-1, 0), 0.9, _ACCENT),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
    ]
    for index in range(2, len(data), 2):
        style.append(("BACKGROUND", (0, index), (-1, index), colors.HexColor("#FBFDFC")))
    table.setStyle(TableStyle(style))
    return table


def _code_flowable(code: str, width: float, styles: dict[str, ParagraphStyle]) -> Table:
    block = Table(
        [[XPreformatted(html.escape(code, quote=False), styles["code"])]],
        colWidths=[width],
    )
    block.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#F4F8F7")),
                ("BOX", (0, 0), (-1, -1), 0.6, _LINE),
                ("LEFTPADDING", (0, 0), (-1, -1), 8),
                ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                ("TOPPADDING", (0, 0), (-1, -1), 7),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
            ]
        )
    )
    return block


# ---------------------------------------------------------------------------
# Markdown 解析
# ---------------------------------------------------------------------------
def _build_flowables(
    markdown_text: str, width: float, styles: dict[str, ParagraphStyle]
) -> list[Any]:
    lines = markdown_text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    flow: list[Any] = []
    paragraph_lines: list[str] = []

    def flush_paragraph() -> None:
        nonlocal paragraph_lines
        if not paragraph_lines:
            return
        text = " ".join(part.strip() for part in paragraph_lines if part.strip())
        paragraph_lines = []
        if text:
            flow.append(Paragraph(_inline(text), styles["body"]))
            flow.append(Spacer(1, 2))

    index = 0
    while index < len(lines):
        line = lines[index]
        stripped = line.strip()

        if not stripped:
            flush_paragraph()
            index += 1
            continue

        if stripped.startswith("```"):
            flush_paragraph()
            index += 1
            code_lines: list[str] = []
            while index < len(lines) and not lines[index].strip().startswith("```"):
                code_lines.append(lines[index])
                index += 1
            if index < len(lines):
                index += 1
            code = "\n".join(code_lines).strip("\n") or " "
            flow.append(_code_flowable(code, width, styles))
            flow.append(Spacer(1, 6))
            continue

        if (
            "|" in stripped
            and index + 1 < len(lines)
            and _is_table_separator(lines[index + 1])
        ):
            flush_paragraph()
            rows = [_split_row(stripped)]
            index += 2
            while (
                index < len(lines)
                and lines[index].strip()
                and "|" in lines[index]
                and not lines[index].strip().startswith("#")
            ):
                rows.append(_split_row(lines[index]))
                index += 1
            flow.append(Spacer(1, 3))
            flow.append(_table_flowable(rows, width, styles))
            flow.append(Spacer(1, 7))
            continue

        heading = re.match(r"^(#{1,6})\s+(.*)$", stripped)
        if heading:
            flush_paragraph()
            level = min(len(heading.group(1)), 3)
            text = re.sub(r"\s+#+\s*$", "", heading.group(2)).strip()
            if text:
                flow.append(Paragraph(_inline(text), styles[f"h{level}"]))
                flow.append(Spacer(1, 2))
            index += 1
            continue

        if _is_hr(stripped):
            flush_paragraph()
            flow.append(
                HRFlowable(
                    width="100%",
                    thickness=0.8,
                    color=_LINE,
                    spaceBefore=5,
                    spaceAfter=8,
                )
            )
            index += 1
            continue

        if stripped.startswith(">"):
            flush_paragraph()
            quote_lines: list[str] = []
            while index < len(lines) and lines[index].strip().startswith(">"):
                quote_lines.append(lines[index].strip().lstrip(">").strip())
                index += 1
            quote_text = " ".join(part for part in quote_lines if part)
            if quote_text:
                quote = Table(
                    [[Paragraph(_inline(quote_text), styles["quote"])]],
                    colWidths=[width],
                )
                quote.setStyle(
                    TableStyle(
                        [
                            ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#F5FBF8")),
                            ("LINEBEFORE", (0, 0), (0, -1), 2.0, _ACCENT),
                            ("LEFTPADDING", (0, 0), (-1, -1), 9),
                            ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                            ("TOPPADDING", (0, 0), (-1, -1), 6),
                            ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
                        ]
                    )
                )
                flow.append(quote)
                flow.append(Spacer(1, 5))
            continue

        bullet = re.match(r"^\s{0,3}[-*+]\s+(.*)$", line)
        if bullet:
            flush_paragraph()
            while index < len(lines):
                match = re.match(r"^\s{0,3}[-*+]\s+(.*)$", lines[index])
                if not match:
                    break
                flow.append(
                    Paragraph(_inline(match.group(1)), styles["bullet"], bulletText="•")
                )
                index += 1
            flow.append(Spacer(1, 4))
            continue

        ordered = re.match(r"^\s{0,3}(\d+)[.)]\s+(.*)$", line)
        if ordered:
            flush_paragraph()
            while index < len(lines):
                match = re.match(r"^\s{0,3}(\d+)[.)]\s+(.*)$", lines[index])
                if not match:
                    break
                flow.append(
                    Paragraph(
                        _inline(match.group(2)),
                        styles["bullet"],
                        bulletText=f"{match.group(1)}.",
                    )
                )
                index += 1
            flow.append(Spacer(1, 4))
            continue

        paragraph_lines.append(line)
        index += 1

    flush_paragraph()
    return flow


def _footer(canvas: Any, doc: Any) -> None:
    canvas.saveState()
    canvas.setStrokeColor(colors.HexColor("#DDF3EA"))
    canvas.setLineWidth(0.6)
    canvas.line(doc.leftMargin, 16 * mm, A4[0] - doc.rightMargin, 16 * mm)
    canvas.setFont(_CN_REG, 7.6)
    canvas.setFillColor(colors.HexColor("#8A94A6"))
    canvas.drawString(doc.leftMargin, 11 * mm, "FocusMate · AI 伴学 · 学习报告")
    canvas.drawRightString(
        A4[0] - doc.rightMargin, 11 * mm, f"PAGE {doc.page:02d}"
    )
    canvas.restoreState()


# ---------------------------------------------------------------------------
# 对外接口
# ---------------------------------------------------------------------------
def markdown_to_pdf(
    markdown_text: str,
    title: str = "FocusMate 学习报告",
    subtitle: str | None = None,
) -> Path:
    _ensure_fonts()
    markdown_text = (markdown_text or "").strip()
    if not markdown_text:
        raise PDFError("没有可导出的内容。")

    PDF_OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    now = datetime.now()
    filename = f"focusmate_{now:%Y%m%d_%H%M%S}_{uuid.uuid4().hex[:6]}.pdf"
    path = PDF_OUTPUT_DIR / filename

    doc = SimpleDocTemplate(
        str(path),
        pagesize=A4,
        leftMargin=18 * mm,
        rightMargin=18 * mm,
        topMargin=15 * mm,
        bottomMargin=21 * mm,
        title=title,
        author="FocusMate",
        subject="AI 伴学学习报告",
        pageCompression=1,
    )
    width = A4[0] - doc.leftMargin - doc.rightMargin
    styles = _styles()
    flow: list[Any] = [
        _banner(title, subtitle, width, styles, now),
        Spacer(1, 10),
    ]
    flow.extend(_build_flowables(markdown_text, width, styles))
    doc.build(flow, onFirstPage=_footer, onLaterPages=_footer)
    return path


def markdown_to_pdf_bytes(
    markdown_text: str,
    title: str = "FocusMate 学习报告",
    subtitle: str | None = None,
) -> bytes:
    return Path(markdown_to_pdf(markdown_text, title=title, subtitle=subtitle)).read_bytes()
