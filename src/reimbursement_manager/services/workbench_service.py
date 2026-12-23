"""Use cases shared by the three-pane workbench and its check-before-export dialog."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
import logging
from pathlib import Path

from reimbursement_manager.config import AppSettings
from reimbursement_manager.database import DatabaseManager
from reimbursement_manager.database.models import Attachment, Item
from reimbursement_manager.database.repositories import ItemRepository
from reimbursement_manager.domain import ReimbursementStatus
from reimbursement_manager.domain.enums import WarehouseReceiptChoice
from reimbursement_manager.domain.pricing import calculate_total_cents, MAX_SQLITE_INTEGER
from reimbursement_manager.services import (
    AttachmentService, BatchService, CompletenessService, ExportService, ItemService,
    PaymentScreenshotMergeService, RestoreService, StoragePathService, SubmissionReadinessService,
    TemplateService, WorkflowService,
)
from reimbursement_manager.services.backup_service import BackupService
from reimbursement_manager.services.attachment_service import DuplicateAttachmentError
from reimbursement_manager.services.payment_screenshot_merge_service import (
    ORDER_SCREENSHOT_CODE, PAYMENT_SCREENSHOT_CODE,
)

log = logging.getLogger(__name__)
Plan = list[dict[str, list[str]]] | None


def price_in_cents(text: str) -> int:
    if not text.strip():
        raise ValueError("请填写单价，免费物品请填 0。")
    try:
        amount = Decimal(text.strip())
    except InvalidOperation as exc:
        raise ValueError("请填写有效的单价。") from exc
    if (not amount.is_finite() or amount < 0 or amount > MAX_SQLITE_INTEGER
            or amount.as_tuple().exponent < -2):
        raise ValueError("单价应为非负金额，最多两位小数。")
    return int(amount * 100)


@dataclass(frozen=True)
class ItemDraft:
    name: str
    price: str
    quantity: str
    merchant: str
    order_number: str
    template_id: int | None
    receipt: WarehouseReceiptChoice
    purchase_date: str
    platform: str
    notes: str

    def amounts(self, original: Item | None) -> tuple[int | None, int, int]:
        if not self.quantity.isdecimal() or int(self.quantity) < 1:
            raise ValueError("数量必须是正整数。")
        quantity = int(self.quantity)
        if original and original.unit_price_cents is None and not self.price.strip():
            if original.quantity != quantity:
                raise ValueError("旧记录请先补单价，再改数量。")
            return None, quantity, original.total_amount_cents
        price = price_in_cents(self.price)
        return price, quantity, calculate_total_cents(price, quantity)


@dataclass(frozen=True)
class Row:
    item: Item
    missing: tuple[str, ...]
    final_missing: tuple[str, ...]

    @property
    def pending(self) -> bool:
        return self.item.status == ReimbursementStatus.COLLECTING and bool(
            self.missing or self.final_missing
        )


@dataclass(frozen=True)
class ImportResult:
    item_id: int
    added: dict[int, str]
    previous_plan: Plan
    expected_plan: Plan
    messages: tuple[str, ...]
    focus_id: int | None


class WorkbenchService:
    def __init__(self, database: DatabaseManager, settings: AppSettings) -> None:
        self._database = database
        self.settings = settings
        self.storage = StoragePathService(settings.archive_root)
        self.attachments = AttachmentService(database, self.storage)
        self.items = ItemService(database, self.attachments)
        self.batches = BatchService(database, self.storage)
        self.templates = TemplateService(database)
        self.collection = CompletenessService(database, self.storage)
        self.submission = SubmissionReadinessService(database, self.storage)
        self.merge = PaymentScreenshotMergeService(database, self.storage)
        self.export = ExportService(database, self.storage, submission_readiness_service=self.submission)
        self.workflow = WorkflowService(database, self.submission)
        self.backup = BackupService(database, settings)
        self.restore = RestoreService(database, settings)

    def list_rows(self) -> dict[int, Row]:
        rows = {}
        with self._database.transaction() as session:
            for item in ItemRepository(session).list_with_materials():
                collection = self.collection.evaluate(item, item.attachments)
                submission = self.submission.evaluate(item, item.attachments)
                rows[item.id] = Row(item, tuple(m.name for m in collection.missing),
                                    tuple(m.name for m in submission.missing))
        return rows

    def file_state(self, paths: list[str]) -> tuple[tuple[int, int] | None, ...]:
        values = []
        for relative in paths:
            try:
                stat = self.storage.resolve_relative_path(relative).stat()
                values.append((stat.st_size, stat.st_mtime_ns))
            except (ValueError, OSError):
                values.append(None)
        return tuple(values)

    def row(self, item: Item) -> Row:
        collection = self.collection.calculate(item.id)
        submission = self.submission.calculate(item.id)
        return Row(item, tuple(m.name for m in collection.missing),
                   tuple(m.name for m in submission.missing))

    def save(self, draft: ItemDraft, original: Item | None, batch_id: int,
             invoice: Path | None = None) -> Item:
        if not draft.name.strip():
            raise ValueError("请填写物品名称。")
        price, quantity, _ = draft.amounts(original)
        try:
            purchased = date.fromisoformat(draft.purchase_date) if draft.purchase_date else None
        except ValueError as exc:
            raise ValueError("购买日期请使用 YYYY-MM-DD。") from exc
        values = dict(name=draft.name, quantity=quantity, unit_price_cents=price,
                      purchase_date=purchased, merchant=draft.merchant, platform=draft.platform,
                      order_number=draft.order_number, notes=draft.notes,
                      warehouse_receipt_choice=draft.receipt)
        if original is not None:
            return self.items.update_item(original.id, template_id=draft.template_id, **values)
        if not draft.template_id:
            raise ValueError("请先选择模板。")
        template = self.templates.get_template(draft.template_id)
        invoice_type = next((m.material_type_id for m in template.materials
                             if m.material_type.code == "invoice"), None)
        if invoice and not invoice_type:
            raise ValueError("所选模板不含发票，请选择含发票的模板。")
        item = self.items.create_item(batch_id=batch_id, template_id=template.id,
                                      sequence_number=self.items.allocate_sequence(batch_id), **values)
        if invoice and invoice_type:
            try:
                self.attachments.add_attachment(item_id=item.id, material_type_id=invoice_type,
                                                source_path=invoice)
            except Exception:
                self.items.delete_item(item.id)
                raise
        return item

    def attach(self, item_id: int, material_id: int, sources: list[Path | bytes]) -> ImportResult:
        item = self.items.get_item(item_id)
        code = next((r.material_type.code for r in item.requirements
                     if r.material_type_id == material_id), None)
        if not code:
            raise ValueError("当前物品的材料要求已变化，请重新选择。")
        before = {a.id for a in self.attachments.list_attachments(item_id)}
        messages: list[str] = []
        added: list[Attachment] = []
        for source in sources:
            try:
                if isinstance(source, bytes):
                    added.append(self.attachments.add_clipboard_image(item_id, material_id, source))
                else:
                    added.append(self.attachments.add_attachment(
                        item_id=item_id, material_type_id=material_id, source_path=source))
            except DuplicateAttachmentError:
                messages.append("物品中已有该文件")
            except Exception as error:
                log.exception("Import failed for item %s", item_id)
                messages.append(f"添加失败 · {error}")
        focus_id = added[-1].id if added else None
        if added and code in (ORDER_SCREENSHOT_CODE, PAYMENT_SCREENSHOT_CODE):
            try:
                result = self.merge.auto_generate(item_id)
                if result and result.id not in before:
                    added.append(result)
            except Exception as error:
                log.exception("Auto merge failed for item %s", item_id)
                messages.append(f"原件已归档，未拼接 · {error}")
        return ImportResult(item_id, {a.id: a.sha256 for a in added}, item.payment_merge_plan,
                            self.items.get_item(item_id).payment_merge_plan, tuple(messages), focus_id)

    def undo(self, result: ImportResult) -> None:
        self.attachments.undo_import(result.item_id, result.added, result.previous_plan,
                                     result.expected_plan)

    def export_batch(self, batch_id: int, destination: Path, *, zipped: bool, force: bool,
                     submit: bool = False) -> tuple[Path, str]:
        export = self.export.export_batch_zip if zipped else self.export.export_batch
        result = export(batch_id, destination, force=force)
        if submit and not result.incomplete_items:
            try:
                self.workflow.advance_batch(batch_id, ReimbursementStatus.SUBMITTED)
            except Exception as error:
                log.exception("Batch exported, workflow unchanged")
                return result.output_path, f"导出成功，未提交 · {error}"
            return result.output_path, "已导出并标为已提交"
        return result.output_path, "已导出，附缺项报告" if result.forced else "已导出"
