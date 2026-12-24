"""Standalone single-page Data Overview dialog for BaoGo workbench."""
from __future__ import annotations

from collections import Counter

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QKeyEvent, QMouseEvent
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from reimbursement_manager.database.models import ReimbursementBatch
from reimbursement_manager.domain import ReimbursementStatus
from reimbursement_manager.services.workbench_service import WorkbenchService
from reimbursement_manager.ui.workbench.chrome import (
    Colors,
    ElidedLabel,
    NIGHT,
    batch_ring_pixmap,
)
from reimbursement_manager.ui.workbench.editor import money
from reimbursement_manager.ui.workbench.listing import STATUS, warehouse_pending
from reimbursement_manager.ui.workbench.settings_dialog import (
    _center_on_parent,
    _repolish,
    settings_dialog_style,
)


def overview_dialog_style(c: Colors) -> str:
    """Extend the shared v3 dialog palette with single-page overview row rules."""
    archived_bg = "#f1f5f9" if not c.dark else "#131c31"
    archived_border = "#e2e8f0" if not c.dark else "#1e293b"
    row_hover_border = "#e2e8f0" if not c.dark else "#263554"
    return (
        settings_dialog_style(c)
        + f"""
    QDialog#overviewDialog {{
        background:{c.soft};
        color:{c.ink};
    }}
    QFrame#archivedPill {{
        background:{archived_bg};
        border:1px solid {archived_border};
        border-radius:8px;
    }}
    QLabel#archivedText {{
        font-size:12px;
        color:{c.muted};
    }}
    QFrame#batchOverviewRow {{
        background:transparent;
        border:1px solid transparent;
        border-radius:8px;
    }}
    QFrame#batchOverviewRow:hover {{
        background:{c.row_hover};
        border-color:{row_hover_border};
    }}
    """
    )


class BatchOverviewRow(QFrame):
    """Clickable single-layer batch progress row that jumps to the batch on click."""

    clicked = Signal(int)

    def __init__(
        self,
        batch: ReimbursementBatch,
        *,
        done: int,
        total: int,
        amount_cents: int,
        colors: Colors,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.batch_id = batch.id
        self.setObjectName("batchOverviewRow")
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName(
            f"{batch.name} · {STATUS[batch.status]} · {done}/{total} · {money(amount_cents)}"
        )

        row = QHBoxLayout(self)
        row.setContentsMargins(10, 8, 10, 8)
        row.setSpacing(10)

        ring = QLabel()
        ring.setFixedSize(16, 16)
        ring.setPixmap(batch_ring_pixmap(done, total, colors, 16))
        row.addWidget(ring)

        name_lbl = ElidedLabel(batch.name, "rowTitle")
        name_lbl.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        row.addWidget(name_lbl, 1)

        status_lbl = QLabel(STATUS[batch.status])
        status_lbl.setObjectName("statusTag")
        status_lbl.setProperty("status", batch.status.value)
        row.addWidget(status_lbl)

        prog_lbl = QLabel(f"{done}/{total}" if total else "0/0")
        prog_lbl.setObjectName("batchProgressText")
        prog_lbl.setFixedWidth(44)
        prog_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        row.addWidget(prog_lbl)

        amt_lbl = QLabel(money(amount_cents))
        amt_lbl.setObjectName("tabularAmount")
        amt_lbl.setMinimumWidth(88)
        amt_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        row.addWidget(amt_lbl)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if (
            event.button() == Qt.MouseButton.LeftButton
            and self.rect().contains(event.position().toPoint())
        ):
            self.clicked.emit(self.batch_id)
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            self.clicked.emit(self.batch_id)
            event.accept()
            return
        super().keyPressEvent(event)


class OverviewDialog(QDialog):
    """Lightweight single-page batch & monetary overview launched from the titlebar."""

    batch_selected = Signal(int)

    def __init__(
        self,
        services: WorkbenchService,
        *,
        dark: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.services = services
        self._dark = dark
        self._colors = NIGHT if dark else Colors()
        self.selected_batch_id: int | None = None
        self.batch_rows: list[BatchOverviewRow] = []

        self.setObjectName("overviewDialog")
        self.setWindowTitle("BaoGo · 数据概览")
        self.setMinimumSize(540, 380)
        self.resize(640, 480)

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(14)

        # Header
        header = QHBoxLayout()
        header.setSpacing(8)
        title = QLabel("数据概览")
        title.setObjectName("pageHeading")
        header.addWidget(title)
        header.addStretch()
        self.summary_caption = QLabel("")
        self.summary_caption.setObjectName("pageSubheading")
        header.addWidget(self.summary_caption, 0, Qt.AlignmentFlag.AlignVCenter)
        root.addLayout(header)

        # Top 3 equal-width rounded summary cards
        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(10)
        self._metric_values: dict[str, QLabel] = {}
        self._metric_footnotes: dict[str, QLabel] = {}

        for col, (key, label_text, accent) in enumerate(
            (
                ("collecting", "收集中", "warn"),
                ("submitted", "已提交", ""),
                ("reimbursed", "已报销", "good"),
            )
        ):
            card = QFrame()
            card.setObjectName("metricCard")
            cl = QVBoxLayout(card)
            cl.setContentsMargins(14, 12, 14, 12)
            cl.setSpacing(4)
            ml = QLabel(label_text)
            ml.setObjectName("metricLabel")
            mv = QLabel("—")
            mv.setObjectName("metricValue")
            if accent:
                mv.setProperty("accent", accent)
            mf = QLabel("")
            mf.setObjectName("metricFootnote")
            cl.addWidget(ml)
            cl.addWidget(mv)
            cl.addWidget(mf)
            grid.addWidget(card, 0, col)
            grid.setColumnStretch(col, 1)
            self._metric_values[key] = mv
            self._metric_footnotes[key] = mf
        root.addLayout(grid)

        # Optional archived summary pill (shown only when archived batches exist)
        self.archived_pill = QFrame()
        self.archived_pill.setObjectName("archivedPill")
        archived_layout = QHBoxLayout(self.archived_pill)
        archived_layout.setContentsMargins(12, 6, 12, 6)
        self.archived_label = QLabel("")
        self.archived_label.setObjectName("archivedText")
        archived_layout.addWidget(self.archived_label)
        archived_layout.addStretch()
        self.archived_pill.hide()
        root.addWidget(self.archived_pill)

        # Batch progress section
        section_header = QHBoxLayout()
        section_title = QLabel("批次进度")
        section_title.setObjectName("groupHeading")
        section_title.setContentsMargins(2, 0, 0, 0)
        section_header.addWidget(section_title)
        section_header.addStretch()
        self.batch_count_label = QLabel("")
        self.batch_count_label.setObjectName("groupHeading")
        section_header.addWidget(self.batch_count_label)
        root.addLayout(section_header)

        self.batches_card = QFrame()
        self.batches_card.setObjectName("overviewCard")
        card_outer = QVBoxLayout(self.batches_card)
        card_outer.setContentsMargins(6, 6, 6, 6)
        card_outer.setSpacing(0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        container = QWidget()
        self.batches_layout = QVBoxLayout(container)
        self.batches_layout.setContentsMargins(2, 2, 2, 2)
        self.batches_layout.setSpacing(4)
        scroll.setWidget(container)
        card_outer.addWidget(scroll, 1)
        root.addWidget(self.batches_card, 1)

        self.apply_theme(dark)
        _center_on_parent(self, parent)

    @property
    def dark(self) -> bool:
        return self._dark

    def apply_theme(self, dark: bool) -> None:
        self._dark = dark
        self._colors = NIGHT if dark else Colors()
        self.setStyleSheet(overview_dialog_style(self._colors))
        self.refresh()

    def refresh(self) -> None:
        batches = list(reversed(self.services.batches.list_batches()))
        rows = self.services.list_rows()
        all_rows = list(rows.values())

        totals_by_batch: Counter[int] = Counter(r.item.batch_id for r in all_rows)
        ready_by_batch: Counter[int] = Counter(
            r.item.batch_id
            for r in all_rows
            if not r.missing and not r.final_missing and not warehouse_pending(r)
        )
        amount_by_batch: Counter[int] = Counter()
        for r in all_rows:
            amount_by_batch[r.item.batch_id] += r.item.total_amount_cents

        collecting_batches = [
            b for b in batches if b.status == ReimbursementStatus.COLLECTING
        ]
        submitted_batches = [
            b for b in batches if b.status == ReimbursementStatus.SUBMITTED
        ]
        reimbursed_batches = [
            b for b in batches if b.status == ReimbursementStatus.REIMBURSED
        ]
        archived_batches = [
            b for b in batches if b.status == ReimbursementStatus.ARCHIVED
        ]

        collecting_cents = sum(amount_by_batch[b.id] for b in collecting_batches)
        submitted_cents = sum(amount_by_batch[b.id] for b in submitted_batches)
        reimbursed_cents = sum(amount_by_batch[b.id] for b in reimbursed_batches)
        archived_cents = sum(amount_by_batch[b.id] for b in archived_batches)
        pending_items = sum(
            1
            for r in all_rows
            if r.item.status == ReimbursementStatus.COLLECTING and r.pending
        )

        self.summary_caption.setText(f"{len(batches)} 个批次 · {len(all_rows)} 件")

        self._metric_values["collecting"].setText(money(collecting_cents))
        self._metric_values["collecting"].setProperty(
            "accent", "warn" if pending_items else ""
        )
        _repolish(self._metric_values["collecting"])
        self._metric_footnotes["collecting"].setText(f"{len(collecting_batches)} 个批次")

        self._metric_values["submitted"].setText(money(submitted_cents))
        self._metric_footnotes["submitted"].setText(f"{len(submitted_batches)} 个批次")

        self._metric_values["reimbursed"].setText(money(reimbursed_cents))
        self._metric_values["reimbursed"].setProperty(
            "accent", "good" if reimbursed_cents > 0 else ""
        )
        _repolish(self._metric_values["reimbursed"])
        self._metric_footnotes["reimbursed"].setText(f"{len(reimbursed_batches)} 个批次")

        if archived_batches:
            self.archived_label.setText(
                f"已归档 · {len(archived_batches)} 个批次 · {money(archived_cents)}"
            )
            self.archived_pill.show()
        else:
            self.archived_pill.hide()

        self.batch_count_label.setText(f"共 {len(batches)} 个")

        self.batch_rows.clear()
        while self.batches_layout.count():
            child = self.batches_layout.takeAt(0)
            if child.widget() is not None:
                child.widget().deleteLater()

        if not batches:
            empty = QLabel("暂无报销批次")
            empty.setObjectName("rowDesc")
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            empty.setContentsMargins(0, 28, 0, 28)
            self.batches_layout.addWidget(empty)
            self.batches_layout.addStretch()
            return

        for batch in batches:
            row_widget = BatchOverviewRow(
                batch,
                done=ready_by_batch[batch.id],
                total=totals_by_batch[batch.id],
                amount_cents=amount_by_batch[batch.id],
                colors=self._colors,
            )
            row_widget.clicked.connect(self._on_batch_clicked)
            self.batch_rows.append(row_widget)
            self.batches_layout.addWidget(row_widget)
        self.batches_layout.addStretch()

    def _on_batch_clicked(self, batch_id: int) -> None:
        self.selected_batch_id = batch_id
        self.batch_selected.emit(batch_id)
        self.accept()
