"""Frameless browse-first inspector header with click-to-edit inline card and >200 rule bar."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QPointF, QRect, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPaintEvent, QPen, QResizeEvent
from PySide6.QtWidgets import (
    QBoxLayout, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton,
    QSizePolicy, QTextEdit, QVBoxLayout, QWidget,
)

from reimbursement_manager.database.models import Item, Template
from reimbursement_manager.domain import ReimbursementStatus
from reimbursement_manager.domain.enums import WarehouseReceiptChoice
from reimbursement_manager.domain.pricing import WAREHOUSE_RECEIPT_REMINDER_CENTS
from reimbursement_manager.services.invoice_service import InvoiceHints
from reimbursement_manager.services.workbench_service import ItemDraft
from reimbursement_manager.ui.workbench.chrome import (
    Colors, FlatComboBox, FlowLayout, IconButton, more_icon, move_icon,
)


def money(cents: int) -> str:
    return f"¥{cents // 100:,}.{cents % 100:02d}"


def button(text: str, role: str = "") -> QPushButton:
    control = QPushButton(text)
    if role:
        control.setObjectName(role)
    control.setCursor(Qt.CursorShape.PointingHandCursor)
    return control


def label(text: str, role: str = "") -> QLabel:
    widget = QLabel(text)
    widget.setTextFormat(Qt.TextFormat.PlainText)
    if role:
        widget.setObjectName(role)
    return widget


class SummaryRow(QPushButton):
    """Frameless single-line metadata summary (¥628.00 · 天猫 · 普通购物) — click to edit."""

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("summaryBtn")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(26)
        self.setToolTip("点击编辑单价、数量、商家、订单号与模板")
        self.setAccessibleName("编辑物品明细")
        self._colors = Colors()
        self._total = "¥0.00"
        self._qty_note = ""
        self._parts: list[str] = []

    def set_colors(self, colors: Colors) -> None:
        self._colors = colors
        self.setFixedHeight(26 + colors.extra)
        self.update()

    def set_summary(self, total: str, qty_note: str, parts: list[str]) -> None:
        self._total = total
        self._qty_note = qty_note
        self._parts = [p for p in parts if p]
        joined = " · ".join([total, *self._parts])
        self.setAccessibleName(f"编辑物品明细：{joined}")
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        c = self._colors
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        hovered = self.underMouse()
        if hovered or self.hasFocus():
            p.setPen(QPen(QColor(c.orange if self.hasFocus() else c.line), 1.0))
            p.setBrush(QColor(c.card))
            p.drawRoundedRect(rect, 6.0, 6.0)

        x = 5
        right_limit = self.width() - (34 + c.extra if hovered else 6)
        cy = self.height() / 2.0

        bf = QFont(self.font())
        bf.setPixelSize(c.px(13))
        bf.setWeight(QFont.Weight.Bold)
        p.setFont(bf)
        bfm = QFontMetrics(bf)
        tw = bfm.horizontalAdvance(self._total)
        p.setPen(QColor(c.ink))
        p.drawText(QRect(x, 0, tw + 2, self.height()),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, self._total)
        x += tw + 5

        mf = QFont(self.font())
        mf.setPixelSize(c.px(12))
        mf.setWeight(QFont.Weight.Normal)
        p.setFont(mf)
        mfm = QFontMetrics(mf)

        if self._qty_note and x < right_limit - 20:
            qw = mfm.horizontalAdvance(self._qty_note)
            if x + qw <= right_limit:
                p.setPen(QColor(c.subtle))
                p.drawText(QRect(x, 0, qw + 2, self.height()),
                           Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, self._qty_note)
                x += qw + 6

        for part in self._parts:
            if x >= right_limit - 24:
                break
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(c.line_strong))
            p.drawEllipse(QPointF(x + 2.5, cy), 1.5, 1.5)
            x += 10
            avail = max(12, right_limit - x)
            elided = mfm.elidedText(part, Qt.TextElideMode.ElideRight, avail)
            pw = mfm.horizontalAdvance(elided)
            p.setPen(QColor(c.muted))
            p.drawText(QRect(x, 0, pw + 2, self.height()),
                       Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, elided)
            x += pw + 6

        if hovered:
            hf = QFont(self.font())
            hf.setPixelSize(c.px(11))
            hf.setWeight(QFont.Weight.DemiBold)
            p.setFont(hf)
            p.setPen(QColor(c.subtle))
            p.drawText(QRect(self.width() - 32 - c.extra, 0, 26 + c.extra, self.height()),
                       Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, "编辑")
        p.end()


class Editor(QWidget):
    commit = Signal()
    continued = Signal()
    cancel = Signal()
    invoice_preview = Signal()
    edited = Signal()
    move_requested = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("editor")
        self.item: Item | None = None
        self.batch_id = 0
        self.invoice: Path | None = None
        self.dirty = False
        self.loading = False
        self.editing = False
        self.defaults: dict[int, str] = {}
        self._template_names: dict[int, str] = {}
        self._colors = Colors()

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        # ── Row 1: Frameless bold title + lightweight move & more icon buttons ──
        title_line = QHBoxLayout()
        title_line.setContentsMargins(0, 0, 0, 0)
        title_line.setSpacing(2)
        self.name = QLineEdit()
        self.name.setPlaceholderText("物品名称")
        self.name.setObjectName("inspTitle")
        self.name.returnPressed.connect(self._on_title_return)
        title_line.addWidget(self.name, 1)

        self.move_btn = IconButton("移至他批", "移至他批")
        self.move_btn.clicked.connect(self.move_requested.emit)
        self.more = IconButton("更多操作", "更多操作")
        title_line.addWidget(self.move_btn)
        title_line.addWidget(self.more)
        layout.addLayout(title_line)

        # ── Row 2: Frameless metadata summary (browse state) ──
        self.summary = SummaryRow()
        self.summary.clicked.connect(self.open_inline_edit)
        layout.addWidget(self.summary)

        # ── Inline Edit Card (hidden in default browse state) ──
        self.edit_card = QFrame()
        self.edit_card.setObjectName("editCard")
        card_layout = QVBoxLayout(self.edit_card)
        card_layout.setContentsMargins(12, 11, 12, 11)
        card_layout.setSpacing(8)

        self.amounts = QHBoxLayout()
        self.amounts.setSpacing(6)
        self.price = QLineEdit()
        self.price.setPlaceholderText("单价 ¥")
        self.price.setAccessibleName("单价")
        self.price.setToolTip("单价（元）")
        self.quantity = QLineEdit("1")
        self.quantity.setAccessibleName("数量")
        self.quantity.setToolTip("数量")
        self.quantity.setMaximumWidth(56)
        self.quantity.setMaxLength(18)
        self.quantity.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.total = label("", "total")
        factors = QHBoxLayout()
        factors.addWidget(self.price, 1)
        factors.addWidget(label("×", "muted"))
        factors.addWidget(self.quantity)
        result = QHBoxLayout()
        result.addStretch()
        result.addWidget(label("=", "muted"))
        result.addWidget(self.total)
        self.amounts.addLayout(factors, 1)
        self.amounts.addLayout(result)
        card_layout.addLayout(self.amounts)

        self.merchant = QLineEdit()
        self.merchant.setPlaceholderText("商家")
        self.merchant.setToolTip("商家")
        self.order = QLineEdit()
        self.order.setPlaceholderText("订单号")
        self.order.setToolTip("订单号")
        self.template = FlatComboBox()
        self.receipt = FlatComboBox()
        self.receipt.addItem("跟随模板", "template")
        self.receipt.addItem("需要提交", "required")
        self.receipt.addItem("无需提交", "excluded")

        grid = QGridLayout()
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(4)
        grid.addWidget(label("商家", "fieldLabel"), 0, 0)
        grid.addWidget(label("订单号", "fieldLabel"), 0, 1)
        grid.addWidget(self.merchant, 1, 0)
        grid.addWidget(self.order, 1, 1)
        grid.addWidget(label("本项模板", "fieldLabel"), 2, 0)
        grid.addWidget(label("入库单", "fieldLabel"), 2, 1)
        grid.addWidget(self.template, 3, 0)
        grid.addWidget(self.receipt, 3, 1)
        for field in (self.merchant, self.order, self.template, self.receipt):
            field.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        card_layout.addLayout(grid)

        self.invoice_button = button("核对发票", "link")
        self.invoice_button.clicked.connect(self.invoice_preview)
        self.hints = label("", "muted")
        self.hints.setWordWrap(True)
        card_layout.addWidget(self.invoice_button, 0, Qt.AlignmentFlag.AlignLeft)
        card_layout.addWidget(self.hints)

        line = QHBoxLayout()
        self.fold = button("日期、平台与备注 ›", "link")
        self.fold.clicked.connect(self.toggle)
        self.status = label("", "okay")
        line.addWidget(self.fold)
        line.addStretch()
        line.addWidget(self.status)
        card_layout.addLayout(line)

        self.extra = QWidget()
        extra_layout = QVBoxLayout(self.extra)
        extra_layout.setContentsMargins(0, 0, 0, 0)
        extra_layout.setSpacing(6)
        self.purchased = QLineEdit()
        self.purchased.setPlaceholderText("购买日期 YYYY-MM-DD")
        self.platform = QLineEdit()
        self.platform.setPlaceholderText("平台")
        self.notes = QTextEdit()
        self.notes.setPlaceholderText("备注")
        self.notes.setFixedHeight(64)
        for field in (self.purchased, self.platform, self.notes):
            extra_layout.addWidget(field)
        self.extra.hide()
        card_layout.addWidget(self.extra)

        actions = FlowLayout(h_spacing=6, v_spacing=6)
        self.discard = button("取消", "ghostBtn")
        self.save = button("完成", "primary")
        self.again = button("保存并继续", "primary")
        self.discard.clicked.connect(self.cancel)
        self.save.clicked.connect(self.commit)
        self.again.clicked.connect(self.continued)
        for field in (self.discard, self.save, self.again):
            actions.addWidget(field)
        card_layout.addLayout(actions)
        layout.addWidget(self.edit_card)

        # ── Row 3: Compact >200 Warehouse Receipt Rule Bar (neutral restrained buttons) ──
        self.reminder = QFrame()
        self.reminder.setObjectName("ruleBanner")
        rule_row = QHBoxLayout(self.reminder)
        rule_row.setContentsMargins(10, 7, 10, 7)
        rule_row.setSpacing(6)
        rule_row.addWidget(label("需入库单？", "ruleText"))
        rule_row.addStretch()
        self.reminder_yes = button("需要", "ruleBtn")
        self.reminder_no = button("不需要", "ruleBtn")
        self.reminder_yes.clicked.connect(lambda: self._quick_receipt("required"))
        self.reminder_no.clicked.connect(lambda: self._quick_receipt("excluded"))
        rule_row.addWidget(self.reminder_yes)
        rule_row.addWidget(self.reminder_no)
        self.reminder.hide()
        layout.addWidget(self.reminder)

        # ── Validation Error (always top-level so visible even if card was closed) ──
        self.error = label("", "error")
        self.error.setWordWrap(True)
        self.error.hide()
        layout.addWidget(self.error)

        for field in (self.name, self.price, self.quantity, self.order,
                      self.merchant, self.purchased, self.platform, self.notes):
            field.textChanged.connect(self.changed)
        for field in (self.price, self.quantity, self.order, self.merchant, self.purchased, self.platform):
            field.returnPressed.connect(self.enter)
        self.receipt.currentIndexChanged.connect(self.changed)
        self.template.currentIndexChanged.connect(self.changed)
        self.apply_colors(self._colors)

    def apply_colors(self, colors: Colors) -> None:
        self._colors = colors
        self.notes.setFixedHeight(64 + colors.extra * 2)
        self.move_btn.setIcon(move_icon(colors.muted))
        self.more.setIcon(more_icon(colors.muted))
        self.summary.set_colors(colors)
        self.template.set_colors(colors)
        self.receipt.set_colors(colors)
        self._fit_fields()

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._fit_fields()

    def _fit_fields(self) -> None:
        # Leave enough room for a full unit price before showing the total inline.
        compact = self.width() < 260 + self._colors.extra * 9
        self.amounts.setDirection(
            QBoxLayout.Direction.TopToBottom if compact else QBoxLayout.Direction.LeftToRight
        )
        default = self.defaults.get(self.template.currentData(), "原清单")
        self.receipt.setItemText(0, f"模板 · {default}" if compact else f"跟随模板 · {default}")

    def _on_title_return(self) -> None:
        if self.item is None:
            self.to_price()
        else:
            self.commit.emit()

    def to_price(self) -> None:
        self.set_editing(True)
        self.price.setFocus()
        self.price.selectAll()

    def open_inline_edit(self, *, expand_extra: bool = False) -> None:
        self.set_editing(True)
        if expand_extra and self.extra.isHidden():
            self.toggle()
        self.price.setFocus()
        self.price.selectAll()

    def set_editing(self, editing: bool) -> None:
        self.editing = editing or self.item is None
        self.summary.setVisible(not self.editing and self.item is not None)
        self.edit_card.setVisible(self.editing)
        if not self.loading:
            self.refresh()

    def _quick_receipt(self, value: str) -> None:
        idx = self.receipt.findData(value)
        if idx >= 0:
            self.receipt.setCurrentIndex(idx)
            if self.item is not None:
                self.commit.emit()

    def enter(self) -> None:
        if self.item is None and not self.invoice:
            self.continued.emit()
        else:
            self.commit.emit()

    def toggle(self) -> None:
        self.extra.setVisible(self.extra.isHidden())
        self.fold.setText("收起 ↑" if not self.extra.isHidden() else "日期、平台与备注 ›")

    def draft(self) -> ItemDraft:
        return ItemDraft(
            self.name.text().strip(), self.price.text(), self.quantity.text(),
            self.merchant.text(), self.order.text(), self.template.currentData(),
            WarehouseReceiptChoice(self.receipt.currentData()),
            self.purchased.text().strip(), self.platform.text(), self.notes.toPlainText(),
        )

    def bind(self, item: Item | None, batch_id: int, batch_name: str, templates: list[Template],
             *, default_template: int | None = None, invoice: Path | None = None,
             hints: InvoiceHints | None = None) -> None:
        self.loading = True
        self.item, self.batch_id, self.invoice = item, batch_id, invoice
        self.name.setText(item.name if item else hints.name if hints else "")
        self.name.setCursorPosition(0)
        self.price.setPlaceholderText("单价未记录" if item and item.unit_price_cents is None else "单价 ¥")
        cents = item.unit_price_cents if item else None
        self.price.setText(
            f"{cents // 100}.{cents % 100:02d}"
            if cents is not None
            else (hints.unit_price or hints.total) if hints else ""
        )
        self.quantity.setText(
            str(item.quantity)
            if item
            else str(hints.quantity) if hints and hints.quantity >= 1 else "1"
        )
        self.order.setText((item.order_number or "") if item else hints.order_number if hints else "")
        self.order.setCursorPosition(0)
        self.merchant.setText((item.merchant or "") if item else hints.merchant if hints else "")
        self.merchant.setCursorPosition(0)
        self.template.clear()
        if item and item.template_id is None:
            self.template.addItem("保留现有清单", None)
        self.defaults = {}
        self._template_names = {}
        for template in templates:
            self.template.addItem(template.name, template.id)
            self._template_names[template.id] = template.name
            receipt = next((m for m in template.materials if m.material_type.code == "warehouse_receipt"), None)
            self.defaults[template.id] = "无需" if not receipt else "需要" if receipt.required else "可选"
        template_id = item.template_id if item else default_template
        if invoice:
            template_id = next((t.id for t in templates
                                if any(m.material_type.code == "invoice" for m in t.materials)), template_id)
        self.template.setCurrentIndex(max(0, self.template.findData(template_id)))
        self.receipt.setCurrentIndex(self.receipt.findData(item.warehouse_receipt_choice.value if item else "template"))
        self.purchased.setText(
            item.purchase_date.isoformat()
            if item and item.purchase_date
            else hints.purchase_date if hints else ""
        )
        self.platform.setText(item.platform or "" if item else "")
        self.notes.setPlainText(item.notes or "" if item else "")
        self.extra.hide()
        self.fold.setText("日期、平台与备注 ›")
        self.invoice_button.setVisible(bool(invoice))
        self.hints.setVisible(bool(hints))
        if hints:
            if hints.total:
                lead = f"已按价税合计预填 {hints.quantity} 件，请核对明细和金额。"
            else:
                lead = "未读出合计，请手动填写单价。"
            self.hints.setText(f"{lead}\n{hints.details}" if hints.details else lead)
        self.move_btn.setVisible(bool(item and item.status == ReimbursementStatus.COLLECTING))
        self.more.setVisible(bool(item))
        self.again.setVisible(not item and not invoice)
        self.save.setText("完成" if item else "确认归档" if invoice else "保存并结束")
        self.save.setObjectName("ghostBtn" if (not item and not invoice) else "primary")
        self.save.style().unpolish(self.save)
        self.save.style().polish(self.save)
        self.loading = False
        self.dirty = bool(invoice)
        self.set_editing(item is None)
        self.refresh()

    def changed(self) -> None:
        if self.loading:
            return
        self.dirty = True
        self.refresh()
        self.edited.emit()

    def refresh(self) -> None:
        self.error.hide()
        self.status.setText("待保存" if self.dirty else "")
        self.discard.setVisible(self.dirty or self.item is None or self.editing)
        self.save.setVisible(self.dirty or self.item is None or self.editing)
        tpl_id = self.template.currentData()
        tpl_default = self.defaults.get(tpl_id, "原清单")
        self._fit_fields()
        try:
            price, qty, total = self.draft().amounts(self.item)
        except ValueError:
            self.total.setText("—")
            self.reminder.hide()
        else:
            total_text = money(total)
            self.total.setText(total_text)
            qty_note = f"({money(price)} × {qty})" if qty > 1 and price is not None else ""
            merchant_text = self.merchant.text().strip()
            tpl_text = self._template_names.get(tpl_id, "") if tpl_id is not None else ""
            self.summary.set_summary(total_text, qty_note, [merchant_text, tpl_text])

            unlocked = self.item is None or self.item.status == ReimbursementStatus.COLLECTING
            needs_decision = (
                unlocked
                and price is not None
                and price > WAREHOUSE_RECEIPT_REMINDER_CENTS
                and self.receipt.currentData() == "template"
                and tpl_default != "需要"
            )
            self.reminder.setVisible(needs_decision)

    def invalid(self, message: str) -> None:
        self.error.setText(message)
        self.error.show()
        self.status.setText("未保存")
        if self.item is not None and not self.editing:
            self.set_editing(True)
