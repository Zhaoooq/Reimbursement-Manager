"""Top bar, left navigation rail, batch progress list, and merged single-line item header."""
from __future__ import annotations

from collections import Counter

from PySide6.QtCore import QEvent, QModelIndex, QObject, QRect, QRectF, QSize, Qt, QSignalBlocker, Signal
from PySide6.QtGui import QAction, QColor, QFont, QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMenu, QPushButton,
    QScrollArea, QSizePolicy, QStackedWidget, QStyle, QStyledItemDelegate, QStyleOptionViewItem,
    QVBoxLayout, QWidget,
)

from reimbursement_manager.database.models import ReimbursementBatch
from reimbursement_manager.domain import ReimbursementStatus
from reimbursement_manager.services.workbench_service import Row
from reimbursement_manager.ui.workbench.chrome import (
    Colors, ElidedLabel, IconButton, NavItemButton, batch_ring_pixmap, brand_logo_pixmap,
    gear_icon, search_icon, theme_icon,
)
from reimbursement_manager.ui.workbench.editor import button, label, money
from reimbursement_manager.ui.workbench.listing import STATUS, ItemList, warehouse_pending
from reimbursement_manager.ui.workbench.settings_dialog import (
    SECTION_OVERVIEW, SECTION_SETTINGS, SECTION_TEMPLATES,
)

ALL = -1
PENDING = 0
ROLE = Qt.ItemDataRole.UserRole
STATS_ROLE = Qt.ItemDataRole.UserRole + 1


class BatchRowDelegate(QStyledItemDelegate):
    """Paints left-rail batches as floating white cards with 16x16 progress rings."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.colors = Colors()

    def sizeHint(self, option: QStyleOptionViewItem, index: QModelIndex) -> QSize:
        return QSize(120, 38)

    def paint(self, p: QPainter, option: QStyleOptionViewItem, index: QModelIndex) -> None:
        c = self.colors
        r = option.rect
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)
        name = str(index.data(Qt.ItemDataRole.DisplayRole) or "")
        done, total = index.data(STATS_ROLE) or (0, 0)

        p.save()
        p.setClipRect(r)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        card = QRectF(r).adjusted(0.5, 1.5, -0.5, -1.5)
        if selected:
            if not c.dark:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(15, 23, 42, 13))
                p.drawRoundedRect(card.translated(0, 1.0), 8.0, 8.0)
            p.setPen(QPen(QColor(c.line), 1.0))
            p.setBrush(QColor(c.card))
            p.drawRoundedRect(card, 8.0, 8.0)
        elif hovered:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(c.hover))
            p.drawRoundedRect(card, 8.0, 8.0)

        ring = batch_ring_pixmap(done, total, c, 16)
        ring_x = int(card.left() + 10)
        ring_y = int(card.center().y() - 8)
        p.drawPixmap(ring_x, ring_y, ring)

        right_edge = int(card.right() - 10)
        if total > 0 and done < total:
            frac = f"{done}/{total}"
            ff = QFont(p.font())
            ff.setPixelSize(11)
            ff.setWeight(QFont.Weight.DemiBold)
            p.setFont(ff)
            fw = QFontMetrics(ff).horizontalAdvance(frac)
            p.setPen(QColor(c.subtle))
            p.drawText(QRect(right_edge - fw, int(card.top()), fw, int(card.height())),
                       Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, frac)
            right_edge -= fw + 8

        tf = QFont(p.font())
        tf.setPixelSize(12)
        tf.setWeight(QFont.Weight.DemiBold if selected else QFont.Weight.Medium)
        p.setFont(tf)
        p.setPen(QColor(c.ink if selected or hovered else c.muted))
        text_left = ring_x + 16 + 9
        text_w = max(12, right_edge - text_left)
        elided = QFontMetrics(tf).elidedText(name, Qt.TextElideMode.ElideRight, text_w)
        p.drawText(QRect(text_left, int(card.top()), text_w, int(card.height())),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, elided)
        p.restore()


class Library(QObject):
    scope_changed = Signal(int)
    selected = Signal(int)
    export = Signal(int)
    admin = Signal(object)
    create_requested = Signal()
    import_pdf_requested = Signal()

    def __init__(self) -> None:
        super().__init__()
        self._colors = Colors()
        self._can_create = False

        # ── Top Bar (44px) ──
        self.bar = QFrame()
        self.bar.setObjectName("topBar")
        self.bar.setFixedHeight(44)
        bar_layout = QHBoxLayout(self.bar)
        bar_layout.setContentsMargins(16, 0, 12, 0)
        bar_layout.setSpacing(8)

        brand_wrap = QHBoxLayout()
        brand_wrap.setContentsMargins(0, 0, 0, 0)
        brand_wrap.setSpacing(8)
        self.brand_logo = QLabel()
        self.brand_logo.setFixedSize(24, 24)
        brand_wrap.addWidget(self.brand_logo)
        brand_wrap.addWidget(label("豹销", "brand"))
        bar_layout.addLayout(brand_wrap)
        bar_layout.addStretch(1)

        self.search = QLineEdit()
        self.search.setObjectName("search")
        self.search.setClearButtonEnabled(True)
        self.search.setFixedHeight(28)
        self.search.setMinimumWidth(140)
        self.search.setMaximumWidth(260)
        self.search.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.search.setPlaceholderText("搜索…")
        self.search.setToolTip("按名称、商家、订单号或批次搜索 · Ctrl+F 搜全部")
        self._search_action = QAction(self.search)
        self.search.addAction(self._search_action, QLineEdit.ActionPosition.LeadingPosition)
        bar_layout.addWidget(self.search, 2)
        bar_layout.addStretch(1)

        self.theme = IconButton("切换深色外观", "切换深色")
        self.settings_btn = IconButton("设置与模板", "设置与模板")
        self.settings_btn.clicked.connect(self._open_settings_menu)
        bar_layout.addWidget(self.theme)
        bar_layout.addWidget(self.settings_btn)

        # ── Left Rail ──
        self.rail = QFrame()
        self.rail.setObjectName("rail")
        self.rail.setMinimumWidth(150)
        left = QVBoxLayout(self.rail)
        left.setContentsMargins(10, 16, 10, 12)
        left.setSpacing(3)

        self.pending = NavItemButton("待补齐", "lightning", warn_pill=True)
        self.all = NavItemButton("全部", "grid", warn_pill=False)
        for control, scope in ((self.pending, PENDING), (self.all, ALL)):
            control.clicked.connect(lambda _=False, s=scope: self.scope_changed.emit(s))
            left.addWidget(control)

        left.addSpacing(9)
        sep = QFrame()
        sep.setObjectName("railSep")
        left.addWidget(sep)
        left.addSpacing(8)

        group = QHBoxLayout()
        group.setContentsMargins(10, 0, 4, 2)
        group.addWidget(label("批次", "railHead"))
        group.addStretch()
        self.add_batch = QPushButton("+")
        self.add_batch.setObjectName("railPlus")
        self.add_batch.setFixedSize(20, 20)
        self.add_batch.setCursor(Qt.CursorShape.PointingHandCursor)
        self.add_batch.setToolTip("新建批次")
        self.add_batch.setAccessibleName("新建批次")
        group.addWidget(self.add_batch)
        left.addLayout(group)

        self.batches = QListWidget()
        self.batches.setObjectName("batches")
        self.batches.setMouseTracking(True)
        self.batches.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        self.batches.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.batch_delegate = BatchRowDelegate(self.batches)
        self.batches.setItemDelegate(self.batch_delegate)
        self.batches.currentItemChanged.connect(
            lambda entry, _: self.scope_changed.emit(entry.data(ROLE)) if entry else None
        )
        left.addWidget(self.batches, 1)

        # ── Center List Column ──
        self.middle = QFrame()
        self.middle.setObjectName("middle")
        self.middle.setMinimumWidth(300)
        mid = QVBoxLayout(self.middle)
        mid.setContentsMargins(0, 0, 0, 0)
        mid.setSpacing(0)

        self.header_frame = QFrame()
        self.header_frame.setObjectName("listHeader")
        self.header_layout = QHBoxLayout(self.header_frame)
        self.header_layout.setContentsMargins(18, 14, 16, 12)
        self.header_layout.setSpacing(8)

        self.title = ElidedLabel("", "title")
        self.header_layout.addWidget(self.title, 0)

        self.options = QPushButton("收集中 ▾")
        self.options.setObjectName("statusPill")
        self.options.setCursor(Qt.CursorShape.PointingHandCursor)
        self.options.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
        self.options.setToolTip("点击切换批次状态或管理批次")
        self.header_layout.addWidget(self.options, 0)

        self.header_layout.addStretch(1)

        self.sum = label("", "total")
        self.sum.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Preferred)
        self.header_layout.addWidget(self.sum, 0)

        self.add_button = button("+ 发票建项", "ghostBtn")
        self.add_button.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
        self.add_button.setToolTip("导入发票 PDF 建项或手动新建物品 (Ctrl+N)")
        self.add_button.clicked.connect(self._open_add_menu)
        self.header_layout.addWidget(self.add_button, 0)

        self.export_button = button("导出", "primary")
        self.export_button.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
        self.header_layout.addWidget(self.export_button, 0)

        self.header_frame.installEventFilter(self)
        mid.addWidget(self.header_frame)

        self.list = ItemList()
        self.list.currentItemChanged.connect(
            lambda entry, _: self.selected.emit(entry.data(ROLE)) if entry else None
        )
        self.stack = QStackedWidget()
        self.stack.addWidget(self.list)
        self.empty = QScrollArea()
        self.empty.setWidgetResizable(True)
        self.stack.addWidget(self.empty)
        mid.addWidget(self.stack, 1)

        self.scope = ALL
        self.export_button.clicked.connect(lambda: self.export.emit(self.scope))
        self.hold_batches: set[int] = set()
        self.apply_colors(self._colors)

    @property
    def can_create(self) -> bool:
        return self._can_create

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if watched is self.header_frame and event.type() == QEvent.Type.Resize:
            compact = self.header_frame.width() < 430
            self.add_button.setText("+ 建项" if compact else "+ 发票建项")
            if compact:
                self.header_layout.setContentsMargins(12, 12, 12, 10)
                self.header_layout.setSpacing(6)
            else:
                self.header_layout.setContentsMargins(18, 14, 16, 12)
                self.header_layout.setSpacing(8)
        return super().eventFilter(watched, event)

    def apply_colors(self, colors: Colors) -> None:
        self._colors = colors
        self.brand_logo.setPixmap(brand_logo_pixmap(24, dark=colors.dark))
        self._search_action.setIcon(search_icon(colors.subtle))
        self.theme.setIcon(theme_icon(colors.dark, colors.muted))
        self.theme.setToolTip("切换浅色外观" if colors.dark else "切换深色外观")
        self.theme.setAccessibleName("切换浅色" if colors.dark else "切换深色")
        self.settings_btn.setIcon(gear_icon(colors.muted))
        self.pending.set_colors(colors)
        self.all.set_colors(colors)
        self.batch_delegate.colors = colors
        self.list.renderer.colors = colors
        self.batches.viewport().update()
        self.list.viewport().update()

    def _open_settings_menu(self) -> None:
        menu = QMenu(self.settings_btn)
        menu.setObjectName("workbenchMenu")
        templates = menu.addAction("材料模板")
        settings = menu.addAction("设置与备份")
        menu.addSeparator()
        overview = menu.addAction("数据概览")
        chosen = menu.exec(self.settings_btn.mapToGlobal(self.settings_btn.rect().bottomLeft()))
        if chosen is templates:
            self.admin.emit(SECTION_TEMPLATES)
        elif chosen is settings:
            self.admin.emit(SECTION_SETTINGS)
        elif chosen is overview:
            self.admin.emit(SECTION_OVERVIEW)

    def _open_add_menu(self) -> None:
        menu = QMenu(self.add_button)
        pdf_action = menu.addAction("导入发票 PDF 建项…")
        manual_action = menu.addAction("手动新建物品  (Ctrl+N)")
        manual_action.setEnabled(self._can_create)
        chosen = menu.exec(self.add_button.mapToGlobal(self.add_button.rect().bottomLeft()))
        if chosen is pdf_action:
            self.import_pdf_requested.emit()
        elif chosen is manual_action:
            self.create_requested.emit()

    def _update_status_pill(self, status: ReimbursementStatus) -> None:
        self.options.setText(f"{STATUS[status]} ▾")
        self.options.setProperty("status", status.value)
        self.options.style().unpolish(self.options)
        self.options.style().polish(self.options)

    def render(self, scope: int, selected: int | None, rows: dict[int, Row],
               batches: dict[int, ReimbursementBatch]) -> list[int]:
        same_scope = self.scope == scope
        position = self.list.verticalScrollBar().value()
        self.scope = scope
        self.pending.setChecked(scope == PENDING)
        self.all.setChecked(scope == ALL)
        self.pending.set_count(sum(r.pending for r in rows.values()))
        self.all.set_count(len(rows))

        totals = Counter(row.item.batch_id for row in rows.values())
        ready = Counter(
            row.item.batch_id for row in rows.values()
            if not row.missing and not row.final_missing and not warehouse_pending(row)
        )
        with QSignalBlocker(self.batches):
            self.batches.clear()
            for batch in reversed(list(batches.values())):
                entry = QListWidgetItem(batch.name)
                done, total = ready[batch.id], totals[batch.id]
                entry.setToolTip(f"{batch.name} · {STATUS[batch.status]} · {done}/{total} 齐备")
                entry.setData(ROLE, batch.id)
                entry.setData(STATS_ROLE, (done, total))
                self.batches.addItem(entry)
                if scope == batch.id:
                    self.batches.setCurrentItem(entry)

        self.title.setText(batches[scope].name if scope > 0 else "全部物品" if scope == ALL else "待补齐")
        self.title.setToolTip(self.title.text())

        self.options.setVisible(scope > 0)
        if scope > 0:
            self._update_status_pill(batches[scope].status)
        self.export_button.setVisible(scope > 0)
        self.add_button.setVisible(bool(batches))
        self._can_create = scope > 0 and batches[scope].status == ReimbursementStatus.COLLECTING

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

        total = sum(r.item.total_amount_cents for r in scoped)
        self.sum.setText(money(total))
        self.sum.setToolTip(("批次合计 " if scope > 0 else "合计 ") + money(total))
        self.stack.setCurrentIndex(0 if visible else 1)
        if not visible:
            self.show_empty(scope, query, rows, batches)
        return visible

    def show_empty(self, scope: int, query: str, rows: dict[int, Row],
                   batches: dict[int, ReimbursementBatch]) -> None:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(24, 36, 24, 18)
        layout.setSpacing(10)
        if query:
            layout.addWidget(label("无匹配物品", "section"))
            layout.addWidget(label("试试其他关键词", "muted"))
        elif not batches:
            layout.addWidget(label("从第一个报销批次开始", "section"))
            new = button("+ 新建批次", "primary")
            new.clicked.connect(self.add_batch.click)
            layout.addWidget(new, 0, Qt.AlignmentFlag.AlignLeft)
        elif scope == PENDING:
            layout.addWidget(label("全部已齐备", "okay"))
            for batch in batches.values():
                items = [r.item for r in rows.values() if r.item.batch_id == batch.id]
                if not items or (batch.id not in self.hold_batches and not any(
                        i.status == ReimbursementStatus.COLLECTING for i in items)):
                    continue
                total = sum(i.total_amount_cents for i in items)
                info = label(f"{batch.name}    ·    {money(total)}", "section")
                info.setWordWrap(True)
                layout.addWidget(info)
                export = button("导出", "primary")
                export.clicked.connect(lambda _=False, bid=batch.id: self.export.emit(bid))
                layout.addWidget(export, 0, Qt.AlignmentFlag.AlignLeft)
        else:
            layout.addWidget(label("暂无物品", "section"))
            layout.addWidget(label("拖入发票 PDF 或点击右上角「+ 发票建项」", "muted"))
        layout.addStretch()
        self.empty.setWidget(page)
