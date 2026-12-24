"""v3 Settings & Management modal dialog for BaoGo workbench.

Replaces the legacy six-item MainWindow shell with a compact, dual-theme modal
containing only low-frequency management views:
  1. 材料模板 (Material Templates + v3 Template Editor / Custom Material Type dialogs)
  2. 设置与备份 (Appearance sync, Archive directory, Backup & Restore, About / Updates)
  3. 数据概览 (Restrained batch & monetary summary without legacy pending-list duplication)
"""
from __future__ import annotations

from collections import Counter
from collections.abc import Callable
import logging
import os
from pathlib import Path
import subprocess

from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPaintEvent, QPen
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QDialog,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)
from sqlalchemy.exc import SQLAlchemyError

from reimbursement_manager.database.models import MaterialType, Template
from reimbursement_manager.domain import ReimbursementStatus
from reimbursement_manager.services.desktop_integration_service import (
    DesktopIntegrationError,
    DesktopIntegrationService,
)
from reimbursement_manager.services.restore_service import (
    DatabaseReplacementError,
    InvalidBackupDatabaseError,
    RestoreServiceError,
    SafetyBackupError,
    UnknownSchemaRevisionError,
)
from reimbursement_manager.services.template_service import (
    DEFAULT_TEMPLATE_NAME,
    TemplateService,
    TemplateServiceError,
)
from reimbursement_manager.services.update_service import (
    EXECUTABLE_NAME,
    LATEST_RELEASE_PAGE,
    UpdateInfo,
)
from reimbursement_manager.services.workbench_service import WorkbenchService
from reimbursement_manager.ui.windows.update_dialog import (
    UpdateCheckWorker,
    UpdateContext,
    UpdateDialog,
)
from reimbursement_manager.ui.workbench.chrome import (
    Colors,
    ElidedLabel,
    FlowLayout,
    NIGHT,
    batch_ring_pixmap,
    brand_logo_pixmap,
    draw_chart,
    draw_layers,
    draw_sliders,
)
from reimbursement_manager.ui.workbench.editor import money
from reimbursement_manager.ui.workbench.listing import STATUS, warehouse_pending
from reimbursement_manager.updater import UPDATE_FLAG
from reimbursement_manager.version import __version__

logger = logging.getLogger(__name__)

SECTION_TEMPLATES = "templates"
SECTION_SETTINGS = "settings"
SECTION_OVERVIEW = "overview"

LEGACY_PAGE_TO_SECTION: dict[int, str] = {
    4: SECTION_TEMPLATES,
    5: SECTION_SETTINGS,
    0: SECTION_OVERVIEW,
}

_FONT_STACK = '"Segoe UI Variable Text","Segoe UI","Microsoft YaHei UI",sans-serif'


def resolve_section(page: int | str) -> str:
    """Map either a v3 section key or legacy integer index to a valid section key."""
    if isinstance(page, str) and page in (SECTION_TEMPLATES, SECTION_SETTINGS, SECTION_OVERVIEW):
        return page
    if isinstance(page, int):
        return LEGACY_PAGE_TO_SECTION.get(page, SECTION_TEMPLATES)
    return SECTION_TEMPLATES


def settings_dialog_style(c: Colors) -> str:
    """1:1 BaoGo v3 stylesheet for the Settings dialog and all its sub-dialogs."""
    scroll_thumb = "rgba(148,163,184,0.38)" if not c.dark else "rgba(148,163,184,0.28)"
    sec_text = "#334155" if not c.dark else "#e2e8f0"
    sec_hover_bg = "#f1f5f9" if not c.dark else "#23314d"
    danger_bg = "#fef2f2" if not c.dark else "#2d1619"
    danger_hover = "#fee2e2" if not c.dark else "#3b1b20"
    danger_border = "#fecaca" if not c.dark else "#7f1d1d"
    danger_ink = "#dc2626" if not c.dark else "#f87171"
    danger_ghost_ink = "#64748b" if not c.dark else "#94a3b8"
    opt_pill_bg = "#f1f5f9" if not c.dark else "#1e293b"
    opt_pill_border = "#e2e8f0" if not c.dark else "#334155"
    opt_pill_ink = "#475569" if not c.dark else "#94a3b8"
    seg_bg = "#e2e8f0" if not c.dark else "#0f172a"
    path_bg = "#f8fafc" if not c.dark else "#131c31"
    bar_track = "#e2e8f0" if not c.dark else "#1e293b"

    return f"""
    QWidget {{
        color:{c.ink};
        font-family:{_FONT_STACK};
        font-size:13px;
        background:transparent;
    }}
    QDialog, QDialog#settingsDialog, QDialog#templateEditorDialog,
    QDialog#newMaterialTypeDialog, QDialog#standardDialog, QMessageBox {{
        background:{c.soft};
        color:{c.ink};
        font-family:{_FONT_STACK};
        font-size:13px;
    }}
    QFrame#settingsRail {{
        background:{c.rail};
        border-right:1px solid {c.line};
    }}
    QFrame#settingsContentArea, QFrame#dialogBody {{
        background:{c.soft};
    }}
    QScrollArea {{
        background:transparent;
        border:none;
    }}
    QScrollArea > QWidget > QWidget {{
        background:transparent;
    }}
    QFrame#settingsCard, QFrame#templateCard, QFrame#overviewCard, QFrame#metricCard {{
        background:{c.card};
        border:1px solid {c.line};
        border-radius:10px;
    }}
    QFrame#emptyCard {{
        background:{c.card};
        border:1px dashed {c.line_strong};
        border-radius:10px;
    }}
    QFrame#materialRowCard {{
        background:{c.card};
        border:1px solid {c.line};
        border-radius:8px;
    }}
    QFrame#materialRowCard[checked="false"] {{
        background:{c.soft};
        border-color:{c.line};
    }}
    QFrame#dialogFooter {{
        background:{c.card};
        border-top:1px solid {c.line};
    }}
    QFrame#rowSep {{
        background:{c.line};
        max-height:1px;
        min-height:1px;
    }}
    QFrame#segmentedBar {{
        background:{seg_bg};
        border:1px solid {c.line};
        border-radius:8px;
    }}
    QLabel#railBrand {{
        font-size:13px;
        font-weight:700;
        color:{c.ink};
    }}
    QLabel#railVersion {{
        font-size:11px;
        color:{c.subtle};
    }}
    QLabel#pageHeading {{
        font-size:18px;
        font-weight:700;
        color:{c.ink};
    }}
    QLabel#pageSubheading {{
        font-size:12px;
        color:{c.muted};
    }}
    QLabel#groupHeading {{
        font-size:11px;
        font-weight:700;
        color:{c.subtle};
    }}
    QLabel#rowTitle, QLabel#cardTitle {{
        font-size:14px;
        font-weight:600;
        color:{c.ink};
    }}
    QLabel#rowDesc {{
        font-size:12px;
        color:{c.muted};
    }}
    QLabel#fieldLabel {{
        font-size:12px;
        font-weight:600;
        color:{c.muted};
    }}
    QLabel#dialogTitle {{
        font-size:16px;
        font-weight:700;
        color:{c.ink};
    }}
    QLabel#dialogHint {{
        font-size:12px;
        color:{c.muted};
    }}
    QLabel#inlineError {{
        background:{danger_bg};
        border:1px solid {danger_border};
        border-radius:8px;
        color:{danger_ink};
        padding:7px 11px;
        font-size:12px;
        font-weight:600;
    }}
    QLabel#resultBanner {{
        background:{c.cool};
        border:1px solid {c.good_border};
        border-radius:8px;
        color:{c.good_ink};
        padding:8px 11px;
        font-size:12px;
    }}
    QLabel#pathPill {{
        background:{path_bg};
        border:1px solid {c.line};
        border-radius:6px;
        color:{c.muted};
        padding:4px 9px;
        font-size:12px;
    }}
    QLabel#reqPill {{
        background:{c.cool};
        border:1px solid {c.good_border};
        border-radius:6px;
        color:{c.good_ink};
        padding:2px 8px;
        font-size:11px;
        font-weight:600;
    }}
    QLabel#optPill {{
        background:{opt_pill_bg};
        border:1px solid {opt_pill_border};
        border-radius:6px;
        color:{opt_pill_ink};
        padding:2px 8px;
        font-size:11px;
        font-weight:500;
    }}
    QLabel#defaultPill {{
        background:{c.warm};
        border:1px solid {c.orange_pill_border};
        border-radius:6px;
        color:{c.accent};
        padding:2px 7px;
        font-size:11px;
        font-weight:600;
    }}
    QLabel#statusTag {{
        border-radius:6px;
        padding:2px 7px;
        font-size:11px;
        font-weight:600;
    }}
    QLabel#statusTag[status="collecting"] {{
        background:{c.warm};
        color:{c.accent};
        border:1px solid {c.orange_pill_border};
    }}
    QLabel#statusTag[status="submitted"] {{
        background:{c.navy_soft};
        color:{c.navy};
        border:1px solid {c.line};
    }}
    QLabel#statusTag[status="reimbursed"] {{
        background:{c.cool};
        color:{c.good_ink};
        border:1px solid {c.good_border};
    }}
    QLabel#statusTag[status="archived"] {{
        background:{opt_pill_bg};
        color:{opt_pill_ink};
        border:1px solid {opt_pill_border};
    }}
    QLabel#metricLabel {{
        font-size:12px;
        font-weight:600;
        color:{c.muted};
    }}
    QLabel#metricValue {{
        font-size:20px;
        font-weight:700;
        color:{c.ink};
    }}
    QLabel#metricValue[accent="good"] {{
        color:{c.good_ink};
    }}
    QLabel#metricValue[accent="warn"] {{
        color:{c.accent};
    }}
    QLabel#metricFootnote {{
        font-size:11px;
        color:{c.subtle};
    }}
    QLabel#tabularAmount {{
        font-size:13px;
        font-weight:600;
        color:{c.ink};
    }}
    QLabel#batchProgressText {{
        font-size:12px;
        color:{c.muted};
    }}
    QLineEdit, QTextEdit {{
        background:{c.card};
        border:1px solid {c.line_strong};
        border-radius:8px;
        padding:6px 10px;
        color:{c.ink};
        selection-background-color:{c.orange};
        selection-color:#ffffff;
    }}
    QLineEdit {{
        min-height:20px;
    }}
    QLineEdit:hover, QTextEdit:hover {{
        border-color:{c.subtle};
    }}
    QLineEdit:focus, QTextEdit:focus {{
        border-color:{c.orange};
    }}
    QPushButton {{
        background:{c.card};
        border:1px solid {c.line_strong};
        border-radius:8px;
        color:{sec_text};
        padding:0 12px;
        min-height:30px;
        font-size:12px;
        font-weight:600;
    }}
    QPushButton:hover {{
        background:{sec_hover_bg};
        color:{c.ink};
    }}
    QPushButton:disabled {{
        background:{c.soft};
        border-color:{c.line};
        color:{c.subtle};
    }}
    QPushButton#primaryBtn, QPushButton#primaryButton {{
        background:{c.orange};
        border:1px solid {c.orange};
        border-radius:8px;
        color:#ffffff;
        padding:0 15px;
        min-height:32px;
        font-size:12px;
        font-weight:600;
    }}
    QPushButton#primaryBtn:hover, QPushButton#primaryButton:hover {{
        background:{c.orange_hover};
        border-color:{c.orange_hover};
        color:#ffffff;
    }}
    QPushButton#primaryBtn:disabled, QPushButton#primaryButton:disabled {{
        background:{c.line_strong};
        border-color:{c.line_strong};
        color:{c.paper};
    }}
    QPushButton#secondaryBtn, QPushButton#secondaryButton {{
        background:{c.card};
        border:1px solid {c.line_strong};
        border-radius:8px;
        color:{sec_text};
        padding:0 12px;
        min-height:30px;
        font-size:12px;
        font-weight:600;
    }}
    QPushButton#secondaryBtn:hover, QPushButton#secondaryButton:hover {{
        background:{sec_hover_bg};
        color:{c.ink};
    }}
    QPushButton#ghostDangerBtn {{
        background:transparent;
        border:1px solid transparent;
        border-radius:8px;
        color:{danger_ghost_ink};
        padding:0 11px;
        min-height:30px;
        font-size:12px;
        font-weight:600;
    }}
    QPushButton#ghostDangerBtn:hover {{
        background:{danger_bg};
        border-color:{danger_border};
        color:{danger_ink};
    }}
    QPushButton#ghostDangerBtn:disabled {{
        background:transparent;
        border-color:transparent;
        color:{c.subtle};
    }}
    QPushButton#dangerBtn {{
        background:{danger_bg};
        border:1px solid {danger_border};
        border-radius:8px;
        color:{danger_ink};
        padding:0 12px;
        min-height:30px;
        font-size:12px;
        font-weight:600;
    }}
    QPushButton#dangerBtn:hover {{
        background:{danger_hover};
        border-color:{danger_ink};
        color:{danger_ink};
    }}
    QPushButton#dangerBtn:disabled {{
        background:{c.soft};
        border-color:{c.line};
        color:{c.subtle};
    }}
    QPushButton#segmentBtn {{
        background:transparent;
        border:none;
        border-radius:6px;
        color:{c.muted};
        padding:0 12px;
        min-height:26px;
        max-height:26px;
        font-size:12px;
        font-weight:600;
    }}
    QPushButton#segmentBtn:hover {{
        color:{c.ink};
    }}
    QPushButton#segmentBtn[active="true"] {{
        background:{c.card};
        border:1px solid {c.line};
        color:{c.ink};
    }}
    QPushButton#requiredToggle {{
        background:{opt_pill_bg};
        border:1px solid {opt_pill_border};
        border-radius:6px;
        color:{opt_pill_ink};
        padding:0 10px;
        min-height:24px;
        max-height:24px;
        min-width:52px;
        font-size:11px;
        font-weight:600;
    }}
    QPushButton#requiredToggle:checked {{
        background:{c.cool};
        border-color:{c.good_border};
        color:{c.good_ink};
    }}
    QPushButton#requiredToggle:disabled {{
        background:transparent;
        border-color:{c.line};
        color:{c.subtle};
    }}
    QTextBrowser#updateNotes {{
        background:{c.card};
        border:1px solid {c.line};
        border-radius:8px;
        padding:8px;
        color:{c.ink};
    }}
    QProgressBar#updateProgress {{
        background:{bar_track};
        border:none;
        border-radius:3px;
        max-height:6px;
        min-height:6px;
        color:transparent;
    }}
    QProgressBar#updateProgress::chunk {{
        background:{c.orange};
        border-radius:3px;
    }}
    QScrollBar:vertical {{
        background:transparent;
        width:6px;
        margin:2px 1px;
    }}
    QScrollBar::handle:vertical {{
        background:{scroll_thumb};
        min-height:28px;
        border-radius:3px;
    }}
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical,
    QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
        height:0;
        background:transparent;
    }}
    """


def _center_on_parent(dialog: QDialog, parent: QWidget | None) -> None:
    """Center dialog gracefully over parent window within available screen bounds."""
    if parent is None:
        return
    anchor = parent.window()
    center = anchor.frameGeometry().center()
    screen = QApplication.screenAt(center) or anchor.screen()
    if screen is None:
        return
    bounds = screen.availableGeometry()
    w = dialog.width()
    h = dialog.height()
    x = max(bounds.left() + 8, min(center.x() - w // 2, bounds.right() - w - 8))
    y = max(bounds.top() + 8, min(center.y() - h // 2, bounds.bottom() - h - 8))
    dialog.move(QPoint(x, y))


def _repolish(widget: QWidget) -> None:
    widget.style().unpolish(widget)
    widget.style().polish(widget)


def _divider() -> QFrame:
    sep = QFrame()
    sep.setObjectName("rowSep")
    sep.setFixedHeight(1)
    return sep


class SettingsNavButton(QPushButton):
    """Floating rounded capsule navigation item for the Settings rail."""

    def __init__(self, title: str, icon_kind: str, section_key: str) -> None:
        super().__init__(title)
        self._title = title
        self._icon_kind = icon_kind
        self.section_key = section_key
        self._colors = Colors()
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(36)
        self.setObjectName("settingsNavItem")

    def set_colors(self, colors: Colors) -> None:
        self._colors = colors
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
            # Crisp left orange active indicator bar
            bar = QRectF(rect.left() + 4.0, rect.top() + 8.0, 3.0, rect.height() - 16.0)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(c.orange))
            p.drawRoundedRect(bar, 1.5, 1.5)
        elif hovered:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(c.hover))
            p.drawRoundedRect(rect, 8.0, 8.0)

        icon_rect = QRectF(14.0, (self.height() - 15.0) / 2.0, 15.0, 15.0)
        icon_color = c.orange if checked else c.ink if hovered else c.muted
        if self._icon_kind == "layers":
            draw_layers(p, icon_rect, icon_color)
        elif self._icon_kind == "sliders":
            draw_sliders(p, icon_rect, icon_color)
        else:
            draw_chart(p, icon_rect, icon_color)

        tf = QFont(self.font())
        tf.setPixelSize(13)
        tf.setWeight(QFont.Weight.DemiBold if checked else QFont.Weight.Medium)
        p.setFont(tf)
        p.setPen(QColor(c.ink if checked or hovered else c.muted))
        text_rect = QRect(38, 0, max(0, self.width() - 46), self.height())
        p.drawText(text_rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, self._title)
        p.end()


class CrispCheckBox(QCheckBox):
    """Custom-painted rounded checkbox with BaoGo orange checked state & vector checkmark."""

    def __init__(self, text: str, colors: Colors) -> None:
        super().__init__(text)
        self._colors = colors
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumHeight(24)

    def set_colors(self, colors: Colors) -> None:
        self._colors = colors
        self.update()

    def sizeHint(self) -> QSize:
        fm = QFontMetrics(self.font())
        return QSize(26 + fm.horizontalAdvance(self.text()) + 6, 26)

    def paintEvent(self, event: QPaintEvent) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        c = self._colors
        checked = self.isChecked()
        hovered = self.underMouse()

        box = QRectF(1.0, (self.height() - 16.0) / 2.0, 16.0, 16.0)
        if checked:
            p.setPen(QPen(QColor(c.orange), 1.2))
            p.setBrush(QColor(c.orange))
            p.drawRoundedRect(box, 4.5, 4.5)
            p.setPen(QPen(QColor("#ffffff"), 1.9, Qt.PenStyle.SolidLine,
                          Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            p.drawLine(QPointF(box.left() + 3.6, box.center().y() + 0.3),
                       QPointF(box.left() + 6.7, box.bottom() - 4.0))
            p.drawLine(QPointF(box.left() + 6.7, box.bottom() - 4.0),
                       QPointF(box.right() - 3.4, box.top() + 4.3))
        else:
            p.setPen(QPen(QColor(c.orange if hovered else c.line_strong), 1.3))
            p.setBrush(QColor(c.card))
            p.drawRoundedRect(box, 4.5, 4.5)

        tf = QFont(self.font())
        tf.setPixelSize(13)
        tf.setWeight(QFont.Weight.DemiBold if checked else QFont.Weight.Normal)
        p.setFont(tf)
        p.setPen(QColor(c.ink if checked else c.muted))
        text_rect = QRect(26, 0, max(0, self.width() - 28), self.height())
        p.drawText(text_rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, self.text())
        p.end()


class ThinProgressBar(QWidget):
    """Crisp 4px pill progress bar painted directly in v3 colors."""

    def __init__(self, ratio: float, complete: bool, colors: Colors) -> None:
        super().__init__()
        self._ratio = max(0.0, min(1.0, ratio))
        self._complete = complete
        self._colors = colors
        self.setFixedSize(72, 6)

    def paintEvent(self, event: QPaintEvent) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        c = self._colors
        track = QRectF(0.0, 1.0, float(self.width()), 4.0)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(c.line if not c.dark else "#1e293b"))
        p.drawRoundedRect(track, 2.0, 2.0)
        if self._ratio > 0:
            fill_w = max(6.0, track.width() * self._ratio)
            fill = QRectF(0.0, 1.0, fill_w, 4.0)
            p.setBrush(QColor(c.good if self._complete else c.orange))
            p.drawRoundedRect(fill, 2.0, 2.0)
        p.end()


class NewMaterialTypeV3Dialog(QDialog):
    """v3 modal sub-dialog for adding a reusable custom material type."""

    def __init__(self, colors: Colors, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._colors = colors
        self.setObjectName("newMaterialTypeDialog")
        self.setWindowTitle("新增材料类型")
        self.setMinimumWidth(420)
        self.setStyleSheet(settings_dialog_style(colors))

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        body = QFrame()
        body.setObjectName("dialogBody")
        body_layout = QVBoxLayout(body)
        body_layout.setContentsMargins(22, 20, 22, 16)
        body_layout.setSpacing(12)

        title = QLabel("新增材料类型")
        title.setObjectName("dialogTitle")
        body_layout.addWidget(title)

        hint = QLabel("创建后可在所有报销模板中重复选用。")
        hint.setObjectName("dialogHint")
        body_layout.addWidget(hint)

        name_lbl = QLabel("材料名称 *")
        name_lbl.setObjectName("fieldLabel")
        body_layout.addWidget(name_lbl)
        self.name_input = QLineEdit()
        self.name_input.setPlaceholderText("例如：验收单、保修卡、快递单")
        self.name_input.setMaxLength(100)
        body_layout.addWidget(self.name_input)

        desc_lbl = QLabel("说明（可选）")
        desc_lbl.setObjectName("fieldLabel")
        body_layout.addWidget(desc_lbl)
        self.description_input = QTextEdit()
        self.description_input.setFixedHeight(58)
        self.description_input.setPlaceholderText("简述该材料的用途或采集要求")
        body_layout.addWidget(self.description_input)

        self.error_label = QLabel()
        self.error_label.setObjectName("inlineError")
        self.error_label.setWordWrap(True)
        self.error_label.hide()
        body_layout.addWidget(self.error_label)
        root.addWidget(body, 1)

        footer = QFrame()
        footer.setObjectName("dialogFooter")
        foot_layout = QHBoxLayout(footer)
        foot_layout.setContentsMargins(22, 12, 22, 12)
        foot_layout.setSpacing(8)
        foot_layout.addStretch()

        self.cancel_button = QPushButton("取消")
        self.cancel_button.setObjectName("secondaryBtn")
        self.cancel_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.cancel_button.clicked.connect(self.reject)

        self.save_button = QPushButton("添加材料")
        self.save_button.setObjectName("primaryBtn")
        self.save_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.save_button.clicked.connect(self._accept_if_valid)

        foot_layout.addWidget(self.cancel_button)
        foot_layout.addWidget(self.save_button)
        root.addWidget(footer)

        self.name_input.textChanged.connect(lambda: self.error_label.hide())
        self.adjustSize()
        _center_on_parent(self, parent)

    def _accept_if_valid(self) -> None:
        if not self.material_name():
            self.error_label.setText("材料名称不能为空。")
            self.error_label.show()
            self.name_input.setFocus()
            return
        self.accept()

    def material_name(self) -> str:
        return self.name_input.text().strip()

    def description(self) -> str | None:
        text = self.description_input.toPlainText().strip()
        return text or None


class TemplateEditorV3Dialog(QDialog):
    """v3 modal dialog for creating or editing a material template."""

    def __init__(
        self,
        template_service: TemplateService,
        material_types: list[MaterialType],
        colors: Colors,
        template: Template | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._template_service = template_service
        self._template = template
        self._colors = colors
        self.template_id: int | None = None
        self.material_inputs: dict[str, tuple[CrispCheckBox, QPushButton]] = {}
        self._material_cards: dict[str, QFrame] = {}

        is_edit = template is not None
        self.setObjectName("templateEditorDialog")
        self.setWindowTitle("编辑模板" if is_edit else "新建模板")
        self.setMinimumSize(500, 520)
        self.resize(540, 600)
        self.setStyleSheet(settings_dialog_style(colors))

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        body = QFrame()
        body.setObjectName("dialogBody")
        body_layout = QVBoxLayout(body)
        body_layout.setContentsMargins(24, 18, 24, 12)
        body_layout.setSpacing(10)

        header = QVBoxLayout()
        header.setSpacing(3)
        title = QLabel("编辑模板" if is_edit else "新建模板")
        title.setObjectName("dialogTitle")
        header.addWidget(title)
        hint = QLabel("保存后，使用此模板的物品将同步更新材料清单。")
        hint.setObjectName("dialogHint")
        hint.setWordWrap(True)
        header.addWidget(hint)
        body_layout.addLayout(header)

        name_lbl = QLabel("模板名称 *")
        name_lbl.setObjectName("fieldLabel")
        body_layout.addWidget(name_lbl)
        self.name_input = QLineEdit(template.name if template is not None else "")
        self.name_input.setPlaceholderText("例如：实验耗材采购、差旅报销")
        self.name_input.setMaxLength(120)
        body_layout.addWidget(self.name_input)

        desc_lbl = QLabel("描述（可选）")
        desc_lbl.setObjectName("fieldLabel")
        body_layout.addWidget(desc_lbl)
        self.description_input = QTextEdit(
            (template.description or "") if template is not None else ""
        )
        self.description_input.setPlaceholderText("简述此模板的适用场景")
        self.description_input.setFixedHeight(48)
        body_layout.addWidget(self.description_input)

        mat_header = QHBoxLayout()
        mat_header.setContentsMargins(0, 4, 0, 0)
        mat_title = QLabel("模板材料")
        mat_title.setObjectName("fieldLabel")
        mat_header.addWidget(mat_title)
        mat_header.addStretch()
        self.add_material_type_button = QPushButton("+ 新增材料类型")
        self.add_material_type_button.setObjectName("secondaryBtn")
        self.add_material_type_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.add_material_type_button.setFixedHeight(28)
        self.add_material_type_button.clicked.connect(self._add_custom_material_type)
        mat_header.addWidget(self.add_material_type_button)
        body_layout.addLayout(mat_header)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        list_host = QWidget()
        self._material_list_layout = QVBoxLayout(list_host)
        self._material_list_layout.setContentsMargins(0, 0, 4, 0)
        self._material_list_layout.setSpacing(6)

        selected = {
            value.material_type.code: value.required
            for value in (template.materials if template is not None else ())
        }
        for material_type in material_types:
            self._append_material_row(
                material_type,
                checked=material_type.code in selected,
                required=selected.get(material_type.code, True),
            )
        self._material_list_layout.addStretch()
        scroll.setWidget(list_host)
        body_layout.addWidget(scroll, 1)

        self.error_label = QLabel()
        self.error_label.setObjectName("inlineError")
        self.error_label.setWordWrap(True)
        self.error_label.hide()
        body_layout.addWidget(self.error_label)
        root.addWidget(body, 1)

        footer = QFrame()
        footer.setObjectName("dialogFooter")
        foot_layout = QHBoxLayout(footer)
        foot_layout.setContentsMargins(24, 12, 24, 12)
        foot_layout.setSpacing(8)
        foot_layout.addStretch()

        self.cancel_button = QPushButton("取消")
        self.cancel_button.setObjectName("secondaryBtn")
        self.cancel_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.cancel_button.clicked.connect(self.reject)

        self.save_button = QPushButton("保存模板" if is_edit else "创建模板")
        self.save_button.setObjectName("primaryBtn")
        self.save_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.save_button.clicked.connect(self._save)

        foot_layout.addWidget(self.cancel_button)
        foot_layout.addWidget(self.save_button)
        root.addWidget(footer)

        self.name_input.textChanged.connect(lambda: self.error_label.hide())
        _center_on_parent(self, parent)

    def _append_material_row(
        self,
        material_type: MaterialType,
        *,
        checked: bool,
        required: bool = True,
    ) -> None:
        code = material_type.code
        if code in self.material_inputs:
            return

        card = QFrame()
        card.setObjectName("materialRowCard")
        card.setProperty("checked", "true" if checked else "false")
        row = QHBoxLayout(card)
        row.setContentsMargins(12, 8, 12, 8)
        row.setSpacing(8)

        included = CrispCheckBox(material_type.name, self._colors)
        included.setChecked(checked)
        if material_type.description:
            included.setToolTip(material_type.description)

        req_btn = QPushButton("必需" if required else "可选")
        req_btn.setObjectName("requiredToggle")
        req_btn.setCheckable(True)
        req_btn.setChecked(required)
        req_btn.setEnabled(checked)
        req_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        req_btn.setToolTip("点击切换此材料为必需或可选")

        def _sync_row_state(is_checked: bool) -> None:
            req_btn.setEnabled(is_checked)
            card.setProperty("checked", "true" if is_checked else "false")
            _repolish(card)
            req_btn.setText(
                ("必需" if req_btn.isChecked() else "可选") if is_checked else "未选"
            )
            self.error_label.hide()

        def _sync_req_label(is_required: bool) -> None:
            if included.isChecked():
                req_btn.setText("必需" if is_required else "可选")

        if not checked:
            req_btn.setText("未选")

        included.toggled.connect(_sync_row_state)
        req_btn.toggled.connect(_sync_req_label)

        row.addWidget(included, 1)
        row.addWidget(req_btn, 0)

        insert_pos = max(0, self._material_list_layout.count() - 1)
        if self._material_list_layout.count() == 0:
            self._material_list_layout.addWidget(card)
        else:
            last_item = self._material_list_layout.itemAt(self._material_list_layout.count() - 1)
            if last_item is not None and last_item.spacerItem() is not None:
                self._material_list_layout.insertWidget(insert_pos, card)
            else:
                self._material_list_layout.addWidget(card)

        self.material_inputs[code] = (included, req_btn)
        self._material_cards[code] = card

    def _add_custom_material_type(self) -> None:
        dialog = NewMaterialTypeV3Dialog(self._colors, self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        try:
            material_type = self._template_service.create_material_type(
                dialog.material_name(), dialog.description()
            )
        except (TemplateServiceError, ValueError, SQLAlchemyError) as error:
            logger.warning("Failed to create a custom material type", exc_info=error)
            self.error_label.setText(str(error))
            self.error_label.show()
            return
        self._append_material_row(material_type, checked=True, required=True)

    def _save(self) -> None:
        selected = {
            code: req_btn.isChecked()
            for code, (included, req_btn) in self.material_inputs.items()
            if included.isChecked()
        }
        if not self.name_input.text().strip():
            self.error_label.setText("模板名称不能为空。")
            self.error_label.show()
            self.name_input.setFocus()
            return
        if not selected:
            self.error_label.setText("请至少勾选一项材料。")
            self.error_label.show()
            return

        try:
            if self._template is None:
                saved = self._template_service.create_template(
                    self.name_input.text(),
                    self.description_input.toPlainText(),
                    materials=selected,
                )
            else:
                saved = self._template_service.update_template(
                    self._template.id,
                    name=self.name_input.text(),
                    description=self.description_input.toPlainText(),
                    materials=selected,
                )
            self.template_id = saved.id
        except (TemplateServiceError, ValueError, SQLAlchemyError) as error:
            logger.exception("Failed to save template")
            self.error_label.setText(str(error))
            self.error_label.show()
            return
        self.accept()


class SettingsDialog(QDialog):
    """Clean BaoGo v3 Settings & Management modal dialog."""

    templates_changed = Signal()

    def __init__(
        self,
        services: WorkbenchService,
        *,
        dark: bool = False,
        initial_section: int | str = SECTION_SETTINGS,
        on_theme_changed: Callable[[bool], None] | None = None,
        on_templates_changed: Callable[[], None] | None = None,
        update_context: UpdateContext | None = None,
        trial: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.services = services
        self._dark = dark
        self._colors = NIGHT if dark else Colors()
        self._on_theme_changed = on_theme_changed
        self._on_templates_changed = on_templates_changed
        self._update_context = update_context
        self._trial = trial
        self._desktop = DesktopIntegrationService()
        self._check_worker: UpdateCheckWorker | None = None
        self._download_dialog: UpdateDialog | None = None
        self.changed = False

        self.setObjectName("settingsDialog")
        self.setWindowTitle("豹销 BaoGo · 设置与管理")
        self.setMinimumSize(680, 460)
        self.resize(840, 620)

        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # ── Left Rail (only low-frequency management sections) ──
        self.rail = QFrame()
        self.rail.setObjectName("settingsRail")
        self.rail.setFixedWidth(184)
        rail_layout = QVBoxLayout(self.rail)
        rail_layout.setContentsMargins(12, 18, 12, 14)
        rail_layout.setSpacing(4)

        brand_row = QHBoxLayout()
        brand_row.setContentsMargins(6, 0, 6, 12)
        brand_row.setSpacing(8)
        self.brand_logo = QLabel()
        self.brand_logo.setFixedSize(20, 20)
        brand_title = QLabel("设置与管理")
        brand_title.setObjectName("railBrand")
        brand_row.addWidget(self.brand_logo)
        brand_row.addWidget(brand_title)
        brand_row.addStretch()
        rail_layout.addLayout(brand_row)

        self.nav_buttons: dict[str, SettingsNavButton] = {}
        for key, title, icon_kind in (
            (SECTION_TEMPLATES, "材料模板", "layers"),
            (SECTION_SETTINGS, "设置与备份", "sliders"),
            (SECTION_OVERVIEW, "数据概览", "chart"),
        ):
            btn = SettingsNavButton(title, icon_kind, key)
            btn.clicked.connect(lambda _=False, s=key: self.select_section(s))
            self.nav_buttons[key] = btn
            rail_layout.addWidget(btn)

        rail_layout.addStretch()
        ver_text = f"v{__version__} · 试用版" if trial else f"v{__version__}"
        self.rail_version = QLabel(ver_text)
        self.rail_version.setObjectName("railVersion")
        self.rail_version.setContentsMargins(8, 0, 8, 0)
        rail_layout.addWidget(self.rail_version)
        root.addWidget(self.rail)

        # ── Right Content Area ──
        self.content_area = QFrame()
        self.content_area.setObjectName("settingsContentArea")
        content_layout = QVBoxLayout(self.content_area)
        content_layout.setContentsMargins(0, 0, 0, 0)
        content_layout.setSpacing(0)

        self.pages = QStackedWidget()
        self._page_widgets: dict[str, QWidget] = {
            SECTION_TEMPLATES: self._build_templates_page(),
            SECTION_SETTINGS: self._build_settings_page(),
            SECTION_OVERVIEW: self._build_overview_page(),
        }
        for widget in self._page_widgets.values():
            self.pages.addWidget(widget)
        content_layout.addWidget(self.pages, 1)
        root.addWidget(self.content_area, 1)

        self.apply_theme(dark)
        self.select_section(resolve_section(initial_section))
        _center_on_parent(self, parent)

    # ── Theme & Navigation ──────────────────────────────────────────────────

    @property
    def dark(self) -> bool:
        return self._dark

    @property
    def current_section(self) -> str:
        current = self.pages.currentWidget()
        for key, widget in self._page_widgets.items():
            if widget is current:
                return key
        return SECTION_TEMPLATES

    def apply_theme(self, dark: bool) -> None:
        self._dark = dark
        self._colors = NIGHT if dark else Colors()
        self.setStyleSheet(settings_dialog_style(self._colors))
        dpr = max(2.0, self.devicePixelRatioF())
        self.brand_logo.setPixmap(brand_logo_pixmap(20, dark=dark, dpr=dpr))
        self.about_logo.setPixmap(brand_logo_pixmap(36, dark=dark, dpr=dpr))
        for btn in self.nav_buttons.values():
            btn.set_colors(self._colors)
        self._sync_theme_segment()
        self.refresh_overview()

    def _switch_theme(self, dark: bool) -> None:
        if dark == self._dark:
            return
        self.apply_theme(dark)
        if self._on_theme_changed is not None:
            self._on_theme_changed(dark)

    def _sync_theme_segment(self) -> None:
        self.light_theme_btn.setProperty("active", "false" if self._dark else "true")
        self.dark_theme_btn.setProperty("active", "true" if self._dark else "false")
        _repolish(self.light_theme_btn)
        _repolish(self.dark_theme_btn)

    def select_section(self, section: int | str) -> None:
        key = resolve_section(section)
        for nav_key, btn in self.nav_buttons.items():
            btn.setChecked(nav_key == key)
        self.pages.setCurrentWidget(self._page_widgets[key])
        if key == SECTION_TEMPLATES:
            self.refresh_templates()
        elif key == SECTION_OVERVIEW:
            self.refresh_overview()

    # ── Section 1: Material Templates ───────────────────────────────────────

    def _build_templates_page(self) -> QWidget:
        page = QWidget()
        page.setObjectName("templatesSectionPage")
        outer = QVBoxLayout(page)
        outer.setContentsMargins(28, 24, 28, 20)
        outer.setSpacing(16)

        header = QHBoxLayout()
        header.setSpacing(12)
        title_box = QVBoxLayout()
        title_box.setSpacing(3)
        title = QLabel("材料模板")
        title.setObjectName("pageHeading")
        subtitle = QLabel("管理新建报销物品时自动生成的材料清单")
        subtitle.setObjectName("pageSubheading")
        title_box.addWidget(title)
        title_box.addWidget(subtitle)
        header.addLayout(title_box, 1)

        self.new_template_button = QPushButton("+ 新建模板")
        self.new_template_button.setObjectName("primaryBtn")
        self.new_template_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.new_template_button.clicked.connect(lambda: self._open_template_editor(None))
        header.addWidget(self.new_template_button, 0, Qt.AlignmentFlag.AlignVCenter)
        outer.addLayout(header)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        container = QWidget()
        self.template_cards_layout = QVBoxLayout(container)
        self.template_cards_layout.setContentsMargins(0, 0, 4, 8)
        self.template_cards_layout.setSpacing(10)
        scroll.setWidget(container)
        outer.addWidget(scroll, 1)

        self.template_cards: list[QFrame] = []
        return page

    def refresh_templates(self) -> None:
        while self.template_cards_layout.count():
            child = self.template_cards_layout.takeAt(0)
            if child.widget() is not None:
                child.widget().deleteLater()
        self.template_cards = []

        try:
            templates = self.services.templates.list_templates()
        except (TemplateServiceError, SQLAlchemyError):
            logger.exception("Failed to list templates")
            templates = []

        if not templates:
            empty = QFrame()
            empty.setObjectName("emptyCard")
            el = QVBoxLayout(empty)
            el.setContentsMargins(24, 32, 24, 32)
            el.setSpacing(8)
            el.setAlignment(Qt.AlignmentFlag.AlignCenter)
            t = QLabel("暂无材料模板")
            t.setObjectName("cardTitle")
            t.setAlignment(Qt.AlignmentFlag.AlignCenter)
            d = QLabel("创建模板后，新建报销物品时可一键生成材料清单。")
            d.setObjectName("rowDesc")
            d.setAlignment(Qt.AlignmentFlag.AlignCenter)
            btn = QPushButton("+ 新建模板")
            btn.setObjectName("primaryBtn")
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda: self._open_template_editor(None))
            el.addWidget(t)
            el.addWidget(d)
            el.addSpacing(6)
            el.addWidget(btn, 0, Qt.AlignmentFlag.AlignCenter)
            self.template_cards_layout.addWidget(empty)
            self.template_cards_layout.addStretch()
            return

        for template in templates:
            card = self._build_template_card(template)
            self.template_cards.append(card)
            self.template_cards_layout.addWidget(card)
        self.template_cards_layout.addStretch()

    def _build_template_card(self, template: Template) -> QFrame:
        card = QFrame()
        card.setObjectName("templateCard")
        card.setProperty("templateId", template.id)
        layout = QHBoxLayout(card)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(14)

        left = QVBoxLayout()
        left.setSpacing(7)

        title_row = QHBoxLayout()
        title_row.setContentsMargins(0, 0, 0, 0)
        title_row.setSpacing(8)
        name_lbl = QLabel(template.name)
        name_lbl.setObjectName("cardTitle")
        title_row.addWidget(name_lbl)

        if template.name == DEFAULT_TEMPLATE_NAME:
            default_tag = QLabel("默认")
            default_tag.setObjectName("defaultPill")
            title_row.addWidget(default_tag)

        req_count = sum(1 for m in template.materials if m.required)
        opt_count = len(template.materials) - req_count
        summary_parts = [f"{req_count} 项必需"]
        if opt_count:
            summary_parts.append(f"{opt_count} 项可选")
        count_lbl = QLabel(" · ".join(summary_parts))
        count_lbl.setObjectName("optPill")
        title_row.addWidget(count_lbl)
        title_row.addStretch()
        left.addLayout(title_row)

        if template.description:
            desc_lbl = QLabel(template.description)
            desc_lbl.setObjectName("rowDesc")
            desc_lbl.setWordWrap(True)
            left.addWidget(desc_lbl)

        pills_host = QWidget()
        pills_flow = FlowLayout(pills_host, h_spacing=6, v_spacing=6)
        ordered = sorted(template.materials, key=lambda m: (not m.required, m.sort_order, m.id))
        for mat in ordered:
            pill_text = mat.material_type.name if mat.required else f"{mat.material_type.name} · 可选"
            pill = QLabel(pill_text)
            pill.setObjectName("reqPill" if mat.required else "optPill")
            pills_flow.addWidget(pill)
        left.addWidget(pills_host)

        layout.addLayout(left, 1)

        actions = QHBoxLayout()
        actions.setSpacing(6)
        edit_btn = QPushButton("编辑")
        edit_btn.setObjectName("secondaryBtn")
        edit_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        edit_btn.clicked.connect(
            lambda _=False, tid=template.id: self._open_template_editor(tid)
        )
        delete_btn = QPushButton("删除")
        delete_btn.setObjectName("ghostDangerBtn")
        delete_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        delete_btn.clicked.connect(
            lambda _=False, tid=template.id, tname=template.name: self._delete_template(tid, tname)
        )
        actions.addWidget(edit_btn)
        actions.addWidget(delete_btn)
        layout.addLayout(actions, 0)
        return card

    def _open_template_editor(self, template_id: int | None) -> None:
        try:
            template = (
                self.services.templates.get_template(template_id)
                if template_id is not None
                else None
            )
            material_types = self.services.templates.list_material_types()
        except (TemplateServiceError, SQLAlchemyError) as error:
            logger.exception("Failed to open template editor")
            QMessageBox.warning(self, "无法打开模板", str(error))
            return

        dialog = TemplateEditorV3Dialog(
            self.services.templates,
            material_types,
            self._colors,
            template=template,
            parent=self,
        )
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.changed = True
            self.refresh_templates()
            self._notify_templates_changed()

    def _delete_template(self, template_id: int, name: str) -> None:
        linked_count = sum(
            1 for row in self.services.list_rows().values()
            if row.item.template_id == template_id
        )
        if linked_count > 0:
            body = (
                f"确定删除模板「{name}」吗？\n"
                f"当前有 {linked_count} 件物品关联此模板，删除后这些物品将保留现有材料清单，不再随模板同步。"
            )
        else:
            body = f"确定删除模板「{name}」吗？\n已创建物品的材料清单不会受影响。"

        confirmed = QMessageBox.question(
            self,
            "删除模板",
            body,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if confirmed != QMessageBox.StandardButton.Yes:
            return
        try:
            self.services.templates.delete_template(template_id)
        except (TemplateServiceError, SQLAlchemyError) as error:
            logger.exception("Failed to delete template %s", template_id)
            QMessageBox.warning(self, "无法删除模板", str(error) or "删除模板失败，请稍后重试。")
            return
        self.changed = True
        self.refresh_templates()
        self._notify_templates_changed()

    def _notify_templates_changed(self) -> None:
        self.templates_changed.emit()
        if self._on_templates_changed is not None:
            self._on_templates_changed()

    # ── Section 2: Settings & Backup ────────────────────────────────────────

    def _build_settings_page(self) -> QWidget:
        page = QWidget()
        page.setObjectName("settingsSectionPage")
        outer = QVBoxLayout(page)
        outer.setContentsMargins(0, 0, 0, 0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        outer.addWidget(scroll)

        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(28, 20, 28, 20)
        layout.setSpacing(12)

        header = QVBoxLayout()
        header.setSpacing(2)
        title = QLabel("设置与备份")
        title.setObjectName("pageHeading")
        subtitle = QLabel("管理外观偏好、本地数据存储与数据库备份")
        subtitle.setObjectName("pageSubheading")
        header.addWidget(title)
        header.addWidget(subtitle)
        layout.addLayout(header)

        # ── Group 1: Appearance & Workbench ──
        layout.addWidget(self._group_heading("外观与工作台"))
        appearance_card = QFrame()
        appearance_card.setObjectName("settingsCard")
        app_layout = QVBoxLayout(appearance_card)
        app_layout.setContentsMargins(16, 12, 16, 12)
        app_layout.setSpacing(0)

        theme_row = QHBoxLayout()
        theme_row.setSpacing(12)
        theme_meta = QVBoxLayout()
        theme_meta.setSpacing(2)
        theme_title = QLabel("界面外观")
        theme_title.setObjectName("rowTitle")
        theme_desc = QLabel("实时切换清爽浅色或深海暗色，主工作台同步生效")
        theme_desc.setObjectName("rowDesc")
        theme_meta.addWidget(theme_title)
        theme_meta.addWidget(theme_desc)
        theme_row.addLayout(theme_meta, 1)

        seg_frame = QFrame()
        seg_frame.setObjectName("segmentedBar")
        seg_layout = QHBoxLayout(seg_frame)
        seg_layout.setContentsMargins(3, 3, 3, 3)
        seg_layout.setSpacing(2)
        self.light_theme_btn = QPushButton("清爽浅色")
        self.light_theme_btn.setObjectName("segmentBtn")
        self.light_theme_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.light_theme_btn.clicked.connect(lambda: self._switch_theme(False))
        self.dark_theme_btn = QPushButton("深海暗色")
        self.dark_theme_btn.setObjectName("segmentBtn")
        self.dark_theme_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.dark_theme_btn.clicked.connect(lambda: self._switch_theme(True))
        seg_layout.addWidget(self.light_theme_btn)
        seg_layout.addWidget(self.dark_theme_btn)
        theme_row.addWidget(seg_frame, 0, Qt.AlignmentFlag.AlignVCenter)
        app_layout.addLayout(theme_row)
        layout.addWidget(appearance_card)

        # ── Group 2: Storage & Backup ──
        layout.addWidget(self._group_heading("数据存储与备份"))
        data_card = QFrame()
        data_card.setObjectName("settingsCard")
        data_layout = QVBoxLayout(data_card)
        data_layout.setContentsMargins(16, 12, 16, 12)
        data_layout.setSpacing(11)

        # Row: Archive Root
        archive_block = QVBoxLayout()
        archive_block.setSpacing(8)
        archive_top = QHBoxLayout()
        archive_top.setSpacing(12)
        archive_meta = QVBoxLayout()
        archive_meta.setSpacing(2)
        archive_title = QLabel("报销附件归档目录")
        archive_title.setObjectName("rowTitle")
        archive_desc = QLabel("所有上传的发票、截图与实物照片均按批次整理保存在此目录")
        archive_desc.setObjectName("rowDesc")
        archive_meta.addWidget(archive_title)
        archive_meta.addWidget(archive_desc)
        archive_top.addLayout(archive_meta, 1)

        self._archive_root_path: Path | None = self.services.settings.archive_root
        self.open_archive_root_button = QPushButton("打开目录")
        self.open_archive_root_button.setObjectName("secondaryBtn")
        self.open_archive_root_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.open_archive_root_button.setEnabled(self._archive_root_path is not None)
        self.open_archive_root_button.clicked.connect(self._open_archive_root)
        archive_top.addWidget(self.open_archive_root_button, 0, Qt.AlignmentFlag.AlignVCenter)
        archive_block.addLayout(archive_top)

        self.archive_root_label = QLabel(
            str(self._archive_root_path) if self._archive_root_path else "未配置"
        )
        self.archive_root_label.setObjectName("pathPill")
        self.archive_root_label.setWordWrap(True)
        self.archive_root_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        archive_block.addWidget(self.archive_root_label)
        data_layout.addLayout(archive_block)

        data_layout.addWidget(_divider())

        # Row: Backup Database
        backup_block = QVBoxLayout()
        backup_block.setSpacing(8)
        backup_row = QHBoxLayout()
        backup_row.setSpacing(12)
        backup_meta = QVBoxLayout()
        backup_meta.setSpacing(2)
        backup_title = QLabel("备份数据库")
        backup_title.setObjectName("rowTitle")
        backup_desc = QLabel("导出 SQLite 数据库与元信息文件，不包含图片、PDF 等附件原件")
        backup_desc.setObjectName("rowDesc")
        backup_desc.setWordWrap(True)
        backup_meta.addWidget(backup_title)
        backup_meta.addWidget(backup_desc)
        backup_row.addLayout(backup_meta, 1)

        self.backup_database_button = QPushButton("备份数据库")
        self.backup_database_button.setObjectName("secondaryBtn")
        self.backup_database_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.backup_database_button.clicked.connect(self._backup_database)
        backup_row.addWidget(self.backup_database_button, 0, Qt.AlignmentFlag.AlignVCenter)
        backup_block.addLayout(backup_row)

        self.backup_result_label = QLabel()
        self.backup_result_label.setObjectName("resultBanner")
        self.backup_result_label.setWordWrap(True)
        self.backup_result_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        self.backup_result_label.hide()
        backup_block.addWidget(self.backup_result_label)
        data_layout.addLayout(backup_block)

        data_layout.addWidget(_divider())

        # Row: Restore Database
        restore_block = QVBoxLayout()
        restore_block.setSpacing(8)
        restore_row = QHBoxLayout()
        restore_row.setSpacing(12)
        restore_meta = QVBoxLayout()
        restore_meta.setSpacing(2)
        restore_title = QLabel("恢复数据库")
        restore_title.setObjectName("rowTitle")
        restore_desc = QLabel("替换当前数据库，系统会先自动留存安全备份；附件目录不受影响")
        restore_desc.setObjectName("rowDesc")
        restore_desc.setWordWrap(True)
        restore_meta.addWidget(restore_title)
        restore_meta.addWidget(restore_desc)
        restore_row.addLayout(restore_meta, 1)

        self.restore_database_button = QPushButton("恢复数据库")
        self.restore_database_button.setObjectName("dangerBtn")
        self.restore_database_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.restore_database_button.clicked.connect(self._restore_database)
        restore_row.addWidget(self.restore_database_button, 0, Qt.AlignmentFlag.AlignVCenter)
        restore_block.addLayout(restore_row)

        self.restore_result_label = QLabel()
        self.restore_result_label.setObjectName("resultBanner")
        self.restore_result_label.setWordWrap(True)
        self.restore_result_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        self.restore_result_label.hide()
        restore_block.addWidget(self.restore_result_label)
        data_layout.addLayout(restore_block)

        layout.addWidget(data_card)

        # ── Group 3: About & Updates ──
        layout.addWidget(self._group_heading("关于豹销"))
        about_card = QFrame()
        about_card.setObjectName("settingsCard")
        about_layout = QVBoxLayout(about_card)
        about_layout.setContentsMargins(16, 12, 16, 12)
        about_layout.setSpacing(11)

        about_row = QHBoxLayout()
        about_row.setSpacing(12)
        self.about_logo = QLabel()
        self.about_logo.setFixedSize(36, 36)
        about_row.addWidget(self.about_logo, 0, Qt.AlignmentFlag.AlignVCenter)
        about_meta = QVBoxLayout()
        about_meta.setSpacing(2)
        about_title = QLabel("豹销 BaoGo")
        about_title.setObjectName("rowTitle")
        about_desc_text = (
            "独立试用版 · 数据隔离在 BaoGo-Trial 目录，已禁用自动更新"
            if self._trial
            else "本地优先的个人报销材料整理工具"
        )
        about_desc = QLabel(about_desc_text)
        about_desc.setObjectName("rowDesc")
        about_desc.setWordWrap(True)
        about_meta.addWidget(about_title)
        about_meta.addWidget(about_desc)
        about_row.addLayout(about_meta, 1)

        badges = QHBoxLayout()
        badges.setSpacing(6)
        if self._trial:
            trial_pill = QLabel("独立试用版")
            trial_pill.setObjectName("defaultPill")
            trial_pill.setFixedHeight(24)
            badges.addWidget(trial_pill, 0, Qt.AlignmentFlag.AlignVCenter)
        self.application_version_label = QLabel(f"v{__version__}")
        self.application_version_label.setObjectName("optPill")
        self.application_version_label.setFixedHeight(24)
        badges.addWidget(self.application_version_label, 0, Qt.AlignmentFlag.AlignVCenter)
        about_row.addLayout(badges, 0)
        about_layout.addLayout(about_row)

        self.check_update_button: QPushButton | None = None
        self.update_status_label: QLabel | None = None
        self.update_release_link: QLabel | None = None
        if self._update_context is not None:
            about_layout.addWidget(_divider())
            update_block = QVBoxLayout()
            update_block.setSpacing(6)
            update_row = QHBoxLayout()
            update_row.setSpacing(12)
            update_meta = QVBoxLayout()
            update_meta.setSpacing(2)
            update_title = QLabel("应用更新")
            update_title.setObjectName("rowTitle")
            update_desc = QLabel("更新仅替换程序文件，数据库与归档附件不受影响")
            update_desc.setObjectName("rowDesc")
            update_meta.addWidget(update_title)
            update_meta.addWidget(update_desc)
            update_row.addLayout(update_meta, 1)

            self.check_update_button = QPushButton("检查更新")
            self.check_update_button.setObjectName("secondaryBtn")
            self.check_update_button.setCursor(Qt.CursorShape.PointingHandCursor)
            self.check_update_button.clicked.connect(self._check_for_update)
            update_row.addWidget(self.check_update_button, 0, Qt.AlignmentFlag.AlignVCenter)
            update_block.addLayout(update_row)

            self.update_status_label = QLabel()
            self.update_status_label.setObjectName("rowDesc")
            self.update_status_label.setWordWrap(True)
            self.update_status_label.hide()
            update_block.addWidget(self.update_status_label)

            self.update_release_link = QLabel(
                f'<a href="{LATEST_RELEASE_PAGE}">打开官方发布页</a>'
            )
            self.update_release_link.setOpenExternalLinks(True)
            self.update_release_link.hide()
            update_block.addWidget(self.update_release_link)
            about_layout.addLayout(update_block)

        layout.addWidget(about_card)
        layout.addStretch()
        scroll.setWidget(content)
        return page

    @staticmethod
    def _group_heading(text: str) -> QLabel:
        lbl = QLabel(text)
        lbl.setObjectName("groupHeading")
        lbl.setContentsMargins(2, 0, 0, 0)
        return lbl

    def _open_archive_root(self) -> None:
        path = self._archive_root_path
        if path is None:
            QMessageBox.warning(self, "无法打开目录", "归档目录尚未配置。")
            return
        if not path.exists():
            try:
                path.mkdir(parents=True, exist_ok=True)
            except OSError:
                logger.exception("Failed to create archive root %s", path)
                QMessageBox.warning(self, "无法打开目录", "归档目录不存在且无法创建，请检查磁盘权限。")
                return
        try:
            self._desktop.open_folder(path)
        except DesktopIntegrationError:
            logger.exception("Failed to open archive root %s", path)
            QMessageBox.warning(self, "无法打开目录", "打开目录失败，请稍后重试。")

    def _backup_database(self) -> None:
        backup_dir = QFileDialog.getExistingDirectory(self, "选择数据库备份目录")
        if not backup_dir:
            return
        try:
            result = self.services.backup.create_backup(Path(backup_dir))
        except Exception:
            logger.exception("Failed to back up database")
            QMessageBox.warning(self, "数据库备份失败", "数据库备份失败，请检查目录权限后重试。")
            return

        self.backup_result_label.setText(
            "数据库备份完成。\n"
            f"数据库：{result.database_path}\n"
            f"元信息：{result.metadata_path}"
        )
        self.backup_result_label.show()

    def _restore_database(self) -> None:
        backup_db_path, _ = QFileDialog.getOpenFileName(
            self, "选择数据库备份", "", "SQLite Database (*.db)"
        )
        if not backup_db_path:
            return

        if not self._confirm_restore(
            "确定恢复这个数据库吗？",
            "当前数据库会被替换。\n"
            "系统会先自动备份当前数据库。\n"
            "附件目录不会被修改。\n"
            "恢复后建议重新启动应用。",
            "继续恢复",
        ):
            return
        if not self._confirm_restore(
            "即将替换当前数据库，是否继续？",
            "当前数据库将被替换，附件目录不会被修改。",
            "确认恢复",
        ):
            return

        try:
            result = self.services.restore.restore_database(Path(backup_db_path))
        except UnknownSchemaRevisionError:
            logger.warning("Restore rejected because the backup schema is incompatible")
            QMessageBox.warning(self, "无法恢复数据库", "该备份数据库版本无法被当前应用识别。")
        except InvalidBackupDatabaseError:
            logger.warning("Restore rejected because the selected file is invalid")
            QMessageBox.warning(self, "无法恢复数据库", "选择的文件不是有效的报销数据库。")
        except SafetyBackupError:
            logger.exception("Restore cancelled because the safety backup failed")
            QMessageBox.warning(self, "无法恢复数据库", "恢复前备份当前数据库失败，恢复已取消。")
        except DatabaseReplacementError:
            logger.exception("Database restore failed after replacement was attempted")
            QMessageBox.warning(self, "无法恢复数据库", "数据库恢复失败，原数据库已恢复。")
        except RestoreServiceError:
            logger.exception("Database restore failed")
            QMessageBox.warning(self, "无法恢复数据库", "数据库恢复失败，请检查日志后重试。")
        except Exception:
            logger.exception("Unexpected database restore failure")
            QMessageBox.warning(self, "无法恢复数据库", "数据库恢复失败，请检查日志后重试。")
        else:
            self.changed = True
            self.restore_result_label.setText(
                "数据库恢复成功。\n"
                f"恢复来源：{result.source_backup_path}\n"
                f"恢复前安全备份：{result.safety_backup_path}\n"
                "建议重新启动应用以加载恢复后的全部数据。"
            )
            self.restore_result_label.show()

    def _confirm_restore(self, title: str, text: str, confirm_label: str) -> bool:
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle(title)
        box.setText(text)
        cancel_btn = box.addButton("取消", QMessageBox.ButtonRole.RejectRole)
        confirm_btn = box.addButton(confirm_label, QMessageBox.ButtonRole.AcceptRole)
        confirm_btn.setObjectName("dangerBtn")
        box.setDefaultButton(cancel_btn)
        box.exec()
        return box.clickedButton() is confirm_btn

    # ── Update Check Support (Packaged Non-Trial) ───────────────────────────

    def _check_for_update(self) -> None:
        if self._update_context is None or self._check_worker is not None or self._download_dialog is not None:
            return
        if self.check_update_button is not None:
            self.check_update_button.setEnabled(False)
        if self.update_release_link is not None:
            self.update_release_link.hide()
        self._set_update_status("正在检查更新…")

        self._check_worker = UpdateCheckWorker(
            self._update_context.service, self._update_context.current_version, self
        )
        self._check_worker.succeeded.connect(self._on_update_checked)
        self._check_worker.failed.connect(self._on_update_failed)
        self._check_worker.finished.connect(self._on_update_check_finished)
        self._check_worker.start()

    def _set_update_status(self, message: str) -> None:
        if self.update_status_label is not None:
            self.update_status_label.setText(message)
            self.update_status_label.show()

    def _on_update_check_finished(self) -> None:
        if self._check_worker is not None:
            self._check_worker.deleteLater()
            self._check_worker = None
        if self.check_update_button is not None:
            self.check_update_button.setEnabled(self._download_dialog is None)

    def _on_update_checked(self, info: object) -> None:
        if self._update_context is None:
            return
        if info is None:
            self._set_update_status(f"已是最新版本（v{self._update_context.current_version}）。")
            return
        if not isinstance(info, UpdateInfo):
            self._set_update_status("更新信息异常，请稍后重试。")
            return
        self._set_update_status(f"发现新版本 v{info.version}。")
        dialog = UpdateDialog(
            info,
            self._update_context.service,
            self._update_context.updates_directory,
            current_version=self._update_context.current_version,
            parent=self,
        )
        dialog.setStyleSheet(settings_dialog_style(self._colors))
        self._download_dialog = dialog
        dialog.finished.connect(lambda result: self._on_update_dialog_finished(info.version, result))
        dialog.open_centered()

    def _on_update_failed(self, message: str) -> None:
        self._set_update_status(f"检查更新失败：{message}")
        if self.update_release_link is not None:
            self.update_release_link.show()

    def _on_update_dialog_finished(self, version: str, result: int) -> None:
        dialog = self._download_dialog
        if dialog is None or self._update_context is None:
            return
        program_dir = dialog.program_directory
        self._download_dialog = None
        dialog.deleteLater()
        if self.check_update_button is not None:
            self.check_update_button.setEnabled(self._check_worker is None)
        if result != QDialog.DialogCode.Accepted or program_dir is None:
            self._set_update_status(f"可更新至 v{version}。")
            return
        executable = program_dir / EXECUTABLE_NAME
        if not executable.is_file():
            QMessageBox.warning(self, "无法完成更新", "更新包中没有找到主程序，请手动重新安装。")
            return
        command = [
            str(executable),
            UPDATE_FLAG,
            "--from", str(program_dir),
            "--to", str(self._update_context.install_directory),
            "--wait-pid", str(os.getpid()),
            "--version", version,
        ]
        try:
            subprocess.Popen(command, cwd=str(program_dir), close_fds=True)  # noqa: S603
        except OSError as error:
            logger.exception("Could not start the updater")
            QMessageBox.warning(self, "无法完成更新", f"启动更新程序失败：{error}")
            return
        self._set_update_status("正在重启以安装新版本…")
        app = QApplication.instance()
        if app is not None:
            app.quit()

    # ── Section 3: Data Overview (Pure Restrained Statistics) ───────────────

    def _build_overview_page(self) -> QWidget:
        page = QWidget()
        page.setObjectName("overviewSectionPage")
        outer = QVBoxLayout(page)
        outer.setContentsMargins(0, 0, 0, 0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        outer.addWidget(scroll)

        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(28, 24, 28, 24)
        layout.setSpacing(18)

        header = QVBoxLayout()
        header.setSpacing(3)
        title = QLabel("数据概览")
        title.setObjectName("pageHeading")
        subtitle = QLabel("报销批次与各状态金额进度汇总")
        subtitle.setObjectName("pageSubheading")
        header.addWidget(title)
        header.addWidget(subtitle)
        layout.addLayout(header)

        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(10)
        self._metric_values: dict[str, QLabel] = {}
        self._metric_footnotes: dict[str, QLabel] = {}

        metric_specs = (
            ("batches", "报销批次", ""),
            ("collecting", "收集中", "warn"),
            ("submitted", "已提交", ""),
            ("reimbursed", "已报销", "good"),
        )
        for col, (key, title_text, accent) in enumerate(metric_specs):
            card = QFrame()
            card.setObjectName("metricCard")
            cl = QVBoxLayout(card)
            cl.setContentsMargins(14, 12, 14, 12)
            cl.setSpacing(4)
            ml = QLabel(title_text)
            ml.setObjectName("metricLabel")
            mv = QLabel("—")
            mv.setObjectName("metricValue")
            if accent:
                mv.setProperty("accent", accent)
            mf = QLabel("")
            mf.setObjectName("metricFootnote")
            cl.addWidget(ml)
            cl.addWidget(mv)
            cl.addWidget(mf)
            grid.addWidget(card, 0, col)
            grid.setColumnStretch(col, 1)
            self._metric_values[key] = mv
            self._metric_footnotes[key] = mf
        layout.addLayout(grid)

        progress_header = QHBoxLayout()
        progress_header.addWidget(self._group_heading("批次进度"))
        progress_header.addStretch()
        self.overview_batch_count = QLabel("")
        self.overview_batch_count.setObjectName("groupHeading")
        progress_header.addWidget(self.overview_batch_count)
        layout.addLayout(progress_header)

        self.overview_batches_card = QFrame()
        self.overview_batches_card.setObjectName("overviewCard")
        self.overview_batches_layout = QVBoxLayout(self.overview_batches_card)
        self.overview_batches_layout.setContentsMargins(16, 12, 16, 12)
        self.overview_batches_layout.setSpacing(10)
        layout.addWidget(self.overview_batches_card)

        layout.addStretch()
        scroll.setWidget(content)
        return page

    def refresh_overview(self) -> None:
        batches = list(reversed(self.services.batches.list_batches()))
        rows = self.services.list_rows()
        all_rows = list(rows.values())

        collecting_rows = [r for r in all_rows if r.item.status == ReimbursementStatus.COLLECTING]
        submitted_rows = [r for r in all_rows if r.item.status == ReimbursementStatus.SUBMITTED]
        reimbursed_rows = [r for r in all_rows if r.item.status == ReimbursementStatus.REIMBURSED]

        collecting_cents = sum(r.item.total_amount_cents for r in collecting_rows)
        submitted_cents = sum(r.item.total_amount_cents for r in submitted_rows)
        reimbursed_cents = sum(r.item.total_amount_cents for r in reimbursed_rows)
        pending_count = sum(1 for r in collecting_rows if r.pending)

        self._metric_values["batches"].setText(str(len(batches)))
        self._metric_footnotes["batches"].setText(f"共 {len(all_rows)} 件物品")

        self._metric_values["collecting"].setText(money(collecting_cents))
        self._metric_values["collecting"].setProperty("accent", "warn" if pending_count else "")
        _repolish(self._metric_values["collecting"])
        self._metric_footnotes["collecting"].setText(
            f"{len(collecting_rows)} 件 · {pending_count} 件待补齐"
            if pending_count
            else f"{len(collecting_rows)} 件 · 已齐备"
        )

        self._metric_values["submitted"].setText(money(submitted_cents))
        self._metric_footnotes["submitted"].setText(f"{len(submitted_rows)} 件待打款")

        self._metric_values["reimbursed"].setText(money(reimbursed_cents))
        self._metric_values["reimbursed"].setProperty("accent", "good" if reimbursed_cents > 0 else "")
        _repolish(self._metric_values["reimbursed"])
        self._metric_footnotes["reimbursed"].setText(f"{len(reimbursed_rows)} 件已完成")

        self.overview_batch_count.setText(f"共 {len(batches)} 个批次")

        while self.overview_batches_layout.count():
            child = self.overview_batches_layout.takeAt(0)
            if child.widget() is not None:
                child.widget().deleteLater()

        if not batches:
            empty = QLabel("暂无报销批次")
            empty.setObjectName("rowDesc")
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            empty.setContentsMargins(0, 16, 0, 16)
            self.overview_batches_layout.addWidget(empty)
            return

        totals_by_batch = Counter(r.item.batch_id for r in all_rows)
        ready_by_batch = Counter(
            r.item.batch_id for r in all_rows
            if not r.missing and not r.final_missing and not warehouse_pending(r)
        )
        amount_by_batch: Counter[int] = Counter()
        for r in all_rows:
            amount_by_batch[r.item.batch_id] += r.item.total_amount_cents

        for idx, batch in enumerate(batches):
            if idx > 0:
                self.overview_batches_layout.addWidget(_divider())
            row_widget = QWidget()
            rl = QHBoxLayout(row_widget)
            rl.setContentsMargins(0, 2, 0, 2)
            rl.setSpacing(10)

            done = ready_by_batch[batch.id]
            total = totals_by_batch[batch.id]

            ring = QLabel()
            ring.setFixedSize(16, 16)
            ring.setPixmap(batch_ring_pixmap(done, total, self._colors, 16))
            rl.addWidget(ring)

            name_lbl = ElidedLabel(batch.name, "rowTitle")
            name_lbl.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
            rl.addWidget(name_lbl, 1)

            status_lbl = QLabel(STATUS[batch.status])
            status_lbl.setObjectName("statusTag")
            status_lbl.setProperty("status", batch.status.value)
            rl.addWidget(status_lbl)

            prog_text = QLabel(f"{done}/{total} 齐备" if total else "0 件")
            prog_text.setObjectName("batchProgressText")
            prog_text.setFixedWidth(64)
            prog_text.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            rl.addWidget(prog_text)

            ratio = (done / total) if total else 0.0
            bar = ThinProgressBar(ratio, total > 0 and done >= total, self._colors)
            rl.addWidget(bar)

            amt_lbl = QLabel(money(amount_by_batch[batch.id]))
            amt_lbl.setObjectName("tabularAmount")
            amt_lbl.setMinimumWidth(88)
            amt_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            rl.addWidget(amt_lbl)

            self.overview_batches_layout.addWidget(row_widget)

    def closeEvent(self, event) -> None:  # type: ignore[override]
        if self._check_worker is not None:
            self._check_worker.wait(2000)
        super().closeEvent(event)
