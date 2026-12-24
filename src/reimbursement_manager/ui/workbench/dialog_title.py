"""Integrated captions for owned dialogs. Keep Qt's modal and close paths intact."""
from __future__ import annotations

from ctypes import wintypes

from PySide6.QtCore import QAbstractNativeEventFilter, QByteArray, QEvent, QObject, QPoint, Qt
from PySide6.QtGui import QHideEvent, QShowEvent
from PySide6.QtWidgets import (
    QAbstractButton, QApplication, QDialog, QDialogButtonBox, QFrame, QHBoxLayout, QInputDialog, QLabel,
    QMessageBox, QWidget,
)

from reimbursement_manager.ui.workbench import windows_frame
from reimbursement_manager.ui.workbench.chrome import Colors, FontSize
from reimbursement_manager.ui.workbench.title_bar import Caption, CaptionButton


def dialog_colors(parent: QWidget | None) -> Colors:
    owner = parent.window() if parent else None
    if owner and owner.layout() and isinstance(owner.layout().menuBar(), DialogTitleBar):
        return owner.layout().menuBar().colors
    return Colors.themed(getattr(owner, "dark", False), getattr(owner, "font_size", FontSize.STANDARD))


class _DialogFrame(QAbstractNativeEventFilter):
    """Only the visible dialog's own HWND, including Qt-created message/input dialogs."""

    def __init__(self, bar: DialogTitleBar, hwnd: int) -> None:
        super().__init__()
        self.bar = bar
        self.hwnd = hwnd

    def nativeEventFilter(self, event_type: QByteArray, message: int) -> tuple[bool, int]:
        if event_type == b"windows_generic_MSG":
            msg = wintypes.MSG.from_address(int(message))
            if msg.hWnd == self.hwnd and msg.message in (
                windows_frame.WM_NCCALCSIZE, windows_frame.WM_NCHITTEST,
            ):
                result = windows_frame.handle_message(self.bar, int(message))
                if result is not None:
                    return True, result
        return False, 0


class DialogTitleBar(QFrame):
    """Use the layout's full-width top slot, outside any scrolling form or footer."""

    def __init__(self, dialog: QDialog, colors: Colors | None = None, *, inset: int = 16) -> None:
        super().__init__(dialog)
        self.setObjectName("dialogCaption")
        self._frame: _DialogFrame | None = None
        row = QHBoxLayout(self)
        row.setContentsMargins(inset, 0, 0, 0)
        row.setSpacing(0)
        self.title = QLabel(dialog.windowTitle())
        self.title.setTextFormat(Qt.TextFormat.PlainText)
        self.title.setObjectName("dialogTitle")
        dialog.windowTitleChanged.connect(self.title.setText)
        row.addWidget(self.title)
        row.addStretch(1)
        self.actions = QHBoxLayout()
        self.actions.setSpacing(6)
        row.addLayout(self.actions)
        self.close_button = CaptionButton(Caption.CLOSE)
        self.close_button.clicked.connect(dialog.close)
        row.addSpacing(10)
        row.addWidget(self.close_button)
        self.close_button.setVisible(QApplication.platformName() in ("windows", "offscreen"))
        self.apply_colors(colors or dialog_colors(dialog.parentWidget()))
        dialog.layout().setMenuBar(self)

    def apply_colors(self, colors: Colors) -> None:
        self.colors = colors
        self.setFixedHeight(42 + colors.extra)
        self.title.setStyleSheet(
            f"font-size:{colors.px(16)}px; font-weight:700; color:{colors.ink}; background:transparent;"
        )
        self.close_button.colors = colors
        self.close_button.update()

    def control_at(self, point: QPoint) -> QWidget | None:
        control = self.childAt(point)
        return control if isinstance(control, QAbstractButton) else None

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        if QApplication.platformName() == "windows" and self._frame is None:
            dialog = self.window()
            self._frame = _DialogFrame(self, int(dialog.winId()))
            QApplication.instance().installNativeEventFilter(self._frame)
            windows_frame.extend_title_bar(dialog)
            # Qt appends the display name to the HWND title in trial builds.
            windows_frame.user32.SetWindowTextW(wintypes.HWND(self._frame.hwnd), dialog.windowTitle())

    def hideEvent(self, event: QHideEvent) -> None:
        if self._frame is not None:
            QApplication.instance().removeNativeEventFilter(self._frame)
            self._frame = None
        super().hideEvent(event)


class _StandardTitles(QObject):
    """Qt's static question/warning/getItem factories construct these internally."""

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:
        if event.type() == QEvent.Type.Show and isinstance(obj, (QMessageBox, QInputDialog)):
            layout = obj.layout()
            if layout is not None and layout.menuBar() is None:
                bar = DialogTitleBar(obj)
                bar.show()
                # QMessageBox sets a fixed size from its content, excluding
                # the layout's top slot when it computes the minimum width.
                buttons = obj.findChild(QDialogButtonBox)
                if buttons is not None:
                    buttons.setMinimumWidth(max(260, bar.sizeHint().width()))
                obj.adjustSize()
        return False


def install_standard_titles(app: QApplication) -> None:
    if app.platformName() == "windows" and app.findChild(_StandardTitles) is None:
        app.installEventFilter(_StandardTitles(app))
