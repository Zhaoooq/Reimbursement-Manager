from __future__ import annotations

from itertools import zip_longest

from PySide6.QtCore import QMimeData, QPoint, QSize, Qt
from PySide6.QtGui import QDrag, QDragEnterEvent, QDragMoveEvent, QDropEvent, QIcon, QImageReader, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView, QDialog, QDialogButtonBox, QGroupBox, QHBoxLayout, QLabel,
    QListWidget, QListWidgetItem, QMenu, QMessageBox, QPushButton, QScrollArea,
    QVBoxLayout, QWidget,
)

from reimbursement_manager.domain.payment_merge import MergeGroup
from reimbursement_manager.services.image_merge_service import ImageMergeError, ImageMergeService
from reimbursement_manager.services.payment_screenshot_merge_service import MergeInputs


class _ScreenshotList(QListWidget):
    def __init__(self, side: int, dialog: PaymentMergeDialog) -> None:
        super().__init__()
        self.side = side
        self.dialog = dialog
        self.setDragDropMode(QAbstractItemView.DragDropMode.DragDrop)
        self.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.setIconSize(QSize(64, 58))
        self.setMinimumHeight(84)
        self.setMaximumHeight(220)
        self.setAlternatingRowColors(True)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self._move_menu)

    def keys(self) -> tuple[str, ...]:
        return tuple(self.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.count()))

    def startDrag(self, supported_actions: Qt.DropAction) -> None:
        item = self.currentItem()
        if item is None:
            return
        drag = QDrag(self)
        mime = QMimeData()
        mime.setData("application/x-rm-screenshot", b"1")
        drag.setMimeData(mime)
        drag.setPixmap(item.icon().pixmap(self.iconSize()))
        drag.exec(Qt.DropAction.MoveAction)

    def _accept_source(self, event: QDragEnterEvent | QDragMoveEvent | QDropEvent) -> bool:
        source = event.source()
        if isinstance(source, _ScreenshotList) and source.side == self.side and source.dialog is self.dialog:
            event.setDropAction(Qt.DropAction.MoveAction)
            event.accept()
            return True
        event.ignore()
        return False

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        self._accept_source(event)

    def dragMoveEvent(self, event: QDragMoveEvent) -> None:
        self._accept_source(event)

    def dropEvent(self, event: QDropEvent) -> None:
        if self._accept_source(event):
            position = event.position().toPoint()
            target = self.itemAt(position)
            index = self.count() if target is None else self.row(target) + int(
                position.y() > self.visualItemRect(target).center().y()
            )
            source = event.source()
            source.move_current(self, index)

    def move_current(self, target: _ScreenshotList, index: int) -> None:
        row = self.currentRow()
        if row < 0:
            return
        if target is self and index > row:
            index -= 1
        item = self.takeItem(row)
        target.insertItem(index, item)
        target.setCurrentItem(item)

    def _move_menu(self, position: QPoint) -> None:
        item = self.itemAt(position)
        if item is None:
            return
        self.setCurrentItem(item)
        menu = QMenu(self)
        up = menu.addAction("上移")
        down = menu.addAction("下移")
        row = self.row(item)
        up.setEnabled(row > 0)
        down.setEnabled(row < self.count() - 1)
        targets = {
            menu.addAction(f"移到第 {i} 组"): columns[self.side]
            for i, columns in enumerate(self.dialog.columns, 1) if columns[self.side] is not self
        }
        selected = menu.exec(self.viewport().mapToGlobal(position))
        if selected is up:
            self.move_current(self, row - 1)
        elif selected is down:
            self.move_current(self, row + 2)
        elif selected in targets:
            self.move_current(targets[selected], targets[selected].count())


class PaymentMergeDialog(QDialog):
    def __init__(self, inputs: MergeInputs, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("多图拼接")
        self.resize(720, 580)
        self.inputs = inputs
        self.sources = {s.sha256: s for s in (*inputs.orders, *inputs.payments)}
        self.icons: dict[str, QIcon] = {}
        self.columns: list[tuple[_ScreenshotList, _ScreenshotList]] = []
        layout = QVBoxLayout(self)
        buttons = QHBoxLayout()
        for title, callback in (("同一笔付款", self.combine), ("按上传顺序配对", self.pair),
                                ("添加分组", self.add_group)):
            button = QPushButton(title)
            button.clicked.connect(callback)
            buttons.addWidget(button)
        layout.addLayout(buttons)
        hint = QLabel("请核对每组的订单和支付截图。可拖动截图调整顺序或分组，也可右键移动。")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        layout.addWidget(self.scroll, 1)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")
        self.generate_button = self.buttons.addButton("生成全部凭证", QDialogButtonBox.ButtonRole.AcceptRole)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)

        groups = list(inputs.saved_groups)
        assigned = {key for group in groups for key in (*group.orders, *group.payments)}
        all_images = inputs.combined_group()
        remaining = MergeGroup(tuple(k for k in all_images.orders if k not in assigned),
                               tuple(k for k in all_images.payments if k not in assigned))
        if remaining.orders or remaining.payments:
            if len(groups) == 1 and min(len(inputs.orders), len(inputs.payments)) == 1:
                saved = groups[0]
                groups[0] = MergeGroup(saved.orders + remaining.orders, saved.payments + remaining.payments)
            else:
                groups.append(remaining)
        self._show_groups(groups)

    def combine(self) -> None:
        self._show_groups([self.inputs.combined_group()])

    def pair(self) -> None:
        all_images = self.inputs.combined_group()
        self._show_groups([
            MergeGroup((order,) if order else (), (payment,) if payment else ())
            for order, payment in zip_longest(all_images.orders, all_images.payments)
        ])

    def add_group(self) -> None:
        box = self._append_group(MergeGroup((), ()))
        self.scroll.ensureWidgetVisible(box)

    def _show_groups(self, groups: list[MergeGroup]) -> None:
        container = QWidget()
        self.groups_layout = QVBoxLayout(container)
        self.groups_layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.columns.clear()
        for group in groups:
            self._append_group(group)
        self.scroll.setWidget(container)

    def _append_group(self, group: MergeGroup) -> QGroupBox:
        index = len(self.columns) + 1
        box = QGroupBox(f"第 {index} 组")
        layout = QHBoxLayout(box)
        columns = (_ScreenshotList(0, self), _ScreenshotList(1, self))
        self.columns.append(columns)
        for widget, title, keys in zip(columns, ("订单截图", "支付截图"), (group.orders, group.payments)):
            lane = QVBoxLayout()
            lane.addWidget(QLabel(title))
            lane.addWidget(widget)
            layout.addLayout(lane, 1)
            for key in keys:
                if key not in self.sources:
                    continue
                source = self.sources[key]
                if key not in self.icons:
                    reader = QImageReader(str(source.path))
                    size = reader.size()
                    if not size.isEmpty():
                        reader.setScaledSize(size.scaled(widget.iconSize(), Qt.AspectRatioMode.KeepAspectRatio))
                    self.icons[key] = QIcon(QPixmap.fromImage(reader.read()))
                item = QListWidgetItem(self.icons[key], source.filename, widget)
                item.setToolTip(source.filename)
                item.setData(Qt.ItemDataRole.UserRole, key)
        preview = QPushButton("预览")
        preview.clicked.connect(lambda: self._preview(index))
        layout.addWidget(preview)
        self.groups_layout.addWidget(box)
        return box

    def selected_groups(self) -> list[MergeGroup]:
        return [MergeGroup(left.keys(), right.keys()) for left, right in self.columns
                if left.count() or right.count()]

    def accept(self) -> None:
        for i, (left, right) in enumerate(self.columns, 1):
            if bool(left.count()) != bool(right.count()):
                QMessageBox.information(self, "请调整分组", f"第 {i} 组需要同时包含订单截图和支付截图。")
                return
        if self.selected_groups():
            super().accept()

    def _preview(self, index: int) -> None:
        left, right = self.columns[index - 1]
        limit = self.screen().availableGeometry().size() * 0.75
        try:
            image = ImageMergeService.render_columns(
                [self.sources[k].path for k in left.keys()],
                [self.sources[k].path for k in right.keys()], limit,
            )
        except ImageMergeError as error:
            QMessageBox.information(self, "无法预览", str(error))
            return
        preview = QDialog(self)
        preview.setWindowTitle(f"第 {index} 组 · 拼接预览")
        layout = QVBoxLayout(preview)
        label = QLabel()
        label.setPixmap(QPixmap.fromImage(image))
        layout.addWidget(label)
        preview.exec()
