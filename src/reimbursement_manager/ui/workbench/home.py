"""Inline global totals and search-aware controls for the all-items list."""
from __future__ import annotations

from collections import Counter

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QFontMetrics, QKeyEvent, QResizeEvent
from PySide6.QtWidgets import QBoxLayout, QFrame, QHBoxLayout, QPushButton, QSizePolicy, QVBoxLayout

from reimbursement_manager.domain import ReimbursementStatus as Status
from reimbursement_manager.ui.workbench.chrome import Colors, ElidedLabel
from reimbursement_manager.ui.workbench.editor import label, money
from reimbursement_manager.ui.workbench.listing import STATUS


def _overview_label(status: Status) -> str:
    # The original amount bucket includes collecting and ready batches alike.
    return "未提交" if status == Status.COLLECTING else STATUS[status]


class HomeButton(QPushButton):
    """Native mouse and Space activation, with Enter support outside dialogs."""

    def __init__(self, text: str, role: str) -> None:
        super().__init__(text)
        self.setObjectName(role)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.click()
            return
        super().keyPressEvent(event)


class OverviewStrip(QFrame):
    """Three batch-status totals with a separate line for archived batches."""

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("overviewStrip")
        self._amount_size = 19
        self.setToolTip("全部批次金额，不随搜索和筛选变化")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 10, 0, 10)
        layout.setSpacing(4)
        columns = QHBoxLayout()
        columns.setSpacing(0)
        layout.addLayout(columns)
        self.values: dict[Status, ElidedLabel] = {}
        for status in (Status.COLLECTING, Status.SUBMITTED, Status.REIMBURSED):
            if self.values:
                divider = QFrame()
                divider.setObjectName("metricDivider")
                divider.setFixedWidth(1)
                columns.addWidget(divider)
            cell = QVBoxLayout()
            cell.setContentsMargins(9, 0, 5, 0)
            cell.setSpacing(2)
            heading = QHBoxLayout()
            heading.setSpacing(5)
            dot = QFrame()
            dot.setObjectName("metricDot")
            dot.setProperty("status", status.value)
            dot.setFixedSize(6, 6)
            heading.addWidget(dot)
            heading.addWidget(label(_overview_label(status), "metricHeading"))
            heading.addStretch()
            cell.addLayout(heading)
            value = ElidedLabel("", "metricAmount")
            value.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
            self.values[status] = value
            cell.addWidget(value)
            columns.addLayout(cell, 1)
        self.archived = ElidedLabel("", "metricHeading")
        self.archived.setContentsMargins(9, 0, 5, 0)
        self.archived.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        layout.addWidget(self.archived)

    def set_totals(self, counts: Counter[Status], amounts: Counter[Status], *, ready_count: int) -> None:
        for status, value in self.values.items():
            text = money(amounts[status])
            value.setText(text)
            tip = f"{_overview_label(status)} · {counts[status]} 个批次 · {text}"
            if status == Status.COLLECTING and ready_count:
                tip += f"（其中 {ready_count} 个待提交）"
            value.setAccessibleName(tip)
            value.setToolTip(tip)
        archived = counts[Status.ARCHIVED]
        self.archived.setVisible(bool(archived))
        self.archived.setText(f"已归档 · {archived} 个批次 · {money(amounts[Status.ARCHIVED])}")
        self.archived.setToolTip(self.archived.text())
        self._fit_amounts()

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._fit_amounts()

    def apply_colors(self, colors: Colors) -> None:
        self._amount_size = colors.px(19)
        self._fit_amounts()

    def _fit_amounts(self) -> None:
        # Keep all three figures at the same size without widening the splitter.
        available = (self.width() - 2) // 3 - 16
        font = next(iter(self.values.values())).font()
        for size in range(self._amount_size, 10, -1):
            font.setPixelSize(size)
            metrics = QFontMetrics(font)
            if all(metrics.horizontalAdvance(v.text()) <= available for v in self.values.values()):
                break
        rule = f"font-size:{size}px"
        for value in self.values.values():
            if value.styleSheet() != rule:
                value.setStyleSheet(rule)


class HomeFilters(QFrame):
    """The subtotal counts matches only, even while a completed item is pinned."""

    review_requested = Signal(int)

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("homeFilters")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.results = QHBoxLayout()
        layout.addLayout(self.results)
        tabs = QHBoxLayout()
        tabs.setSpacing(10)
        self.results.addLayout(tabs)
        self.all = HomeButton("全部", "allTab")
        self.pending = HomeButton("待补齐", "pendingTab")
        for tab in (self.all, self.pending):
            tab.setCheckable(True)
            tabs.addWidget(tab)
        self.subtotal = ElidedLabel("", "subtotal")
        self.subtotal.setAlignment(Qt.AlignmentFlag.AlignRight)
        self.subtotal.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.results.addWidget(self.subtotal, 1)

        self.review = QFrame()
        self.review.setObjectName("readyRow")
        ready = QHBoxLayout(self.review)
        ready.setContentsMargins(8, 3, 4, 3)
        ready.setSpacing(4)
        self.ready_text = ElidedLabel("", "okay")
        ready.addWidget(self.ready_text, 1)
        ready.addStretch()
        self.review_button = HomeButton("核对导出", "reviewBatch")
        self._batch_id = 0
        self.review_button.clicked.connect(lambda: self.review_requested.emit(self._batch_id))
        ready.addWidget(self.review_button)
        layout.addWidget(self.review)

    def set_results(self, count: int, pending_count: int, total: int, *,
                    pending: bool, searching: bool) -> None:
        self.all.setText(f"全部  {count}")
        self.pending.setText(f"待补齐  {pending_count}")
        self.all.setChecked(not pending)
        self.pending.setChecked(pending)
        prefix = "待补小计" if pending else "结果小计" if searching else "合计"
        text = f"{prefix}  {money(total)}"
        self.subtotal.setText(text)
        self.subtotal.setToolTip(text)
        self.fit_subtotal()

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self.fit_subtotal()

    def fit_subtotal(self) -> None:
        needed = sum(w.sizeHint().width() for w in (self.all, self.pending, self.subtotal)) + 20
        wrap = self.width() < needed
        self.results.setDirection(
            QBoxLayout.Direction.TopToBottom if wrap else QBoxLayout.Direction.LeftToRight
        )
        self.results.setSpacing(0 if wrap else 10)

    def show_review(self, batch_id: int | None, name: str = "") -> None:
        self.review.setVisible(batch_id is not None)
        if batch_id is not None:
            self._batch_id = batch_id
            self.ready_text.setText(f"待补已清空 · {name}")
            self.ready_text.setToolTip(self.ready_text.text())
            self.review_button.setToolTip(f"核对并导出「{name}」")
            self.review_button.setAccessibleName(self.review_button.toolTip())
