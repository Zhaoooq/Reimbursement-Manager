from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtGui import QImage
from sqlalchemy.orm import Session

from reimbursement_manager.database import DatabaseManager
from reimbursement_manager.database.models import Attachment, Item
from reimbursement_manager.database.repositories import (
    AttachmentRepository,
    ItemRepository,
    MaterialTypeRepository,
)
from reimbursement_manager.domain import AttachmentHealth
from reimbursement_manager.domain.payment_merge import MergeGroup
from reimbursement_manager.services.file_service import FileService
from reimbursement_manager.services.hash_service import HashService
from reimbursement_manager.services.image_merge_service import ImageMergeError, ImageMergeService
from reimbursement_manager.services.item_service import ItemNotFoundError
from reimbursement_manager.services.naming_service import NamingService
from reimbursement_manager.services.storage_path_service import StoragePathService


IMAGE_EXTENSIONS = frozenset({".jpg", ".jpeg", ".png"})
ORDER_SCREENSHOT_CODE = "order_screenshot"
PAYMENT_SCREENSHOT_CODE = "payment_screenshot"
MERGED_PAYMENT_MATERIAL_NAME = "支付截图_合并"
MERGED_PAYMENT_ORIGINAL_FILENAME = "订单截图 + 支付截图"


class PaymentScreenshotMergeError(Exception):
    """Base exception for recoverable screenshot merge failures."""


class RequiredScreenshotMissingError(PaymentScreenshotMergeError):
    def __init__(self, material_code: str) -> None:
        messages = {
            ORDER_SCREENSHOT_CODE: "请先上传订单截图。",
            PAYMENT_SCREENSHOT_CODE: "请先上传支付截图。",
        }
        super().__init__(messages[material_code])
        self.material_code = material_code


class UnsupportedMergeSourceError(PaymentScreenshotMergeError):
    def __init__(self, material_code: str) -> None:
        messages = {
            ORDER_SCREENSHOT_CODE: "当前订单截图不是可直接拼接的图片，请使用 JPG/PNG 截图。",
            PAYMENT_SCREENSHOT_CODE: "当前支付截图不是可直接拼接的图片，请使用 JPG/PNG 截图。",
        }
        super().__init__(messages[material_code])
        self.material_code = material_code


@dataclass(frozen=True, slots=True)
class MergeAvailability:
    can_generate: bool
    message: str


@dataclass(frozen=True)
class MergeSource:
    sha256: str
    filename: str
    path: Path


@dataclass(frozen=True)
class MergeInputs:
    orders: tuple[MergeSource, ...]
    payments: tuple[MergeSource, ...]
    saved_groups: tuple[MergeGroup, ...]

    def combined_group(self) -> MergeGroup:
        return MergeGroup(
            tuple(source.sha256 for source in self.orders),
            tuple(source.sha256 for source in self.payments),
        )


class PaymentScreenshotMergeService:
    """Generate an item's ordered payment certificates as a single transaction."""

    def __init__(
        self,
        database: DatabaseManager,
        storage_path_service: StoragePathService,
        *,
        image_merge_service: ImageMergeService | None = None,
        file_service: FileService | None = None,
        hash_service: HashService | None = None,
        naming_service: NamingService | None = None,
    ) -> None:
        self._database = database
        self._storage_path_service = storage_path_service
        self._image_merge_service = image_merge_service or ImageMergeService()
        self._file_service = file_service or FileService()
        self._hash_service = hash_service or HashService()
        self._naming_service = naming_service or NamingService()

    def get_availability(self, item_id: int) -> MergeAvailability:
        try:
            self.get_inputs(item_id)
        except (PaymentScreenshotMergeError, OSError, ValueError) as error:
            return MergeAvailability(False, str(error))
        return MergeAvailability(True, "")

    def get_inputs(self, item_id: int, *, allow_incomplete: bool = False) -> MergeInputs:
        with self._database.transaction() as session:
            item = ItemRepository(session).get_by_id(item_id)
            if item is None:
                raise ItemNotFoundError(item_id)
            return self._load_inputs(session, item, allow_incomplete=allow_incomplete)

    def _load_inputs(self, session: Session, item: Item, *, allow_incomplete: bool = False) -> MergeInputs:
        materials = MaterialTypeRepository(session)
        repository = AttachmentRepository(session)
        columns: list[tuple[MergeSource, ...]] = []
        for code in (ORDER_SCREENSHOT_CODE, PAYMENT_SCREENSHOT_CODE):
            material = materials.get_by_code(code)
            if material is None:
                raise RequiredScreenshotMissingError(code)
            originals = [a for a in repository.list_by_material(
                item_id=item.id, material_type_id=material.id
            ) if not a.is_derived]
            if not originals:
                if allow_incomplete:
                    columns.append(())
                    continue
                raise RequiredScreenshotMissingError(code)
            sources = []
            for attachment in originals:
                path = self._storage_path_service.resolve_relative_path(attachment.relative_path)
                if attachment.file_extension.lower() in IMAGE_EXTENSIONS and self._file_service.file_exists(path):
                    sources.append(MergeSource(attachment.sha256, attachment.original_filename, path))
            if not sources:
                raise UnsupportedMergeSourceError(code)
            columns.append(tuple(sources))
        if not any(columns):
            raise RequiredScreenshotMissingError(ORDER_SCREENSHOT_CODE)
        return MergeInputs(
            columns[0], columns[1],
            tuple(MergeGroup.from_dict(entry) for entry in item.payment_merge_plan or ()),
        )

    def current_results(self, item: Item, records: Sequence[Attachment]) -> list[Attachment | None]:
        return checked_payment_results(item, records, self._storage_path_service)[0]

    def auto_generate(self, item_id: int) -> Attachment | None:
        """Only run after a completed import, never as a side effect of viewing."""
        with self._database.transaction() as session:
            item = ItemRepository(session).get_by_id_with_requirements(item_id)
            if item is None:
                raise ItemNotFoundError(item_id)
            ids = screenshot_ids(item)
            if ids is None:
                return None
            records = AttachmentRepository(session).list_by_item(item_id)
            if any(sum(not a.is_derived and a.material_type_id == side for a in records) != 1
                   for side in ids):
                return None
            inputs = self._load_inputs(session, item)
            if len(inputs.saved_groups) > 1 or any(
                len(group.orders) != 1 or len(group.payments) != 1
                for group in inputs.saved_groups
            ):
                return None
            current, _ = checked_payment_results(item, records, self._storage_path_service)
            if current and current[0]:
                return current[0]
        return self.generate_groups(item_id, [inputs.combined_group()])[0]

    def generate(self, item_id: int) -> Attachment:
        inputs = self.get_inputs(item_id)
        if len(inputs.orders) > 1 and len(inputs.payments) > 1:
            raise PaymentScreenshotMergeError("请先确认订单与支付截图的分组。")
        return self.generate_groups(item_id, [inputs.combined_group()])[0]

    def generate_groups(self, item_id: int, groups: Sequence[MergeGroup]) -> list[Attachment]:
        outputs: list[Path] = []
        results: list[Attachment] = []
        try:
            with self._database.transaction() as session:
                item = ItemRepository(session).get_by_id_with_requirements(item_id)
                if item is None:
                    raise ItemNotFoundError(item_id)
                inputs = self._load_inputs(session, item)
                orders = {entry.sha256: entry.path for entry in inputs.orders}
                payments = {entry.sha256: entry.path for entry in inputs.payments}
                self._validate_groups(groups, orders, payments)
                if any(self._hash_service.calculate_sha256(s.path) != s.sha256
                       for s in (*inputs.orders, *inputs.payments)):
                    raise PaymentScreenshotMergeError("无法读取原图，归档内容已更改，请移除旧记录并重新添加。")

                payment = MaterialTypeRepository(session).get_by_code(PAYMENT_SCREENSHOT_CODE)
                assert payment is not None
                repository = AttachmentRepository(session)
                attachments = repository.list_by_material(item_id=item.id, material_type_id=payment.id)
                active = current_payment_results(item.payment_merge_plan, attachments, payment.id)
                reusable = {a.merge_group_key: a for a in active if a is not None}
                regrouped = tuple(groups) != inputs.saved_groups
                directory = self._storage_path_service.get_item_directory(
                    batch_name=item.batch.name, batch_date=item.batch.created_at.date(),
                    sequence_number=item.sequence_number, item_name=item.name,
                )
                existing_names = self._file_service.list_file_names(directory)
                existing_names.extend(a.stored_filename for a in attachments)
                count = sum(a.is_derived for a in attachments)
                for group in groups:
                    previous = reusable.get(group.key)
                    if regrouped and previous is not None and matches_archive(
                        previous, self._storage_path_service
                    ):
                        results.append(previous)
                        continue
                    count += 1
                    filename = self._naming_service.generate_filename(
                        sequence_number=item.sequence_number, item_name=item.name,
                        material_name=MERGED_PAYMENT_MATERIAL_NAME, file_index=count,
                        extension="png", existing_names=existing_names,
                    )
                    existing_names.append(filename)
                    relative_path = (directory / filename).relative_to(self._storage_path_service.archive_root)
                    path = self._storage_path_service.resolve_relative_path(relative_path.as_posix())
                    self._file_service.ensure_directory(path.parent)
                    # Reserve exclusively so rollback can only remove our own files.
                    path.touch(exist_ok=False)
                    outputs.append(path)
                    self._image_merge_service.merge_columns(
                        [orders[key] for key in group.orders],
                        [payments[key] for key in group.payments], path,
                    )
                    results.append(repository.create(Attachment(
                        item_id=item_id, material_type_id=payment.id,
                        merge_group_key=group.key, is_derived=True, health=AttachmentHealth.OK,
                        original_filename=MERGED_PAYMENT_ORIGINAL_FILENAME, stored_filename=filename,
                        relative_path=relative_path.as_posix(),
                        file_extension=".png", file_size=self._file_service.get_file_size(path),
                        sha256=self._hash_service.calculate_sha256(path),
                    )))
                if any(self._hash_service.calculate_sha256(s.path) != s.sha256
                       for s in (*inputs.orders, *inputs.payments)):
                    raise PaymentScreenshotMergeError("拼图期间原图发生改变，请重新核对。")
                item.payment_merge_plan = [group.as_dict() for group in groups]
        except Exception as error:
            for path in outputs:
                path.unlink(missing_ok=True)
            if isinstance(error, ImageMergeError):
                raise PaymentScreenshotMergeError(str(error)) from error
            raise
        return results

    @staticmethod
    def _validate_groups(
        groups: Sequence[MergeGroup], orders: dict[str, Path], payments: dict[str, Path]
    ) -> None:
        if not groups:
            raise PaymentScreenshotMergeError("请至少添加一组截图。")
        seen: set[str] = set()
        for index, group in enumerate(groups, 1):
            if not group.orders or not group.payments:
                raise PaymentScreenshotMergeError(f"第 {index} 组需要同时包含订单截图和支付截图。")
            if not set(group.orders) <= orders.keys() or not set(group.payments) <= payments.keys():
                raise PaymentScreenshotMergeError(f"第 {index} 组的原图已变更，请重新选择。")
            for digest in (*group.orders, *group.payments):
                if digest in seen:
                    raise PaymentScreenshotMergeError("同一张原图不能重复分配。")
                seen.add(digest)
        if seen != orders.keys() | payments.keys():
            raise PaymentScreenshotMergeError("还有截图未分组，请重新打开多图拼接，确认所有原图。")


def screenshot_ids(item: Item) -> tuple[int, int] | None:
    ids = {r.material_type.code: r.material_type_id for r in item.requirements if r.required}
    if ORDER_SCREENSHOT_CODE not in ids or PAYMENT_SCREENSHOT_CODE not in ids:
        return None
    return ids[ORDER_SCREENSHOT_CODE], ids[PAYMENT_SCREENSHOT_CODE]


def matches_archive(record: Attachment, storage: StoragePathService) -> bool:
    try:
        path = storage.resolve_relative_path(record.relative_path)
        return HashService().calculate_sha256(path) == record.sha256
    except (OSError, ValueError):
        return False


def checked_payment_results(
    item: Item, records: Sequence[Attachment], storage: StoragePathService,
) -> tuple[list[Attachment | None], str]:
    """Readiness and even forced export must agree about obsolete certificates."""
    ids = screenshot_ids(item)
    if not ids:
        return [], ""
    plan = item.payment_merge_plan
    results = current_payment_results(plan, records, ids[1])
    empty = [None] * (len(results) or 1)
    if not plan and not any(results):
        return empty, ""
    sources = [[a for a in records if a.material_type_id == side and not a.is_derived
                and a.file_extension.lower() in IMAGE_EXTENSIONS] for side in ids]
    if any(not matches_archive(a, storage) for side in sources for a in side):
        return empty, "原图缺失或已变更"
    if plan is not None:
        for side, key in zip(sources, ("orders", "payments")):
            assigned = [digest for group in plan for digest in group[key]]
            actual = {a.sha256 for a in side}
            if actual - set(assigned):
                return empty, "新增截图待拼接"
            if len(assigned) != len(actual) or set(assigned) != actual:
                return empty, "原图缺失或已变更"
    else:
        # Older databases did not record source hashes on the output. Only
        # accept a legacy certificate if its pixels still match the originals.
        if any(len(side) != 1 for side in sources):
            return empty, "请核对旧凭证"
        try:
            paths = [storage.resolve_relative_path(side[0].relative_path) for side in sources]
            expected = ImageMergeService.render_columns([paths[0]], [paths[1]])
            saved = results[0]
            if saved is None or QImage(str(storage.resolve_relative_path(saved.relative_path))).convertToFormat(
                expected.format()
            ) != expected:
                return empty, "请核对旧凭证"
        except (ValueError, OSError):
            return empty, "请核对旧凭证"
    return [a if a and matches_archive(a, storage) else None for a in results], ""


def current_payment_results(
    plan: list[dict[str, list[str]]] | None, attachments: Sequence[Attachment],
    payment_material_type_id: int,
) -> list[Attachment | None]:
    """Return the latest healthy output for each active group, preserving empty slots."""
    latest = {
        attachment.merge_group_key: attachment
        for attachment in sorted(attachments, key=lambda a: a.id)
        if attachment.health is AttachmentHealth.OK and is_merged_payment_screenshot(
            attachment, payment_material_type_id=payment_material_type_id
        )
    }
    if plan is None:
        return [latest.get(None)]  # v0.2.8 and earlier stored one ungrouped certificate.
    return [latest.get(MergeGroup.from_dict(entry).key) for entry in plan]


def is_merged_payment_screenshot(
    attachment: Attachment, *, payment_material_type_id: int
) -> bool:
    """Return whether an attachment was created by this payment merge flow."""
    return (
        attachment.material_type_id == payment_material_type_id
        and attachment.is_derived
        and attachment.original_filename == MERGED_PAYMENT_ORIGINAL_FILENAME
    )
