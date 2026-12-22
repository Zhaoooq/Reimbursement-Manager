from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QModelIndex, QRect, QSize, Qt, Signal
from PySide6.QtGui import QColor, QDragEnterEvent, QDragMoveEvent, QDropEvent, QPainter, QPen
from PySide6.QtWidgets import (QListWidget, QStyle, QStyledItemDelegate, QStyleOptionViewItem,
                               QWidget)

from reimbursement_manager.services.workbench_service import Row
from reimbursement_manager.ui.workbench.editor import money

STATUS = {"collecting": "收集中", "submitted": "已提交", "reimbursed": "已报销", "archived": "已归档"}


@dataclass(frozen=True)
class Colors:
    ink: str = "#0f172a"
    muted: str = "#475569"
    rail: str = "#f1f5f9"
    paper: str = "#ffffff"
    soft: str = "#f8fafc"
    line: str = "#e2e8f0"
    selected: str = "#eef2ff"
    accent: str = "#c2410c"
    warm: str = "#fff2e7"
    good: str = "#087969"
    cool: str = "#e2f7f0"


NIGHT = Colors("#e6edf6", "#a6b8cc", "#111b2c", "#162338", "#1a2a41",
               "#34445d", "#253e5e", "#ffad71", "#412c26", "#62dcc9", "#153c3c")


def style(c: Colors) -> str:
    return f"""
    QWidget {{ color:{c.ink}; font-size:13px; background:transparent; }}
    QMainWindow, QDialog, QMessageBox, QMenu, QComboBox QAbstractItemView {{ background:{c.paper}; }}
    QMenu::item {{ padding:7px 20px; }}
    QMenu::item:selected, QComboBox QAbstractItemView::item:selected {{ background:{c.selected}; color:{c.ink}; }}
    QFrame#rail {{ background:{c.rail}; }}
    QFrame#topBar {{ background:{'#edf2f7' if c != NIGHT else c.paper}; border-bottom:1px solid {c.line}; }}
    QFrame#middle, QFrame#slot, QFrame#footer {{ background:{c.paper}; }}
    QFrame#right, QLabel#canvas {{ background:{c.soft}; }}
    QFrame#slot {{ border:1px solid {c.line}; border-radius:9px; }}
    QFrame#slot[over="true"] {{ border:2px solid {c.accent}; background:{c.warm}; }}
    QSplitter::handle {{ background:{c.line}; }}
    QSplitter::handle:hover {{ background:{c.accent}; }}
    QScrollArea, QListWidget {{ border:0; outline:none; }}
    QListWidget#batches::item {{ border-radius:6px; padding:9px 6px; }}
    QListWidget#batches::item:selected, QPushButton:checked {{ color:{c.ink}; background:{c.selected}; font-weight:600; }}
    QLineEdit, QComboBox, QTextEdit {{ background:{c.paper}; border:1px solid {c.line};
        border-radius:6px; padding:5px 7px; min-height:19px; selection-background-color:#2563ab; selection-color:white; }}
    QComboBox {{ padding-right:14px; }}
    QLineEdit:focus, QComboBox:focus, QTextEdit:focus {{ border-color:{c.good}; }}
    QLineEdit#name {{ font-size:18px; font-weight:650; min-height:25px; }}
    QLineEdit#search {{ background:{c.soft}; }}
    QPushButton {{ border:1px solid {c.line}; border-radius:6px; padding:5px 9px;
        min-height:18px; background:{c.paper}; font-weight:500; }}
    QPushButton#nav, QPushButton#link {{ background:transparent; border:none; text-align:left; padding:3px 2px; color:{c.muted}; }}
    QPushButton#nav {{ padding:8px; color:{c.ink}; }}
    QPushButton#nav:checked {{ background:{c.selected}; color:{c.ink}; font-weight:650; }}
    QPushButton:hover, QPushButton#nav:hover, QPushButton#link:hover, QListWidget#batches::item:hover {{ background:{c.selected}; }}
    QPushButton#primary {{ background:#de530f; color:#fff; font-weight:600; border:1px solid #de530f; }}
    QPushButton#primary:hover {{ background:#bf4008; }}
    QPushButton#navy {{ background:#173456; border-color:#26486b; color:white; font-weight:600; }}
    QPushButton#navy:hover {{ background:#255580; }}
    QPushButton#fileMenu {{ background:transparent; color:{c.muted}; border:1px solid transparent;
        font-size:14px; font-weight:650; padding:1px 4px; }}
    QPushButton#fileMenu::menu-indicator {{ image:none; width:0; }}
    QPushButton#fileMenu:hover, QPushButton#fileMenu:pressed {{ background:{c.selected}; }}
    QPushButton:disabled {{ color:{c.muted}; background:{c.soft}; border-color:{c.line}; }}
    QPushButton:focus, QPushButton#fileMenu:focus, QPushButton#tile:focus {{ border-color:{c.good}; }}
    QLabel#muted, QPushButton#link {{ color:{c.muted}; font-size:12px; }}
    QLabel#brand {{ font-size:22px; font-weight:700; }}
    QLabel#title {{ font-size:19px; font-weight:700; }}
    QLabel#total {{ font-size:17px; font-weight:650; }}
    QLabel#section {{ font-size:14px; font-weight:650; }}
    QLabel#okay {{ color:{c.good}; font-weight:600; }}
    QLabel#error {{ color:{c.accent}; }}
    QLabel#hint {{ background:{c.cool}; color:{c.good}; border-radius:6px; padding:6px; }}
    QPushButton#tile {{ background:{c.soft}; color:{c.muted}; border:1px dashed {c.line};
        min-height:84px; max-height:84px; padding:0; }}
    QScrollBar:vertical {{ background:transparent; width:7px; }}
    QScrollBar::handle:vertical {{ background:{c.line}; min-height:28px; border-radius:3px; }}
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height:0; }}
    """


def material_tag(row: Row, *, compact: bool) -> str:
    if not row.missing:
        return "待拼图" if row.final_missing else ""
    short = {"实物照片": "实物照", "支付截图": "支付图", "订单截图": "订单图"}
    names = [short.get(name, name) for name in row.missing]
    limit = 1 if compact or len("、".join(names[:2])) > 9 else 2
    extra = f" +{len(names) - limit}" if len(names) > limit else ""
    return "缺" + "、".join(names[:limit]) + extra


class RowPainter(QStyledItemDelegate):
    def __init__(self, owner: QWidget) -> None:
        super().__init__(owner)
        self.colors = Colors()
        self.rows: dict[int, Row] = {}
        self.cross_batch: dict[int, str] = {}

    def sizeHint(self, option: QStyleOptionViewItem, index: QModelIndex) -> QSize:
        return QSize(80, 47)

    def paint(self, p: QPainter, option: QStyleOptionViewItem, index: QModelIndex) -> None:
        row = self.rows.get(index.data(Qt.ItemDataRole.UserRole))
        if not row:
            return
        item = row.item
        c = self.colors
        r = option.rect
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hover = bool(option.state & QStyle.StateFlag.State_MouseOver)
        p.save()
        p.setClipRect(r)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(r, QColor(c.selected if selected else c.soft if hover else c.paper))
        if selected:
            p.fillRect(r.left(), r.top() + 4, 3, r.height() - 8, QColor(c.ink))
        p.fillRect(r.left() + 12, r.bottom(), r.width() - 24, 1, QColor(c.line))

        def draw(text: str, x: int, width: int, color: str, size: int = 13,
                 bold: bool = False, right: bool = False) -> None:
            font = p.font()
            font.setPixelSize(size)
            font.setBold(bold)
            p.setFont(font)
            p.setPen(QColor(color))
            p.drawText(QRect(x, r.top(), max(0, width), r.height()),
                       Qt.AlignmentFlag.AlignVCenter | (Qt.AlignmentFlag.AlignRight if right
                                                        else Qt.AlignmentFlag.AlignLeft),
                       p.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight, max(0, width)))

        compact = r.width() < 450
        amount = money(item.total_amount_cents)
        amount_width = min(max(len(amount) * 8 + 5, 68), max(75, r.width() // 3))
        right = r.right() - 10 - amount_width
        draw(amount, right, amount_width, c.ink, 12 if compact else 13, True, True)
        number = f"{item.sequence_number:03d}"
        left = r.left() + 12
        nw = len(number) * 8 + 7
        draw(number, left, nw, c.muted, 12)
        left += nw
        tag = material_tag(row, compact=r.width() < 540)
        if tag:
            font = p.font()
            font.setPixelSize(11)
            p.setFont(font)
            width = min(88 if compact else 157, p.fontMetrics().horizontalAdvance(tag) + 15)
            right -= width + 6
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(c.warm))
            p.drawRoundedRect(QRect(right, r.center().y() - 11, width, 23), 5, 5)
            draw(tag, right + 7, width - 12, c.accent, 11)
        else:
            right -= 22
            y = r.center().y()
            p.setPen(QPen(QColor(c.good), 2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.drawLine(right, y, right + 4, y + 4)
            p.drawLine(right + 4, y + 4, right + 11, y - 4)
            if item.status.value != "collecting":
                right -= 42
                draw(STATUS[item.status], right, 38, c.muted, 11)
        qw = max(31, 16 + len(str(item.quantity)) * 8) if item.quantity != 1 else 0
        right -= qw + 5
        draw(f"×{item.quantity}", right, qw, c.muted, 12)
        batch = self.cross_batch.get(item.batch_id)
        if batch:
            bw = max(28, min(108, (right - left) // 3))
            draw(batch, right - bw, bw - 3, c.muted, 11)
            right -= bw
        draw(item.name, left, right - left - 4, c.ink, 13, selected)
        p.restore()


class ItemList(QListWidget):
    invoices = Signal(list)

    def __init__(self) -> None:
        super().__init__()
        self.setAcceptDrops(True)
        self.setMouseTracking(True)
        self.setUniformItemSizes(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.renderer = RowPainter(self)
        self.setItemDelegate(self.renderer)

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        urls = event.mimeData().urls()
        if urls and all(u.isLocalFile() and u.toLocalFile().lower().endswith(".pdf") for u in urls):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragMoveEvent(self, event: QDragMoveEvent) -> None:
        event.acceptProposedAction()

    def dropEvent(self, event: QDropEvent) -> None:
        event.setDropAction(Qt.DropAction.CopyAction)
        event.accept()
        self.invoices.emit([Path(u.toLocalFile()) for u in event.mimeData().urls()])
