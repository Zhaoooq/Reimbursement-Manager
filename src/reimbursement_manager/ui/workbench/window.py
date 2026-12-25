"""Three-pane, ID-bound desktop view. Navigation commits the old editor first."""
from __future__ import annotations

from collections.abc import Callable
import logging
from pathlib import Path
from typing import Any

from PySide6.QtCore import QByteArray, QEvent, QObject, QSettings, Qt, QThreadPool, QTimer
from PySide6.QtGui import QCloseEvent, QDragEnterEvent, QDropEvent, QKeyEvent, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication, QFileDialog, QFrame, QHBoxLayout, QLineEdit, QMainWindow,
    QMessageBox, QScrollArea, QSizePolicy, QSplitter, QStackedWidget, QTextEdit, QVBoxLayout,
    QWidget,
)

from reimbursement_manager.services.invoice_service import read_invoice
from reimbursement_manager.services.workbench_service import ImportResult, Row, WorkbenchService
from reimbursement_manager.ui.windows.update_dialog import UpdateContext, UpdateController
from reimbursement_manager.ui.workbench import windows_frame
from reimbursement_manager.ui.workbench.chrome import Colors, FontSize
from reimbursement_manager.ui.workbench.commands import Commands
from reimbursement_manager.ui.workbench.editor import Editor, button, label, money
from reimbursement_manager.ui.workbench.library import ALL, PENDING, Library
from reimbursement_manager.ui.workbench.listing import item_status, matches_search, style
from reimbursement_manager.ui.workbench.materials import Materials
from reimbursement_manager.ui.workbench.media import ProofView
from reimbursement_manager.ui.workbench.settings_dialog import (
    SECTION_OVERVIEW, SECTION_SETTINGS, SettingsDialog,
)

logger = logging.getLogger(__name__)


class Workbench(QMainWindow):
    def __init__(
        self,
        services: WorkbenchService,
        config_dir: Path,
        management: Callable[[], QMainWindow] | None = None,
        *,
        update_context: UpdateContext | None = None,
        trial: bool = False,
    ) -> None:
        super().__init__()
        self.services = services
        self.management = management
        self._trial = trial
        self._active_settings_dialog: SettingsDialog | None = None
        self.settings = QSettings(str(config_dir / "baogo.ini"), QSettings.Format.IniFormat)
        self.setWindowTitle("BaoGo")
        self.setAcceptDrops(True)
        self.scope = ALL
        self.current_id: int | None = None
        self.completed_id: int | None = None
        self._search = ""
        self.creating = False
        self.undo_record: ImportResult | None = None
        self.rows: dict[int, Row] = {}
        self.default_template: int | None = None
        self.preview_sizes: list[int] = []
        self.invoice_queue: list[Path] = []
        self.busy = False
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(3)
        self.lib = Library()
        self.commands = Commands(self)
        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter.setChildrenCollapsible(False)
        self.splitter.setHandleWidth(2)
        self.splitter.addWidget(self.lib.rail)
        self.splitter.addWidget(self.lib.middle)
        self.setup_right()
        central = QWidget()
        stack = QVBoxLayout(central)
        stack.setContentsMargins(0, 0, 0, 0)
        stack.setSpacing(0)
        stack.addWidget(self.lib.bar)
        stack.addWidget(self.splitter, 1)
        self.setCentralWidget(central)
        self.lib.bar.align_panes(self.lib.rail, self.right)
        self.splitter.setStretchFactor(0, 0)
        self.splitter.setStretchFactor(1, 1)
        self.splitter.setStretchFactor(2, 0)
        screen = self.screen().availableGeometry()
        self.resize(min(1320, screen.width() - 16), min(840, screen.height() - 44))
        self.setMinimumSize(780, 490)
        saved = self.settings.value("columns")
        self.splitter.setSizes([int(i) for i in saved] if isinstance(saved, list) and len(saved) == 3
                               else [196, 560, 324])
        self.dark = self.settings.value("dark", False, type=bool)
        self.font_size = FontSize.from_setting(self.settings.value("fontSize", "standard"))
        self.apply_style()
        self.bind_signals()
        self.lib.overview_button.setChecked(self.settings.value("overviewExpanded", True, type=bool))
        self.reload(ALL)
        self.lib.list.setFocus()
        self.watch = QTimer(self)
        self.watch.timeout.connect(lambda: self.run(self.check_files))
        self.watch.start(1800)
        self.updates = (
            UpdateController(update_context, self, dialog_owner=self._update_owner)
            if update_context is not None and not trial else None
        )
        if QApplication.platformName() == "windows":
            windows_frame.extend_title_bar(self)

    def nativeEvent(self, event_type: QByteArray, message: int) -> object:
        if event_type == b"windows_generic_MSG":
            result = windows_frame.handle_message(self.lib.bar, int(message))
            if result is not None:
                return True, result
        return super().nativeEvent(event_type, message)

    def check_files(self) -> None:
        if (not self.current_id or self.busy or not self.isVisible()
                or QApplication.activeModalWidget() or not self.materials.paths):
            return
        if self.services.file_state(self.materials.paths) != self.materials.file_state:
            self.collapse()
            self.refresh_item(self.current_id)
            self.notice(f"{self.rows[self.current_id].item.name} · 归档文件已变化，请核对")

    def setup_right(self) -> None:
        self.right = QFrame()
        self.right.setObjectName("right")
        self.right.setMinimumWidth(305)
        right = QVBoxLayout(self.right)
        right.setContentsMargins(0, 0, 0, 0)
        right.setSpacing(0)
        self.pages = QStackedWidget()
        right.addWidget(self.pages, 1)
        self.blank = QWidget()
        blank = QVBoxLayout(self.blank)
        blank.addStretch()
        blank.addWidget(label("选择物品以查看附件", "muted"), 0, Qt.AlignmentFlag.AlignCenter)
        blank.addStretch()
        self.pages.addWidget(self.blank)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.pages.addWidget(self.scroll)
        self.proof = ProofView(self.pool)
        self.pages.addWidget(self.proof)
        content = QWidget()
        content.setMinimumWidth(0)
        self.scroll.setWidget(content)
        body = QVBoxLayout(content)
        body.setContentsMargins(18, 18, 18, 22)
        body.setSpacing(18)
        self.editor = Editor()
        body.addWidget(self.editor)
        self.materials = Materials(self.services, self.pool)
        body.addWidget(self.materials)
        body.addStretch()
        self.feedback = QWidget()
        msg = QHBoxLayout(self.feedback)
        msg.setContentsMargins(12, 6, 12, 10)
        msg.setSpacing(6)
        self.message = label("", "hint")
        self.message.setWordWrap(True)
        self.message.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.message.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.undo_button = button("撤销", "ghostBtn")
        self.finish = button("完成核对", "ghostBtn")
        self.finish.clicked.connect(lambda: self.switch(PENDING))
        close = button("×", "link")
        close.clicked.connect(self.feedback.hide)
        msg.addWidget(self.message, 1)
        msg.addWidget(self.undo_button)
        msg.addWidget(self.finish)
        msg.addWidget(close)
        right.addWidget(self.feedback)
        self.feedback.hide()
        self.splitter.addWidget(self.right)

    def apply_style(self) -> None:
        colors = Colors.themed(self.dark, self.font_size)
        self.setStyleSheet(style(colors))
        self.lib.apply_colors(colors)
        self.editor.apply_colors(colors)
        self.materials.set_colors(colors)

    def set_font_size(self, size: FontSize) -> None:
        if self.font_size == size:
            return
        self.font_size = size
        self.settings.setValue("fontSize", size.value)
        self.apply_style()
        dialog = self._active_settings_dialog
        if dialog is not None and dialog.font_size != size:
            dialog.set_font_size(size)

    def set_dark(self, dark: bool) -> None:
        if self.dark == dark:
            return
        self.dark = dark
        self.apply_style()
        self.settings.setValue("dark", self.dark)
        if self._active_settings_dialog is not None and self._active_settings_dialog.dark != dark:
            self._active_settings_dialog.apply_theme(dark)

    def toggle_theme(self) -> None:
        self.set_dark(not self.dark)

    def bind_signals(self) -> None:
        self.lib.scope_changed.connect(self.switch)
        self.lib.selected.connect(self.choose)
        self.lib.search.textChanged.connect(self.filter)
        self.lib.filter_requested.connect(lambda scope: self.switch(scope, keep_search=True))
        self.lib.overview_button.toggled.connect(
            lambda expanded: self.settings.setValue("overviewExpanded", expanded)
        )
        self.lib.theme.clicked.connect(self.toggle_theme)
        self.lib.create_requested.connect(lambda: self.begin())
        self.lib.import_pdf_requested.connect(lambda: self.run(self.choose_pdf))
        self.lib.admin.connect(self.manage)
        self.editor.commit.connect(lambda: self.flush(explicit=True))
        self.editor.continued.connect(self.continue_entry)
        self.editor.cancel.connect(self.cancel)
        self.editor.invoice_preview.connect(self.preview_invoice)
        self.editor.move_requested.connect(lambda: self.run(self.commands.move_item))
        self.proof.back.connect(self.collapse)
        self.lib.list.invoices.connect(lambda paths: self.run(self.invoices, paths))
        expand = QShortcut(QKeySequence(Qt.Key.Key_Space), self.lib.list)
        expand.setContext(Qt.ShortcutContext.WidgetShortcut)
        expand.activated.connect(self.preview_first)
        self.lib.export.connect(lambda bid: self.run(self.commands.export, bid))
        self.materials.dropped.connect(self.attach)
        self.materials.pick.connect(self.pick)
        self.materials.view.connect(self.preview)
        self.materials.action.connect(lambda *args: self.run(self.commands.attachment, *args))
        self.materials.merge.connect(lambda: self.run(self.commands.merge))
        self.materials.require_warehouse.connect(lambda: self.editor._quick_receipt("required"))
        for control, action in (
            (self.lib.add_batch, self.commands.new_batch),
            (self.editor.more, self.commands.item_menu),
            (self.lib.options, self.commands.batch_menu),
            (self.undo_button, self.undo),
        ):
            control.clicked.connect(lambda _=False, callback=action: self.run(callback))
        self.proof.open_file.connect(lambda: self.run(self.open_preview))
        QApplication.instance().focusChanged.connect(self.focus_changed)
        for control in [*self.editor.findChildren(QLineEdit), self.editor.notes]:
            control.installEventFilter(self)

    def eventFilter(self, target: QObject, event: QEvent) -> bool:
        if (isinstance(event, QKeyEvent) and event.type() == QEvent.Type.KeyPress
                and event.matches(QKeySequence.StandardKey.Paste) and self.current_id):
            mime = QApplication.clipboard().mimeData()
            if mime and (mime.hasImage() or mime.hasUrls() and any(u.isLocalFile() for u in mime.urls())):
                self.run(self.commands.paste)
                return True
        return super().eventFilter(target, event)

    def run(self, callback: Callable[..., Any], *args: Any) -> None:
        try:
            callback(*args)
        except Exception as error:
            logger.exception("Workbench command failed")
            QMessageBox.warning(self, "操作未完成", str(error) or "请检查文件或数据后重试。")

    def notice(self, text: str, undo: ImportResult | None = None) -> None:
        self.undo_record = undo
        self.message.setText(text)
        self.message.setToolTip(text)
        self.undo_button.setVisible(bool(undo))
        self.finish.setVisible(bool(undo and self.scope == PENDING and not self.rows[undo.item_id].pending))
        self.feedback.show()

    def reload(self, scope: int, selected: int | None = None) -> None:
        self.collapse()
        self.creating = False
        self.invoice_queue.clear()
        self.batches = {b.id: b for b in self.services.batches.list_batches()}
        self.templates = self.services.templates.list_templates()
        self.rows = self.services.list_rows()
        self.scope = scope if scope in (ALL, PENDING) or scope in self.batches else next(
            reversed(self.batches), ALL)
        self.current_id = selected if selected in self.rows else None
        self._set_search("")
        self.rebuild()

    def render_rows(self) -> list[int]:
        return self.lib.render(self.scope, self.current_id, self.rows, self.batches, self.completed_id)

    def rebuild(self) -> None:
        self.completed_id = None
        visible = self.render_rows()
        if self.current_id not in visible:
            self.current_id = next(iter(visible), None)
            self.render_rows()
        self.bind_current()

    def bind_current(self) -> None:
        self.collapse()
        self.feedback.hide()
        self.undo_record = None
        self.creating = False
        if self.current_id is None:
            self.pages.setCurrentWidget(self.blank)
            return
        item = self.services.items.get_item(self.current_id)
        row = self.services.row(item)
        previous = self.rows[item.id]
        self.rows[item.id] = row
        if (previous.missing != row.missing or previous.final_missing != row.final_missing
                or previous.item.status != item.status or previous.item.batch_id != item.batch_id
                or previous.item.total_amount_cents != item.total_amount_cents
                or item_status(previous) != item_status(row)):
            self.render_rows()
        self.pages.setCurrentWidget(self.scroll)
        self.editor.bind(item, item.batch_id, item.batch.name + "   ·   " + item_status(row), self.templates)
        self.materials.show()
        self.materials.bind(item, row)
        self.scroll.verticalScrollBar().setValue(0)

    def focus_changed(self, old: QWidget | None, new: QWidget | None) -> None:
        # Opening appearance settings must not save or close the current draft.
        if new is self.lib.settings_btn or self._active_settings_dialog is not None:
            return
        if (not self.busy and old and new and self.editor.isAncestorOf(old)
                and not self.right.isAncestorOf(new) and self.isAncestorOf(new)
                and not self.creating):
            key = self.current_id
            if self.editor.dirty:
                QTimer.singleShot(0, self, lambda: self.flush() if key == self.current_id else None)
            elif self.editor.editing:
                QTimer.singleShot(0, self, lambda: self.editor.set_editing(False) if key == self.current_id and not self.editor.dirty else None)

    def flush(self, *, explicit: bool = False) -> bool:
        """Do not let callbacks from an earlier editor commit into a new selection."""
        if self.busy:
            return False
        if not self.editor.dirty and not (explicit and self.creating):
            if explicit and self.editor.editing and not self.creating:
                self.editor.set_editing(False)
            return True
        if self.creating and not explicit:
            self.editor.invalid("请先确认保存新物品，或取消录入。")
            return False
        if not self.creating and (not self.editor.item or self.editor.item.id != self.current_id):
            return False
        self.busy = True
        try:
            draft = self.editor.draft()
            item = self.services.save(draft, self.editor.item, self.editor.batch_id, self.editor.invoice)
            self.default_template = item.template_id
            self.creating = False
            self.current_id = item.id
            self.refresh_item(item.id)
            self.editor.bind(item, item.batch_id, item.batch.name + "   ·   " + item_status(self.rows[item.id]), self.templates)
            self.editor.status.setText("已保存")
            if self.invoice_queue:
                self.begin(self.invoice_queue.pop(0))
            return True
        except Exception as error:
            logger.warning("Could not save draft", exc_info=True)
            self.editor.invalid(str(error))
            self.scroll.ensureWidgetVisible(self.editor.error)
            return False
        finally:
            self.busy = False

    def switch(self, scope: int, *, keep_search: bool = False) -> bool:
        if not self.flush():
            self.render_rows()
            return False
        self.scope = scope
        if not keep_search:
            self.current_id = None
            self._set_search("")
        self.rebuild()
        return True

    def choose(self, item_id: int) -> None:
        if item_id == self.current_id:
            return
        if not self.flush():
            self.render_rows()
            return
        self.current_id = item_id
        self.completed_id = None
        self.bind_current()
        self.render_rows()

    def _set_search(self, text: str) -> None:
        # Let QLineEdit receive its own textChanged signal to update the clear button.
        self._search = text
        if self.lib.search.text() != text:
            self.lib.search.setText(text)

    def filter(self, query: str) -> None:
        if query == self._search:
            return
        if not self.flush():
            self._set_search(self._search)
            self.render_rows()
            return
        self._set_search(query)
        self.rebuild()

    def begin(self, invoice: Path | None = None) -> None:
        if not self.lib.can_create or (not self.busy and not self.flush()):
            return
        self.collapse()
        self.current_id = None
        self.creating = True
        self.feedback.hide()
        self.undo_record = None
        self._set_search("")
        self.render_rows()
        self.pages.setCurrentWidget(self.scroll)
        self.materials.hide()
        self.editor.bind(None, self.scope, self.batches[self.scope].name, self.templates,
                         default_template=self.default_template, invoice=invoice,
                         hints=read_invoice(invoice) if invoice else None)
        self.scroll.verticalScrollBar().setValue(0)
        self.editor.name.setFocus()
        self.editor.name.selectAll()

    def continue_entry(self) -> None:
        if self.creating and self.flush(explicit=True):
            self.begin()

    def cancel(self) -> None:
        if self.invoice_queue and not self.commands.confirm("取消录入", "同时取消其余未归档的发票？"):
            return
        self.invoice_queue.clear()
        self.editor.dirty = False
        self.rebuild()

    def _track_completion(self, row: Row) -> None:
        """Hold only the current item when it actually leaves the pending set."""
        if self.scope > 0 or row.item.id != self.current_id:
            return
        old = self.rows.get(row.item.id)
        if row.pending:
            self.completed_id = None
        elif old and old.pending:
            self.completed_id = row.item.id

    def refresh_item(self, item_id: int, preferred: int | None = None) -> None:
        item = self.services.items.get_item(item_id)
        row = self.services.row(item)
        self._track_completion(row)
        self.rows[item_id] = row
        if self.current_id == item_id and self.lib.search.text():
            query = self.lib.search.text().strip().casefold()
            if not matches_search(row, item.batch.name, query):
                self._set_search("")
        self.render_rows()
        if self.current_id == item_id:
            self.materials.show()
            self.materials.bind(item, row, preferred)

    def attach(self, item_id: int, kind: int, sources: list[Path | bytes]) -> None:
        if item_id != self.current_id or self.creating or not self.flush():
            return
        self.run(self.do_attach, item_id, kind, sources)

    def do_attach(self, item_id: int, kind: int, sources: list[Path | bytes]) -> None:
        result = self.services.attach(item_id, kind, sources)
        self.refresh_item(item_id, result.focus_id)
        row = self.rows[item_id]
        text = "已补齐" if not row.pending and not row.missing and not row.final_missing else "已添加附件"
        if not result.added:
            text = "未添加"
        self.notice(f"{row.item.name} · {text}" + (" · " + "，".join(result.messages) if result.messages else ""),
                    result if result.added else None)

    def undo(self) -> None:
        record = self.undo_record
        if not record or record.item_id != self.current_id or not self.flush():
            return
        self.services.undo(record)
        self.collapse()
        self.refresh_item(record.item_id)
        self.notice(f"{self.rows[record.item_id].item.name} · 已撤销本次添加")

    def pick(self, item_id: int, kind: int) -> None:
        if item_id != self.current_id or not self.flush():
            return
        paths, _ = QFileDialog.getOpenFileNames(
            self, "添加附件", "", "材料 (*.png *.jpg *.jpeg *.pdf *.bmp *.webp *.tif *.tiff *.heic *.heif)"
        )
        if paths:
            self.attach(item_id, kind, [Path(p) for p in paths])

    def choose_pdf(self) -> None:
        if not self.flush():
            return
        paths, _ = QFileDialog.getOpenFileNames(self, "导入发票建项", "", "发票 (*.pdf)")
        if paths:
            self.invoices([Path(p) for p in paths])

    def invoices(self, paths: list[Path]) -> None:
        if not paths or not self.flush():
            return
        if self.scope <= 0 or not self.lib.can_create:
            target = self.commands.choose_batch("发票归档到")
            if not target:
                return
            self.switch(target)
        self.invoice_queue = paths[1:]
        self.begin(paths[0])

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        point = self.lib.middle.mapFrom(self, event.position().toPoint())
        urls = event.mimeData().urls()
        if self.lib.middle.rect().contains(point) and urls and all(
                u.isLocalFile() and u.toLocalFile().lower().endswith(".pdf") for u in urls):
            event.acceptProposedAction()

    def dropEvent(self, event: QDropEvent) -> None:
        point = self.lib.middle.mapFrom(self, event.position().toPoint())
        if self.lib.middle.rect().contains(point):
            event.setDropAction(Qt.DropAction.CopyAction)
            event.accept()
            self.run(self.invoices, [Path(u.toLocalFile()) for u in event.mimeData().urls()])

    def preview(self, item_id: int, attachment_id: int) -> None:
        if item_id != self.current_id or not self.flush():
            return
        self.run(self.show_attachment, item_id, attachment_id)

    def preview_first(self) -> None:
        if self.current_id and self.materials.first_id:
            self.preview(self.current_id, self.materials.first_id)

    def show_attachment(self, item_id: int, attachment_id: int) -> None:
        item = self.rows[item_id].item
        if not any(a.id == attachment_id for a in self.services.attachments.list_attachments(item_id)):
            raise ValueError("附件已变化，请重新选择。")
        path = self.services.attachments.get_attachment_path(attachment_id)
        self.expand(path, f"{item.name}    {money(item.total_amount_cents)}")

    def preview_invoice(self) -> None:
        if self.editor.invoice:
            self.expand(self.editor.invoice, self.editor.name.text() + "   " + self.editor.total.text())

    def expand(self, path: Path, title: str) -> None:
        if not self.preview_sizes:
            self.preview_sizes = self.splitter.sizes()
        self.pages.setCurrentWidget(self.proof)
        self.splitter.setSizes([160, 340, 520])
        self.proof.show_file(path, title)
        self.proof.heading.setToolTip(str(path))
        self.proof.area.setFocus()

    def collapse(self) -> None:
        if self.preview_sizes:
            self.proof.canvas.token += 1
            self.proof.canvas.clear()
            self.proof.path = None
            self.pages.setCurrentWidget(self.scroll)
            self.splitter.setSizes(self.preview_sizes)
            self.preview_sizes = []
            self.lib.list.setFocus()

    def open_preview(self) -> None:
        if self.proof.path:
            self.commands.desktop.open_file(self.proof.path)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        focus = QApplication.focusWidget()
        if event.key() == Qt.Key.Key_Escape and self.preview_sizes:
            self.collapse()
        elif event.matches(QKeySequence.StandardKey.Save):
            self.flush(explicit=True)
        elif event.matches(QKeySequence.StandardKey.Find):
            if self.switch(ALL):
                self.lib.search.setFocus()
        elif event.matches(QKeySequence.StandardKey.New) and self.lib.can_create:
            self.begin()
        elif event.key() == Qt.Key.Key_F5 and self.flush():
            self.reload(self.scope, self.current_id)
        elif isinstance(focus, (QLineEdit, QTextEdit)):
            super().keyPressEvent(event)
        elif event.matches(QKeySequence.StandardKey.Paste) and not self.preview_sizes:
            self.run(self.commands.paste)
        elif event.key() == Qt.Key.Key_Space and not event.isAutoRepeat():
            if self.preview_sizes:
                self.collapse()
            elif self.current_id and self.materials.first_id:
                self.preview(self.current_id, self.materials.first_id)
        else:
            super().keyPressEvent(event)

    def _sync_templates_from_settings(self) -> None:
        """Immediately reflect template additions/edits/deletions in the workbench."""
        self.templates = self.services.templates.list_templates()
        rows = self.services.list_rows()
        if self.current_id in rows:
            self._track_completion(rows[self.current_id])
        else:
            self.current_id = None
        self.rows = rows
        self.render_rows()
        if self.current_id is not None and not self.creating:
            item = self.services.items.get_item(self.current_id)
            row = self.services.row(item)
            self.rows[item.id] = row
            self.editor.bind(
                item, item.batch_id, item.batch.name + "   ·   " + item_status(row), self.templates
            )
            self.materials.show()
            self.materials.bind(item, row)

    def open_overview(self) -> None:
        """Route legacy overview commands to the home page without opening a dialog."""
        if self.switch(ALL):
            self.lib.overview_button.setChecked(True)
            self.lib.overview_button.setFocus()

    def _update_owner(self) -> QWidget | None:
        if self.busy or self.editor.dirty or self.creating or not self.isVisible():
            return None
        modal = QApplication.activeModalWidget()
        if modal is not None:
            return modal if modal is self._active_settings_dialog else None
        return self

    def create_settings_dialog(self, page: int | str = SECTION_SETTINGS) -> SettingsDialog:
        """Create a themed v3 Settings & Templates modal bound to this workbench."""
        return SettingsDialog(
            self.services,
            dark=self.dark,
            font_size=self.font_size,
            on_font_size_changed=self.set_font_size,
            initial_section=page,
            on_theme_changed=self.set_dark,
            before_data_action=self.flush,
            on_templates_changed=self._sync_templates_from_settings,
            updates=self.updates,
            trial=self._trial,
            parent=self,
        )

    def manage(self, page: int | str = SECTION_SETTINGS) -> None:
        if page in (SECTION_OVERVIEW, 0):
            self.open_overview()
            return
        if self.busy:
            return
        dialog = self.create_settings_dialog(page)
        self._active_settings_dialog = dialog
        try:
            dialog.exec()
        finally:
            self._active_settings_dialog = None
            changed = dialog.changed
            dialog.deleteLater()
        if changed:
            self.reload(self.scope, self.current_id)

    open_settings = manage

    def closeEvent(self, event: QCloseEvent) -> None:
        if not self.flush() and not self.commands.confirm("尚未保存", "放弃未保存的编辑并退出？"):
            event.ignore()
            return
        self.settings.setValue("columns", self.preview_sizes or self.splitter.sizes())
        self.settings.sync()
        if self.updates is not None:
            self.updates.shutdown()
        self.watch.stop()
        self.pool.clear()
        self.pool.waitForDone()
        super().closeEvent(event)
