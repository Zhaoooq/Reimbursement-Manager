"""Bounded image decoding. Each receiver owns a request token, never a row index."""
from __future__ import annotations

import logging
from pathlib import Path

from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, Signal, Slot
from PySide6.QtGui import QImage, QImageReader, QPixmap
from PySide6.QtPdf import QPdfDocument
from PySide6.QtWidgets import (
    QHBoxLayout, QLabel, QPushButton, QScrollArea, QSizePolicy, QVBoxLayout, QWidget,
)

from reimbursement_manager.ui.workbench.chrome import Colors, mini_placeholder_pixmap

logger = logging.getLogger(__name__)


def decode(path: Path, width: int, page: int, thumb: bool) -> tuple[QImage, int]:
    if path.suffix.lower() == ".pdf":
        doc = QPdfDocument(None)
        try:
            if doc.load(str(path)) != QPdfDocument.Error.None_ or page >= doc.pageCount():
                return QImage(), 0
            size = doc.pagePointSize(page).toSize().scaled(
                width, width * 4, Qt.AspectRatioMode.KeepAspectRatio)
            image, pages = doc.render(page, size), doc.pageCount()
        finally:
            doc.close()
    else:
        reader = QImageReader(str(path))
        reader.setAutoTransform(True)
        size = reader.size()
        if size.isValid():
            reader.setScaledSize(size.scaled(width, 10000, Qt.AspectRatioMode.KeepAspectRatio))
        image, pages = reader.read(), 1
    if thumb and not image.isNull() and image.height() > image.width() * 1.6:
        image = image.copy(0, 0, image.width(), width * 3 // 4)
    return image, pages


class Result(QObject):
    ready = Signal(int, QImage, int)


class DecodeTask(QRunnable):
    def __init__(self, token: int, path: Path, width: int, page: int, thumb: bool) -> None:
        super().__init__()
        self.result = Result()
        self.args = path, width, page, thumb
        self.token = token

    def run(self) -> None:
        try:
            image, pages = decode(*self.args)
        except Exception:
            logger.exception("Could not render local attachment")
            image, pages = QImage(), 0
        self.result.ready.emit(self.token, image, pages)


class Canvas(QLabel):
    rendered = Signal(int)

    def __init__(
        self,
        pool: QThreadPool,
        thumb: bool = False,
        *,
        placeholder_code: str = "",
        colors: Colors | None = None,
        thumb_height: int = 62,
    ) -> None:
        super().__init__()
        self.pool = pool
        self.token = 0
        self.thumb = thumb
        self._placeholder_code = placeholder_code
        self._colors = colors or Colors()
        self._thumb_height = thumb_height
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setObjectName("canvas")
        if thumb:
            self.setFixedHeight(thumb_height)
            self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
            self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

    def load(self, path: Path, width: int = 240, page: int = 0) -> None:
        self.token += 1
        self.setText("加载中…")
        task = DecodeTask(self.token, path, width, page, self.thumb)
        task.result.ready.connect(self.receive, Qt.ConnectionType.QueuedConnection)
        self.pool.start(task, 0 if self.thumb else 1)

    @Slot(int, QImage, int)
    def receive(self, token: int, image: QImage, pages: int) -> None:
        if token != self.token:
            return
        if image.isNull():
            if self.thumb and self._placeholder_code:
                self.setPixmap(mini_placeholder_pixmap(self._placeholder_code, self._colors))
            else:
                self.setText("无法预览")
                self.adjustSize()
        else:
            pixmap = QPixmap.fromImage(image)
            if self.thumb:
                max_w = max(84, self.width() if self.width() > 40 else 116)
                pixmap = pixmap.scaled(
                    max_w,
                    self._thumb_height,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
            self.setPixmap(pixmap)
            if not self.thumb:
                self.resize(pixmap.size())
        self.rendered.emit(pages)


class ProofView(QWidget):
    back = Signal()
    open_file = Signal()

    def __init__(self, pool: QThreadPool) -> None:
        super().__init__()
        self.canvas = Canvas(pool)
        self.canvas.rendered.connect(self.rendered)
        self.heading = QLabel()
        self.heading.setObjectName("title")
        self.heading.setWordWrap(True)
        self.heading.setTextFormat(Qt.TextFormat.PlainText)
        self.path: Path | None = None
        self.page = 0
        self.zoom = 1.0
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(10)
        layout.addWidget(self.heading)
        bar = QHBoxLayout()
        bar.setSpacing(6)
        layout.addLayout(bar)
        self.previous = QPushButton("上一页")
        self.next = QPushButton("下一页")
        self.counter = QLabel()
        self.previous.clicked.connect(lambda: self.turn(-1))
        self.next.clicked.connect(lambda: self.turn(1))
        for widget in (self.previous, self.counter, self.next):
            bar.addWidget(widget)
        bar.addStretch()
        for text, action in (("－", lambda: self.scale(0.8)), ("＋", lambda: self.scale(1.25)),
                             ("打开原件", self.open_file.emit), ("收起 Esc", self.back.emit)):
            btn = QPushButton(text)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _=False, cb=action: cb())
            bar.addWidget(btn)
        self.area = QScrollArea()
        self.area.setWidget(self.canvas)
        self.area.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
        layout.addWidget(self.area)
        self.location = QLabel()
        self.location.setTextFormat(Qt.TextFormat.PlainText)
        self.location.setObjectName("muted")
        self.location.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.location.setWordWrap(True)
        self.location.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        layout.addWidget(self.location)

    def show_file(self, path: Path, title: str) -> None:
        self.heading.setText(title)
        self.location.setText(str(path))
        self.path = path
        self.zoom = 1.0
        self.page = 0
        self.rendered(0)
        self.draw()

    def draw(self) -> None:
        if self.path:
            width = max(240, min(2304, int((self.area.viewport().width() - 18) * self.zoom)))
            self.canvas.load(self.path, width, self.page)
            self.area.verticalScrollBar().setValue(0)
            self.previous.setEnabled(False)
            self.next.setEnabled(False)

    def rendered(self, pages: int) -> None:
        self.previous.setEnabled(self.page > 0)
        self.next.setEnabled(self.page + 1 < pages)
        self.counter.setText(f"{self.page + 1}/{pages}")
        for widget in (self.previous, self.counter, self.next):
            widget.setVisible(pages > 1)

    def turn(self, direction: int) -> None:
        self.page += direction
        self.draw()

    def scale(self, factor: float) -> None:
        self.zoom = min(3.0, max(0.5, self.zoom * factor))
        self.draw()
