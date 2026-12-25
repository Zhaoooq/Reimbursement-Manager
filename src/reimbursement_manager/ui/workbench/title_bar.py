"""Workbench title row, aligned with the resizable panes below it."""
from __future__ import annotations

from enum import Enum

from PySide6.QtCore import QEvent, QObject, QPoint, QRect, Qt
from PySide6.QtGui import QAction, QColor, QPainter, QPaintEvent
from PySide6.QtWidgets import (
    QAbstractButton, QApplication, QFrame, QHBoxLayout, QLabel, QLayout, QLineEdit,
    QSizePolicy, QWidget,
)

from reimbursement_manager.ui.workbench.chrome import (
    Colors, IconButton, gear_icon, search_icon, theme_icon, titlebar_logo_pixmap,
)


class Caption(Enum):
    MINIMIZE = "最小化"
    MAXIMIZE = "最大化"
    RESTORE = "还原"
    CLOSE = "关闭"


class CaptionButton(QAbstractButton):
    """Windows-sized targets with pixel-aligned glyphs at fractional scale factors."""

    def __init__(self, action: Caption) -> None:
        super().__init__()
        self.setFixedWidth(46)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Expanding)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.set_action(action)
        self.colors = Colors()
        self.native_hover = False

    def set_action(self, action: Caption) -> None:
        self.action = action
        self.setAccessibleName(action.value)
        self.setToolTip(action.value)
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:
        p = QPainter(self)
        c = self.colors
        ink = c.ink if self.isActiveWindow() else c.muted
        if self.isDown() or self.underMouse() or self.native_hover:
            if self.action is Caption.CLOSE:
                fill = "#b42318" if self.isDown() else "#d92d20"
                ink = "#ffffff"
            else:
                fill = c.line_strong if self.isDown() else c.hover
                ink = c.ink
            p.fillRect(self.rect(), QColor(fill))

        scale = self.devicePixelRatioF()
        p.scale(1 / scale, 1 / scale)
        size = round(10 * scale)
        x = round((self.width() * scale - size) / 2)
        y = round((self.height() * scale - size) / 2)
        pen = p.pen()
        pen.setColor(QColor(ink))
        pen.setWidth(max(1, round(scale)))
        p.setPen(pen)
        if self.action is Caption.MINIMIZE:
            p.drawLine(x, y + size // 2, x + size - 1, y + size // 2)
        elif self.action is Caption.CLOSE:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.drawLine(x, y, x + size, y + size)
            p.drawLine(x, y + size, x + size, y)
        elif self.action is Caption.RESTORE:
            offset = round(2 * scale)
            p.drawRect(x, y + offset, size - offset, size - offset)
            p.drawLine(x + offset, y, x + size, y)
            p.drawLine(x + size, y, x + size, y + size - offset)
            p.drawLine(x + offset, y, x + offset, y + offset)
            p.drawLine(x + size - offset, y + size - offset, x + size, y + size - offset)
        else:
            p.drawRect(x, y, size - 1, size - 1)
        p.end()


class TitleBar(QFrame):
    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("topBar")
        self.setFixedHeight(40)
        row = QHBoxLayout(self)
        row.setSizeConstraint(QLayout.SizeConstraint.SetNoConstraint)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)

        self.brand_panel = QFrame()
        self.brand_panel.setObjectName("brandPanel")
        brand = QHBoxLayout(self.brand_panel)
        brand.setContentsMargins(16, 0, 0, 0)
        brand.setSpacing(8)
        self.logo = QLabel()
        self.logo.setFixedSize(24, 24)
        self.logo.setAlignment(Qt.AlignmentFlag.AlignCenter)
        brand.addWidget(self.logo, 0, Qt.AlignmentFlag.AlignVCenter)
        self.brand = QLabel("BaoGo")
        self.brand.setObjectName("brand")
        brand.addWidget(self.brand)
        brand.addStretch()
        row.addWidget(self.brand_panel)

        self.search = QLineEdit()
        self.search.setObjectName("search")
        self.search.setClearButtonEnabled(True)
        self.search.setFixedHeight(28)
        self.search.setMinimumWidth(140)
        self.search.setMaximumWidth(360)
        self.search.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.search.setPlaceholderText("搜索物品、批次或进度")
        self.search.setToolTip("按名称、商家、订单号、批次或进度搜索（如未提交、待提交、已提交、已报销） · Ctrl+F 搜全部")
        self._search_action = QAction(self.search)
        self.search.addAction(self._search_action, QLineEdit.ActionPosition.LeadingPosition)
        row.addStretch(1)
        row.addWidget(self.search, 4)
        row.addStretch(1)

        self.tools = QFrame()
        self.tools.setObjectName("windowTools")
        tools = QHBoxLayout(self.tools)
        tools.setContentsMargins(0, 0, 0, 0)
        tools.setSpacing(0)
        self.theme = IconButton()
        self.settings_btn = IconButton("设置与模板", "设置与模板")
        tools.addStretch()
        tools.addWidget(self.theme)
        tools.addSpacing(6)
        tools.addWidget(self.settings_btn)
        tools.addSpacing(12)
        self.minimize = CaptionButton(Caption.MINIMIZE)
        self.maximize = CaptionButton(Caption.MAXIMIZE)
        self.close_button = CaptionButton(Caption.CLOSE)
        self.minimize.clicked.connect(lambda: self.window().showMinimized())
        self.maximize.clicked.connect(self.toggle_maximized)
        self.close_button.clicked.connect(lambda: self.window().close())
        self.buttons = (self.minimize, self.maximize, self.close_button)
        # Other desktop platforms retain their own window decorations.
        if QApplication.platformName() in ("windows", "offscreen"):
            divider = QFrame()
            divider.setObjectName("captionDivider")
            divider.setFixedSize(1, 16)
            tools.addWidget(divider)
            tools.addSpacing(4)
            for button in self.buttons:
                tools.addWidget(button)
        row.addWidget(self.tools)

    def align_panes(self, rail: QWidget, inspector: QWidget) -> None:
        self._panels = {rail: self.brand_panel, inspector: self.tools}
        for pane, panel in self._panels.items():
            pane.installEventFilter(self)
            panel.setFixedWidth(pane.width())
        self.window().installEventFilter(self)

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if event.type() == QEvent.Type.Resize and watched in self._panels:
            self._panels[watched].setFixedWidth(watched.width())
        elif event.type() == QEvent.Type.WindowStateChange:
            self.maximize.set_action(
                Caption.RESTORE if self.window().isMaximized() else Caption.MAXIMIZE
            )
        elif event.type() == QEvent.Type.ActivationChange:
            for button in self.buttons:
                button.update()
        return super().eventFilter(watched, event)

    def toggle_maximized(self) -> None:
        window = self.window()
        if window.isMaximized():
            window.showNormal()
        else:
            window.showMaximized()

    def control_at(self, point: QPoint) -> QWidget | None:
        """Include the search field's clear button and other child controls."""
        for control in (
            self.search, self.theme, self.settings_btn, *self.buttons
        ):
            if QRect(control.mapTo(self, QPoint()), control.size()).contains(point):
                return control
        return None

    def apply_colors(self, colors: Colors) -> None:
        self.setFixedHeight(40 + colors.extra)
        self.search.setFixedHeight(28 + colors.extra)
        self.logo.setPixmap(
            titlebar_logo_pixmap(
                self.logo.width(),
                dark=colors.dark,
                bg_cut=colors.rail,
                dpr=max(2.0, self.devicePixelRatioF()),
            )
        )
        self._search_action.setIcon(search_icon(colors.subtle))
        self.theme.setIcon(theme_icon(colors.dark, colors.muted))
        self.theme.setToolTip("切换浅色外观" if colors.dark else "切换深色外观")
        self.theme.setAccessibleName("切换浅色" if colors.dark else "切换深色")
        self.settings_btn.setIcon(gear_icon(colors.muted))
        for button in self.buttons:
            button.colors = colors
            button.update()
