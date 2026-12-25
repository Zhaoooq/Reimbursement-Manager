"""Navigation, batch progress, and the shared item list for BaoGo."""
from __future__ import annotations

from collections import Counter, defaultdict

from PySide6.QtCore import QEvent, QModelIndex, QObject, QRect, QRectF, QSize, Qt, QSignalBlocker, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import (
    QBoxLayout, QFrame, QHBoxLayout, QListWidget, QListWidgetItem, QMenu, QPushButton,
    QScrollArea, QSizePolicy, QStackedWidget, QStyle, QStyledItemDelegate, QStyleOptionViewItem,
    QVBoxLayout, QWidget,
)

from reimbursement_manager.database.models import ReimbursementBatch
from reimbursement_manager.domain import ReimbursementStatus
from reimbursement_manager.domain.workflow_display import accepts_items, batch_progress
from reimbursement_manager.services.workbench_service import Row
from reimbursement_manager.ui.workbench.chrome import (
    Colors, ElidedLabel, batch_ring_pixmap, overview_icon, rail_icon,
)
from reimbursement_manager.ui.workbench.editor import button, label, money
from reimbursement_manager.ui.workbench.home import HomeButton, HomeFilters, OverviewStrip
from reimbursement_manager.ui.workbench.listing import (
    BATCH_LABELS, ItemList, item_status, matches_search, shows_checkmark, warehouse_pending,
)
from reimbursement_manager.ui.workbench.settings_dialog import SECTION_SETTINGS
from reimbursement_manager.ui.workbench.title_bar import TitleBar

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
        return QSize(120, 38 + self.colors.extra)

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
        if total > 0:
            frac = f"{done}/{total}"
            ff = QFont(p.font())
            ff.setPixelSize(c.px(11))
            ff.setWeight(QFont.Weight.DemiBold)
            p.setFont(ff)
            fw = QFontMetrics(ff).horizontalAdvance(frac)
            p.setPen(QColor(c.muted))
            p.drawText(QRect(right_edge - fw, int(card.top()), fw, int(card.height())),
                       Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, frac)
            right_edge -= fw + 8

        tf = QFont(p.font())
        tf.setPixelSize(c.px(12))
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
    filter_requested = Signal(int)
    selected = Signal(int)
    export = Signal(int)
    admin = Signal(object)
    create_requested = Signal()
    import_pdf_requested = Signal()

    def __init__(self) -> None:
        super().__init__()
        self._colors = Colors()
        self._can_create = False
        self.open_batches: set[int] = set()
        self.scope = ALL

        self.bar = TitleBar()
        self.search = self.bar.search
        self.theme = self.bar.theme
        self.settings_btn = self.bar.settings_btn
        self.settings_btn.clicked.connect(lambda: self.admin.emit(SECTION_SETTINGS))

        # ── Left Rail ──
        self.rail = QFrame()
        self.rail.setObjectName("rail")
        self.rail.setMinimumWidth(150)
        left = QVBoxLayout(self.rail)
        left.setContentsMargins(10, 16, 10, 12)
        left.setSpacing(3)

        self.home = QFrame()
        self.home.setObjectName("homeRow")
        home = QHBoxLayout(self.home)
        home.setContentsMargins(0, 0, 5, 0)
        home.setSpacing(1)
        self.all = HomeButton("全部物品", "homeAll")
        self.all.setCheckable(True)
        self.all.setIconSize(QSize(15, 15))
        self.all.clicked.connect(lambda: self.scope_changed.emit(ALL))
        home.addWidget(self.all, 1)
        # The badge is a sibling of the navigation button, so activation is exclusive.
        self.pending = HomeButton("", "pendingBadge")
        self.pending.setIconSize(QSize(12, 12))
        self.pending.clicked.connect(lambda: self.scope_changed.emit(PENDING))
        home.addWidget(self.pending)
        left.addWidget(self.home)

        left.addSpacing(9)
        sep = QFrame()
        sep.setObjectName("railSep")
        left.addWidget(sep)
        left.addSpacing(8)

        group = QHBoxLayout()
        group.setContentsMargins(10, 0, 4, 2)
        group.addWidget(label("报销批次", "railHead"))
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
        header_info = QHBoxLayout()
        actions = QHBoxLayout()
        self.header_layout.addLayout(header_info, 1)
        self.header_layout.addLayout(actions)

        self.title = ElidedLabel("", "title")
        header_info.addWidget(self.title)

        self.options = QPushButton("收集中 ▾")
        self.options.setObjectName("statusPill")
        self.options.setCursor(Qt.CursorShape.PointingHandCursor)
        self.options.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
        self.options.setToolTip("点击切换批次状态或管理批次")
        header_info.addWidget(self.options)
        header_info.addStretch()

        self.sum = label("", "total")
        self.sum.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Preferred)
        actions.addWidget(self.sum)
        actions.addStretch()

        self.add_button = button("+ 发票建项", "ghostBtn")
        self.add_button.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
        self.add_button.setToolTip("导入发票 PDF 建项或手动新建物品 (Ctrl+N)")
        self.add_button.clicked.connect(self._open_add_menu)
        actions.addWidget(self.add_button)

        self.export_button = button("导出", "primary")
        self.export_button.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
        actions.addWidget(self.export_button)

        self.overview_button = HomeButton("数据概览", "toggleOverview")
        self.overview_button.setIconSize(QSize(14, 14))
        self.overview_button.setCheckable(True)
        self.overview_button.setAccessibleName("数据概览")
        actions.addWidget(self.overview_button)
        self.header_frame.installEventFilter(self)
        mid.addWidget(self.header_frame)

        self.home_panel = QFrame()
        panel = QVBoxLayout(self.home_panel)
        panel.setContentsMargins(12, 0, 12, 0)
        panel.setSpacing(4)
        self.overview = OverviewStrip()
        panel.addWidget(self.overview)
        self.filters = HomeFilters()
        self.filters.all.clicked.connect(lambda: self.filter_requested.emit(ALL))
        self.filters.pending.clicked.connect(lambda: self.filter_requested.emit(PENDING))
        self.filters.review_requested.connect(self.export)
        panel.addWidget(self.filters)
        mid.addWidget(self.home_panel)
        self.overview_button.toggled.connect(self._show_overview)
        self.overview_button.setChecked(True)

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

        self.export_button.clicked.connect(lambda: self.export.emit(self.scope))
        self.apply_colors(self._colors)

    @property
    def can_create(self) -> bool:
        return self._can_create

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if watched is self.header_frame and event.type() == QEvent.Type.Resize:
            self._layout_header()
        return super().eventFilter(watched, event)

    def _layout_header(self) -> None:
        compact = self.header_frame.width() < 430 + self._colors.extra * 10
        batch = self.scope > 0
        wrap = (batch and compact) or self.header_frame.width() < 270 + self._colors.extra * 6
        self.header_layout.setDirection(
            QBoxLayout.Direction.TopToBottom if wrap else QBoxLayout.Direction.LeftToRight
        )
        self.add_button.setText("+ 建项" if compact else "+ 发票建项")
        inset = 12 if compact else 16
        self.header_layout.setContentsMargins(inset, 12, inset, 10 if batch else 8)
        self.header_layout.setSpacing(6 if compact else 8)

    def _show_overview(self, expanded: bool) -> None:
        self.overview.setVisible(expanded)
        self.overview_button.setText("数据概览  ▴" if expanded else "数据概览  ▾")
        self.overview_button.setToolTip("收起数据概览" if expanded else "展开数据概览")

    def apply_colors(self, colors: Colors) -> None:
        self._colors = colors
        self.rail.setMinimumWidth(150 + colors.extra * 2)
        self.add_batch.setFixedSize(20 + colors.extra, 20 + colors.extra)
        self._layout_header()
        self.overview.apply_colors(colors)
        self.filters.fit_subtotal()
        self.bar.apply_colors(colors)
        self.pending.setIcon(rail_icon(colors.orange, lightning=True))
        self.all.setIcon(rail_icon(colors.ink))
        self.overview_button.setIcon(overview_icon(colors.muted))
        self.batch_delegate.colors = colors
        self.list.renderer.colors = colors
        self.batches.doItemsLayout()
        self.list.doItemsLayout()
        self.batches.viewport().update()
        self.list.viewport().update()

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

    def _update_status_pill(self, key: str, counts: Counter[ReimbursementStatus]) -> None:
        self.options.setText(f"{BATCH_LABELS[key]} ▾")
        self.options.setProperty("status", key)
        tip = "材料已齐备，点击可整批标记已提交" if key == "ready" else "点击查看批次操作"
        if len(counts) > 1:
            tip = " · ".join(
                f"{'未提交' if s == ReimbursementStatus.COLLECTING else BATCH_LABELS[s]} {counts[s]} 项"
                for s in ReimbursementStatus if counts[s]
            )
        self.options.setToolTip(tip)
        self.options.setAccessibleName(f"{BATCH_LABELS[key]} · {tip}")
        self.options.style().unpolish(self.options)
        self.options.style().polish(self.options)

    def _render_navigation(self, scope: int, rows: dict[int, Row],
                           batches: dict[int, ReimbursementBatch]) -> int:
        self.scope = scope
        self._layout_header()
        self.all.setChecked(scope <= 0)
        self.home_panel.setVisible(scope <= 0)
        self.overview_button.setVisible(scope <= 0)
        self.sum.setVisible(scope > 0)
        if self.home.property("active") != (scope <= 0):
            self.home.setProperty("active", scope <= 0)
            self.home.style().unpolish(self.home)
            self.home.style().polish(self.home)
        pending_count = sum(r.pending for r in rows.values())
        self.pending.setText(str(pending_count))
        self.pending.setVisible(pending_count > 0)
        self.pending.setToolTip(f"查看全部 {pending_count} 件待补齐物品")
        self.pending.setAccessibleName(self.pending.toolTip())

        # Group before filtering. Item transitions do not rewrite historical batch flags.
        counts: dict[int, Counter[ReimbursementStatus]] = defaultdict(Counter)
        amounts: Counter[int] = Counter()
        by_status: Counter[ReimbursementStatus] = Counter()
        ready: Counter[int] = Counter()
        for row in rows.values():
            item = row.item
            counts[item.batch_id][item.status] += 1
            amounts[item.batch_id] += item.total_amount_cents
            by_status[item.status] += item.total_amount_cents
            ready[item.batch_id] += int(shows_checkmark(row))
        progress = {bid: batch_progress(counts[bid], all_ready=ready[bid] == counts[bid].total())
                    for bid in batches}
        self.open_batches = {b.id for b in batches.values() if accepts_items(counts[b.id], b.status)}
        self.overview.set_totals(Counter(r.item.status for r in rows.values()), by_status,
                                 ready_count=sum(key == "ready" for key in progress.values()))
        self.list.renderer.mixed_batch = scope > 0 and len(counts[scope]) > 1
        with QSignalBlocker(self.batches):
            self.batches.clear()
            for batch in reversed(list(batches.values())):
                entry = QListWidgetItem(batch.name)
                done, total = ready[batch.id], counts[batch.id].total()
                status = BATCH_LABELS[progress[batch.id]]
                entry.setToolTip(f"{batch.name} · {status} · {done}/{total} 齐备"
                                 f" · {money(amounts[batch.id])}")
                entry.setData(Qt.ItemDataRole.AccessibleTextRole, entry.toolTip())
                entry.setData(ROLE, batch.id)
                entry.setData(STATS_ROLE, (done, total))
                self.batches.addItem(entry)
                if scope == batch.id:
                    self.batches.setCurrentItem(entry)

        self.title.setText(batches[scope].name if scope > 0 else "全部物品")
        self.title.setToolTip(self.title.text())

        self.options.setVisible(scope > 0)
        if scope > 0:
            self._update_status_pill(progress[scope], counts[scope])
        self.export_button.setVisible(scope > 0)
        self.add_button.setVisible(bool(batches))
        self._can_create = scope in self.open_batches
        self.export_button.setEnabled(bool(counts.get(scope)))
        return pending_count

    def render(self, scope: int, selected: int | None, rows: dict[int, Row],
               batches: dict[int, ReimbursementBatch], completed_id: int | None = None) -> list[int]:
        same_scope = self.scope == scope
        position = self.list.verticalScrollBar().value()
        pending_count = self._render_navigation(scope, rows, batches)
        query = self.search.text().strip().casefold()
        visible: list[int] = []
        matched = pending_matches = total = 0
        held_batch: int | None = None
        for item_id, row in sorted(rows.items(), key=lambda pair: (
                -pair[1].item.batch_id, pair[1].item.sequence_number, pair[0])):
            item = row.item
            if scope > 0 and item.batch_id != scope:
                continue
            if query and not matches_search(row, batches[item.batch_id].name, query):
                continue
            matched += 1
            pending_matches += row.pending
            held = item_id == selected == completed_id
            if held:
                held_batch = item.batch_id
            if scope == PENDING and not row.pending:
                if not held:
                    continue
            else:
                total += item.total_amount_cents
            visible.append(item_id)

        if scope <= 0:
            self.filters.set_results(matched, pending_matches, total,
                                     pending=scope == PENDING, searching=bool(query))
            if held_batch is not None and not pending_count:
                self.filters.show_review(held_batch, batches[held_batch].name)
            else:
                self.filters.show_review(None)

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
                elif warehouse_pending(row):
                    readiness = "入库待定"
                details = (f"{batches[item.batch_id].name}  /  {item.sequence_number:03d}  {item.name}\n"
                           f"{readiness}   ·   {item_status(row)}   ·   {money(item.total_amount_cents)}")
                entry.setToolTip(details)
                entry.setData(Qt.ItemDataRole.AccessibleTextRole, details)
                self.list.addItem(entry)
                if item_id == selected:
                    self.list.setCurrentItem(entry)

        if same_scope and self.list.currentItem():
            self.list.verticalScrollBar().setValue(position)
            self.list.scrollToItem(self.list.currentItem())

        self.sum.setText(money(total))
        self.sum.setToolTip(("结果小计 " if query else "批次合计 ") + money(total))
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
            clear = button("清空搜索", "ghostBtn")
            clear.clicked.connect(self.search.clear)
            layout.addWidget(clear, 0, Qt.AlignmentFlag.AlignLeft)
        elif not batches:
            layout.addWidget(label("从第一个报销批次开始", "section"))
            new = button("+ 新建批次", "primary")
            new.clicked.connect(self.add_batch.click)
            layout.addWidget(new, 0, Qt.AlignmentFlag.AlignLeft)
        elif scope == PENDING and rows:
            layout.addWidget(label("暂无待补齐物品", "okay"))
            for batch in batches.values():
                items = [r.item for r in rows.values() if r.item.batch_id == batch.id]
                if not any(i.status == ReimbursementStatus.COLLECTING for i in items):
                    continue
                total = sum(i.total_amount_cents for i in items)
                info = label(f"{batch.name}    ·    {money(total)}", "section")
                info.setWordWrap(True)
                layout.addWidget(info)
                export = button("核对导出", "primary")
                export.clicked.connect(lambda _=False, bid=batch.id: self.export.emit(bid))
                layout.addWidget(export, 0, Qt.AlignmentFlag.AlignLeft)
        else:
            layout.addWidget(label("暂无物品", "section"))
            layout.addWidget(label("拖入发票 PDF 或点击右上角「+ 发票建项」", "muted"))
        layout.addStretch()
        self.empty.setWidget(page)
