"""Bounded, read-only preview of the very same two columns used for generation."""
from __future__ import annotations

import logging
from pathlib import Path

from PySide6.QtCore import QObject, QPointF, QRunnable, QSize, Qt, QThreadPool, QTimer, Signal, Slot
from PySide6.QtGui import QBrush, QColor, QImage, QMouseEvent, QPainter, QPixmap, QResizeEvent
from PySide6.QtWidgets import QGraphicsScene, QGraphicsView

from reimbursement_manager.domain.payment_merge import MergeGroup
from reimbursement_manager.services.image_merge_service import ImageMergeError, ImageMergeService
from reimbursement_manager.services.payment_screenshot_merge_service import MergeSource
from reimbursement_manager.ui.workbench.chrome import Colors

logger = logging.getLogger(__name__)


class _Result(QObject):
    ready = Signal(int, QImage, str)


class _Render(QRunnable):
    def __init__(self, token: int, orders: list[Path], payments: list[Path]) -> None:
        super().__init__()
        self.result = _Result()
        self.token = token
        self.orders = orders
        self.payments = payments

    def run(self) -> None:
        try:
            image = ImageMergeService.render_columns(
                self.orders, self.payments, QSize(2304, 6144), allow_partial_preview=True,
            )
        except (ImageMergeError, OSError) as error:
            logger.warning("Cannot preview payment group: %s", error)
            self.result.ready.emit(self.token, QImage(), str(error))
        else:
            self.result.ready.emit(self.token, image, "")


class MergePreview(QGraphicsView):
    zoom_changed = Signal(int)
    rendered = Signal(str)

    def __init__(self, colors: Colors, sources: dict[str, MergeSource], sizes: dict[str, QSize]) -> None:
        super().__init__()
        self.setObjectName("mergePreview")
        self.setScene(QGraphicsScene(self))
        self.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        self.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
        self.setFrameShape(QGraphicsView.Shape.NoFrame)
        self.setAccessibleName("拼接预览")
        dot = QPixmap(14, 14)
        dot.fill(QColor(colors.rail))
        painter = QPainter(dot)
        painter.setPen(QColor(colors.line_strong))
        painter.drawPoint(7, 7)
        painter.end()
        self.setBackgroundBrush(QBrush(dot))
        self.sources = sources
        self.sizes = sizes
        self.token = 0
        self.group = MergeGroup((), ())
        self.image = QImage()
        self.zoom = 1.0
        self._fit = False
        self._focus = ""
        self._delay = QTimer(self)
        self._delay.setSingleShot(True)
        self._delay.timeout.connect(self._start)

    def load(self, group: MergeGroup, focus: str = "") -> None:
        self.cancel()
        self.group = group
        self._focus = focus
        self._fit = False
        self.zoom = 1.0
        self.zoom_changed.emit(100)
        self.image = QImage()
        self._message("正在拼接…" if group.orders or group.payments else "请移入订单和支付截图")
        if group.orders or group.payments:
            self._delay.start(35)

    def cancel(self) -> None:
        self.token += 1
        self._delay.stop()

    def _start(self) -> None:
        task = _Render(self.token, [self.sources[k].path for k in self.group.orders],
                       [self.sources[k].path for k in self.group.payments])
        task.result.ready.connect(self.receive, Qt.ConnectionType.QueuedConnection)
        pool = getattr(self.window().parentWidget(), "pool", None)
        (pool or QThreadPool.globalInstance()).start(task)

    def _message(self, text: str) -> None:
        self.scene().clear()
        self.resetTransform()
        label = self.scene().addText(text, self.font())
        label.setDefaultTextColor(self.palette().windowText().color())
        self.setSceneRect(label.boundingRect())
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)

    @Slot(int, QImage, str)
    def receive(self, token: int, image: QImage, error: str) -> None:
        if token != self.token:
            return
        if error:
            self._message(error)
        else:
            self.image = image
            self.scene().clear()
            self.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
            self.scene().addPixmap(QPixmap.fromImage(image))
            if not self.group.orders or not self.group.payments:
                label = self.scene().addText("待补支付图" if self.group.orders else "待补订单图")
                label.setDefaultTextColor(QColor("#c2410c"))
                label.setScale(image.width() / 5 / label.boundingRect().width())
                label.setPos(image.width() * (0.65 if self.group.orders else 0.15), image.height() * 0.12)
            self._rescale()
            self.verticalScrollBar().setValue(self.verticalScrollBar().minimum())
            if self._focus:
                self.focus_source(self._focus, enlarge=False)
        self.rendered.emit(error)

    def _rescale(self) -> None:
        if self.image.isNull():
            return
        w, h = self.image.width(), self.image.height()
        width, height = max(1, self.width() - 46), max(1, self.height() - 36)
        rows = max(len(self.group.orders), len(self.group.payments), 1)
        # Show roughly one row at a time. A stack stays readable and scrolls.
        base = min(width / w, height / min(h / rows, 1.2 * w))
        if self._fit:
            self.zoom = min(1.0, height / h / base)
        scale = base * self.zoom
        self.resetTransform()
        self.scale(scale, scale)
        margin = 16 / scale
        self.setSceneRect(-margin, -margin, w + 2 * margin, h + 2 * margin)
        self.viewport().setCursor(Qt.CursorShape.PointingHandCursor)
        self.zoom_changed.emit(round(self.zoom * 100))

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._rescale()

    def adjust_zoom(self, delta: float) -> None:
        self._fit = False
        self.zoom = max(0.2, min(2.4, round(self.zoom + delta, 2)))
        self._rescale()

    def fit(self) -> None:
        self._fit = True
        self._rescale()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self.itemAt(event.position().toPoint()):
            point = self.mapToScene(event.position().toPoint())
            self._fit = False
            self.zoom = 1.0 if self.zoom > 1 else 1.8
            self._rescale()
            self.centerOn(point)
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def focus_source(self, key: str, *, enlarge: bool = True) -> None:
        self._focus = key
        if self.image.isNull():
            return
        columns = self.group.orders, self.group.payments
        widths = [max((self.sizes[k].width() for k in keys), default=0) for keys in columns]
        ratio = self.image.width() / (sum(widths) if all(widths) else 2 * max(widths))
        side = int(key in self.group.payments)
        keys = columns[side]
        x = (widths[0] or widths[1]) * side
        y = sum(self.sizes[k].height() for k in keys[:keys.index(key)])
        if enlarge:
            self._fit = False
            self.zoom = 1.8
            self._rescale()
        self.centerOn(QPointF((x + self.sizes[key].width() / 2) * ratio, y * ratio)
                      + QPointF(0, (self.viewport().height() / 2 - 16) / self.transform().m22()))
