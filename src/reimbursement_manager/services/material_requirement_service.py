from collections.abc import Sequence

from sqlalchemy.orm import Session

from reimbursement_manager.database.models import (
    Item, MaterialRequirement, MaterialType, TemplateMaterial,
)
from reimbursement_manager.database.repositories import ItemRepository, MaterialTypeRepository
from reimbursement_manager.database.seed import WAREHOUSE_RECEIPT
from reimbursement_manager.domain.enums import WarehouseReceiptChoice


def sync_item_requirements(
    session: Session, item: Item, materials: Sequence[TemplateMaterial | MaterialRequirement]
) -> None:
    """Apply the template and the item's explicit warehouse receipt preference."""
    desired = {
        material.material_type_id: (material.required, material.sort_order)
        for material in materials
    }
    if item.warehouse_receipt_choice != WarehouseReceiptChoice.FOLLOW_TEMPLATE:
        types = MaterialTypeRepository(session)
        receipt = types.get_by_code(WAREHOUSE_RECEIPT.code)
        if item.warehouse_receipt_choice == WarehouseReceiptChoice.REQUIRED:
            if receipt is None:
                receipt = types.create(MaterialType(
                    code=WAREHOUSE_RECEIPT.code, name=WAREHOUSE_RECEIPT.name,
                    description=WAREHOUSE_RECEIPT.description,
                ))
            if receipt.id in desired:
                _, position = desired[receipt.id]
            else:
                position = max((m.sort_order for m in materials), default=0) + 1
            desired[receipt.id] = (True, position)
        elif receipt is not None:
            desired.pop(receipt.id, None)

    existing = {row.material_type_id: row for row in item.requirements}
    for type_id in existing.keys() - desired.keys():
        item.requirements.remove(existing[type_id])

    repository = ItemRepository(session)
    for type_id, (required, sort_order) in desired.items():
        requirement = existing.get(type_id)
        if requirement is None:
            repository.create_requirement(
                MaterialRequirement(item=item, material_type_id=type_id,
                                    required=required, sort_order=sort_order)
            )
        else:
            requirement.required = required
            requirement.sort_order = sort_order
