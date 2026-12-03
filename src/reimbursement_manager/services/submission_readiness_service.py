from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from reimbursement_manager.database import DatabaseManager
from reimbursement_manager.database.models import Attachment, MaterialRequirement
from reimbursement_manager.database.repositories import (
    AttachmentRepository,
    ItemRepository,
)
from reimbursement_manager.domain import AttachmentHealth
from reimbursement_manager.services.file_service import FileService
from reimbursement_manager.services.item_service import ItemNotFoundError
from reimbursement_manager.services.payment_screenshot_merge_service import (
    IMAGE_EXTENSIONS,
    current_payment_results,
)
from reimbursement_manager.services.storage_path_service import StoragePathService


PHYSICAL_PHOTO_CODE = "physical_photo"
INVOICE_CODE = "invoice"
PAYMENT_SCREENSHOT_CODE = "payment_screenshot"
ORDER_SCREENSHOT_CODE = "order_screenshot"
MERGED_PAYMENT_SCREENSHOT_CODE = "merged_payment_screenshot"
MERGED_PAYMENT_SCREENSHOT_NAME = "合并支付截图"

#: Conventional order of the final submission package. Materials outside this
#: list follow in their own template order.
_BASE_SUBMISSION_ORDER = (
    PHYSICAL_PHOTO_CODE,
    INVOICE_CODE,
    PAYMENT_SCREENSHOT_CODE,
)


@dataclass(frozen=True, slots=True)
class MissingSubmissionMaterial:
    code: str
    name: str


@dataclass(frozen=True, slots=True)
class SubmissionMaterial:
    """One entry of an Item's final submission package.

    ``merged_payment`` marks the derived screenshot that replaces both the
    order screenshot and the payment screenshot in the exported package.
    """

    code: str
    name: str
    material_type_id: int
    merged_payment: bool = False


@dataclass(frozen=True, slots=True)
class SubmissionReadinessResult:
    required_count: int
    completed_count: int
    is_ready: bool
    missing: tuple[MissingSubmissionMaterial, ...]


def supports_payment_merge(
    requirements: Iterable[MaterialRequirement],
) -> bool:
    """Return whether an Item can produce a merged payment screenshot.

    The merge joins the order screenshot with the payment screenshot, so it is
    only meaningful when the Item actually requires both of them.
    """
    required_codes = {
        requirement.material_type.code
        for requirement in requirements
        if requirement.required
    }
    return (
        ORDER_SCREENSHOT_CODE in required_codes
        and PAYMENT_SCREENSHOT_CODE in required_codes
    )


def build_submission_materials(
    requirements: Sequence[MaterialRequirement],
) -> tuple[SubmissionMaterial, ...]:
    """Derive the final submission package from an Item's own requirements.

    Templates are free to omit order or payment screenshots. Whatever an Item
    requires is what its submission package contains; the merged payment
    screenshot only exists when both of its sources are required.
    """
    required = sorted(
        (requirement for requirement in requirements if requirement.required),
        key=lambda requirement: (
            requirement.sort_order,
            requirement.material_type_id,
        ),
    )
    by_code = {
        requirement.material_type.code: requirement for requirement in required
    }
    merge_payment = supports_payment_merge(required)

    materials: list[SubmissionMaterial] = []
    for code in _BASE_SUBMISSION_ORDER:
        requirement = by_code.get(code)
        if requirement is None:
            continue
        if code == PAYMENT_SCREENSHOT_CODE and merge_payment:
            materials.append(
                SubmissionMaterial(
                    code=MERGED_PAYMENT_SCREENSHOT_CODE,
                    name=MERGED_PAYMENT_SCREENSHOT_NAME,
                    material_type_id=requirement.material_type_id,
                    merged_payment=True,
                )
            )
            continue
        materials.append(
            SubmissionMaterial(
                code=code,
                name=requirement.material_type.name,
                material_type_id=requirement.material_type_id,
            )
        )

    consumed_codes = set(_BASE_SUBMISSION_ORDER)
    if merge_payment:
        consumed_codes.add(ORDER_SCREENSHOT_CODE)
    for requirement in required:
        code = requirement.material_type.code
        if code in consumed_codes:
            continue
        materials.append(
            SubmissionMaterial(
                code=code,
                name=requirement.material_type.name,
                material_type_id=requirement.material_type_id,
            )
        )
    return tuple(materials)


class SubmissionReadinessService:
    """Derive whether an Item has the files its final submission package needs."""

    def __init__(
        self,
        database: DatabaseManager,
        storage_path_service: StoragePathService,
        *,
        file_service: FileService | None = None,
    ) -> None:
        self._database = database
        self._storage_path_service = storage_path_service
        self._file_service = file_service or FileService()

    def calculate(self, item_id: int) -> SubmissionReadinessResult:
        with self._database.transaction() as session:
            item = ItemRepository(session).get_by_id_with_requirements(item_id)
            if item is None:
                raise ItemNotFoundError(item_id)

            attachment_repository = AttachmentRepository(session)
            attachments = attachment_repository.list_by_item(item_id)
            self._refresh_attachment_health(attachments, attachment_repository)

            materials = build_submission_materials(item.requirements)
            missing: list[MissingSubmissionMaterial] = []
            for material in materials:
                if material.merged_payment:
                    results = current_payment_results(
                        item.payment_merge_plan, attachments, material.material_type_id
                    )
                    gaps = [str(i) for i, result in enumerate(results, 1) if result is None]
                    source_types = {
                        r.material_type_id for r in item.requirements
                        if r.material_type.code in (ORDER_SCREENSHOT_CODE, PAYMENT_SCREENSHOT_CODE)
                    }
                    assigned = {
                        digest for group in item.payment_merge_plan or ()
                        for side in ("orders", "payments") for digest in group[side]
                    }
                    new_sources = item.payment_merge_plan is not None and any(
                        a.material_type_id in source_types and not a.is_derived
                        and a.health is AttachmentHealth.OK and a.file_extension.lower() in IMAGE_EXTENSIONS
                        and a.sha256 not in assigned for a in attachments
                    )
                    if gaps or new_sources:
                        name = material.name
                        if gaps and len(results) > 1:
                            name += f"（第 {'、'.join(gaps)} 组）"
                        if new_sources:
                            name += "（新增截图待拼接）"
                        missing.append(MissingSubmissionMaterial(material.code, name))
                elif not any(
                    attachment.health is AttachmentHealth.OK and not attachment.is_derived
                    and attachment.material_type_id == material.material_type_id
                    for attachment in attachments
                ):
                    missing.append(MissingSubmissionMaterial(material.code, material.name))
            required_count = len(materials)
            completed_count = required_count - len(missing)
            return SubmissionReadinessResult(
                required_count=required_count,
                completed_count=completed_count,
                is_ready=not missing,
                missing=tuple(missing),
            )

    def _refresh_attachment_health(
        self,
        attachments: list[Attachment],
        repository: AttachmentRepository,
    ) -> None:
        for attachment in attachments:
            health = self._get_attachment_health(attachment)
            if attachment.health is not health:
                attachment.health = health
                repository.update(attachment)

    def _get_attachment_health(self, attachment: Attachment) -> AttachmentHealth:
        try:
            absolute_path = self._storage_path_service.resolve_relative_path(
                attachment.relative_path
            )
            exists = self._file_service.file_exists(absolute_path)
        except (OSError, ValueError):
            exists = False
        return AttachmentHealth.OK if exists else AttachmentHealth.MISSING
