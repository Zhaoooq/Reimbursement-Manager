"""Review the originals and the resulting payment certificate side by side."""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QIcon, QImageReader, QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QDialog, QFrame, QHBoxLayout, QLabel, QMenu, QPushButton, QScrollArea,
    QVBoxLayout, QWidget,
)

from reimbursement_manager.domain.payment_merge import MergeGroup
from reimbursement_manager.services.payment_screenshot_merge_service import MergeInputs
from reimbursement_manager.ui.windows.merge_draft import MergeDraft, missing
from reimbursement_manager.ui.windows.merge_preview import MergePreview
from reimbursement_manager.ui.windows.merge_widgets import GroupTab, SourceCard, glyph, icon_label, style, tool
from reimbursement_manager.ui.workbench.dialog_title import DialogTitleBar, dialog_colors


def _divider(*, vertical: bool = False) -> QFrame:
    line = QFrame()
    line.setObjectName("divider")
    if vertical:
        line.setFixedWidth(1)
    else:
        line.setFixedHeight(1)
    return line


def _heading(text: str) -> QLabel:
    label = QLabel(text)
    label.setObjectName("heading")
    return label


def _replace_content(area: QScrollArea) -> QWidget:
    old = area.takeWidget()
    if old is not None:
        old.hide()
        old.deleteLater()
    widget = QWidget()
    area.setWidget(widget)
    return widget


class PaymentMergeDialog(QDialog):
    def __init__(self, inputs: MergeInputs, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("多图拼接")
        self.setObjectName("paymentMerge")
        self.colors = dialog_colors(parent)
        self.setStyleSheet(style(self.colors))
        self.draft = MergeDraft(inputs)
        self.sources = {s.sha256: s for s in (*inputs.orders, *inputs.payments)}
        self.sizes: dict[str, QSize] = {}
        self.thumbs: dict[str, QPixmap] = {}
        for key, source in self.sources.items():
            reader = QImageReader(str(source.path))
            size = self.sizes[key] = reader.size()
            if not size.isEmpty():
                reader.setScaledSize(size.scaled(72, 96, Qt.AspectRatioMode.KeepAspectRatio))
            thumb = QPixmap.fromImage(reader.read())
            thumb.setDevicePixelRatio(2)
            self.thumbs[key] = thumb
        self.preview = MergePreview(self.colors, self.sources, self.sizes)
        self.preview.rendered.connect(self._preview_result)
        self.finished.connect(self.preview.cancel)
        self._errors: set[MergeGroup] = set()
        self._build()
        self._refresh()
        self.resize(QSize(940, 640).boundedTo(self.screen().availableGeometry().size() - QSize(32, 48)))

    def _build(self) -> None:
        c = self.colors
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 4, 16, 14)
        root.setSpacing(12)
        self.caption = DialogTitleBar(self, c)
        self.caption.setFixedHeight(54 + c.extra)
        self.undo_button = tool("undo", "撤销上一步 (Ctrl+Z)", c)
        self.combine_button = tool("combine", "把所有截图合为同一笔付款", c, "合为一组")
        self.pair_button = tool("pair", "按上传顺序拆分成组", c, "按顺序配对")
        self.add_button = tool("add", "添加分组", c, "添加分组")
        for button, action in ((self.undo_button, self.undo), (self.combine_button, self.combine),
                               (self.pair_button, self.pair), (self.add_button, self.add_group)):
            button.clicked.connect(action)
            self.caption.actions.addWidget(button)
        QShortcut(QKeySequence.StandardKey.Undo, self, activated=self.undo)
        self.tabs = QScrollArea()
        self.tabs.setWidgetResizable(True)
        self.tabs.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.tabs.setFixedHeight(42 + c.extra)
        root.addWidget(self.tabs)

        sheet = QFrame()
        sheet.setObjectName("sheet")
        columns = QHBoxLayout(sheet)
        columns.setContentsMargins(1, 1, 1, 1)
        columns.setSpacing(0)
        self.strip = QScrollArea()
        self.strip.setWidgetResizable(True)
        self.strip.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.strip.setFixedWidth(244 + 4 * c.extra)
        columns.addWidget(self.strip)
        columns.addWidget(_divider(vertical=True))
        right = QVBoxLayout()
        right.setSpacing(0)
        tools = QHBoxLayout()
        tools.setContentsMargins(14, 9, 12, 9)
        tools.setSpacing(6)
        tools.addWidget(icon_label("eye", c.ink))
        tools.addWidget(_heading("拼接预览"))
        hint = QLabel("· 点图放大")
        hint.setObjectName("meta")
        tools.addWidget(hint)
        tools.addStretch()
        self.minus = tool("minus", "缩小", c)
        self.plus = tool("add", "放大", c)
        self.fit = tool("fit", "适应窗口", c)
        self.percent = QLabel("100%")
        self.percent.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.percent.setMinimumWidth(45 + c.extra)
        self.minus.clicked.connect(lambda: self.preview.adjust_zoom(-0.2))
        self.plus.clicked.connect(lambda: self.preview.adjust_zoom(0.2))
        self.fit.clicked.connect(self.preview.fit)
        self.preview.zoom_changed.connect(self._zoom_changed)
        for widget in (self.minus, self.percent, self.plus, self.fit):
            tools.addWidget(widget)
        right.addLayout(tools)
        right.addWidget(_divider())
        self.preview.setMinimumSize(320, 235)
        right.addWidget(self.preview, 1)
        columns.addLayout(right, 1)
        root.addWidget(sheet, 1)

        footer = QHBoxLayout()
        self.tick = icon_label("tick", c.good, 18)
        footer.addWidget(self.tick)
        self.ready = QLabel("已配齐")
        footer.addWidget(self.ready)
        self.count = QLabel(f"·  {len(self.sources)} 张截图")
        self.count.setObjectName("meta")
        footer.addWidget(self.count)
        self.problem = QPushButton()
        self.problem.setObjectName("problem")
        self.problem.clicked.connect(self._locate)
        footer.addWidget(self.problem)
        footer.addStretch()
        self.cancel_button = QPushButton("取消")
        self.cancel_button.clicked.connect(self.reject)
        self.generate_button = QPushButton()
        self.generate_button.setObjectName("generate")
        self.generate_button.clicked.connect(self.accept)
        for button in (self.problem, self.cancel_button, self.generate_button):
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setAutoDefault(False)
        footer.addWidget(self.cancel_button)
        footer.addWidget(self.generate_button)
        root.addLayout(footer)

    def _zoom_changed(self, value: int) -> None:
        self.percent.setText(f"{value}%")
        self.minus.setEnabled(value > 20)
        self.plus.setEnabled(value < 240)

    def _refresh(self, focus: str = "") -> None:
        groups = self.draft.groups
        self.undo_button.setEnabled(bool(self.draft.history))
        self.combine_button.setVisible(len(groups) > 1)
        self.pair_button.setVisible(any(len(g.orders) > 1 or len(g.payments) > 1 for g in groups))
        self.tabs.setVisible(len(groups) > 1)
        if len(groups) > 1:
            self._show_tabs()
        self._show_cards(focus)
        self._sync_footer()
        self.preview.load(self.draft.current, focus)

    def _show_tabs(self) -> None:
        widget = _replace_content(self.tabs)
        row = QHBoxLayout(widget)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        self.group_tabs: list[GroupTab] = []
        for i, group in enumerate(self.draft.groups):
            reason = self._problem(group)
            tab = GroupTab(f"第 {i + 1} 组" + (f"  ·  {reason}" if reason else ""))
            tab.setProperty("problem", bool(reason))
            if not reason:
                tab.setIcon(QIcon(glyph("tick", self.colors.good)))
            tab.setChecked(i == self.draft.index)
            tab.clicked.connect(lambda _=False, index=i: self.select_group(index))
            tab.moved.connect(lambda key, index=i: self.move(key, index))
            self.group_tabs.append(tab)
            row.addWidget(tab)
        if missing(self.draft.current) == "空组":
            remove = QPushButton("移除空组")
            remove.setAutoDefault(False)
            remove.clicked.connect(self.remove_empty)
            row.addWidget(remove)
        row.addStretch()
        widget.setMinimumWidth(row.sizeHint().width())
        QTimer.singleShot(0, self, self._reveal_tab)

    def _reveal_tab(self) -> None:
        if len(self.draft.groups) > 1:
            self.tabs.ensureWidgetVisible(self.group_tabs[self.draft.index], 4, 0)

    def _show_cards(self, focus: str) -> None:
        current = self.draft.current
        content = _replace_content(self.strip)
        body = QVBoxLayout(content)
        body.setContentsMargins(10, 14, 10, 14)
        body.setSpacing(7)
        self.cards: dict[str, SourceCard] = {}
        for side, (title, icon, keys) in enumerate((
            ("订单", "order", current.orders), ("支付", "pay", current.payments)
        )):
            if side:
                body.addSpacing(6)
                body.addWidget(_divider())
                body.addSpacing(6)
            heading = QHBoxLayout()
            heading.setContentsMargins(4, 0, 4, 2)
            heading.addWidget(icon_label(icon, self.colors.ink))
            heading.addWidget(_heading(f"{title}截图"))
            number = QLabel(str(len(keys)))
            number.setObjectName("meta")
            heading.addWidget(number)
            heading.addStretch()
            body.addLayout(heading)
            if not keys:
                empty = QLabel(f"缺{title}图")
                empty.setObjectName("missing")
                empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
                body.addWidget(empty)
            for index, key in enumerate(keys):
                card = SourceCard(key, self.sources[key].filename, self.thumbs[key], self.sizes[key],
                                  side, index, len(keys), self.colors)
                card.setProperty("active", key == focus)
                card.reorder.connect(self.reorder)
                card.move_requested.connect(self._move_menu)
                card.zoom_requested.connect(self.preview.focus_source)
                self.cards[key] = card
                body.addWidget(card)
        if len(self.draft.groups) > 1 or self.pair_button.isVisibleTo(self):
            help_text = QLabel("拖动排序，点箭头移组")
            help_text.setObjectName("meta")
            body.addWidget(help_text)
        body.addStretch()
        if focus in self.cards:
            self.strip.ensureWidgetVisible(self.cards[focus])

    def _move_menu(self, key: str) -> None:
        card = self.cards[key]
        menu = QMenu(self)
        targets = {menu.addAction(f"移到第 {i + 1} 组"): i for i in range(len(self.draft.groups))
                   if i != self.draft.index}
        targets[menu.addAction("移到新分组")] = len(self.draft.groups)
        chosen = menu.exec(card.mapToGlobal(card.rect().bottomLeft()))
        if chosen in targets:
            self.move(key, targets[chosen])
        menu.deleteLater()

    def _problem(self, group: MergeGroup) -> str:
        if any(self.thumbs[k].isNull() for k in group.orders + group.payments):
            return "图片无法读取"
        return missing(group) or ("预览失败" if group in self._errors else "")

    def _sync_footer(self) -> None:
        groups = self.draft.groups
        self._invalid = next((i for i, g in enumerate(groups) if self._problem(g)), None)
        ready = self._invalid is None
        for widget in (self.tick, self.ready, self.count):
            widget.setVisible(ready)
        self.problem.setVisible(not ready)
        if self._invalid is not None:
            reason = self._problem(groups[self._invalid])
            self.problem.setText(f"第 {self._invalid + 1} 组 · {reason}  ›")
        self.generate_button.setText(f"生成 {len(groups)} 张凭证" if ready else "生成凭证")
        self.generate_button.setEnabled(ready)

    def _preview_result(self, error: str) -> None:
        group = self.draft.current
        if error:
            self._errors.add(group)
        elif group not in self._errors:
            return
        else:
            self._errors.remove(group)
        if len(self.draft.groups) > 1:
            self._show_tabs()
        self._sync_footer()

    def _locate(self) -> None:
        if self._invalid is not None:
            self.select_group(self._invalid)

    def select_group(self, index: int) -> None:
        self.draft.index = index
        self._refresh()

    def move(self, key: str, target: int) -> None:
        self.draft.move(key, target)
        self._refresh(key)

    def reorder(self, key: str, position: int) -> None:
        self.draft.move(key, self.draft.index, position)
        self._refresh(key)

    def undo(self) -> None:
        if self.draft.history:
            self.draft.undo()
            self._refresh()

    def pair(self) -> None:
        self.draft.pair()
        self._refresh()

    def combine(self) -> None:
        self.draft.combine()
        self._refresh()

    def add_group(self) -> None:
        self.draft.add()
        self._refresh()

    def remove_empty(self) -> None:
        self.draft.remove_empty()
        self._refresh()

    def selected_groups(self) -> list[MergeGroup]:
        return list(self.draft.groups)

    def accept(self) -> None:
        if self._invalid is None:
            super().accept()
        else:
            self._locate()
