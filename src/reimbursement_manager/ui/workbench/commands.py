"""Explicit workflow, batch and attachment commands for the workbench."""
from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import QBuffer, QIODevice
from PySide6.QtGui import QImage
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QDialog, QDialogButtonBox, QFileDialog, QInputDialog,
    QMenu, QMessageBox, QTextBrowser, QVBoxLayout,
)

from reimbursement_manager.domain import ReimbursementStatus as Status
from reimbursement_manager.services.desktop_integration_service import DesktopIntegrationService
from reimbursement_manager.services.workflow_service import SubmissionNotReadyError
from reimbursement_manager.ui.windows.main_window import NewBatchDialog
from reimbursement_manager.ui.windows.payment_merge_dialog import PaymentMergeDialog
from reimbursement_manager.ui.workbench.chrome import FlatComboBox
from reimbursement_manager.ui.workbench.dialog_title import DialogTitleBar
from reimbursement_manager.ui.workbench.editor import label, money
from reimbursement_manager.ui.workbench.library import ALL

if TYPE_CHECKING:
    from reimbursement_manager.ui.workbench.window import Workbench


class Commands:
    def __init__(self, window: Workbench) -> None:
        self.w = window
        self.s = window.services
        self.desktop = DesktopIntegrationService()

    def confirm(self, title: str, text: str) -> bool:
        return QMessageBox.question(self.w, title, text,
                                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                    QMessageBox.StandardButton.No) == QMessageBox.StandardButton.Yes

    def new_batch(self) -> None:
        if not self.w.flush():
            return
        dialog = NewBatchDialog(self.w)
        if dialog.exec():
            batch = self.s.batches.create_batch(
                name=dialog.name_input.text(), project_name=dialog.project_name_input.text(),
                reimburser=dialog.reimburser_input.text(), notes=dialog.notes_input.toPlainText())
            self.w.reload(batch.id)

    def batch_menu(self) -> None:
        if not self.w.flush():
            return
        batch_id = self.w.scope
        rows = self.s.items.list_items_by_batch(batch_id)
        menu = QMenu(self.w)
        if not rows:
            delete = menu.addAction("删除空批次")
        else:
            delete = None
            for status, action in ((Status.COLLECTING, "整批标记已提交"),
                                   (Status.SUBMITTED, "整批标记已报销")):
                if all(i.status == status for i in rows):
                    menu.addAction(action)
            if len({i.status for i in rows}) > 1:
                menu.addAction("进度不同，请在物品「…」中逐项标记").setEnabled(False)
            elif not menu.actions():
                menu.addAction("当前无整批可推进的步骤").setEnabled(False)
        selected = menu.exec(self.w.lib.options.mapToGlobal(self.w.lib.options.rect().bottomLeft()))
        if not selected:
            return
        if selected is delete:
            if self.confirm("删除空批次", f"确认删除「{self.w.batches[batch_id].name}」？"):
                self.s.batches.delete_batch(batch_id)
                self.w.reload(ALL)
        else:
            self.advance(batch_id, True, selected.text())

    def advance(self, record_id: int, batch: bool, title: str) -> None:
        name = self.w.batches[record_id].name if batch else self.w.rows[record_id].item.name
        if not self.confirm(title, f"确认将「{name}」{title}？"):
            return

        def advance(force: bool) -> None:
            if batch:
                target = Status.SUBMITTED if "提交" in title else Status.REIMBURSED
                self.s.workflow.advance_batch(record_id, target, allow_unready_submission=force)
            else:
                self.s.workflow.advance_item(record_id, allow_unready_submission=force)
        try:
            advance(False)
        except SubmissionNotReadyError as error:
            details = "\n".join(i.item_name + " · 缺 " + "、".join(m.name for m in i.readiness.missing)
                                for i in error.items)
            if not self.confirm("材料未齐", details + "\n仍标记为已提交？"):
                return
            advance(True)
        self.w.reload(self.w.scope, self.w.current_id)
        self.w.notice(f"{name} · {title}")

    def move_item(self) -> None:
        if not self.w.flush() or not self.w.current_id:
            return
        item = self.s.items.get_item(self.w.current_id)
        if item.status != Status.COLLECTING:
            raise ValueError("仅支持移动收集中的物品。")
        target = self.choose_batch("移动到其他批次", item.batch_id)
        if target and self.confirm("移动物品", f"将「{item.name}」及附件移动到「{self.w.batches[target].name}」？"):
            self.s.items.move_item(item.id, target)
            self.w.reload(target, item.id)
            self.w.notice(f"已移动 · {item.name}")

    def item_menu(self) -> None:
        if not self.w.flush() or not self.w.current_id:
            return
        item = self.s.items.get_item(self.w.current_id)
        menu = QMenu(self.w)
        edit_extra = menu.addAction("编辑日期、平台与备注")
        menu.addSeparator()
        menu.addAction("导出本项")
        menu.addAction("打开归档目录")
        menu.addAction("移动到其他批次…").setEnabled(item.status == Status.COLLECTING)
        title = {Status.COLLECTING: "标记已提交", Status.SUBMITTED: "标记已报销",
                 Status.REIMBURSED: "归档"}.get(item.status)
        if title:
            menu.addAction(title)
        menu.addSeparator()
        menu.addAction("删除物品")
        more = self.w.editor.more
        choice = menu.exec(more.mapToGlobal(more.rect().bottomLeft()))
        if not choice:
            return
        if choice is edit_extra:
            self.w.editor.open_inline_edit(expand_extra=True)
        elif choice.text() == "导出本项":
            path = QFileDialog.getExistingDirectory(self.w, "选择导出目录")
            if path:
                result = self.s.export.export_item(item.id, Path(path))
                self.w.notice(f"已导出 · {result.output_directory}")
        elif choice.text() == "打开归档目录":
            self.desktop.open_folder(self.s.attachments.item_directory(item))
        elif choice.text() == "移动到其他批次…":
            self.move_item()
        elif choice.text() == "删除物品":
            if self.confirm("删除物品", f"删除 {item.sequence_number:03d}「{item.name}」并将附件移到回收目录？"):
                self.s.items.delete_item(item.id)
                self.w.reload(self.w.scope)
        elif title:
            self.advance(item.id, False, title)

    def choose_batch(self, title: str, exclude: int = 0) -> int | None:
        batches = {f"{b.name}  ·  #{b.id}": b.id for b in self.w.batches.values()
                   if b.id != exclude and b.id in self.w.lib.open_batches}
        if not batches:
            raise ValueError("没有可用的收集批次，请先新建批次。")
        selected, ok = QInputDialog.getItem(self.w, title, "选择批次", list(batches), 0, False)
        return batches[selected] if ok else None

    def merge(self) -> None:
        if not self.w.flush() or not self.w.current_id:
            return
        item_id = self.w.current_id
        inputs = self.s.merge.get_inputs(item_id, allow_incomplete=True)
        dialog = PaymentMergeDialog(inputs, self.w)
        try:
            if not dialog.exec():
                return
            groups = dialog.selected_groups()
        finally:
            dialog.deleteLater()
        item = self.s.items.get_item(item_id)
        existing = self.s.merge.current_results(item, self.s.attachments.list_attachments(item_id))
        if tuple(groups) != inputs.saved_groups or not all(existing):
            self.s.merge.generate_groups(item_id, groups)
        self.w.refresh_item(item_id)
        self.w.notice(f"{item.name} · {len(groups)} 组支付凭证已就绪")

    def attachment(self, item_id: int, attachment_id: int, action: str) -> None:
        if item_id != self.w.current_id or not self.w.flush():
            return
        entry = next((a for a in self.s.attachments.list_attachments(item_id) if a.id == attachment_id), None)
        if not entry:
            raise ValueError("附件已变化，请刷新后重试。")
        if action == "移除附件":
            if self.confirm("移除附件", "移到回收目录？\n" + entry.stored_filename):
                self.s.attachments.remove_attachment(attachment_id)
                self.w.refresh_item(item_id)
                self.w.notice("已移除 · " + entry.stored_filename)
        else:
            path = self.s.attachments.get_attachment_path(attachment_id)
            if action == "打开原件":
                self.desktop.open_file(path)
            else:
                self.desktop.open_folder(path.parent)

    def paste(self) -> None:
        if not self.w.current_id or not self.w.flush():
            return
        item = self.s.items.get_item(self.w.current_id)
        mime = QApplication.clipboard().mimeData()
        sources: list[Path | bytes] = []
        if mime and mime.hasUrls():
            sources.extend(Path(u.toLocalFile()) for u in mime.urls() if u.isLocalFile())
        elif mime and mime.hasImage():
            buffer = QBuffer()
            buffer.open(QIODevice.OpenModeFlag.WriteOnly)
            if not QImage(QApplication.clipboard().image()).save(buffer, "PNG"):
                raise ValueError("无法读取剪贴板图片。")
            sources.append(bytes(buffer.data()))
        if not sources:
            return
        labels = [r.material_type.name for r in item.requirements]
        if not labels:
            raise ValueError("请先为物品选择含材料的模板。")
        choice, ok = QInputDialog.getItem(self.w, "粘贴到当前物品",
            f"{item.batch.name}  /  {item.sequence_number:03d}  {item.name}\n{len(sources)} 个附件 · 请选择材料类型",
            labels, 0, False)
        if ok:
            self.w.attach(item.id, item.requirements[labels.index(choice)].material_type_id, sources)

    def export(self, batch_id: int) -> None:
        if not self.w.flush():
            return
        items = self.s.items.list_items_by_batch(batch_id)
        missing = self.s.export.preflight(batch_id)
        dialog = QDialog(self.w)
        dialog.setWindowTitle("核对批次导出")
        dialog.setMinimumWidth(390)
        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(16, 4, 16, 16)
        DialogTitleBar(dialog)
        layout.addWidget(label(self.w.batches[batch_id].name, "title"))
        layout.addWidget(label(f"{len(items)} 件    {money(sum(i.total_amount_cents for i in items))}", "total"))
        if missing:
            details = QTextBrowser()
            details.setPlainText("\n".join(
                f"{i.sequence_number:03d} {i.item_name}    缺 " + "、".join(i.missing_material_names)
                for i in missing))
            layout.addWidget(details)
            layout.addWidget(label("强制导出仅含有效提交材料，并附缺项报告。", "error"))
        else:
            layout.addWidget(label("提交材料已齐备", "okay"))
        fmt = FlatComboBox()
        fmt.set_colors(self.w.lib.list.renderer.colors)
        fmt.addItems(["ZIP 压缩包", "文件夹"])
        layout.addWidget(fmt)
        submit = QCheckBox("导出成功后标为已提交")
        submit.setChecked(False)
        submit.setEnabled(not missing and all(i.status == Status.COLLECTING for i in items))
        layout.addWidget(submit)
        controls = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        controls.button(QDialogButtonBox.StandardButton.Ok).setText("强制导出" if missing else "导出")
        controls.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")
        controls.accepted.connect(dialog.accept)
        controls.rejected.connect(dialog.reject)
        layout.addWidget(controls)
        if not dialog.exec():
            return
        path = QFileDialog.getExistingDirectory(self.w, "选择导出目录")
        if not path:
            return
        if self.s.export.preflight(batch_id) != missing:
            raise ValueError("材料情况有变化，请重新核对后导出。")
        output, message = self.s.export_batch(batch_id, Path(path), zipped=fmt.currentIndex() == 0,
                                              force=bool(missing), submit=submit.isChecked())
        self.w.reload(self.w.scope, self.w.current_id)
        self.w.notice(f"{message} · {output}")
