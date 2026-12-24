"""Single-layer visual material cards, warm-orange dashed empty slots, and payment voucher tray."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QEvent, QObject, QPointF, QRect, QRectF, QSize, Qt, QThreadPool, Signal
from PySide6.QtGui import (
    QColor, QDragEnterEvent, QDragLeaveEvent, QDropEvent, QFont, QFontMetrics, QPainter,
    QPaintEvent, QPen,
)
from PySide6.QtWidgets import (
    QFrame, QGridLayout, QHBoxLayout, QMenu, QPushButton, QSizePolicy, QVBoxLayout, QWidget,
)

from reimbursement_manager.database.models import Attachment, Item
from reimbursement_manager.domain import AttachmentHealth, ReimbursementStatus
from reimbursement_manager.domain.enums import WarehouseReceiptChoice
from reimbursement_manager.services.submission_readiness_service import supports_payment_merge
from reimbursement_manager.services.workbench_service import Row, WorkbenchService
from reimbursement_manager.ui.workbench.chrome import Colors, FlowLayout
from reimbursement_manager.ui.workbench.editor import button, label
from reimbursement_manager.ui.workbench.media import Canvas

SHORT_LABEL = {
    "order_screenshot": "订单",
    "payment_screenshot": "支付",
    "invoice": "发票",
    "physical_photo": "实物照",
    "warehouse_receipt": "入库单",
    "order_detail": "订单明细",
    "other": "其他",
}

EMPTY_LABEL = {
    "order_screenshot": "+ 订单图",
    "payment_screenshot": "+ 支付图",
    "invoice": "+ 发票",
    "physical_photo": "+ 实物照",
    "warehouse_receipt": "+ 入库单",
    "order_detail": "+ 订单明细",
    "other": "+ 其他",
}


class DashedEmptyCard(QPushButton):
    """QPainter-rendered warm-orange dashed rounded empty slot."""

    def __init__(
        self,
        text: str,
        *,
        required: bool,
        colors: Colors,
        height: int,
        radius: int,
        tooltip: str,
        accessible: str,
    ) -> None:
        super().__init__()
        self._label = text
        self._required = required
        self._colors = colors
        self._height = height
        self._radius = radius
        self._drag_over = False
        self.setObjectName("emptyTile")
        self.setFixedHeight(height + colors.extra)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(tooltip)
        self.setAccessibleName(accessible)

    def sizeHint(self) -> QSize:
        return QSize(100, self._height + self._colors.extra)

    def minimumSizeHint(self) -> QSize:
        return QSize(80, self._height + self._colors.extra)

    def set_colors(self, colors: Colors) -> None:
        self._colors = colors
        self.setFixedHeight(self._height + colors.extra)
        self.update()

    def set_drag_over(self, active: bool) -> None:
        if self._drag_over != active:
            self._drag_over = active
            self.update()

    def paintEvent(self, event: QPaintEvent) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        c = self._colors
        rect = QRectF(self.rect()).adjusted(1.0, 1.0, -1.0, -1.0)
        hovered = self.underMouse() or self.hasFocus()

        if self._required or self._drag_over:
            fill = QColor(249, 115, 22, 52 if self._drag_over else 36) if c.dark else QColor(c.warm)
            border_color = QColor(c.orange if (hovered or self._drag_over) else c.orange_border)
            text_color = QColor(c.accent)
        else:
            fill = QColor(c.card if hovered else c.soft)
            border_color = QColor(c.orange if hovered else c.line_strong)
            text_color = QColor(c.ink if hovered else c.muted)

        pen = QPen(border_color, 1.8 if self._drag_over else 1.5)
        if not self._drag_over:
            pen.setDashPattern([4.2, 3.0])
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        p.setBrush(fill)
        p.drawRoundedRect(rect, float(self._radius), float(self._radius))

        tf = QFont(self.font())
        tf.setPixelSize(c.px(12))
        tf.setWeight(QFont.Weight.DemiBold)
        p.setFont(tf)
        p.setPen(text_color)
        p.drawText(rect, Qt.AlignmentFlag.AlignCenter,
                   QFontMetrics(tf).elidedText(self._label, Qt.TextElideMode.ElideRight, self.width() - 12))
        p.end()


class CornerMenuButton(QPushButton):
    """Spotless at rest; appears on card hover or Tab keyboard focus (always isVisible=True)."""

    def __init__(self, parent: QWidget, colors: Colors) -> None:
        super().__init__(parent)
        self._colors = colors
        self._card_hovered = False
        self.setObjectName("fileMenu")
        self.setFixedSize(20, 20)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def set_card_hovered(self, hovered: bool) -> None:
        if self._card_hovered != hovered:
            self._card_hovered = hovered
            self.update()

    def _should_paint(self) -> bool:
        menu = self.menu()
        return (
            self._card_hovered
            or self.underMouse()
            or self.hasFocus()
            or (menu is not None and menu.isVisible())
        )

    def paintEvent(self, event: QPaintEvent) -> None:
        if not self._should_paint():
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        bg = QColor(15, 23, 42, 205 if self.underMouse() else 165)
        p.setBrush(bg)
        p.setPen(QPen(QColor(self._colors.orange), 1.4) if self.hasFocus() else Qt.PenStyle.NoPen)
        p.drawEllipse(rect)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#ffffff"))
        cy = rect.center().y()
        for dx in (-4.0, 0.0, 4.0):
            p.drawEllipse(QPointF(rect.center().x() + dx, cy), 1.15, 1.15)
        p.end()


class CornerRemoveButton(QPushButton):
    """Quick remove × button shown only when hovering the parent card."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self._card_hovered = False
        self.setFixedSize(18, 18)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("移除附件")
        self.setAccessibleName("移除附件")

    def set_card_hovered(self, hovered: bool) -> None:
        if self._card_hovered != hovered:
            self._card_hovered = hovered
            self.update()

    def paintEvent(self, event: QPaintEvent) -> None:
        if not self._card_hovered and not self.underMouse():
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#e11d48") if self.underMouse() else QColor(15, 23, 42, 165))
        p.drawEllipse(rect)
        p.setPen(QPen(QColor("#ffffff"), 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        cx, cy = rect.center().x(), rect.center().y()
        p.drawLine(QPointF(cx - 3.0, cy - 3.0), QPointF(cx + 3.0, cy + 3.0))
        p.drawLine(QPointF(cx + 3.0, cy - 3.0), QPointF(cx - 3.0, cy + 3.0))
        p.end()


class UploadedTileCard(QPushButton):
    """Single-layer rounded white card with real thumbnail, centered caption, and hover corner controls."""

    remove_clicked = Signal()

    def __init__(
        self,
        *,
        caption: str,
        show_check: bool,
        colors: Colors,
        height: int,
        radius: int,
        missing: bool,
        canvas: Canvas | None,
        menu: QMenu,
        menu_accessible: str,
        menu_tooltip: str,
        card_accessible: str,
        card_tooltip: str,
    ) -> None:
        super().__init__()
        self._caption = caption
        self._show_check = show_check
        self._colors = colors
        self._height = height
        self._radius = radius
        self._missing = missing
        self._drag_over = False
        self.setObjectName("tile")
        self.setFixedHeight(height + colors.extra)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName(card_accessible)
        self.setToolTip(card_tooltip)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)

        inner = QVBoxLayout(self)
        inner.setContentsMargins(7, 7, 7, 23 + colors.extra)
        inner.setSpacing(0)
        if canvas is not None:
            inner.addWidget(canvas)
        else:
            miss = label("文件缺失", "error")
            miss.setAlignment(Qt.AlignmentFlag.AlignCenter)
            miss.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            inner.addWidget(miss)

        self.menu_btn = CornerMenuButton(self, colors)
        self.menu_btn.setAccessibleName(menu_accessible)
        self.menu_btn.setToolTip(menu_tooltip)
        self.menu_btn.setMenu(menu)
        self.customContextMenuRequested.connect(
            lambda pos: menu.exec(self.mapToGlobal(pos))
        )

        self.remove_btn = CornerRemoveButton(self)
        self.remove_btn.clicked.connect(self.remove_clicked.emit)
        self.installEventFilter(self)

    def sizeHint(self) -> QSize:
        return QSize(100, self._height + self._colors.extra)

    def minimumSizeHint(self) -> QSize:
        return QSize(80, self._height + self._colors.extra)

    def set_colors(self, colors: Colors) -> None:
        self._colors = colors
        self.setFixedHeight(self._height + colors.extra)
        self.layout().setContentsMargins(7, 7, 7, 23 + colors.extra)
        self.update()

    def set_drag_over(self, active: bool) -> None:
        if self._drag_over != active:
            self._drag_over = active
            self.update()

    def resizeEvent(self, event) -> None:  # type: ignore[override]
        super().resizeEvent(event)
        self.menu_btn.move(self.width() - self.menu_btn.width() - 5, 5)
        self.remove_btn.move(self.width() - self.menu_btn.width() - self.remove_btn.width() - 9, 6)
        self.menu_btn.raise_()
        self.remove_btn.raise_()

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if watched is self:
            if event.type() == QEvent.Type.Enter:
                self.menu_btn.set_card_hovered(True)
                self.remove_btn.set_card_hovered(True)
                self.update()
            elif event.type() == QEvent.Type.Leave:
                self.menu_btn.set_card_hovered(False)
                self.remove_btn.set_card_hovered(False)
                self.update()
        return super().eventFilter(watched, event)

    def paintEvent(self, event: QPaintEvent) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        c = self._colors
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        hovered = self.underMouse() or self.hasFocus()

        if self._drag_over:
            p.setPen(QPen(QColor(c.orange), 1.8))
            p.setBrush(QColor(c.warm))
        else:
            border = c.orange if self.hasFocus() else c.line_strong if hovered else c.line
            p.setPen(QPen(QColor(border), 1.0))
            p.setBrush(QColor(c.thumb_paper if not self._show_check else c.card))
        p.drawRoundedRect(rect, float(self._radius), float(self._radius))

        # Centered bottom caption
        cf = QFont(self.font())
        cf.setPixelSize(c.px(11))
        cf.setWeight(QFont.Weight.DemiBold)
        p.setFont(cf)
        cfm = QFontMetrics(cf)
        cap_y = self.height() - 21 - c.extra
        cap_h = 18 + c.extra

        if self._show_check and not self._missing:
            check = " ✓"
            check_w = cfm.horizontalAdvance(check)
            caption = cfm.elidedText(self._caption, Qt.TextElideMode.ElideRight, self.width() - check_w - 12)
            text_w = cfm.horizontalAdvance(caption)
            total_w = text_w + check_w
            start_x = int((self.width() - total_w) / 2.0)
            p.setPen(QColor(c.muted))
            p.drawText(QRect(start_x, cap_y, text_w + 1, cap_h),
                       Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, caption)
            p.setPen(QColor(c.good))
            p.drawText(QRect(start_x + text_w, cap_y, check_w + 2, cap_h),
                       Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, check)
        else:
            p.setPen(QColor(c.subtle if not self._show_check else c.muted))
            p.drawText(QRect(6, cap_y, max(10, self.width() - 12), cap_h),
                       Qt.AlignmentFlag.AlignCenter,
                       cfm.elidedText(self._caption, Qt.TextElideMode.ElideRight, max(10, self.width() - 12)))
        p.end()


class MaterialTile(QFrame):
    dropped = Signal(int, int, list)
    pick = Signal(int, int)
    view = Signal(int, int)
    action = Signal(int, int, str)

    def __init__(
        self,
        item_id: int,
        kind: int,
        code: str,
        title: str,
        required: bool,
        records: list[Attachment],
        services: WorkbenchService,
        pool: QThreadPool,
        colors: Colors,
        *,
        derived: bool = False,
        voucher_mode: bool = False,
    ) -> None:
        super().__init__()
        self.item_id, self.kind = item_id, kind
        self._cards: list[DashedEmptyCard | UploadedTileCard] = []
        self.setMinimumWidth(80)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.setAcceptDrops(not derived)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)

        card_h = 104 if voucher_mode else 92
        radius = 8 if voucher_mode else 10
        thumb_h = 68 if voucher_mode else 58
        short_name = SHORT_LABEL.get(code, title)
        empty_text = EMPTY_LABEL.get(code, f"+ {short_name}")

        if not records:
            empty = DashedEmptyCard(
                empty_text,
                required=required,
                colors=colors,
                height=card_h,
                radius=radius,
                tooltip=f"点击上传{title}，也可拖入文件或按 Ctrl+V 粘贴",
                accessible="添加" + title,
            )
            empty.clicked.connect(lambda: self.pick.emit(item_id, kind))
            layout.addWidget(empty)
            self._cards.append(empty)
            return

        for index, entry in enumerate(records, 1):
            missing = entry.health == AttachmentHealth.MISSING
            suffix = f" {index}/{len(records)}" if len(records) > 1 else ""
            caption = f"{short_name}{suffix}"
            accessible_caption = f"{title}{suffix}"

            canvas: Canvas | None = None
            if missing:
                location = entry.relative_path
            else:
                path = services.storage.resolve_relative_path(entry.relative_path)
                location = str(path)
                canvas = Canvas(pool, thumb=True, placeholder_code=code, colors=colors, thumb_height=thumb_h)
                canvas.load(path)

            details = f"{entry.file_extension.lstrip('.').upper()} · {entry.original_filename}\n{location}"
            menu = QMenu(self)
            for text in ("打开原件", "打开所在目录"):
                menu.addAction(text)
            add_more = None
            if not derived:
                add_more = menu.addAction(f"添加更多{short_name}…")
            menu.addSeparator()
            menu.addAction("移除附件")

            def _on_menu(act, aid: int = entry.id, more_act=add_more) -> None:
                if more_act is not None and act is more_act:
                    self.pick.emit(item_id, kind)
                else:
                    self.action.emit(item_id, aid, act.text())

            menu.triggered.connect(_on_menu)

            card = UploadedTileCard(
                caption=caption,
                show_check=not voucher_mode,
                colors=colors,
                height=card_h,
                radius=radius,
                missing=missing,
                canvas=canvas,
                menu=menu,
                menu_accessible=accessible_caption + "附件操作",
                menu_tooltip="打开原件、打开所在目录或移除附件\n" + details,
                card_accessible="预览" + accessible_caption,
                card_tooltip=details,
            )
            if missing:
                card.setEnabled(False)
            else:
                card.clicked.connect(lambda _=False, a=entry.id: self.view.emit(item_id, a))
            card.remove_clicked.connect(lambda a=entry.id: self.action.emit(item_id, a, "移除附件"))
            layout.addWidget(card)
            self._cards.append(card)

    def mark(self, enabled: bool) -> None:
        for card in self._cards:
            card.set_drag_over(enabled)

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        urls = event.mimeData().urls()
        if urls and all(u.isLocalFile() for u in urls):
            event.acceptProposedAction()
            self.mark(True)
        else:
            event.ignore()

    def dragLeaveEvent(self, event: QDragLeaveEvent) -> None:
        self.mark(False)
        event.accept()

    def dropEvent(self, event: QDropEvent) -> None:
        self.mark(False)
        event.setDropAction(Qt.DropAction.CopyAction)
        event.accept()
        self.dropped.emit(self.item_id, self.kind, [Path(u.toLocalFile()) for u in event.mimeData().urls()])


class Materials(QWidget):
    dropped = Signal(int, int, list)
    pick = Signal(int, int)
    view = Signal(int, int)
    action = Signal(int, int, str)
    merge = Signal()
    require_warehouse = Signal()

    def __init__(self, services: WorkbenchService, pool: QThreadPool) -> None:
        super().__init__()
        self.services, self.pool = services, pool
        self.colors = Colors()
        self.box = QVBoxLayout(self)
        self.box.setContentsMargins(0, 0, 0, 0)
        self.content = QWidget()
        self.box.addWidget(self.content)
        self.first_id: int | None = None
        self.paths: list[str] = []
        self.file_state = self.services.file_state([])
        self._last_bind: tuple[Item, Row, int | None] | None = None
        self._active_group_idx = 0
        self._active_item_id: int | None = None

    def set_colors(self, colors: Colors) -> None:
        theme_changed = colors.dark != self.colors.dark
        self.colors = colors
        if theme_changed and self._last_bind is not None:
            self.bind(*self._last_bind)
        else:
            # Reflow captions in place so changing text size never reloads an image.
            for card_type in (DashedEmptyCard, UploadedTileCard):
                for card in self.content.findChildren(card_type):
                    card.set_colors(colors)

    def _switch_group(self, index: int) -> None:
        self._active_group_idx = index
        if self._last_bind is not None:
            self.bind(*self._last_bind)

    def bind(self, item: Item, row: Row, preferred: int | None = None) -> None:
        if item.id != self._active_item_id:
            self._active_item_id = item.id
            self._active_group_idx = 0
        self._last_bind = (item, row, preferred)
        self.pool.clear()
        self.box.removeWidget(self.content)
        self.content.hide()
        self.content.deleteLater()
        self.content = QWidget()
        self.box.addWidget(self.content)
        layout = QVBoxLayout(self.content)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(16)

        records = self.services.attachments.list_attachments(item.id)
        self.paths = [a.relative_path for a in records]
        self.file_state = self.services.file_state(self.paths)
        valid = [a.id for a in records if a.health == AttachmentHealth.OK and not a.is_derived]
        self.first_id = preferred if preferred in valid else next(iter(valid), None)

        def make_tile(
            kind: int, code: str, title: str, required: bool,
            entries: list[Attachment], *, derived: bool = False, voucher_mode: bool = False,
        ) -> MaterialTile:
            tile = MaterialTile(
                item.id, kind, code, title, required, entries,
                self.services, self.pool, self.colors,
                derived=derived, voucher_mode=voucher_mode,
            )
            tile.view.connect(self.view)
            tile.action.connect(self.action)
            tile.pick.connect(self.pick)
            tile.dropped.connect(self.dropped)
            return tile

        codes = ("order_screenshot", "payment_screenshot")
        merged = supports_payment_merge(item.requirements)
        active_derived: set[int] = set()

        # ── Section 1: 支付凭证 (single-layer tray with side-by-side cards) ──
        if merged:
            results = self.services.merge.current_results(item, records)
            active_derived = {a.id for a in results if a}
            all_paired = bool(results) and all(results)
            plan = item.payment_merge_plan or []
            group_count = max(len(results), len(plan))
            if self._active_group_idx >= max(1, group_count):
                self._active_group_idx = 0

            sec = QVBoxLayout()
            sec.setSpacing(8)
            head = QHBoxLayout()
            head.setSpacing(7)
            head.addWidget(label("支付凭证", "section"))
            if all_paired:
                current_merged = results[self._active_group_idx] if self._active_group_idx < len(results) else results[0]
                badge = button("✓ 已合成", "mergedBadge")
                badge.setToolTip("点击预览合成支付凭证")
                badge.setAccessibleName("预览合成凭证")
                if current_merged is not None:
                    badge.clicked.connect(lambda _=False, a=current_merged.id: self.view.emit(item.id, a))
                head.addWidget(badge)
            head.addStretch()
            add_group = button("+ 分组", "link")
            add_group.setToolTip("管理订单与支付截图分组与拼接")
            add_group.clicked.connect(self.merge)
            head.addWidget(add_group)
            sec.addLayout(head)

            if group_count >= 2:
                tabs = FlowLayout()
                for idx in range(group_count):
                    tab = button(f"分组 {idx + 1}", "groupTab")
                    tab.setProperty("active", idx == self._active_group_idx)
                    tab.clicked.connect(lambda _=False, g=idx: self._switch_group(g))
                    tabs.addWidget(tab)
                sec.addLayout(tabs)

            tray = QFrame()
            tray.setObjectName("voucherTray")
            tray_grid = QGridLayout(tray)
            tray_grid.setContentsMargins(9, 9, 9, 9)
            tray_grid.setHorizontalSpacing(8)
            tray_grid.setColumnStretch(0, 1)
            tray_grid.setColumnStretch(1, 1)

            group_plan = plan[self._active_group_idx] if len(plan) >= 2 and self._active_group_idx < len(plan) else None
            for col_idx, code in enumerate(codes):
                req = next(r for r in item.requirements if r.material_type.code == code)
                side_records = [a for a in records if a.material_type_id == req.material_type_id and not a.is_derived]
                if group_plan is not None:
                    plan_key = "orders" if code == "order_screenshot" else "payments"
                    wanted = set(group_plan.get(plan_key, ()))
                    filtered = [a for a in side_records if a.sha256 in wanted]
                    if filtered:
                        side_records = filtered
                tray_grid.addWidget(
                    make_tile(req.material_type_id, code, req.material_type.name, True,
                              side_records, voucher_mode=True),
                    0, col_idx,
                )
            sec.addWidget(tray)

            if not all_paired and (any(a.is_derived for a in records) or not row.missing):
                reason = next((s for s in row.final_missing if "合并支付截图" in s), "")
                if reason:
                    note = label(f"{reason} · 请点击「+ 分组」核对", "error")
                    note.setWordWrap(True)
                    sec.addWidget(note)
            layout.addLayout(sec)

        # ── Section 2: 附件 (2-column visual card grid) ──
        ordinary = [r for r in item.requirements if not merged or r.material_type.code not in codes]
        priority = {"invoice": 0, "physical_photo": 1, "warehouse_receipt": 2}
        ordinary.sort(key=lambda r: (priority.get(r.material_type.code, 10), r.sort_order, r.id))

        if ordinary or (
            item.warehouse_receipt_choice == WarehouseReceiptChoice.EXCLUDED
            and item.status == ReimbursementStatus.COLLECTING
        ):
            att_sec = QVBoxLayout()
            att_sec.setSpacing(8)
            att_head = QHBoxLayout()
            att_head.addWidget(label("附件", "section"))
            att_head.addStretch()
            if (
                item.warehouse_receipt_choice == WarehouseReceiptChoice.EXCLUDED
                and item.status == ReimbursementStatus.COLLECTING
            ):
                need_wh = button("+ 入库单", "link")
                need_wh.setToolTip("改为需要提交入库单")
                need_wh.clicked.connect(self.require_warehouse.emit)
                att_head.addWidget(need_wh)
            att_sec.addLayout(att_head)

            att_grid = QGridLayout()
            att_grid.setContentsMargins(0, 0, 0, 0)
            att_grid.setHorizontalSpacing(10)
            att_grid.setVerticalSpacing(10)
            att_grid.setColumnStretch(0, 1)
            att_grid.setColumnStretch(1, 1)
            for index, req in enumerate(ordinary):
                tile = make_tile(
                    req.material_type_id, req.material_type.code, req.material_type.name, req.required,
                    [a for a in records if a.material_type_id == req.material_type_id and not a.is_derived],
                )
                att_grid.addWidget(tile, index // 2, index % 2)
            att_sec.addLayout(att_grid)
            layout.addLayout(att_sec)

        # ── Collapsible history / off-template attachments ──
        types = {r.material_type_id for r in item.requirements}
        history = [
            a for a in records
            if (a.is_derived and a.id not in active_derived)
            or (not a.is_derived and a.material_type_id not in types)
        ]
        if history:
            toggle = button(f"历史凭证与清单外附件 · {len(history)} ›", "link")
            layout.addWidget(toggle, 0, Qt.AlignmentFlag.AlignLeft)
            old = QWidget()
            older = QGridLayout(old)
            older.setContentsMargins(0, 0, 0, 0)
            older.setHorizontalSpacing(10)
            older.setVerticalSpacing(10)
            older.setColumnStretch(0, 1)
            older.setColumnStretch(1, 1)
            for i, a in enumerate(history):
                older.addWidget(
                    make_tile(a.material_type_id, "other", "历史图" if a.is_derived else "原附件",
                              False, [a], derived=True),
                    i // 2, i % 2,
                )
            old.hide()
            layout.addWidget(old)
            toggle.clicked.connect(lambda: old.setVisible(old.isHidden()))
