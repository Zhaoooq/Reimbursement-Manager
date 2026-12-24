"""Shared visual tokens, vector icon painters, and frameless/flat controls for BaoGo v2."""
from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import QByteArray, QPoint, QPointF, QRect, QRectF, QSize, Qt
from PySide6.QtGui import (
    QColor, QFont, QFontMetrics, QIcon, QPainter, QPainterPath, QPaintEvent, QPen, QPixmap,
)
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QComboBox, QLabel, QLayout, QLayoutItem, QPushButton, QSizePolicy, QWidget,
)


@dataclass(frozen=True)
class Colors:
    ink: str = "#0f172a"
    muted: str = "#475569"
    subtle: str = "#94a3b8"
    titlebar: str = "#edf2f7"
    rail: str = "#f1f5f9"
    paper: str = "#ffffff"
    card: str = "#ffffff"
    soft: str = "#f8fafc"
    hover: str = "#e2e8f0"
    row_hover: str = "#f8fafc"
    selected: str = "#eef2ff"
    row_bar: str = "#0f172a"
    line: str = "#e2e8f0"
    line_strong: str = "#cbd5e1"
    orange: str = "#ea580c"
    orange_hover: str = "#c2410c"
    accent: str = "#c2410c"
    warm: str = "#fff7ed"
    orange_border: str = "#fdba74"
    orange_pill_border: str = "#fed7aa"
    good: str = "#0d9488"
    good_ink: str = "#0f766e"
    cool: str = "#f0fdfa"
    good_border: str = "#99f6e4"
    amber_soft: str = "#fffbeb"
    amber_border: str = "#fde68a"
    amber_ink: str = "#b45309"
    navy_soft: str = "#eff6ff"
    navy: str = "#0f172a"
    thumb_bg: str = "#eef2f6"
    thumb_paper: str = "#ffffff"
    dark: bool = False


NIGHT = Colors(
    ink="#f8fafc",
    muted="#94a3b8",
    subtle="#64748b",
    titlebar="#080d19",
    rail="#0b1120",
    paper="#0f172a",
    card="#19243d",
    soft="#131c31",
    hover="#1e293b",
    row_hover="#162036",
    selected="#1c2b48",
    row_bar="#fb923c",
    line="#1e293b",
    line_strong="#334155",
    orange="#f97316",
    orange_hover="#ea580c",
    accent="#fdba74",
    warm="#2b1f1b",
    orange_border="#ea580c",
    orange_pill_border="#7c2d12",
    good="#14b8a6",
    good_ink="#5eead4",
    cool="#122d32",
    good_border="#1e4d4f",
    amber_soft="#2a2416",
    amber_border="#6b4e16",
    amber_ink="#fcd34d",
    navy_soft="#15283f",
    navy="#38bdf8",
    thumb_bg="#0f172a",
    thumb_paper="#1e293b",
    dark=True,
)


def _scaled_canvas(width: int, height: int) -> tuple[QPixmap, QPainter]:
    dpr = 2
    pm = QPixmap(width * dpr, height * dpr)
    pm.setDevicePixelRatio(dpr)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    return pm, p


APP_ICON_SQUIRCLE_SVG = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" fill="none">
  <defs>
    <linearGradient id="bg" x1="4" y1="2" x2="60" y2="62" gradientUnits="userSpaceOnUse">
      <stop offset="0" stop-color="#22314A"/>
      <stop offset="1" stop-color="#0B1120"/>
    </linearGradient>
    <linearGradient id="tl" x1="28" y1="44" x2="50" y2="28" gradientUnits="userSpaceOnUse">
      <stop offset="0" stop-color="#0D9488"/>
      <stop offset="1" stop-color="#2DD4BF"/>
    </linearGradient>
  </defs>
  <rect width="64" height="64" rx="15" fill="url(#bg)"/>
  <g transform="translate(32 32) scale(0.86) translate(-32 -32)">
    <path d="M16 20 C16 14.5, 19.2 10.6, 23.0 11.2 C25.2 11.6, 26.8 14.0, 28.2 16.0 L35.8 16.0 C37.2 14.0, 38.8 11.6, 41.0 11.2 C44.8 10.6, 48.0 14.5, 48.0 20.0 L48.0 49.5 C48.0 51.0, 46.4 51.8, 45.2 51.0 L41.8 48.6 C40.8 47.9, 39.4 47.9, 38.4 48.6 L33.8 51.8 C32.7 52.6, 31.3 52.6, 30.2 51.8 L25.6 48.6 C24.6 47.9, 23.2 47.9, 22.2 48.6 L18.8 51.0 C17.6 51.8, 16.0 51.0, 16.0 49.5 Z" fill="#FFFFFF"/>
    <circle cx="22.4" cy="15.8" r="2.2" fill="#FB923C"/>
    <circle cx="41.6" cy="15.8" r="2.2" fill="#FB923C"/>
    <rect x="23" y="25.5" width="14" height="3.6" rx="1.8" fill="#EA580C"/>
    <rect x="23" y="32.5" width="18" height="3.0" rx="1.5" fill="#94A3B8" opacity="0.5"/>
    <circle cx="42.5" cy="40.5" r="10.8" fill="#152033"/>
    <circle cx="42.5" cy="40.5" r="8.8" fill="url(#tl)"/>
    <path d="M38.6 40.6 L41.3 43.3 L46.6 37.9" fill="none" stroke="#FFFFFF" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"/>
  </g>
</svg>"""

_TITLEBAR_GLYPH_SVG_TEMPLATE = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" fill="none">
  <defs>
    <linearGradient id="tl" x1="28" y1="44" x2="50" y2="28" gradientUnits="userSpaceOnUse">
      <stop offset="0" stop-color="#0D9488"/>
      <stop offset="1" stop-color="#2DD4BF"/>
    </linearGradient>
  </defs>
  <path d="M16 20 C16 14.5, 19.2 10.6, 23.0 11.2 C25.2 11.6, 26.8 14.0, 28.2 16.0 L35.8 16.0 C37.2 14.0, 38.8 11.6, 41.0 11.2 C44.8 10.6, 48.0 14.5, 48.0 20.0 L48.0 49.5 C48.0 51.0, 46.4 51.8, 45.2 51.0 L41.8 48.6 C40.8 47.9, 39.4 47.9, 38.4 48.6 L33.8 51.8 C32.7 52.6, 31.3 52.6, 30.2 51.8 L25.6 48.6 C24.6 47.9, 23.2 47.9, 22.2 48.6 L18.8 51.0 C17.6 51.8, 16.0 51.0, 16.0 49.5 Z" fill="{sheetFill}"/>
  <circle cx="22.4" cy="15.8" r="2.2" fill="#FB923C"/>
  <circle cx="41.6" cy="15.8" r="2.2" fill="#FB923C"/>
  <rect x="23" y="25.5" width="14" height="3.6" rx="1.8" fill="#EA580C"/>
  <rect x="23" y="32.5" width="18" height="3.0" rx="1.5" fill="{barMuted}" opacity="0.5"/>
  <circle cx="42.5" cy="40.5" r="10.8" fill="{bgCut}"/>
  <circle cx="42.5" cy="40.5" r="8.8" fill="url(#tl)"/>
  <path d="M38.6 40.6 L41.3 43.3 L46.6 37.9" fill="none" stroke="#FFFFFF" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"/>
</svg>"""


def titlebar_glyph_svg(dark: bool = False, *, bg_cut: str | None = None) -> str:
    """Return the frameless S1 micro-ear receipt SVG for Light or Dark titlebars."""
    if dark:
        return _TITLEBAR_GLYPH_SVG_TEMPLATE.format(
            sheetFill="#F8FAFC", barMuted="#94A3B8", bgCut=bg_cut or "#0B1120"
        )
    return _TITLEBAR_GLYPH_SVG_TEMPLATE.format(
        sheetFill="#0F172A", barMuted="#CBD5E1", bgCut=bg_cut or "#F1F5F9"
    )


def _render_svg_pixmap(svg: str, size: int, *, dpr: float = 2.0) -> QPixmap:
    scale = max(2.0, float(dpr))
    px = max(1, round(size * scale))
    pm = QPixmap(px, px)
    pm.setDevicePixelRatio(scale)
    pm.fill(Qt.GlobalColor.transparent)
    renderer = QSvgRenderer(QByteArray(svg.encode("utf-8")))
    p = QPainter(pm)
    p.setRenderHints(
        QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform
    )
    renderer.render(p, QRectF(0.0, 0.0, float(size), float(size)))
    p.end()
    return pm


def brand_logo_pixmap(size: int = 24, dark: bool = False, *, dpr: float = 2.0) -> QPixmap:
    """Render the S1 micro-ear receipt squircle app icon at crisp HiDPI resolution."""
    _ = dark
    return _render_svg_pixmap(APP_ICON_SQUIRCLE_SVG, size, dpr=dpr)


def titlebar_logo_pixmap(
    size: int = 22,
    dark: bool = False,
    *,
    bg_cut: str | None = None,
    dpr: float = 2.0,
) -> QPixmap:
    """Render the frameless S1 titlebar glyph matching the active surface background."""
    return _render_svg_pixmap(
        titlebar_glyph_svg(dark=dark, bg_cut=bg_cut), size, dpr=dpr
    )


def draw_lightning(p: QPainter, rect: QRectF, color: str) -> None:
    p.save()
    p.translate(rect.topLeft())
    p.scale(rect.width() / 24.0, rect.height() / 24.0)
    path = QPainterPath()
    path.moveTo(13, 2)
    path.lineTo(3, 14)
    path.lineTo(12, 14)
    path.lineTo(11, 22)
    path.lineTo(21, 10)
    path.lineTo(12, 10)
    path.closeSubpath()
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(QColor(color), 2.2, Qt.PenStyle.SolidLine,
                  Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    p.drawPath(path)
    p.restore()


def draw_grid(p: QPainter, rect: QRectF, color: str) -> None:
    p.save()
    p.translate(rect.topLeft())
    p.scale(rect.width() / 24.0, rect.height() / 24.0)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(QColor(color), 2.0, Qt.PenStyle.SolidLine,
                  Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    for x, y in ((3, 3), (14, 3), (14, 14), (3, 14)):
        p.drawRoundedRect(QRectF(x, y, 7, 7), 1.4, 1.4)
    p.restore()


def draw_layers(p: QPainter, rect: QRectF, color: str) -> None:
    """Stacked checklist/template cards icon for Material Templates."""
    p.save()
    p.translate(rect.topLeft())
    p.scale(rect.width() / 24.0, rect.height() / 24.0)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(QColor(color), 2.0, Qt.PenStyle.SolidLine,
                  Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    top = QPainterPath()
    top.moveTo(12.0, 3.0)
    top.lineTo(21.0, 7.8)
    top.lineTo(12.0, 12.6)
    top.lineTo(3.0, 7.8)
    top.closeSubpath()
    p.drawPath(top)
    mid = QPainterPath()
    mid.moveTo(3.0, 12.5)
    mid.lineTo(12.0, 17.2)
    mid.lineTo(21.0, 12.5)
    p.drawPath(mid)
    bot = QPainterPath()
    bot.moveTo(3.0, 17.0)
    bot.lineTo(12.0, 21.5)
    bot.lineTo(21.0, 17.0)
    p.drawPath(bot)
    p.restore()


def draw_sliders(p: QPainter, rect: QRectF, color: str) -> None:
    """Horizontal preference sliders icon for Settings & Backup."""
    p.save()
    p.translate(rect.topLeft())
    p.scale(rect.width() / 24.0, rect.height() / 24.0)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(QColor(color), 2.0, Qt.PenStyle.SolidLine,
                  Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    # Row 1
    p.drawLine(QPointF(3.5, 6.5), QPointF(8.0, 6.5))
    p.drawLine(QPointF(13.0, 6.5), QPointF(20.5, 6.5))
    p.drawEllipse(QPointF(10.5, 6.5), 2.3, 2.3)
    # Row 2
    p.drawLine(QPointF(3.5, 12.0), QPointF(14.0, 12.0))
    p.drawLine(QPointF(19.0, 12.0), QPointF(20.5, 12.0))
    p.drawEllipse(QPointF(16.5, 12.0), 2.3, 2.3)
    # Row 3
    p.drawLine(QPointF(3.5, 17.5), QPointF(7.0, 17.5))
    p.drawLine(QPointF(12.0, 17.5), QPointF(20.5, 17.5))
    p.drawEllipse(QPointF(9.5, 17.5), 2.3, 2.3)
    p.restore()


def draw_chart(p: QPainter, rect: QRectF, color: str) -> None:
    """Restrained three-bar analytics icon for Data Overview."""
    p.save()
    p.translate(rect.topLeft())
    p.scale(rect.width() / 24.0, rect.height() / 24.0)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(QColor(color), 2.0, Qt.PenStyle.SolidLine,
                  Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    p.drawRoundedRect(QRectF(3.5, 12.5, 4.2, 8.0), 1.2, 1.2)
    p.drawRoundedRect(QRectF(9.9, 4.5, 4.2, 16.0), 1.2, 1.2)
    p.drawRoundedRect(QRectF(16.3, 8.5, 4.2, 12.0), 1.2, 1.2)
    p.restore()


def search_icon(color: str, size: int = 14) -> QIcon:
    pm, p = _scaled_canvas(size, size)
    p.scale(size / 24.0, size / 24.0)
    p.setPen(QPen(QColor(color), 2.1, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawEllipse(QPointF(11.0, 11.0), 7.2, 7.2)
    p.drawLine(QPointF(16.5, 16.5), QPointF(21.0, 21.0))
    p.end()
    return QIcon(pm)


def theme_icon(dark: bool, color: str, size: int = 16) -> QIcon:
    """Sun icon when currently dark (switch to light); Moon icon when light."""
    pm, p = _scaled_canvas(size, size)
    p.scale(size / 24.0, size / 24.0)
    p.setPen(QPen(QColor(color), 2.0, Qt.PenStyle.SolidLine,
                  Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    p.setBrush(Qt.BrushStyle.NoBrush)
    if dark:
        p.drawEllipse(QPointF(12.0, 12.0), 4.2, 4.2)
        for dx, dy in ((0, -1), (0, 1), (-1, 0), (1, 0), (-0.7, -0.7), (0.7, -0.7), (-0.7, 0.7), (0.7, 0.7)):
            p.drawLine(QPointF(12 + dx * 7.2, 12 + dy * 7.2), QPointF(12 + dx * 9.5, 12 + dy * 9.5))
    else:
        moon = QPainterPath()
        moon.moveTo(20.2, 14.5)
        moon.cubicTo(19.0, 18.2, 15.6, 20.8, 11.5, 20.8)
        moon.cubicTo(6.6, 20.8, 3.0, 16.9, 3.0, 12.0)
        moon.cubicTo(3.0, 7.9, 5.7, 4.5, 9.5, 3.5)
        moon.cubicTo(8.3, 6.2, 8.7, 9.6, 11.0, 11.9)
        moon.cubicTo(13.3, 14.2, 17.0, 15.1, 20.2, 14.5)
        moon.closeSubpath()
        p.drawPath(moon)
    p.end()
    return QIcon(pm)


def overview_icon(color: str, size: int = 16) -> QIcon:
    """Minimalist 3-bar statistics icon matching the titlebar stroke language."""
    pm, p = _scaled_canvas(size, size)
    p.scale(size / 24.0, size / 24.0)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(QColor(color), 1.8, Qt.PenStyle.SolidLine,
                  Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    p.drawRoundedRect(QRectF(3.8, 12.2, 4.0, 7.8), 1.1, 1.1)
    p.drawRoundedRect(QRectF(10.0, 4.5, 4.0, 15.5), 1.1, 1.1)
    p.drawRoundedRect(QRectF(16.2, 8.5, 4.0, 11.5), 1.1, 1.1)
    p.end()
    return QIcon(pm)


def gear_icon(color: str, size: int = 16) -> QIcon:
    import math

    pm, p = _scaled_canvas(size, size)
    p.scale(size / 24.0, size / 24.0)
    p.setPen(QPen(QColor(color), 1.9, Qt.PenStyle.SolidLine,
                  Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawEllipse(QPointF(12.0, 12.0), 3.1, 3.1)
    p.drawEllipse(QPointF(12.0, 12.0), 6.8, 6.8)
    for step in range(8):
        angle = step * math.pi / 4.0
        x1 = 12.0 + math.cos(angle) * 7.3
        y1 = 12.0 + math.sin(angle) * 7.3
        x2 = 12.0 + math.cos(angle) * 9.7
        y2 = 12.0 + math.sin(angle) * 9.7
        p.drawLine(QPointF(x1, y1), QPointF(x2, y2))
    p.end()
    return QIcon(pm)


def move_icon(color: str, size: int = 15) -> QIcon:
    pm, p = _scaled_canvas(size, size)
    p.scale(size / 24.0, size / 24.0)
    p.setPen(QPen(QColor(color), 2.1, Qt.PenStyle.SolidLine,
                  Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawLine(QPointF(15, 4), QPointF(20, 9))
    p.drawLine(QPointF(20, 9), QPointF(15, 14))
    path = QPainterPath()
    path.moveTo(4, 20)
    path.lineTo(4, 13)
    path.quadTo(4, 9, 8, 9)
    path.lineTo(20, 9)
    p.drawPath(path)
    p.end()
    return QIcon(pm)


def more_icon(color: str, size: int = 15) -> QIcon:
    pm, p = _scaled_canvas(size, size)
    p.scale(size / 24.0, size / 24.0)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(color))
    for cx in (5.5, 12.0, 18.5):
        p.drawEllipse(QPointF(cx, 12.0), 1.8, 1.8)
    p.end()
    return QIcon(pm)


def batch_ring_pixmap(done: int, total: int, colors: Colors, size: int = 16) -> QPixmap:
    pm, p = _scaled_canvas(size, size)
    p.scale(size / 18.0, size / 18.0)
    if total == 0:
        pen = QPen(QColor(colors.line_strong), 1.8)
        pen.setDashPattern([2.5, 2.0])
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(QPointF(9.0, 9.0), 6.5, 6.5)
    elif done >= total:
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(colors.good))
        p.drawEllipse(QPointF(9.0, 9.0), 7.5, 7.5)
        p.setPen(QPen(QColor("#ffffff"), 2.0, Qt.PenStyle.SolidLine,
                      Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        p.drawLine(QPointF(5.8, 9.2), QPointF(8.1, 11.4))
        p.drawLine(QPointF(8.1, 11.4), QPointF(12.4, 6.8))
    else:
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(colors.line_strong), 2.0))
        p.drawEllipse(QPointF(9.0, 9.0), 6.5, 6.5)
        ratio = max(0.08, done / total)
        p.setPen(QPen(QColor(colors.orange), 2.1, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawArc(QRectF(2.5, 2.5, 13.0, 13.0), 90 * 16, -int(360 * 16 * ratio))
    p.end()
    return pm


def mini_placeholder_pixmap(code: str, colors: Colors, width: int = 72, height: int = 52) -> QPixmap:
    """Gentle vector miniature matching the v2 prototype when no raster preview is available."""
    pm, p = _scaled_canvas(width, height)
    if code == "order_screenshot":
        p.scale(width / 76.0, height / 58.0)
        p.setPen(QPen(QColor(colors.line_strong), 1.0))
        p.setBrush(QColor(colors.soft))
        p.drawRoundedRect(QRectF(4, 2, 68, 54), 5, 5)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#0f172a" if not colors.dark else "#334155"))
        p.drawRoundedRect(QRectF(4, 2, 68, 12), 5, 5)
        p.drawRect(QRectF(4, 9, 68, 5))
        p.setBrush(QColor("#ffffff"))
        p.setOpacity(0.85)
        p.drawRoundedRect(QRectF(11, 6, 22, 3.5), 1.7, 1.7)
        p.setOpacity(1.0)
        p.setBrush(QColor(colors.line))
        p.drawRoundedRect(QRectF(11, 21, 16, 16), 3, 3)
        p.setBrush(QColor(colors.subtle))
        p.drawRoundedRect(QRectF(32, 22, 32, 4), 2, 2)
        p.setBrush(QColor(colors.line_strong))
        p.drawRoundedRect(QRectF(32, 30, 20, 3.5), 1.7, 1.7)
        p.setPen(QPen(QColor(colors.line), 1.0))
        p.drawLine(QPointF(11, 44), QPointF(65, 44))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(colors.orange))
        p.drawRoundedRect(QRectF(43, 47, 22, 4.5), 2, 2)
    elif code == "payment_screenshot":
        p.scale(width / 76.0, height / 58.0)
        p.setPen(QPen(QColor(colors.line_strong), 1.0))
        p.setBrush(QColor(colors.soft))
        p.drawRoundedRect(QRectF(4, 2, 68, 54), 5, 5)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(colors.cool))
        p.drawEllipse(QPointF(38, 17), 9, 9)
        p.setPen(QPen(QColor(colors.good), 2.0, Qt.PenStyle.SolidLine,
                      Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        p.drawLine(QPointF(34, 17.2), QPointF(36.9, 20.0))
        p.drawLine(QPointF(36.9, 20.0), QPointF(42.2, 14.4))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(colors.ink))
        p.setOpacity(0.75)
        p.drawRoundedRect(QRectF(23, 30, 30, 5), 2.5, 2.5)
        p.setOpacity(1.0)
        p.setBrush(QColor(colors.line_strong))
        p.drawRoundedRect(QRectF(16, 40, 44, 3), 1.5, 1.5)
        p.setBrush(QColor(colors.line))
        p.drawRoundedRect(QRectF(24, 47, 28, 3), 1.5, 1.5)
    elif code == "invoice":
        p.scale(width / 68.0, height / 48.0)
        p.setPen(QPen(QColor("#fca5a5"), 1.2))
        p.setBrush(QColor(colors.thumb_paper))
        p.drawRoundedRect(QRectF(3, 2, 62, 44), 4, 4)
        p.setPen(QPen(QColor("#dc2626"), 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawLine(QPointF(16, 10), QPointF(52, 10))
        p.setPen(QPen(QColor("#fca5a5"), 1.0))
        p.drawLine(QPointF(20, 13.5), QPointF(48, 13.5))
        p.setPen(QPen(QColor("#fecaca"), 1.0))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(QRectF(10, 20, 48, 16), 1.5, 1.5)
        p.drawLine(QPointF(10, 28), QPointF(58, 28))
        p.drawLine(QPointF(34, 20), QPointF(34, 36))
        p.save()
        p.translate(49, 13)
        p.rotate(-12)
        p.setPen(QPen(QColor(220, 38, 38, 150), 1.1))
        p.drawEllipse(QPointF(0, 0), 8.5, 5.5)
        p.restore()
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(colors.line_strong))
        p.drawRoundedRect(QRectF(10, 39.5, 20, 2.8), 1.4, 1.4)
    elif code == "physical_photo":
        p.scale(width / 68.0, height / 48.0)
        p.setPen(QPen(QColor(colors.line_strong), 1.0))
        p.setBrush(QColor(colors.hover))
        p.drawRoundedRect(QRectF(3, 2, 62, 44), 5, 5)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#ffffff"))
        p.setOpacity(0.9)
        p.drawEllipse(QPointF(21, 15), 5, 5)
        p.setOpacity(0.65)
        p.setBrush(QColor("#94a3b8"))
        m1 = QPainterPath()
        m1.moveTo(5, 42)
        m1.lineTo(24, 23)
        m1.lineTo(38, 35)
        m1.lineTo(49, 25)
        m1.lineTo(63, 42)
        m1.closeSubpath()
        p.drawPath(m1)
        p.setOpacity(0.55)
        p.setBrush(QColor("#64748b"))
        m2 = QPainterPath()
        m2.moveTo(31, 42)
        m2.lineTo(47, 26)
        m2.lineTo(63, 42)
        m2.closeSubpath()
        p.drawPath(m2)
    else:
        p.scale(width / 68.0, height / 48.0)
        p.setPen(QPen(QColor(colors.line_strong), 1.0))
        p.setBrush(QColor(colors.thumb_paper))
        p.drawRoundedRect(QRectF(13, 2, 42, 44), 4, 4)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(colors.good))
        p.setOpacity(0.75)
        p.drawRoundedRect(QRectF(20, 10, 20, 3.5), 1.7, 1.7)
        p.setOpacity(1.0)
        p.setBrush(QColor(colors.line_strong))
        p.drawRoundedRect(QRectF(20, 19, 28, 3), 1.5, 1.5)
        p.drawRoundedRect(QRectF(20, 26, 24, 3), 1.5, 1.5)
        p.setBrush(QColor(colors.line))
        p.drawRoundedRect(QRectF(20, 33, 16, 3), 1.5, 1.5)
    p.end()
    return pm


class ElidedLabel(QLabel):
    """Single-line label that hugs its text width, elides gracefully, and never forces overlap."""

    def __init__(self, text: str = "", role: str = "") -> None:
        super().__init__(text)
        self.setTextFormat(Qt.TextFormat.PlainText)
        if role:
            self.setObjectName(role)
        self.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Preferred)
        self.setMinimumWidth(40)

    def setText(self, text: str) -> None:  # type: ignore[override]
        super().setText(text)
        self.updateGeometry()

    def sizeHint(self) -> QSize:
        fm = QFontMetrics(self.font())
        return QSize(fm.horizontalAdvance(self.text()) + 4, max(24, fm.height() + 4))

    def minimumSizeHint(self) -> QSize:
        return QSize(40, max(24, QFontMetrics(self.font()).height() + 4))

    def paintEvent(self, event: QPaintEvent) -> None:
        p = QPainter(self)
        p.setFont(self.font())
        p.setPen(self.palette().color(self.foregroundRole()))
        rect = self.contentsRect()
        elided = QFontMetrics(self.font()).elidedText(
            self.text(), Qt.TextElideMode.ElideRight, max(0, rect.width())
        )
        p.drawText(rect, self.alignment() | Qt.AlignmentFlag.AlignVCenter, elided)
        p.end()


class IconButton(QPushButton):
    """Quiet 28x28 rounded square icon button for the top bar and inspector header."""

    def __init__(self, tooltip: str = "", accessible: str = "", size: int = 28) -> None:
        super().__init__()
        self.setObjectName("iconBtn")
        self.setFixedSize(size, size)
        self.setIconSize(QSize(15, 15))
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        if tooltip:
            self.setToolTip(tooltip)
        if accessible or tooltip:
            self.setAccessibleName(accessible or tooltip)


class NavItemButton(QPushButton):
    """Left-rail primary navigation item with custom icon, floating white card, and right badge."""

    def __init__(self, title: str, icon_kind: str, *, warn_pill: bool = False) -> None:
        super().__init__(title)
        self._title = title
        self._icon_kind = icon_kind
        self._warn_pill = warn_pill
        self._count = 0
        self._colors = Colors()
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(34)
        self.setObjectName("railNav")

    def set_colors(self, colors: Colors) -> None:
        self._colors = colors
        self.update()

    def set_count(self, count: int) -> None:
        self._count = count
        self.setText(f"{self._title} {count}")
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        c = self._colors
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        checked = self.isChecked()
        hovered = self.underMouse()

        if checked:
            if not c.dark:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(15, 23, 42, 13))
                p.drawRoundedRect(rect.translated(0, 1.0), 8.0, 8.0)
            p.setPen(QPen(QColor(c.line), 1.0))
            p.setBrush(QColor(c.card))
            p.drawRoundedRect(rect, 8.0, 8.0)
        elif hovered:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(c.hover))
            p.drawRoundedRect(rect, 8.0, 8.0)

        icon_rect = QRectF(10.0, (self.height() - 14.0) / 2.0, 14.0, 14.0)
        if self._icon_kind == "lightning":
            draw_lightning(p, icon_rect, c.orange)
        else:
            draw_grid(p, icon_rect, c.ink if checked else c.muted)

        right_edge = self.width() - 10
        if self._warn_pill:
            if self._count > 0:
                badge_text = str(self._count)
                bf = QFont(self.font())
                bf.setPixelSize(11)
                bf.setWeight(QFont.Weight.DemiBold)
                p.setFont(bf)
                tw = QFontMetrics(bf).horizontalAdvance(badge_text)
                bw = max(22, tw + 13)
                bh = 19
                bx = right_edge - bw
                by = (self.height() - bh) / 2.0
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(c.orange))
                p.drawRoundedRect(QRectF(bx, by, bw, bh), bh / 2.0, bh / 2.0)
                p.setPen(QColor("#ffffff"))
                p.drawText(QRectF(bx, by, bw, bh), Qt.AlignmentFlag.AlignCenter, badge_text)
                right_edge = int(bx) - 6
        else:
            count_text = str(self._count)
            cf = QFont(self.font())
            cf.setPixelSize(11)
            cf.setWeight(QFont.Weight.DemiBold)
            p.setFont(cf)
            cw = QFontMetrics(cf).horizontalAdvance(count_text)
            p.setPen(QColor(c.subtle))
            p.drawText(QRect(right_edge - cw, 0, cw, self.height()),
                       Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, count_text)
            right_edge -= cw + 6

        tf = QFont(self.font())
        tf.setPixelSize(13)
        tf.setWeight(QFont.Weight.DemiBold if checked else QFont.Weight.Medium)
        p.setFont(tf)
        p.setPen(QColor(c.ink if checked or hovered else c.muted))
        text_rect = QRect(32, 0, max(0, right_edge - 32), self.height())
        p.drawText(text_rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, self._title)
        p.end()


class FlatComboBox(QComboBox):
    """Flat modern rounded combo box with custom vector chevron (eliminates native Win32 gray arrow)."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._colors = Colors()
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(31)

    def set_colors(self, colors: Colors) -> None:
        self._colors = colors
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        c = self._colors
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        focused = self.hasFocus()
        hovered = self.underMouse() and self.isEnabled()

        border = c.orange if focused else c.line_strong if hovered else c.line
        bg = c.card if self.isEnabled() else c.soft
        p.setPen(QPen(QColor(border), 1.0))
        p.setBrush(QColor(bg))
        p.drawRoundedRect(rect, 7.0, 7.0)

        tf = QFont(self.font())
        tf.setPixelSize(12)
        p.setFont(tf)
        p.setPen(QColor(c.ink if self.isEnabled() else c.subtle))
        text_rect = QRect(9, 0, max(0, self.width() - 28), self.height())
        elided = QFontMetrics(tf).elidedText(
            self.currentText(), Qt.TextElideMode.ElideRight, text_rect.width()
        )
        p.drawText(text_rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, elided)

        # Crisp vector chevron
        cx = self.width() - 14.0
        cy = self.height() / 2.0
        p.setPen(QPen(QColor(c.muted if self.isEnabled() else c.subtle), 1.6,
                      Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        p.drawLine(QPointF(cx - 3.5, cy - 1.6), QPointF(cx, cy + 2.0))
        p.drawLine(QPointF(cx, cy + 2.0), QPointF(cx + 3.5, cy - 1.6))
        p.end()


class FlowLayout(QLayout):
    """Compact wrapping horizontal flow layout for material requirement pills."""

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        h_spacing: int = 6,
        v_spacing: int = 6,
    ) -> None:
        super().__init__(parent)
        self._items: list[QLayoutItem] = []
        self._h_spacing = h_spacing
        self._v_spacing = v_spacing
        self.setContentsMargins(0, 0, 0, 0)

    def addItem(self, item: QLayoutItem) -> None:
        self._items.append(item)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, index: int) -> QLayoutItem | None:
        if 0 <= index < len(self._items):
            return self._items[index]
        return None

    def takeAt(self, index: int) -> QLayoutItem | None:
        if 0 <= index < len(self._items):
            return self._items.pop(index)
        return None

    def expandingDirections(self) -> Qt.Orientation:
        return Qt.Orientation(0)

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        return self._do_layout(QRect(0, 0, width, 0), dry_run=True)

    def setGeometry(self, rect: QRect) -> None:
        super().setGeometry(rect)
        self._do_layout(rect, dry_run=False)

    def sizeHint(self) -> QSize:
        return self.minimumSize()

    def minimumSize(self) -> QSize:
        size = QSize()
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        margins = self.contentsMargins()
        size += QSize(
            margins.left() + margins.right(),
            margins.top() + margins.bottom(),
        )
        return size

    def _do_layout(self, rect: QRect, *, dry_run: bool) -> int:
        margins = self.contentsMargins()
        effective = rect.adjusted(
            margins.left(), margins.top(), -margins.right(), -margins.bottom()
        )
        x = effective.x()
        y = effective.y()
        line_height = 0
        for item in self._items:
            hint = item.sizeHint()
            next_x = x + hint.width() + self._h_spacing
            if next_x - self._h_spacing > effective.right() + 1 and line_height > 0:
                x = effective.x()
                y = y + line_height + self._v_spacing
                next_x = x + hint.width() + self._h_spacing
                line_height = 0
            if not dry_run:
                item.setGeometry(QRect(QPoint(x, y), hint))
            x = next_x
            line_height = max(line_height, hint.height())
        return y + line_height - rect.y() + margins.bottom()
