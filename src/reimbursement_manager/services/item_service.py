from __future__ import annotations

import logging
from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING

from reimbursement_manager.database import DatabaseManager
from reimbursement_manager.database.models import Item
from reimbursement_manager.database.repositories import (
    AttachmentRepository,
    BatchRepository,
    ItemRepository,
    TemplateRepository,
)
from reimbursement_manager.domain import ReimbursementStatus
from reimbursement_manager.domain.workflow_display import accepts_items
from reimbursement_manager.domain.enums import WarehouseReceiptChoice
from reimbursement_manager.domain.pricing import MAX_SQLITE_INTEGER, calculate_total_cents
from reimbursement_manager.services.material_requirement_service import sync_item_requirements
from reimbursement_manager.services.template_service import TemplateNotFoundError

if TYPE_CHECKING:
    from reimbursement_manager.services.attachment_service import (
        AttachmentService,
        AttachmentTrashMove,
        ItemStorageRename,
    )


logger = logging.getLogger(__name__)


class ItemServiceError(Exception):
    """Base exception for recoverable Item service failures."""


class ItemNotFoundError(ItemServiceError, LookupError):
    def __init__(self, item_id: int) -> None:
        super().__init__(f"Item {item_id} does not exist.")
        self.item_id = item_id


class BatchNotFoundError(ItemServiceError, LookupError):
    def __init__(self, batch_id: int) -> None:
        super().__init__(f"Batch {batch_id} does not exist.")
        self.batch_id = batch_id


class ItemSequenceAlreadyExistsError(ItemServiceError, ValueError):
    def __init__(self, batch_id: int, sequence_number: int) -> None:
        super().__init__(
            f"Batch {batch_id} already contains sequence number "
            f"{sequence_number}."
        )
        self.batch_id = batch_id
        self.sequence_number = sequence_number


class ItemDeletionUnavailableError(ItemServiceError):
    """Raised when managed attachment files cannot be safely coordinated."""


class ItemService:
    """Create and read Item aggregates through explicit transactions."""

    def __init__(
        self,
        database: DatabaseManager,
        attachment_service: AttachmentService | None = None,
    ) -> None:
        self._database = database
        self._attachment_service = attachment_service

    def create_item(
        self,
        *,
        batch_id: int,
        template_id: int,
        sequence_number: int,
        name: str,
        purchase_date: date | None = None,
        merchant: str | None = None,
        platform: str | None = None,
        order_number: str | None = None,
        quantity: int = 1,
        unit_price_cents: int | None = None,
        total_amount_cents: int | None = None,
        notes: str | None = None,
        warehouse_receipt_choice: WarehouseReceiptChoice = WarehouseReceiptChoice.FOLLOW_TEMPLATE,
    ) -> Item:
        normalized_name = self._normalize_required_text(name, "name")
        self._validate_positive(sequence_number, "sequence_number")
        self._validate_positive(quantity, "quantity")
        if unit_price_cents is not None:
            calculated = calculate_total_cents(unit_price_cents, quantity)
            if total_amount_cents is not None and total_amount_cents != calculated:
                raise ValueError("总金额必须等于单价乘以数量。")
            total_amount_cents = calculated
        else:
            # Preserve callers that supplied only the total before unit-price entry.
            total_amount_cents = 0 if total_amount_cents is None else total_amount_cents
            self._validate_non_negative(total_amount_cents, "total_amount_cents")
            if max(total_amount_cents, quantity) > MAX_SQLITE_INTEGER:
                raise ValueError("金额或数量超出可保存范围。")
            price, remainder = divmod(total_amount_cents, quantity)
            if remainder == 0:
                unit_price_cents = price

        with self._database.transaction() as session:
            batch_repository = BatchRepository(session)
            if batch_repository.get_by_id(batch_id) is None:
                raise BatchNotFoundError(batch_id)

            template_repository = TemplateRepository(session)
            template = template_repository.get_by_id(template_id)
            if template is None:
                raise TemplateNotFoundError(template_id)

            item_repository = ItemRepository(session)
            duplicate = item_repository.get_by_batch_and_sequence(
                batch_id, sequence_number
            )
            if duplicate is not None:
                raise ItemSequenceAlreadyExistsError(
                    batch_id, sequence_number
                )

            item = item_repository.create(
                Item(
                    batch_id=batch_id,
                    template_id=template.id,
                    sequence_number=sequence_number,
                    name=normalized_name,
                    purchase_date=purchase_date,
                    merchant=self._normalize_optional_text(merchant),
                    platform=self._normalize_optional_text(platform),
                    order_number=self._normalize_optional_text(order_number),
                    quantity=quantity,
                    unit_price_cents=unit_price_cents,
                    warehouse_receipt_choice=warehouse_receipt_choice,
                    total_amount_cents=total_amount_cents,
                    status=ReimbursementStatus.COLLECTING,
                    notes=self._normalize_optional_text(notes),
                )
            )

            # Read the template after inserting the item, under SQLite's write lock.
            sync_item_requirements(session, item, template.materials)
            return self._require_loaded_item(item_repository, item.id)

    def assign_template(self, item_id: int, template_id: int) -> None:
        """Associate a legacy item and apply the selected material list immediately."""
        with self._database.transaction() as session:
            item = self._require_loaded_item(ItemRepository(session), item_id)
            template = TemplateRepository(session).get_by_id_with_materials(template_id)
            if template is None:
                raise TemplateNotFoundError(template_id)
            item.template_id = template.id
            sync_item_requirements(session, item, template.materials)

    def update_item(
        self, item_id: int, *, name: str, quantity: int, unit_price_cents: int | None,
        template_id: int | None, purchase_date: date | None, merchant: str | None,
        platform: str | None, order_number: str | None, notes: str | None,
        warehouse_receipt_choice: WarehouseReceiptChoice | None = None,
    ) -> Item:
        normalized_name = self._normalize_required_text(name, "name")
        self._validate_positive(quantity, "quantity")
        moves: list[ItemStorageRename] = []
        try:
            with self._database.transaction() as session:
                repository = ItemRepository(session)
                item = self._require_loaded_item(repository, item_id)
                previous_name = item.name
                if unit_price_cents is None:
                    if quantity != item.quantity or item.unit_price_cents is not None:
                        raise ValueError("请填写单价后再修改数量或金额。")
                else:
                    item.total_amount_cents = calculate_total_cents(unit_price_cents, quantity)
                    item.quantity = quantity
                    item.unit_price_cents = unit_price_cents

                materials = item.requirements
                if template_id is not None:
                    template = TemplateRepository(session).get_by_id_with_materials(template_id)
                    if template is None:
                        raise TemplateNotFoundError(template_id)
                    materials = template.materials
                if normalized_name != item.name:
                    if self._attachment_service is not None:
                        moves = self._attachment_service.rename_item_attachments(session, item, normalized_name)
                    elif AttachmentRepository(session).list_by_item(item_id):
                        raise ItemServiceError("附件归档服务不可用，暂时无法为带附件的物品改名。")
                item.template_id = template_id
                item.name = normalized_name
                item.purchase_date = purchase_date
                item.merchant = self._normalize_optional_text(merchant)
                item.platform = self._normalize_optional_text(platform)
                item.order_number = self._normalize_optional_text(order_number)
                item.notes = self._normalize_optional_text(notes)
                if warehouse_receipt_choice is not None:
                    item.warehouse_receipt_choice = warehouse_receipt_choice
                sync_item_requirements(session, item, materials)
                updated = self._require_loaded_item(repository, item_id)
        except Exception as error:
            if moves and self._attachment_service is not None:
                self._attachment_service.restore_item_storage_renames(moves, error)
            raise
        if self._attachment_service is not None and previous_name != normalized_name:
            self._attachment_service.remove_item_directory_if_empty(updated, previous_name=previous_name)
        return updated

    def get_item(self, item_id: int) -> Item:
        with self._database.transaction() as session:
            repository = ItemRepository(session)
            return self._require_loaded_item(repository, item_id)

    def list_items_by_batch(self, batch_id: int) -> list[Item]:
        """List the Items belonging to one reimbursement batch."""
        with self._database.transaction() as session:
            return ItemRepository(session).list_by_batch(batch_id)

    def search_items(self, query: str = "") -> list[Item]:
        """List Items matching the simple all-items page search query."""
        with self._database.transaction() as session:
            return ItemRepository(session).search(query)

    def move_item(self, item_id: int, target_batch_id: int) -> Item:
        """Append to the destination, closing source gaps under the same transaction."""
        storage = self._attachment_service
        if storage is None:
            raise ItemServiceError("归档服务不可用，无法移动物品。")
        moves: list[ItemStorageRename] = []
        previous: list[Path] = []
        try:
            with self._database.transaction() as session:
                repo = ItemRepository(session)
                item = self._require_loaded_item(repo, item_id)
                target = BatchRepository(session).get_by_id(target_batch_id)
                if target is None:
                    raise BatchNotFoundError(target_batch_id)
                if item.batch_id == target.id:
                    raise ItemServiceError("请选择另一个批次。")
                target_items = repo.list_by_batch(target.id)
                if item.status != ReimbursementStatus.COLLECTING or not accepts_items(
                    {i.status for i in target_items}, target.status
                ):
                    raise ItemServiceError("只可在收集中的批次之间移动未提交的物品。")
                source = item.batch
                if storage.batch_directory(source) == storage.batch_directory(target):
                    raise ItemServiceError("两个批次的归档目录相同，请选择其他批次。")
                others = sorted((i for i in repo.list_by_batch(source.id) if i.id != item_id),
                                key=lambda i: i.sequence_number)
                number = max((i.sequence_number for i in target_items), default=0) + 1
                changes = [(item, target, number)]
                changes.extend((other, source, index) for index, other in enumerate(others, 1)
                               if other.sequence_number != index)
                for record, batch, seq in changes:
                    # Keep the original path information for post-commit cleanup.
                    previous.append(storage.item_directory(record))
                    storage.check_move_sources(session, record)
                    record.batch = batch
                    record.batch_id = batch.id
                    record.sequence_number = seq
                    moves.extend(storage.rename_item_attachments(session, record, record.name))
                    session.flush()
        except Exception as error:
            storage.restore_item_storage_renames(moves, error)
            raise
        for original in previous:
            storage.remove_empty_directory(original)
        return item

    def allocate_sequence(self, batch_id: int) -> int:
        """Return the sequence number for a new Item, closing old gaps first.

        Deletion already compacts a batch, so gaps here only come from data
        written before compaction existed.  Renumbering first keeps the new
        Item at the end of the batch instead of filling an older hole.
        """
        try:
            self.compact_sequences(batch_id)
        except ItemServiceError:
            raise
        except Exception:
            logger.warning(
                "Failed to compact sequence numbers before adding an item "
                "to batch %s",
                batch_id,
                exc_info=True,
            )
        with self._database.transaction() as session:
            sequences = [
                item.sequence_number
                for item in ItemRepository(session).list_by_batch(batch_id)
            ]
        return max(sequences, default=0) + 1

    def compact_sequences(self, batch_id: int) -> list[Item]:
        """Renumber a batch's Items to 1..n and move their archive files.

        Items keep their creation order.  Attachment rows and managed files
        follow their Item, so archive names stay aligned with the new numbers.
        """
        with self._database.transaction() as session:
            batch = BatchRepository(session).get_by_id(batch_id)
            if batch is None:
                raise BatchNotFoundError(batch_id)

            item_repository = ItemRepository(session)
            items = sorted(
                item_repository.list_by_batch(batch_id),
                key=lambda value: (value.sequence_number, value.id),
            )
            assignments = [
                (item, target_sequence)
                for target_sequence, item in enumerate(items, start=1)
                if item.sequence_number != target_sequence
            ]
            if not assignments:
                return items

            storage_moves: list[ItemStorageRename] = []
            try:
                if self._attachment_service is not None:
                    for item, target_sequence in assignments:
                        storage_moves.extend(
                            self._attachment_service.rename_item_storage(
                                session,
                                item=item,
                                batch=batch,
                                new_sequence_number=target_sequence,
                            )
                        )

                # Two phases keep the unique (batch_id, sequence_number)
                # constraint satisfiable whatever order rows are flushed in.
                highest_sequence = max(
                    (item.sequence_number for item in items), default=0
                )
                for offset, (item, _) in enumerate(assignments, start=1):
                    item.sequence_number = highest_sequence + offset
                session.flush()

                for item, target_sequence in assignments:
                    item.sequence_number = target_sequence
                session.flush()
            except Exception as operation_error:
                if storage_moves and self._attachment_service is not None:
                    self._attachment_service.restore_item_storage_renames(
                        storage_moves, operation_error
                    )
                raise
            return items

    def delete_item(self, item_id: int) -> None:
        """Safely delete one Item, trash its attachments, and compact numbers.

        Sequence compaction runs after the deletion has committed, so failing
        to rename files can never turn a successful delete into an error.
        """
        attachment_moves: list[AttachmentTrashMove] = []
        item: Item | None = None
        batch_id: int | None = None
        try:
            with self._database.transaction() as session:
                item_repository = ItemRepository(session)
                item = self._require_loaded_item(item_repository, item_id)
                batch_id = item.batch_id
                attachment_repository = AttachmentRepository(session)
                attachments = attachment_repository.list_by_item(item_id)
                if attachments and self._attachment_service is None:
                    raise ItemDeletionUnavailableError(
                        "Item deletion requires the attachment service when "
                        "attachments are present."
                    )
                if self._attachment_service is not None:
                    attachment_moves = (
                        self._attachment_service.move_item_attachments_to_trash(
                            session, item_id
                        )
                    )
                for attachment in attachments:
                    attachment_repository.delete(attachment)
                item_repository.delete(item)
        except Exception as operation_error:
            if attachment_moves and self._attachment_service is not None:
                self._attachment_service.restore_item_attachment_moves(
                    attachment_moves, operation_error
                )
            raise

        if item is not None and self._attachment_service is not None:
            self._attachment_service.remove_item_directory_if_empty(item)
        if batch_id is not None:
            self._resequence_after_deletion(batch_id)

    def _resequence_after_deletion(self, batch_id: int) -> None:
        """Compact sequence numbers after a deletion that already succeeded."""
        try:
            self.compact_sequences(batch_id)
        except Exception:
            logger.warning(
                "Deleted item but failed to compact sequence numbers for batch %s",
                batch_id,
                exc_info=True,
            )

    @staticmethod
    def _require_loaded_item(
        repository: ItemRepository, item_id: int
    ) -> Item:
        item = repository.get_by_id_with_requirements(item_id)
        if item is None:
            raise ItemNotFoundError(item_id)
        return item

    @staticmethod
    def _normalize_required_text(value: str, field_name: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError(f"{field_name} cannot be blank")
        return normalized

    @staticmethod
    def _normalize_optional_text(value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip()
        return normalized or None

    @staticmethod
    def _validate_positive(value: int, field_name: str) -> None:
        if type(value) is not int or value <= 0:
            raise ValueError(f"{field_name} must be greater than zero")

    @staticmethod
    def _validate_non_negative(value: int, field_name: str) -> None:
        if type(value) is not int or value < 0:
            raise ValueError(f"{field_name} must be greater than or equal to zero")
