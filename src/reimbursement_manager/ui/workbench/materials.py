from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, QThreadPool, Signal
from PySide6.QtGui import QDragEnterEvent, QDragLeaveEvent, QDropEvent
from PySide6.QtWidgets import (
    QFrame, QGridLayout, QHBoxLayout, QMenu, QPushButton, QSizePolicy, QVBoxLayout, QWidget,
)

from reimbursement_manager.database.models import Attachment, Item
from reimbursement_manager.domain import AttachmentHealth
from reimbursement_manager.services.workbench_service import Row, WorkbenchService
from reimbursement_manager.services.submission_readiness_service import supports_payment_merge
from reimbursement_manager.ui.workbench.editor import button, label
from reimbursement_manager.ui.workbench.media import Canvas


class MaterialTile(QFrame):
    dropped = Signal(int, int, list)
    pick = Signal(int, int)
    view = Signal(int, int)
    action = Signal(int, int, str)

    def __init__(self, item_id: int, kind: int, title: str, required: bool,
                 records: list[Attachment], services: WorkbenchService,
                 pool: QThreadPool, *, derived: bool = False) -> None:
        super().__init__()
        self.item_id, self.kind = item_id, kind
        self.setObjectName("slot")
        self.setMinimumWidth(80)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.setAcceptDrops(not derived)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 5, 8, 8)
        layout.setSpacing(4)
        line = QHBoxLayout()
        title_label = label(title if required else title + " · 可选")
        title_label.setToolTip(title_label.text())
        title_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        line.addWidget(title_label, 1)
        if not derived:
            add = button("＋", "link")
            add.setToolTip("添加" + title)
            add.setAccessibleName("添加" + title)
            add.clicked.connect(lambda: self.pick.emit(item_id, kind))
            line.addWidget(add)
        layout.addLayout(line)
        if not records:
            empty = button("＋  添加" if required else "＋", "tile")
            empty.setFixedHeight(84)
            empty.setToolTip("点击选择，也可拖入或按 Ctrl+V 粘贴")
            empty.setAccessibleName("添加" + title)
            empty.clicked.connect(lambda: self.pick.emit(item_id, kind))
            layout.addWidget(empty)
        for index, entry in enumerate(records, 1):
            missing = entry.health == AttachmentHealth.MISSING
            view = QPushButton()
            view.setObjectName("tile")
            view.setFixedHeight(84)
            caption = f"{title} {index}/{len(records)}" if len(records) > 1 else title
            view.setAccessibleName("预览" + caption)
            view.setCursor(Qt.CursorShape.PointingHandCursor)
            if missing:
                location = entry.relative_path
                view.setText("文件缺失")
                view.setEnabled(False)
            else:
                path = services.storage.resolve_relative_path(entry.relative_path)
                location = str(path)
                canvas = Canvas(pool, thumb=True)
                inner = QVBoxLayout(view)
                inner.setContentsMargins(0, 0, 0, 0)
                inner.addWidget(canvas)
                canvas.load(path)
                view.clicked.connect(lambda _=False, a=entry.id: self.view.emit(item_id, a))
            details = f"{entry.file_extension.lstrip('.').upper()} · {entry.original_filename}\n{location}"
            view.setToolTip(details)
            layout.addWidget(view)
            single = len(records) == 1
            actions = button("···" if single else f"{index}/{len(records)}  ···", "fileMenu")
            actions.setAccessibleName(caption + "附件操作")
            actions.setToolTip("打开原件、打开所在目录或移除附件\n" + details)
            menu = QMenu(actions)
            for text in ("打开原件", "打开所在目录", "移除附件"):
                menu.addAction(text)
            menu.triggered.connect(lambda action, a=entry.id: self.action.emit(item_id, a, action.text()))
            actions.setMenu(menu)
            if single:
                line.addWidget(actions)
            else:
                layout.addWidget(actions, 0, Qt.AlignmentFlag.AlignRight)
        layout.addStretch()

    def mark(self, enabled: bool) -> None:
        self.setProperty("over", enabled)
        self.style().unpolish(self)
        self.style().polish(self)
        self.update()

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

    def __init__(self, services: WorkbenchService, pool: QThreadPool) -> None:
        super().__init__()
        self.services, self.pool = services, pool
        self.box = QVBoxLayout(self)
        self.box.setContentsMargins(0, 0, 0, 0)
        self.content = QWidget()
        self.box.addWidget(self.content)
        self.first_id: int | None = None
        self.paths: list[str] = []
        self.file_state = self.services.file_state([])

    def bind(self, item: Item, row: Row, preferred: int | None = None) -> None:
        self.pool.clear()
        self.box.removeWidget(self.content)
        self.content.hide()
        self.content.deleteLater()
        self.content = QWidget()
        self.box.addWidget(self.content)
        layout = QVBoxLayout(self.content)
        layout.setContentsMargins(0, 0, 0, 0)
        records = self.services.attachments.list_attachments(item.id)
        self.paths = [a.relative_path for a in records]
        self.file_state = self.services.file_state(self.paths)
        valid = [a.id for a in records if a.health == AttachmentHealth.OK and not a.is_derived]
        self.first_id = preferred if preferred in valid else next(iter(valid), None)
        heading = QHBoxLayout()
        heading.addWidget(label("报销材料", "section"))
        heading.addStretch()
        heading.addWidget(label(f"缺 {len(row.missing)} 项" if row.missing else "原件齐备",
                                "error" if row.missing else "okay"))
        layout.addLayout(heading)

        def grid() -> QGridLayout:
            tiles = QGridLayout()
            tiles.setColumnStretch(0, 1)
            tiles.setColumnStretch(1, 1)
            tiles.setSpacing(8)
            layout.addLayout(tiles)
            return tiles

        def add(tiles: QGridLayout, index: int, kind: int, title: str, required: bool,
                entries: list[Attachment], derived: bool = False) -> None:
            tile = MaterialTile(item.id, kind, title, required, entries,
                                self.services, self.pool, derived=derived)
            tile.view.connect(self.view)
            tile.action.connect(self.action)
            tile.pick.connect(self.pick)
            tile.dropped.connect(self.dropped)
            tiles.addWidget(tile, index // 2, index % 2)

        codes = ("order_screenshot", "payment_screenshot")
        merged = supports_payment_merge(item.requirements)
        ordinary = [r for r in item.requirements if not merged or r.material_type.code not in codes]
        main = grid()
        for index, req in enumerate(ordinary):
            add(main, index, req.material_type_id, req.material_type.name, req.required,
                [a for a in records if a.material_type_id == req.material_type_id and not a.is_derived])
        active: set[int] = set()
        if merged:
            head = QHBoxLayout()
            head.addWidget(label("支付凭证", "section"))
            head.addStretch()
            merge = button("分组与预览  ›", "link")
            merge.clicked.connect(self.merge)
            head.addWidget(merge)
            layout.addLayout(head)
            pair = grid()
            for index, code in enumerate(codes):
                req = next(r for r in item.requirements if r.material_type.code == code)
                add(pair, index, req.material_type_id, req.material_type.name, True,
                    [a for a in records if a.material_type_id == req.material_type_id and not a.is_derived])
            results = self.services.merge.current_results(item, records)
            active = {a.id for a in results if a}
            if not all(results):
                reason = next((s for s in row.final_missing if "合并支付截图" in s), "")
                msg = "两侧各一张 JPG / PNG 时自动拼接"
                if any(a.is_derived for a in records) or not row.missing:
                    msg = reason + " · 请核对分组"
                note = label(msg, "error" if any(a.is_derived for a in records) else "muted")
                note.setWordWrap(True)
                layout.addWidget(note)
            for index, entry in enumerate(results, 1):
                if entry:
                    preview = button(f"查看合成凭证  ·  第 {index} 组  ↗")
                    preview.clicked.connect(lambda _=False, a=entry.id: self.view.emit(item.id, a))
                    preview.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
                    preview.customContextMenuRequested.connect(
                        lambda _, a=entry.id: self.action.emit(item.id, a, "移除附件"))
                    layout.addWidget(preview)
        types = {r.material_type_id for r in item.requirements}
        history = [a for a in records if (a.is_derived and a.id not in active)
                   or (not a.is_derived and a.material_type_id not in types)]
        if history:
            toggle = button(f"历史凭证与清单外附件  ·  {len(history)}  ›", "link")
            layout.addWidget(toggle)
            old = QWidget()
            older = QGridLayout(old)
            older.setContentsMargins(0, 0, 0, 0)
            for i, a in enumerate(history):
                add(older, i, a.material_type_id, "历史图" if a.is_derived else "原附件", False, [a], True)
            old.hide()
            layout.addWidget(old)
            toggle.clicked.connect(lambda: old.setVisible(old.isHidden()))
