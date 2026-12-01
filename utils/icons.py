"""Inline SVG icon set matching the Biometric Guard reference dashboard."""
from __future__ import annotations


def _svg(body: str) -> str:
    return (
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" '
        f'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">{body}</svg>'
    )


BRAND = _svg(
    '<circle cx="12" cy="12" r="3.2"/>'
    '<circle cx="12" cy="12" r="7.5" opacity=".5"/>'
    '<path d="M12 1.5v3M12 19.5v3M1.5 12h3M19.5 12h3"/>'
)
FOCUS = _svg(
    '<circle cx="12" cy="12" r="8"/>'
    '<path d="M12 2v4M12 18v4M2 12h4M18 12h4"/>'
    '<circle cx="12" cy="12" r="1.6" fill="currentColor" stroke="none"/>'
)
MISTAKE = _svg('<path d="M23 7l-7 5 7 5V7z"/><rect x="1" y="5" width="15" height="14" rx="2"/>')
FEYNMAN = _svg('<path d="M3 12h3l3-8 4 16 3-8h5"/>')
NOTES = _svg(
    '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/>'
    '<path d="M14 2v6h6"/><path d="M9 13h6M9 17h4"/>'
)
QA = _svg(
    '<path d="M21 11.5a8.4 8.4 0 0 1-8.5 8.3 9 9 0 0 1-3.8-.8L3 21l1.9-5.1'
    'a8.1 8.1 0 0 1-.9-3.8A8.4 8.4 0 0 1 12.5 3 8.4 8.4 0 0 1 21 11.5Z"/>'
    '<path d="M8.5 12h.01M12 12h.01M15.5 12h.01"/>'
)
FACE = _svg(
    '<path d="M3 8V5a2 2 0 0 1 2-2h3M16 3h3a2 2 0 0 1 2 2v3M21 16v3a2 2 0 0 1-2 2h-3'
    'M8 21H5a2 2 0 0 1-2-2v-3"/><circle cx="12" cy="12" r="4"/>'
)
EYE = _svg(
    '<path d="M2 12s3.5-6.5 10-6.5S22 12 22 12s-3.5 6.5-10 6.5S2 12 2 12z"/>'
    '<circle cx="12" cy="12" r="3"/>'
)
STAR = _svg('<path d="M12 2l3 6 6 1-4.5 4.5L18 20l-6-3-6 3 1.5-6.5L3 9l6-1z"/>')
CLOCK = _svg('<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 3"/>')
