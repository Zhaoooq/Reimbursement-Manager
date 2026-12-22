from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QComboBox, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton,
    QSizePolicy, QTextEdit, QVBoxLayout, QWidget,
)

from reimbursement_manager.database.models import Item, Template
from reimbursement_manager.domain.enums import WarehouseReceiptChoice
from reimbursement_manager.domain.pricing import WAREHOUSE_RECEIPT_REMINDER_CENTS
from reimbursement_manager.services.invoice_service import InvoiceHints
from reimbursement_manager.services.workbench_service import ItemDraft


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


class Editor(QWidget):
    commit = Signal()
    continued = Signal()
    cancel = Signal()
    invoice_preview = Signal()
    edited = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("editor")
        self.item: Item | None = None
        self.batch_id = 0
        self.invoice: Path | None = None
        self.dirty = False
        self.loading = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(7)
        header = QHBoxLayout()
        self.context = label("", "muted")
        self.context.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.more = button("更多  …", "link")
        header.addWidget(self.context, 1)
        header.addWidget(self.more)
        layout.addLayout(header)
        self.name = QLineEdit()
        self.name.setPlaceholderText("物品名称")
        self.name.setObjectName("name")
        self.name.returnPressed.connect(self.to_price)
        layout.addWidget(self.name)
        amounts = QHBoxLayout()
        self.price = QLineEdit()
        self.price.setPlaceholderText("单价 ¥")
        self.price.setAccessibleName("单价")
        self.price.setToolTip("单价（元）")
        self.quantity = QLineEdit("1")
        self.quantity.setAccessibleName("数量")
        self.quantity.setToolTip("数量")
        self.quantity.setMaximumWidth(60)
        self.quantity.setMaxLength(18)
        self.quantity.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.total = label("", "total")
        for widget in (self.price, label("×", "muted"), self.quantity, label("=", "muted"), self.total):
            amounts.addWidget(widget)
        amounts.setStretch(0, 1)
        layout.addLayout(amounts)
        self.reminder = label("单价超过 200 元，请核对入库单选择", "muted")
        self.reminder.setWordWrap(True)
        layout.addWidget(self.reminder)
        self.merchant = QLineEdit()
        self.merchant.setPlaceholderText("商家")
        self.merchant.setToolTip("商家")
        self.order = QLineEdit()
        self.order.setPlaceholderText("订单号")
        self.order.setToolTip("订单号")
        self.template = QComboBox()
        self.receipt = QComboBox()
        self.receipt.addItem("跟随模板", "template")
        self.receipt.addItem("需要提交", "required")
        self.receipt.addItem("无需提交", "excluded")
        grid = QGridLayout()
        for index, field in enumerate((self.merchant, self.order, self.template, self.receipt)):
            field.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
            grid.addWidget(field, 0 if index < 2 else 2, index % 2)
        grid.addWidget(label("本项模板", "muted"), 1, 0)
        grid.addWidget(label("入库单", "muted"), 1, 1)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        grid.setVerticalSpacing(4)
        layout.addLayout(grid)
        self.extra = QWidget()
        extra_layout = QVBoxLayout(self.extra)
        extra_layout.setContentsMargins(0, 0, 0, 0)
        self.purchased = QLineEdit()
        self.purchased.setPlaceholderText("购买日期 YYYY-MM-DD")
        self.platform = QLineEdit()
        self.platform.setPlaceholderText("平台")
        self.notes = QTextEdit()
        self.notes.setPlaceholderText("备注")
        self.notes.setFixedHeight(70)
        for field in (self.purchased, self.platform, self.notes):
            extra_layout.addWidget(field)
        self.extra.hide()
        self.invoice_button = button("核对发票", "link")
        self.invoice_button.clicked.connect(self.invoice_preview)
        self.hints = label("", "muted")
        self.hints.setWordWrap(True)
        layout.addWidget(self.invoice_button)
        layout.addWidget(self.hints)
        line = QHBoxLayout()
        self.fold = button("日期、平台与备注  ›", "link")
        self.fold.clicked.connect(self.toggle)
        self.status = label("", "okay")
        line.addWidget(self.fold)
        line.addStretch()
        line.addWidget(self.status)
        layout.addLayout(line)
        layout.addWidget(self.extra)
        self.error = label("", "error")
        self.error.setWordWrap(True)
        self.error.hide()
        layout.addWidget(self.error)
        actions = QHBoxLayout()
        self.discard = button("取消")
        self.save = button("保存")
        self.again = button("保存并继续", "primary")
        self.discard.clicked.connect(self.cancel)
        self.save.clicked.connect(self.commit)
        self.again.clicked.connect(self.continued)
        for field in (self.discard, self.save, self.again):
            actions.addWidget(field)
        layout.addLayout(actions)
        for field in (self.name, self.price, self.quantity, self.order,
                      self.merchant, self.purchased, self.platform, self.notes):
            field.textChanged.connect(self.changed)
        for field in (self.price, self.quantity, self.order, self.merchant):
            field.returnPressed.connect(self.enter)
        self.receipt.currentIndexChanged.connect(self.changed)
        self.template.currentIndexChanged.connect(self.changed)

    def to_price(self) -> None:
        self.price.setFocus()
        self.price.selectAll()

    def enter(self) -> None:
        if self.item is None and not self.invoice:
            self.continued.emit()
        else:
            self.commit.emit()

    def toggle(self) -> None:
        self.extra.setVisible(self.extra.isHidden())
        self.fold.setText("收起  ↑" if not self.extra.isHidden() else "日期、平台与备注  ›")

    def draft(self) -> ItemDraft:
        return ItemDraft(self.name.text().strip(), self.price.text(), self.quantity.text(),
                         self.merchant.text(), self.order.text(), self.template.currentData(),
                         WarehouseReceiptChoice(self.receipt.currentData()),
                         self.purchased.text().strip(), self.platform.text(), self.notes.toPlainText())

    def bind(self, item: Item | None, batch_id: int, batch_name: str, templates: list[Template],
             *, default_template: int | None = None, invoice: Path | None = None,
             hints: InvoiceHints | None = None) -> None:
        self.loading = True
        self.item, self.batch_id, self.invoice = item, batch_id, invoice
        self.context.setText(f"{item.sequence_number:03d}   /   {batch_name}" if item else f"新增物品   /   {batch_name}")
        self.context.setToolTip(self.context.text())
        self.name.setText(item.name if item else hints.name if hints else "")
        self.price.setPlaceholderText("单价未记录" if item and item.unit_price_cents is None else "单价 ¥")
        cents = item.unit_price_cents if item else None
        self.price.setText(f"{cents // 100}.{cents % 100:02d}" if cents is not None else hints.total if hints else "")
        self.quantity.setText(str(item.quantity) if item else "1")
        self.order.setText((item.order_number or "") if item else "")
        self.merchant.setText((item.merchant or "") if item else hints.merchant if hints else "")
        self.template.clear()
        if item and item.template_id is None:
            self.template.addItem("保留现有清单", None)
        self.defaults = {}
        for template in templates:
            self.template.addItem(template.name, template.id)
            receipt = next((m for m in template.materials if m.material_type.code == "warehouse_receipt"), None)
            self.defaults[template.id] = "无需" if not receipt else "需要" if receipt.required else "可选"
        template_id = item.template_id if item else default_template
        if invoice:
            template_id = next((t.id for t in templates
                                if any(m.material_type.code == "invoice" for m in t.materials)), template_id)
        self.template.setCurrentIndex(max(0, self.template.findData(template_id)))
        self.receipt.setCurrentIndex(self.receipt.findData(item.warehouse_receipt_choice.value if item else "template"))
        self.purchased.setText(item.purchase_date.isoformat() if item and item.purchase_date else "")
        self.platform.setText(item.platform or "" if item else "")
        self.notes.setPlainText(item.notes or "" if item else "")
        self.extra.hide()
        self.fold.setText("日期、平台与备注  ›")
        self.invoice_button.setVisible(bool(invoice))
        self.hints.setVisible(bool(hints))
        if hints:
            self.hints.setText(("已按价税合计预填 1 件，请核对明细和金额。" if hints.total else
                                "未读出合计，请手动填写单价。") + "\n" + hints.details)
        self.more.setVisible(bool(item))
        self.again.setVisible(not item and not invoice)
        self.save.setText("保存" if item else "确认归档" if invoice else "保存并结束")
        self.loading = False
        self.dirty = bool(invoice)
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
        self.discard.setVisible(self.dirty or self.item is None)
        self.save.setVisible(self.dirty or self.item is None)
        self.receipt.setItemText(0, "跟随模板 · " + self.defaults.get(self.template.currentData(), "原清单"))
        try:
            price, _, total = self.draft().amounts(self.item)
        except ValueError:
            self.total.setText("—")
            self.reminder.hide()
        else:
            self.total.setText(money(total))
            self.reminder.setVisible(price is not None and price > WAREHOUSE_RECEIPT_REMINDER_CENTS)

    def invalid(self, message: str) -> None:
        self.error.setText(message)
        self.error.show()
        self.status.setText("未保存")
