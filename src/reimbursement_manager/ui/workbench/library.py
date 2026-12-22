"""Persistent navigation and single-line list. View indices never identify records."""
from __future__ import annotations

from collections import Counter

from PySide6.QtCore import QObject, QSize, Qt, QSignalBlocker, Signal
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLineEdit, QListWidget, QListWidgetItem, QScrollArea, QSizePolicy,
    QStackedWidget, QVBoxLayout, QWidget,
)
from reimbursement_manager.database.models import ReimbursementBatch
from reimbursement_manager.domain import ReimbursementStatus
from reimbursement_manager.services.workbench_service import Row
from reimbursement_manager.ui.workbench.editor import button, label, money
from reimbursement_manager.ui.workbench.listing import STATUS, ItemList

ALL = -1
PENDING = 0
ROLE = Qt.ItemDataRole.UserRole


class Library(QObject):
    scope_changed = Signal(int)
    selected = Signal(int)
    export = Signal(int)
    admin = Signal(int)

    def __init__(self) -> None:
        super().__init__()
        self.rail = QFrame()
        self.rail.setObjectName("rail")
        self.rail.setMinimumWidth(132)
        left = QVBoxLayout(self.rail)
        left.setContentsMargins(12, 19, 12, 12)
        left.setSpacing(6)
        self.bar = QFrame()
        self.bar.setObjectName("topBar")
        brand = QHBoxLayout(self.bar)
        brand.setContentsMargins(18, 5, 16, 5)
        brand.addWidget(label("豹销", "brand"))
        brand.addWidget(label("BaoGo", "error"))
        brand.addSpacing(24)
        self.pending = button("待补齐", "nav")
        self.all = button("全部物品", "nav")
        for control, scope in ((self.pending, PENDING), (self.all, ALL)):
            control.setCheckable(True)
            control.clicked.connect(lambda _, s=scope: self.scope_changed.emit(s))
            left.addWidget(control)
        left.addSpacing(14)
        group = QHBoxLayout()
        group.addWidget(label("报销批次", "muted"))
        group.addStretch()
        self.add_batch = button("＋", "link")
        self.add_batch.setToolTip("新建批次")
        self.add_batch.setAccessibleName("新建批次")
        group.addWidget(self.add_batch)
        left.addLayout(group)
        self.batches = QListWidget()
        self.batches.setIconSize(QSize(16, 16))
        self.batches.setObjectName("batches")
        self.batches.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.batches.currentItemChanged.connect(
            lambda entry, _: self.scope_changed.emit(entry.data(ROLE)) if entry else None)
        left.addWidget(self.batches, 1)
        dashboard = button("首页统计", "nav")
        dashboard.clicked.connect(lambda: self.admin.emit(0))
        left.addWidget(dashboard)

        self.middle = QFrame()
        self.middle.setObjectName("middle")
        self.middle.setMinimumWidth(300)
        mid = QVBoxLayout(self.middle)
        mid.setContentsMargins(0, 0, 0, 0)
        mid.setSpacing(0)
        header = QVBoxLayout()
        header.setContentsMargins(14, 17, 14, 12)
        header.setSpacing(10)
        mid.addLayout(header)
        heading = QHBoxLayout()
        self.title = label("", "title")
        self.title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.create = button("＋ 新增物品", "primary")
        self.options = button("···")
        self.options.setToolTip("批次操作")
        heading.addWidget(self.title, 1)
        heading.addWidget(self.create)
        heading.addWidget(self.options)
        header.addLayout(heading)
        self.search = QLineEdit()
        self.search.setObjectName("search")
        self.search.setClearButtonEnabled(True)
        self.search.setMaximumWidth(260)
        self.search.setPlaceholderText("搜索当前列表   ·   Ctrl+F 搜全部")
        self.search.setToolTip("按名称、商家、订单号或批次搜索")
        brand.addWidget(self.search, 1)
        brand.addStretch()
        self.theme = button("切换深色", "nav")
        brand.addWidget(self.theme)
        for title, page in (("材料模板", 4), ("设置与备份", 5)):
            link = button(title, "nav")
            link.clicked.connect(lambda _, i=page: self.admin.emit(i))
            brand.addWidget(link)
        sub = QHBoxLayout()
        self.count = label("", "muted")
        self.count.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        sub.addWidget(self.count, 1)
        self.import_pdf = button("导入发票 PDF", "link")
        self.import_pdf.setToolTip("选择 PDF 或将发票拖到清单建项")
        sub.addWidget(self.import_pdf)
        header.addLayout(sub)
        self.list = ItemList()
        self.list.currentItemChanged.connect(
            lambda entry, _: self.selected.emit(entry.data(ROLE)) if entry else None)
        self.stack = QStackedWidget()
        self.stack.addWidget(self.list)
        self.empty = QScrollArea()
        self.empty.setWidgetResizable(True)
        self.stack.addWidget(self.empty)
        mid.addWidget(self.stack, 1)
        footer = QHBoxLayout()
        footer.setContentsMargins(14, 12, 14, 14)
        self.sum = label("", "total")
        self.sum.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.export_button = button("核对导出", "navy")
        footer.addWidget(self.sum, 1)
        footer.addWidget(self.export_button)
        mid.addLayout(footer)
        self.scope = ALL
        self.export_button.clicked.connect(lambda: self.export.emit(self.scope))
        self.hold_batches: set[int] = set()

    def render(self, scope: int, selected: int | None, rows: dict[int, Row],
               batches: dict[int, ReimbursementBatch]) -> list[int]:
        same_scope = self.scope == scope
        position = self.list.verticalScrollBar().value()
        self.scope = scope
        self.pending.setChecked(scope == PENDING)
        self.all.setChecked(scope == ALL)
        self.pending.setText(f"待补齐    {sum(r.pending for r in rows.values())}")
        totals = Counter(row.item.batch_id for row in rows.values())
        ready = Counter(row.item.batch_id for row in rows.values() if not row.missing and not row.final_missing)
        with QSignalBlocker(self.batches):
            self.batches.clear()
            for batch in reversed(list(batches.values())):
                entry = QListWidgetItem(batch.name)
                done, total = ready[batch.id], totals[batch.id]
                entry.setToolTip(f"{batch.name} · {STATUS[batch.status]} · {done}/{total} 齐备")
                ring = QPixmap(32, 32)
                ring.fill(Qt.GlobalColor.transparent)
                painter = QPainter(ring)
                painter.setRenderHint(QPainter.RenderHint.Antialiasing)
                painter.setPen(QPen(QColor(self.list.renderer.colors.line), 4))
                painter.drawEllipse(4, 4, 24, 24)
                if total:
                    painter.setPen(QPen(QColor(self.list.renderer.colors.good), 5))
                    painter.drawArc(4, 4, 24, 24, 1440, -int(5760 * done / total))
                    if done == total:
                        painter.setBrush(QColor(self.list.renderer.colors.good))
                        painter.drawEllipse(11, 11, 10, 10)
                painter.end()
                ring.setDevicePixelRatio(2)
                entry.setIcon(QIcon(ring))
                entry.setData(ROLE, batch.id)
                self.batches.addItem(entry)
                if scope == batch.id:
                    self.batches.setCurrentItem(entry)
        self.title.setText(batches[scope].name if scope > 0 else "全部物品" if scope == ALL else "待补齐")
        self.title.setToolTip(self.title.text())
        for widget in (self.create, self.options, self.export_button):
            widget.setVisible(scope > 0)
        self.import_pdf.setVisible(bool(batches))
        self.create.setEnabled(scope > 0 and batches[scope].status == ReimbursementStatus.COLLECTING)
        query = self.search.text().strip().casefold()
        visible: list[int] = []
        scoped: list[Row] = []
        for item_id, row in sorted(rows.items(), key=lambda pair: (
                -pair[1].item.batch_id, pair[1].item.sequence_number, pair[0])):
            item = row.item
            if scope > 0 and item.batch_id != scope:
                continue
            if scope == PENDING and not row.pending and item_id != selected:
                continue
            scoped.append(row)
            if not query or any(query in (value or "").casefold() for value in (
                item.name, item.merchant, item.order_number, batches[item.batch_id].name)):
                visible.append(item_id)
        self.list.renderer.rows = rows
        self.list.renderer.cross_batch = {b.id: b.name for b in batches.values()} if scope <= 0 else {}
        with QSignalBlocker(self.list):
            self.list.clear()
            for item_id in visible:
                row = rows[item_id]
                item = row.item
                entry = QListWidgetItem(item.name)
                entry.setData(ROLE, item_id)
                readiness = "材料齐备"
                if row.missing:
                    readiness = "缺" + "、".join(row.missing)
                elif row.final_missing:
                    readiness = "待拼图 · " + "、".join(row.final_missing)
                details = (f"{batches[item.batch_id].name}  /  {item.sequence_number:03d}  {item.name}\n"
                           f"{readiness}   ·   {STATUS[item.status]}   ·   {money(item.total_amount_cents)}")
                entry.setToolTip(details)
                entry.setData(Qt.ItemDataRole.AccessibleTextRole, details)
                self.list.addItem(entry)
                if item_id == selected:
                    self.list.setCurrentItem(entry)
        self.export_button.setEnabled(bool(scoped))
        if same_scope and self.list.currentItem():
            self.list.verticalScrollBar().setValue(position)
            self.list.scrollToItem(self.list.currentItem())
        count = sum(not r.missing and not r.final_missing for r in scoped)
        summary = f"{len(scoped)} 件   ·   {count} 件齐备"
        if scope == PENDING:
            summary = f"{sum(r.pending for r in scoped)} 件待补" + ("   ·   本项已补齐" if count else "")
        self.count.setText((STATUS[batches[scope].status] + "   ·   " if scope > 0 else "") +
                           (f"找到 {len(visible)} 件" if query else summary))
        total = sum(r.item.total_amount_cents for r in scoped)
        self.sum.setText(("批次合计   " if scope > 0 else "合计   ") + money(total))
        self.sum.setToolTip(self.sum.text())
        self.stack.setCurrentIndex(0 if visible else 1)
        if not visible:
            self.show_empty(scope, query, rows, batches)
        return visible

    def show_empty(self, scope: int, query: str, rows: dict[int, Row],
                   batches: dict[int, ReimbursementBatch]) -> None:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(18, 32, 18, 16)
        if query:
            layout.addWidget(label("没有匹配的物品", "muted"))
        elif not batches:
            layout.addWidget(label("从第一个报销批次开始", "section"))
            new = button("＋ 新建批次", "primary")
            new.clicked.connect(self.add_batch.click)
            layout.addWidget(new)
        elif scope == PENDING:
            layout.addWidget(label("待补材料已清空", "okay"))
            for batch in batches.values():
                items = [r.item for r in rows.values() if r.item.batch_id == batch.id]
                if not items or (batch.id not in self.hold_batches and not any(
                        i.status == ReimbursementStatus.COLLECTING for i in items)):
                    continue
                total = sum(i.total_amount_cents for i in items)
                info = label(f"{batch.name}    ·    {money(total)}", "section")
                info.setWordWrap(True)
                layout.addWidget(info)
                export = button("核对导出", "navy")
                export.clicked.connect(lambda _, bid=batch.id: self.export.emit(bid))
                layout.addWidget(export)
        else:
            layout.addWidget(label("暂无物品", "section"))
            layout.addWidget(label("拖入发票 PDF，或手动新增物品", "muted"))
        layout.addStretch()
        self.empty.setWidget(page)
