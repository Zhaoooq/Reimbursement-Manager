"""Stylesheet tokens, status pills, and divider-free floating-card item list delegate."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QModelIndex, QPointF, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import (
    QColor, QDragEnterEvent, QDragMoveEvent, QDropEvent, QFont, QFontMetrics, QPainter, QPen,
)
from PySide6.QtWidgets import (
    QListWidget, QStyle, QStyledItemDelegate, QStyleOptionViewItem, QWidget,
)

from reimbursement_manager.domain import ReimbursementStatus
from reimbursement_manager.domain.enums import WarehouseReceiptChoice
from reimbursement_manager.domain.pricing import WAREHOUSE_RECEIPT_REMINDER_CENTS
from reimbursement_manager.services.workbench_service import Row
from reimbursement_manager.ui.workbench.chrome import Colors, NIGHT
from reimbursement_manager.ui.workbench.editor import money

STATUS = {"collecting": "收集中", "submitted": "已提交", "reimbursed": "已报销", "archived": "已归档"}
READY_LABEL = "待提交"
BATCH_LABELS = {
    **STATUS, "ready": READY_LABEL, "partial_submission": "部分提交",
    "partial_reimbursement": "部分报销", "partial_archive": "部分归档",
}


def style(c: Colors) -> str:
    scroll_thumb = "rgba(148,163,184,0.34)" if not c.dark else "rgba(148,163,184,0.26)"
    return f"""
    QWidget {{
        color:{c.ink};
        font-family:"Segoe UI Variable Text","Segoe UI","Microsoft YaHei UI",sans-serif;
        font-size:{c.px(13)}px;
        background:transparent;
    }}
    QMainWindow, QDialog, QMessageBox {{ background:{c.paper}; }}
    QMenu, QComboBox QAbstractItemView {{
        background:{c.card};
        border:1px solid {c.line_strong};
        border-radius:8px;
        padding:5px;
        outline:none;
    }}
    QMenu::item, QComboBox QAbstractItemView::item {{
        padding:7px 16px;
        border-radius:6px;
        color:{c.ink};
        font-size:{c.px(12)}px;
        font-weight:500;
    }}
    QMenu::item:selected, QComboBox QAbstractItemView::item:selected {{
        background:{c.hover if not c.dark else c.selected};
        color:{c.ink};
    }}
    QMenu::item:disabled {{
        color:{c.subtle};
    }}
    QMenu::separator {{
        height:1px;
        background:{c.line};
        margin:5px 8px;
    }}
    QFrame#topBar {{
        background:{c.paper};
        border-bottom:1px solid {c.line};
    }}
    QFrame#windowTools {{
        background:{c.soft};
    }}
    QFrame#captionDivider {{
        background:{c.line_strong};
    }}
    QFrame#rail, QFrame#brandPanel {{
        background:{c.rail};
        border-right:1px solid {c.line};
    }}
    QFrame#railSep {{
        background:{c.line};
        max-height:1px;
        min-height:1px;
    }}
    QFrame#middle {{
        background:{c.paper};
        border-right:1px solid {c.line};
    }}
    QFrame#listHeader {{
        background:{c.paper};
    }}
    QFrame#homeRow {{
        border:1px solid transparent;
        border-radius:9px;
    }}
    QFrame#homeRow[active="true"] {{
        background:{c.card};
        border-color:{c.line};
    }}
    QPushButton#homeAll {{
        background:transparent;
        border:1px solid transparent;
        text-align:left;
        color:{c.muted};
        padding:0 0 0 7px;
        min-height:{34 + c.extra}px;
        font-size:{c.px(13)}px;
        font-weight:500;
    }}
    QPushButton#homeAll:checked {{
        color:{c.ink};
        font-weight:700;
    }}
    QPushButton#homeAll:hover, QPushButton#toggleOverview:hover {{
        background:{c.hover};
        color:{c.ink};
    }}
    QPushButton#pendingBadge {{
        border:1px solid transparent;
        background:{c.warm};
        color:{c.accent};
        border-radius:10px;
        padding:0 5px;
        min-height:{20 + c.extra}px;
        font-size:{c.px(11)}px;
        font-weight:700;
    }}
    QPushButton#toggleOverview {{
        background:transparent;
        border:1px solid transparent;
        padding:4px;
        color:{c.muted};
        font-weight:500;
    }}
    QFrame#overviewStrip {{
        background:{c.soft};
        border-radius:10px;
    }}
    QFrame#metricDivider {{ background:{c.line}; }}
    QFrame#metricDot {{ border-radius:3px; background:#668cdf; }}
    QFrame#metricDot[status="collecting"] {{ background:{c.orange}; }}
    QFrame#metricDot[status="reimbursed"] {{ background:{c.good}; }}
    QLabel#metricHeading, QLabel#subtotal {{
        color:{c.muted};
        font-size:{c.px(11)}px;
        font-weight:500;
    }}
    QLabel#metricAmount {{ font-weight:700; }}
    QFrame#homeFilters {{ border-bottom:1px solid {c.line}; }}
    QPushButton#allTab, QPushButton#pendingTab {{
        background:transparent;
        border:1px solid transparent;
        border-bottom:2px solid transparent;
        border-radius:0;
        padding:6px 2px;
        color:{c.muted};
        font-weight:500;
    }}
    QPushButton#allTab:checked {{
        color:{c.ink};
        border-bottom-color:{c.ink};
        font-weight:700;
    }}
    QPushButton#pendingTab:checked {{
        color:{c.accent};
        border-bottom-color:{c.orange};
        font-weight:700;
    }}
    QPushButton#allTab:hover, QPushButton#pendingTab:hover {{ background:{c.soft}; }}
    QFrame#readyRow {{ background:{c.cool}; border-radius:6px; }}
    QPushButton#reviewBatch {{
        color:{c.good_ink};
        background:transparent;
        border:1px solid transparent;
        padding:2px 5px;
    }}
    QPushButton#homeAll:focus, QPushButton#pendingBadge:focus,
    QPushButton#pendingBadge:hover, QPushButton#toggleOverview:focus,
    QPushButton#allTab:focus, QPushButton#pendingTab:focus,
    QPushButton#reviewBatch:hover, QPushButton#reviewBatch:focus {{
        border-color:{c.orange};
    }}
    QFrame#right {{
        background:{c.soft};
    }}
    QFrame#voucherTray {{
        background:{c.thumb_bg};
        border:1px solid {c.line};
        border-radius:10px;
    }}
    QFrame#editCard {{
        background:{c.card};
        border:1px solid {c.line};
        border-radius:10px;
    }}
    QFrame#ruleBanner {{
        background:{c.amber_soft};
        border:1px solid {c.amber_border};
        border-radius:8px;
    }}
    QLabel#canvas {{
        background:transparent;
    }}
    QSplitter::handle {{
        background:transparent;
    }}
    QSplitter::handle:hover {{
        background:{c.orange};
    }}
    QScrollArea, QListWidget {{
        border:0;
        outline:none;
        background:transparent;
    }}
    QListWidget#itemsList {{
        background:{c.paper};
    }}
    QLineEdit, QTextEdit {{
        background:{c.card};
        border:1px solid {c.line};
        border-radius:7px;
        padding:5px 9px;
        min-height:{19 + c.extra}px;
        color:{c.ink};
        selection-background-color:{c.orange};
        selection-color:#ffffff;
    }}
    QLineEdit:hover, QTextEdit:hover {{
        border-color:{c.line_strong};
    }}
    QLineEdit:focus, QTextEdit:focus {{
        border-color:{c.orange};
    }}
    QLineEdit#search {{
        background:{c.soft};
        border:1px solid {c.line};
        border-radius:8px;
        padding:3px 8px;
        font-size:{c.px(12)}px;
        min-height:{20 + c.extra}px;
    }}
    QLineEdit#search:focus {{
        border-color:{c.orange};
    }}
    QLineEdit#inspTitle {{
        background:transparent;
        border:1px solid transparent;
        border-radius:6px;
        padding:2px 5px;
        font-size:{c.px(16)}px;
        font-weight:700;
        min-height:{24 + c.extra}px;
        color:{c.ink};
    }}
    QLineEdit#inspTitle:hover {{
        background:{c.card};
        border-color:{c.line};
    }}
    QLineEdit#inspTitle:focus {{
        background:{c.card};
        border-color:{c.orange};
    }}
    QPushButton {{
        border:1px solid {c.line};
        border-radius:7px;
        padding:5px 11px;
        min-height:{18 + c.extra}px;
        background:{c.card};
        color:{c.ink};
        font-size:{c.px(12)}px;
        font-weight:600;
    }}
    QPushButton:hover {{
        background:{c.soft};
        border-color:{c.line_strong};
    }}
    QPushButton:disabled {{
        color:{c.subtle};
        background:{c.soft};
        border-color:{c.line};
    }}
    QPushButton#ghostBtn {{
        background:{c.card};
        border:1px solid {c.line};
        border-radius:7px;
        color:{c.muted};
        padding:0 10px;
        min-height:{28 + c.extra}px;
        max-height:{30 + c.extra}px;
        font-size:{c.px(12)}px;
        font-weight:600;
    }}
    QPushButton#ghostBtn:hover {{
        background:{c.soft};
        color:{c.ink};
        border-color:{c.line_strong};
    }}
    QPushButton#primary {{
        background:{c.orange};
        border:1px solid {c.orange};
        border-radius:7px;
        color:#ffffff;
        padding:0 13px;
        min-height:{28 + c.extra}px;
        max-height:{30 + c.extra}px;
        font-size:{c.px(12)}px;
        font-weight:600;
    }}
    QPushButton#tile, QPushButton#emptyTile {{
        background:transparent;
        border:none;
        padding:0;
        min-height:0;
        max-height:1000px;
    }}
    QPushButton#primary:hover {{
        background:{c.orange_hover};
        border-color:{c.orange_hover};
    }}
    QPushButton#primary:disabled {{
        background:{c.line_strong};
        border-color:{c.line_strong};
        color:{c.paper};
    }}
    QPushButton#iconBtn {{
        background:transparent;
        border:none;
        border-radius:6px;
        padding:0;
        min-height:0;
        color:{c.muted};
    }}
    QPushButton#iconBtn:hover {{
        background:{c.hover};
        color:{c.ink};
    }}
    QFrame#topBar QPushButton#iconBtn:pressed {{
        background:{c.line_strong};
    }}
    QPushButton#railPlus {{
        background:transparent;
        border:none;
        border-radius:5px;
        padding:0;
        min-height:0;
        font-size:{c.px(15)}px;
        font-weight:600;
        color:{c.subtle};
    }}
    QPushButton#railPlus:hover {{
        background:{c.card};
        color:{c.orange};
    }}
    QPushButton#link {{
        background:transparent;
        border:none;
        border-radius:5px;
        padding:2px 6px;
        min-height:0;
        color:{c.subtle};
        font-size:{c.px(11)}px;
        font-weight:600;
    }}
    QPushButton#link:hover {{
        background:{c.hover};
        color:{c.ink};
    }}
    QPushButton#summaryBtn {{
        background:transparent;
        border:1px solid transparent;
        border-radius:6px;
        padding:3px 5px;
        min-height:0;
        text-align:left;
        font-weight:400;
    }}
    QPushButton#summaryBtn:hover {{
        background:{c.card};
        border-color:{c.line};
    }}
    QPushButton#ruleBtn {{
        background:{c.card};
        border:1px solid {c.amber_border};
        border-radius:6px;
        color:{c.ink};
        padding:0 10px;
        min-height:{24 + c.extra}px;
        max-height:{24 + c.extra}px;
        font-size:{c.px(11)}px;
        font-weight:600;
    }}
    QPushButton#ruleBtn:hover {{
        background:{c.soft};
        border-color:{c.amber_ink};
    }}
    QPushButton#statusPill {{
        border-radius:11px;
        padding:0 9px;
        min-height:{22 + c.extra}px;
        max-height:{22 + c.extra}px;
        font-size:{c.px(11)}px;
        font-weight:600;
    }}
    QPushButton#statusPill[status="collecting"] {{
        background:{c.warm};
        color:{c.accent};
        border:1px solid {c.orange_pill_border};
    }}
    QPushButton#statusPill[status="partial_submission"],
    QPushButton#statusPill[status="partial_reimbursement"],
    QPushButton#statusPill[status="partial_archive"],
    QPushButton#statusPill[status="submitted"] {{
        background:{c.navy_soft};
        color:{c.navy};
        border:1px solid {c.line};
    }}
    QPushButton#statusPill[status="ready"], QPushButton#statusPill[status="reimbursed"] {{
        background:{c.cool};
        color:{c.good_ink};
        border:1px solid {c.good_border};
    }}
    QPushButton#statusPill[status="archived"] {{
        background:{c.rail};
        color:{c.muted};
        border:1px solid {c.line};
    }}
    QPushButton#mergedBadge {{
        background:{c.cool};
        color:{c.good_ink};
        border:1px solid transparent;
        border-radius:9px;
        padding:0 8px;
        min-height:{19 + c.extra}px;
        max-height:{19 + c.extra}px;
        font-size:{c.px(11)}px;
        font-weight:600;
    }}
    QPushButton#mergedBadge:hover {{
        border-color:{c.good};
    }}
    QPushButton#groupTab {{
        background:{c.card};
        color:{c.muted};
        border:1px solid {c.line};
        border-radius:11px;
        padding:0 9px;
        min-height:{22 + c.extra}px;
        max-height:{22 + c.extra}px;
        font-size:{c.px(11)}px;
        font-weight:600;
    }}
    QPushButton#groupTab:hover {{
        border-color:{c.line_strong};
        color:{c.ink};
    }}
    QPushButton#groupTab[active="true"] {{
        background:{c.ink};
        color:{c.paper};
        border-color:{c.ink};
    }}
    QLabel#brand {{
        font-size:{c.px(16)}px;
        font-weight:700;
        color:{c.ink};
    }}
    QLabel#brand:!active {{
        color:{c.muted};
    }}
    QLabel#railHead {{
        font-size:{c.px(11)}px;
        font-weight:600;
        color:{c.subtle};
    }}
    QLabel#title {{
        font-size:{c.px(17)}px;
        font-weight:700;
        color:{c.ink};
    }}
    QLabel#total {{
        font-size:{c.px(14)}px;
        font-weight:700;
        color:{c.ink};
    }}
    QLabel#section {{
        font-size:{c.px(12)}px;
        font-weight:700;
        color:{c.ink};
    }}
    QLabel#fieldLabel {{
        font-size:{c.px(11)}px;
        font-weight:600;
        color:{c.subtle};
    }}
    QLabel#ruleText {{
        font-size:{c.px(12)}px;
        font-weight:600;
        color:{c.amber_ink};
    }}
    QLabel#muted {{
        color:{c.muted};
        font-size:{c.px(12)}px;
    }}
    QLabel#okay {{
        color:{c.good_ink};
        font-size:{c.px(12)}px;
        font-weight:600;
    }}
    QLabel#error {{
        color:{c.accent};
        font-size:{c.px(12)}px;
        font-weight:600;
    }}
    QLabel#hint {{
        background:{c.cool};
        color:{c.good_ink};
        border:1px solid {c.good_border};
        border-radius:8px;
        padding:6px 10px;
        font-size:{c.px(12)}px;
    }}
    QScrollBar:vertical {{
        background:transparent;
        width:6px;
        margin:2px 1px;
    }}
    QScrollBar::handle:vertical {{
        background:{scroll_thumb};
        min-height:{28 + c.extra}px;
        border-radius:3px;
    }}
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical,
    QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
        height:0;
        background:transparent;
    }}
    """


def material_tag(row: Row, *, compact: bool) -> str:
    if not row.missing:
        return "待拼图" if row.final_missing else ""
    short = {"实物照片": "实物照", "支付截图": "支付图", "订单截图": "订单图"}
    names = [short.get(name, name) for name in row.missing]
    limit = 1 if compact or len("、".join(names[:2])) > 9 else 2
    extra = f" +{len(names) - limit}" if len(names) > limit else ""
    return "缺" + "、".join(names[:limit]) + extra


def warehouse_pending(row: Row) -> bool:
    item = row.item
    if (
        item.status != ReimbursementStatus.COLLECTING
        or item.unit_price_cents is None
        or item.unit_price_cents <= WAREHOUSE_RECEIPT_REMINDER_CENTS
        or item.warehouse_receipt_choice != WarehouseReceiptChoice.FOLLOW_TEMPLATE
    ):
        return False
    has_required_wh = any(
        req.material_type.code == "warehouse_receipt" and req.required
        for req in item.requirements
    )
    return not has_required_wh


def shows_checkmark(row: Row) -> bool:
    """Include the unresolved receipt reminder without making it an export requirement."""
    return not row.missing and not row.final_missing and not warehouse_pending(row)


def item_status(row: Row) -> str:
    if row.item.status == ReimbursementStatus.COLLECTING and shows_checkmark(row):
        return READY_LABEL
    return STATUS[row.item.status]


def matches_search(row: Row, batch_name: str, query: str) -> bool:
    """Workflow keywords filter items, independently of material completion."""
    if query == "未提交":
        return row.item.status == ReimbursementStatus.COLLECTING
    if query in STATUS.values() or query == READY_LABEL:
        return item_status(row) == query
    item = row.item
    return any(query in (value or "").casefold() for value in (
        item.name, item.merchant, item.order_number, batch_name,
    ))


def _row_pills(row: Row) -> list[tuple[str, bool]]:
    """Return [(text, is_amber), ...] for exception pills only; empty when ready."""
    pills: list[tuple[str, bool]] = []
    short = {"实物照片": "实物照", "支付截图": "支付图", "订单截图": "订单图"}
    if row.missing:
        names = [short.get(n, n) for n in row.missing]
        if len(names) == 1:
            pills.append((f"缺{names[0]}", False))
        elif len(names) == 2 and not warehouse_pending(row):
            pills.append((f"缺{names[0]}", False))
            pills.append((f"缺{names[1]}", False))
        else:
            pills.append((f"缺{names[0]} +{len(names) - 1}", False))
    elif row.final_missing:
        pills.append(("待拼图", False))
    if warehouse_pending(row) and len(pills) < 2:
        pills.append(("入库待定", True))
    return pills


class RowPainter(QStyledItemDelegate):
    def __init__(self, owner: QWidget) -> None:
        super().__init__(owner)
        self.colors = Colors()
        self.rows: dict[int, Row] = {}
        self.cross_batch: dict[int, str] = {}
        self.mixed_batch = False

    def _layout_two_lines(self, row: Row, width: int, font: QFont) -> bool:
        pills = _row_pills(row)
        has_qty = row.item.quantity != 1
        if not pills and not has_qty:
            return False
        # Measure whether title + extras comfortably fit on one line without truncating title.
        amount = money(row.item.total_amount_cents)
        af = QFont(font)
        af.setPixelSize(self.colors.px(13))
        af.setWeight(QFont.Weight.DemiBold)
        amount_w = max(72, QFontMetrics(af).horizontalAdvance(amount) + 12)
        avail = width - 20 - 16 - 18 - 12 - amount_w - 16
        tf = QFont(font)
        tf.setPixelSize(self.colors.px(14))
        tf.setWeight(QFont.Weight.DemiBold)
        title_w = QFontMetrics(tf).horizontalAdvance(row.item.name)

        extras_w = 0
        pf = QFont(font)
        pf.setPixelSize(self.colors.px(11))
        pf.setWeight(QFont.Weight.DemiBold)
        pfm = QFontMetrics(pf)
        if has_qty:
            extras_w += pfm.horizontalAdvance(f"×{row.item.quantity}") + 8
        for text, _ in pills:
            extras_w += pfm.horizontalAdvance(text) + 20
        return (title_w + extras_w + 8) > avail

    def sizeHint(self, option: QStyleOptionViewItem, index: QModelIndex) -> QSize:
        extra = self.colors.extra
        if self.cross_batch or self.mixed_batch:
            return QSize(80, 62 + extra * 2)
        row = self.rows.get(index.data(Qt.ItemDataRole.UserRole))
        view_w = option.widget.viewport().width() if option.widget else 420
        if row and self._layout_two_lines(row, view_w, option.font):
            return QSize(80, 68 + extra * 2)
        return QSize(80, 52 + extra)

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

        # Card surface (no horizontal divider lines!)
        card = QRectF(r).adjusted(10.0, 2.0, -10.0, -2.0)
        if selected:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(c.selected))
            p.drawRoundedRect(card, 9.0, 9.0)
            bar = QRectF(card.left() + 4.0, card.top() + 11.0, 3.0, max(12.0, card.height() - 22.0))
            p.setBrush(QColor(c.row_bar))
            p.drawRoundedRect(bar, 1.5, 1.5)
        elif hover:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(c.row_hover))
            p.drawRoundedRect(card, 9.0, 9.0)

        pills = _row_pills(row)
        is_ready = shows_checkmark(row)

        # Left 18x18 status circle icon
        cx = card.left() + 16.0 + 9.0
        cy = card.center().y()
        if is_ready:
            p.setBrush(QColor(c.cool))
            p.setPen(QPen(QColor(c.good), 1.4))
            p.drawEllipse(QPointF(cx, cy), 7.5, 7.5)
            p.setPen(QPen(QColor(c.good), 1.8, Qt.PenStyle.SolidLine,
                          Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            p.drawLine(QPointF(cx - 3.1, cy + 0.2), QPointF(cx - 0.9, cy + 2.3))
            p.drawLine(QPointF(cx - 0.9, cy + 2.3), QPointF(cx + 3.3, cy - 2.1))
        else:
            pen = QPen(QColor(c.orange), 1.8)
            pen.setDashPattern([3.0, 2.2])
            pen.setCapStyle(Qt.PenCapStyle.FlatCap)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(pen)
            p.drawEllipse(QPointF(cx, cy), 6.8, 6.8)

        # Right-aligned tabular amount
        amount = money(item.total_amount_cents)
        af = QFont(p.font())
        af.setPixelSize(self.colors.px(13))
        af.setWeight(QFont.Weight.DemiBold)
        p.setFont(af)
        afm = QFontMetrics(af)
        amount_w = max(68, afm.horizontalAdvance(amount) + 6)
        amount_x = int(card.right() - 14.0 - amount_w)
        p.setPen(QColor(c.ink if selected else c.muted))
        extra = c.extra
        two_lines = self.mixed_batch or bool(self.cross_batch) or self._layout_two_lines(row, r.width(), p.font())
        narrow = two_lines and r.width() < 430 + extra * 10
        amount_rect = QRect(amount_x, int(card.top()), amount_w, int(card.height()))
        if narrow:
            amount_rect.setHeight(35 + extra)
        p.drawText(amount_rect,
                   Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, amount)

        content_left = int(card.left() + 16.0 + 18.0 + 12.0)
        content_right = amount_x - 10
        avail_w = max(20, content_right - content_left)

        # Title
        tf = QFont(p.font())
        tf.setPixelSize(self.colors.px(14))
        tf.setWeight(QFont.Weight.DemiBold if selected else QFont.Weight.Medium)
        p.setFont(tf)
        tfm = QFontMetrics(tf)
        p.setPen(QColor(c.ink))

        pf = QFont(p.font())
        pf.setPixelSize(self.colors.px(11))
        pf.setWeight(QFont.Weight.DemiBold)
        pfm = QFontMetrics(pf)

        if self.cross_batch or self.mixed_batch:
            # Reserve a second line for the batch even when there are multiple exceptions.
            right = int(card.right() - 14) if narrow else content_right
            ey = int(card.top() + (30 + extra if narrow else 19 + extra // 2))
            eh = 19 + extra
            for pill_text, is_amber in reversed(pills):
                pw = pfm.horizontalAdvance(pill_text) + 14
                if right - pw < content_left + 60:
                    continue
                pill_rect = QRectF(right - pw, ey, pw, eh)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(c.amber_soft if is_amber else c.warm))
                p.drawRoundedRect(pill_rect, 7, 7)
                p.setPen(QColor(c.amber_ink if is_amber else c.accent))
                p.setFont(pf)
                p.drawText(pill_rect, Qt.AlignmentFlag.AlignCenter, pill_text)
                right -= pw + 6
            title_width = avail_w if narrow else right - content_left
            title = item.name + (f"  ×{item.quantity}" if item.quantity != 1 else "")
            align = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
            p.setFont(tf)
            p.setPen(QColor(c.ink))
            p.drawText(QRect(content_left, int(card.top()) + 7, title_width, 20 + extra), align,
                       tfm.elidedText(title, Qt.TextElideMode.ElideRight, title_width))
            batch = self.cross_batch.get(item.batch_id)
            subtitle = f"{batch} · {item_status(row)}" if batch else item_status(row)
            p.setFont(pf)
            p.setPen(QColor(c.muted))
            p.drawText(QRect(content_left, int(card.top()) + 30 + extra, right - content_left, eh), align,
                       pfm.elidedText(subtitle, Qt.TextElideMode.ElideRight, right - content_left))
            p.restore()
            return
        if two_lines:
            line1_rect = QRect(content_left, int(card.top() + 9), avail_w, 22 + extra)
            p.drawText(line1_rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                       tfm.elidedText(item.name, Qt.TextElideMode.ElideRight, avail_w))
            ex = content_left
            ey = int(card.top() + 36 + extra)
            eh = 19 + extra
            if narrow:
                content_right = int(card.right() - 14)
        else:
            title_elided = tfm.elidedText(item.name, Qt.TextElideMode.ElideRight, avail_w)
            title_w = tfm.horizontalAdvance(title_elided)
            line_rect = QRect(content_left, int(card.top()), avail_w, int(card.height()))
            p.drawText(line_rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, title_elided)
            ex = content_left + title_w + 8
            eh = 19 + extra
            ey = int(card.center().y() - eh / 2.0)

        # Draw optional qty and exception pills in the batch view.
        p.setFont(pf)
        if item.quantity != 1 and ex < content_right - 16:
            qty_text = f"×{item.quantity}"
            qw = pfm.horizontalAdvance(qty_text)
            p.setPen(QColor(c.subtle))
            p.drawText(QRect(ex, ey, qw + 2, eh), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, qty_text)
            ex += qw + 8

        for pill_text, is_amber in pills:
            pw = pfm.horizontalAdvance(pill_text) + 14
            if ex + pw > content_right:
                break
            pill_rect = QRectF(ex, ey, pw, eh)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(c.amber_soft if is_amber else c.warm))
            p.drawRoundedRect(pill_rect, eh / 2.0, eh / 2.0)
            p.setPen(QColor(c.amber_ink if is_amber else c.accent))
            p.drawText(pill_rect, Qt.AlignmentFlag.AlignCenter, pill_text)
            ex += int(pw) + 6

        p.restore()


class ItemList(QListWidget):
    invoices = Signal(list)

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("itemsList")
        self.setAcceptDrops(True)
        self.setMouseTracking(True)
        self.setUniformItemSizes(False)
        self.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setViewportMargins(0, 6, 0, 14)
        self.renderer = RowPainter(self)
        self.setItemDelegate(self.renderer)

    def resizeEvent(self, event) -> None:  # type: ignore[override]
        super().resizeEvent(event)
        self.scheduleDelayedItemsLayout()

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
