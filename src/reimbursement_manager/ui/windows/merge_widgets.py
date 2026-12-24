"""Small controls shared by the screenshot strip and the preview toolbar."""
from __future__ import annotations

from PySide6.QtCore import QMimeData, QObject, QPoint, QSize, Qt, Signal
from PySide6.QtGui import (
    QContextMenuEvent, QDrag, QDragEnterEvent, QDragLeaveEvent, QDropEvent, QIcon,
    QMouseEvent, QPixmap, QResizeEvent,
)
from PySide6.QtWidgets import (
    QApplication, QFrame, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QVBoxLayout,
)

from reimbursement_manager.ui.workbench.chrome import Colors, _render_svg_pixmap


def glyph(name: str, color: str, size: int = 16) -> QPixmap:
    path = {
        "add": "M12 5v14M5 12h14", "minus": "M5 12h14",
        "up": "m6 15 6-6 6 6", "down": "m6 9 6 6 6-6",
        "move": "M4 12h16m-6-6 6 6-6 6", "undo": "M4 9h10a6 6 0 0 1 0 12h-4M9 4 4 9l5 5",
        "fit": "M4 9V4h5M15 4h5v5M4 15v5h5M20 15v5h-5",
        "eye": "M2 12Q12 -3 22 12Q12 27 2 12ZM15 12a3 3 0 1 1-6 0 3 3 0 1 1 6 0",
        "order": "M5 3h14v18l-4-2-3 2-3-2-4 2zM9 8h6M9 12h4",
        "pay": "M3 5h18v14H3zM3 10h18M7 15h3",
        "pair": "M3 6h5l8 12h5M3 18h5l2-3m4-6 2-3h5M18 3l3 3-3 3m0 6 3 3-3 3",
        "tick": "M5 12l4 4L19 6",
        "grip": "M9 6h.1M15 6h.1M9 12h.1M15 12h.1M9 18h.1M15 18h.1",
        "combine": "m12 3 10 5-10 5L2 8zM2 12l10 5 10-5M2 16l10 5 10-5",
    }[name]
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
           f'stroke="{color}" stroke-width="{3.5 if name == "grip" else 1.8}" '
           f'stroke-linecap="round" stroke-linejoin="round"><path d="{path}"/></svg>')
    return _render_svg_pixmap(svg, size)


def icon_label(name: str, color: str, size: int = 16) -> QLabel:
    label = QLabel()
    label.setPixmap(glyph(name, color, size))
    return label


def tool(name: str, tip: str, colors: Colors, text: str = "") -> QPushButton:
    button = QPushButton(text)
    button.setAutoDefault(False)
    button.setObjectName("command" if text else "iconTool")
    button.setAccessibleName(tip)
    button.setToolTip(tip)
    button.setIcon(QIcon(glyph(name, colors.ink if text else colors.muted)))
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    return button


class _ElidedName(QLabel):
    def __init__(self, filename: str) -> None:
        super().__init__()
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.setToolTip(filename)

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self.setText(self.fontMetrics().elidedText(self.toolTip(), Qt.TextElideMode.ElideRight, self.width()))


class GroupTab(QPushButton):
    moved = Signal(str)

    def __init__(self, text: str) -> None:
        super().__init__(text)
        self.setAutoDefault(False)
        self.setAcceptDrops(True)
        self.setObjectName("mergeTab")
        self.setCheckable(True)

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        source = event.source()
        if not self.isChecked() and isinstance(source, SourceCard) and source.window() is self.window():
            self.setDown(True)
            event.acceptProposedAction()

    def dragLeaveEvent(self, event: QDragLeaveEvent) -> None:
        self.setDown(False)

    def dropEvent(self, event: QDropEvent) -> None:
        self.setDown(False)
        source = event.source()
        if not self.isChecked() and isinstance(source, SourceCard) and source.window() is self.window():
            event.acceptProposedAction()
            self.moved.emit(source.key)


class SourceCard(QFrame):
    reorder = Signal(str, int)
    move_requested = Signal(str)
    zoom_requested = Signal(str)

    def __init__(self, key: str, filename: str, thumb: QPixmap, size: QSize,
                 side: int, index: int, count: int, colors: Colors) -> None:
        super().__init__()
        self.key, self.side, self.index = key, side, index
        self.setObjectName("sourceCard")
        self.setToolTip(filename)
        self.setAccessibleName(filename)
        self.setAcceptDrops(True)
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self._press: QPoint | None = None
        row = QHBoxLayout(self)
        row.setContentsMargins(2, 5, 4, 5)
        row.setSpacing(4)
        row.addWidget(icon_label("grip", colors.subtle, 14))
        self.thumb = QLabel()
        self.thumb.setFixedSize(36, 48)
        self.thumb.setAlignment(Qt.AlignmentFlag.AlignCenter)
        if thumb.isNull():
            self.thumb.setText("!")
        else:
            self.thumb.setPixmap(thumb)
        row.addWidget(self.thumb)
        info = QVBoxLayout()
        info.setSpacing(2)
        info.addWidget(_ElidedName(filename))
        dimensions = QLabel(f"{size.width()} × {size.height()}" if not thumb.isNull() else "无法读取")
        dimensions.setObjectName("meta")
        info.addWidget(dimensions)
        row.addLayout(info, 1)
        if count > 1:
            arrows = QVBoxLayout()
            arrows.setSpacing(0)
            for name, tip, dest in (("up", "上移", index - 1), ("down", "下移", index + 1)):
                arrow = tool(name, tip, colors)
                arrow.setEnabled(0 <= dest < count)
                arrow.clicked.connect(lambda _=False, i=dest: self.reorder.emit(key, i))
                arrows.addWidget(arrow)
            row.addLayout(arrows)
        move = tool("move", "移至其他组", colors)
        move.clicked.connect(lambda: self.move_requested.emit(key))
        row.addWidget(move)

    def contextMenuEvent(self, event: QContextMenuEvent) -> None:
        self.move_requested.emit(self.key)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._press = event.position().toPoint()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if self._press is not None and self.rect().contains(event.position().toPoint()):
            self.zoom_requested.emit(self.key)
        self._press = None

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._press is None or not event.buttons() & Qt.MouseButton.LeftButton:
            return
        if (event.position().toPoint() - self._press).manhattanLength() >= QApplication.startDragDistance():
            self._press = None
            drag = QDrag(self)
            mime = QMimeData()
            mime.setData("application/x-baogo-screenshot", b"1")
            drag.setMimeData(mime)
            drag.setPixmap(self.thumb.grab())
            drag.exec(Qt.DropAction.MoveAction)

    def _can_drop(self, source: QObject | None) -> bool:
        return (isinstance(source, SourceCard) and source is not self
                and source.window() is self.window() and source.side == self.side)

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if self._can_drop(event.source()):
            self.setStyleSheet("QFrame#sourceCard { border:1px solid #f97316; }")
            event.acceptProposedAction()

    def dragLeaveEvent(self, event: QDragLeaveEvent) -> None:
        self.setStyleSheet("")

    def dropEvent(self, event: QDropEvent) -> None:
        self.setStyleSheet("")
        source = event.source()
        if self._can_drop(source):
            event.acceptProposedAction()
            self.reorder.emit(source.key, self.index)


def style(c: Colors) -> str:
    return f"""
    QDialog#paymentMerge {{ background:{c.rail}; }}
    QLabel {{ color:{c.ink}; background:transparent; font-size:{c.px(12)}px; }}
    QLabel#heading {{ font-size:{c.px(13)}px; font-weight:600; }}
    QLabel#meta {{ font-size:{c.px(11)}px; color:{c.muted}; }}
    QLabel#missing {{ border:1px dashed {c.orange}; border-radius:7px; color:{c.accent};
                       background:{c.warm}; padding:14px 4px; }}
    QFrame#sheet {{ background:{c.card}; border:1px solid {c.line}; border-radius:11px; }}
    QFrame#divider {{ background:{c.line}; }}
    QScrollArea, QScrollArea > QWidget, QScrollArea > QWidget > QWidget {{
        background:transparent; border:0;
    }}
    QFrame#sourceCard {{ background:{c.soft}; border:1px solid transparent; border-radius:7px; }}
    QFrame#sourceCard:hover, QFrame#sourceCard[active=true] {{ background:{c.selected}; }}
    QPushButton {{ font-size:{c.px(12)}px; color:{c.ink}; padding:4px 9px; border-radius:7px;
                   background:transparent; border:1px solid transparent; min-height:{20+c.extra}px; }}
    QPushButton#command, QPushButton#mergeTab:checked {{ background:{c.card}; border-color:{c.line_strong}; }}
    QPushButton#mergeTab[problem=true], QPushButton#problem {{ color:{c.accent}; }}
    QPushButton#mergeTab:pressed, QPushButton:focus {{ border-color:{c.orange}; }}
    QPushButton#iconTool {{ min-width:22px; max-width:22px; min-height:22px; max-height:22px;
                           padding:0; border-radius:5px; }}
    QPushButton:hover, QPushButton#command:hover {{ background:{c.hover}; }}
    QPushButton:disabled {{ color:{c.subtle}; }}
    QPushButton#generate {{ background:{c.orange}; color:white; padding:7px 18px;
                           font-size:{c.px(13)}px; font-weight:600; border-radius:8px; }}
    QPushButton#generate:hover {{ background:{c.orange_hover}; }}
    QPushButton#generate:disabled {{ background:{c.line}; color:{c.subtle}; }}
    """
