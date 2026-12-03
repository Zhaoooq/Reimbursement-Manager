from collections.abc import Iterator
from datetime import date
from pathlib import Path

import pytest
from sqlalchemy import event, func, select
from sqlalchemy.orm import Session

from reimbursement_manager.database import DatabaseManager
from reimbursement_manager.database.models import (
    Attachment,
    Base,
    Item,
    MaterialRequirement,
    ReimbursementBatch,
)
from reimbursement_manager.database.repositories import (
    BatchRepository,
    ItemRepository,
    MaterialTypeRepository,
)
from reimbursement_manager.domain import ReimbursementStatus
from reimbursement_manager.services import (
    BatchNotFoundError,
    AttachmentService,
    ItemSequenceAlreadyExistsError,
    ItemService,
    StoragePathService,
    TemplateNotFoundError,
    TemplateService,
)


@pytest.fixture
def database() -> Iterator[DatabaseManager]:
    manager = DatabaseManager.in_memory()
    Base.metadata.create_all(manager.engine)
    try:
        yield manager
    finally:
        manager.dispose()


def create_batch(database: DatabaseManager, name: str = "实验耗材") -> int:
    with database.transaction() as session:
        batch = BatchRepository(session).create(ReimbursementBatch(name=name))
        return batch.id


def test_create_item_copies_template_materials_and_all_item_fields(
    database: DatabaseManager,
) -> None:
    template = TemplateService(database).ensure_default_template()
    batch_id = create_batch(database)

    item = ItemService(database).create_item(
        batch_id=batch_id,
        template_id=template.id,
        sequence_number=1,
        name="树莓派 Zero 2 W",
        purchase_date=date(2026, 8, 28),
        merchant="电子器材店",
        platform="淘宝",
        order_number="ORDER-001",
        quantity=2,
        unit_price_cents=12900,
        total_amount_cents=25800,
        notes="实验控制器",
    )

    assert item.id is not None
    assert item.batch_id == batch_id
    assert item.sequence_number == 1
    assert item.name == "树莓派 Zero 2 W"
    assert item.purchase_date == date(2026, 8, 28)
    assert item.merchant == "电子器材店"
    assert item.platform == "淘宝"
    assert item.order_number == "ORDER-001"
    assert item.quantity == 2
    assert item.unit_price_cents == 12900
    assert item.total_amount_cents == 25800
    assert item.status is ReimbursementStatus.COLLECTING
    assert item.notes == "实验控制器"
    assert [
        (value.material_type.code, value.required, value.sort_order)
        for value in item.requirements
    ] == [
        ("physical_photo", True, 1),
        ("payment_screenshot", True, 2),
        ("invoice", True, 3),
        ("order_screenshot", True, 4),
    ]


def test_existing_item_requirements_follow_template_changes(
    database: DatabaseManager,
) -> None:
    template_service = TemplateService(database)
    template = template_service.ensure_default_template()
    item_service = ItemService(database)
    item = item_service.create_item(
        batch_id=create_batch(database),
        template_id=template.id,
        sequence_number=1,
        name="树莓派 Zero 2 W",
        total_amount_cents=100,
    )

    template_service.set_material_required(
        template.id, "invoice", required=False
    )
    template_service.remove_material(template.id, "order_screenshot")

    stored = item_service.get_item(item.id)
    assert [
        (value.material_type.code, value.required)
        for value in stored.requirements
    ] == [
        ("physical_photo", True),
        ("payment_screenshot", True),
        ("invoice", False),
    ]

    template_service.add_material(template.id, "order_detail", required=False)
    assert item_service.get_item(item.id).requirements[-1].material_type.code == "order_detail"
    new_item = item_service.create_item(
        batch_id=item.batch_id,
        template_id=template.id,
        sequence_number=2,
        name="新采购物品",
    )
    assert [
        (value.material_type.code, value.required)
        for value in new_item.requirements
    ] == [
        ("physical_photo", True),
        ("payment_screenshot", True),
        ("invoice", False),
        ("order_detail", False),
    ]


def test_template_sync_preserves_uploads_status_and_other_templates(
    database: DatabaseManager, tmp_path: Path
) -> None:
    templates = TemplateService(database)
    templates.ensure_default_template()
    original = templates.create_template("原模板", materials={"invoice": True})
    other = templates.create_template("另一模板", materials={"invoice": True})
    batch = create_batch(database)
    items = ItemService(database)
    first = items.create_item(batch_id=batch, template_id=original.id, sequence_number=1, name="甲")
    second = items.create_item(batch_id=batch, template_id=other.id, sequence_number=2, name="乙")
    storage = StoragePathService(tmp_path / "archive")
    attachments = AttachmentService(database, storage)
    source = tmp_path / "发票.pdf"
    source.write_bytes(b"invoice")
    uploaded = attachments.add_attachment(
        item_id=first.id, material_type_id=first.requirements[0].material_type_id,
        source_path=source,
    )
    with database.transaction() as session:
        session.get(Item, first.id).status = ReimbursementStatus.SUBMITTED

    templates.update_template(original.id, name="新名称", materials={"order_detail": True})
    stored = items.get_item(first.id)
    assert stored.status is ReimbursementStatus.SUBMITTED
    assert {r.material_type.code: r.required for r in stored.requirements} == {
        "order_detail": True,
    }
    assert storage.resolve_relative_path(uploaded.relative_path).read_bytes() == b"invoice"
    assert [a.id for a in attachments.list_attachments(first.id)] == [uploaded.id]
    assert [(r.material_type.code, r.required) for r in items.get_item(second.id).requirements] == [
        ("invoice", True)
    ]

    templates.delete_template(original.id)
    assert items.get_item(first.id).template_id is None
    assert len(items.get_item(first.id).requirements) == 1
    items.assign_template(first.id, other.id)
    assert items.get_item(first.id).template_id == other.id
    assert [(r.material_type.code, r.required) for r in items.get_item(first.id).requirements] == [
        ("invoice", True)
    ]


def test_failed_template_save_rolls_back_all_linked_items(
    database: DatabaseManager, monkeypatch: pytest.MonkeyPatch
) -> None:
    templates = TemplateService(database)
    templates.ensure_default_template()
    template = templates.create_template("原名", materials={"invoice": True})
    items = ItemService(database)
    batch = create_batch(database)
    first = items.create_item(batch_id=batch, template_id=template.id, sequence_number=1, name="甲")
    second = items.create_item(batch_id=batch, template_id=template.id, sequence_number=2, name="乙")
    write = ItemRepository.create_requirement

    def fail_one(repository: ItemRepository, requirement: MaterialRequirement) -> MaterialRequirement:
        if requirement.item.id == second.id:
            raise RuntimeError("注入故障")
        return write(repository, requirement)

    monkeypatch.setattr(ItemRepository, "create_requirement", fail_one)
    with pytest.raises(RuntimeError, match="注入故障"):
        templates.update_template(template.id, name="改名", materials={"order_detail": True})
    assert templates.get_template(template.id).name == "原名"
    for item in (first, second):
        assert [r.material_type.code for r in items.get_item(item.id).requirements] == ["invoice"]


def test_create_item_validates_parents_values_and_duplicate_sequence(
    database: DatabaseManager,
) -> None:
    template = TemplateService(database).ensure_default_template()
    batch_id = create_batch(database)
    service = ItemService(database)

    with pytest.raises(ValueError, match="总金额"):
        service.create_item(
            batch_id=batch_id, template_id=template.id, sequence_number=1,
            name="冲突金额", quantity=2, unit_price_cents=20001, total_amount_cents=20001,
        )

    with pytest.raises(BatchNotFoundError):
        service.create_item(
            batch_id=999_999,
            template_id=template.id,
            sequence_number=1,
            name="不存在的批次",
        )
    with pytest.raises(TemplateNotFoundError):
        service.create_item(
            batch_id=batch_id,
            template_id=999_999,
            sequence_number=1,
            name="不存在的模板",
        )
    with pytest.raises(ValueError, match="name"):
        service.create_item(
            batch_id=batch_id,
            template_id=template.id,
            sequence_number=1,
            name="  ",
        )
    with pytest.raises(ValueError, match="sequence_number"):
        service.create_item(
            batch_id=batch_id,
            template_id=template.id,
            sequence_number=0,
            name="无效序号",
        )
    with pytest.raises(ValueError, match="quantity"):
        service.create_item(
            batch_id=batch_id,
            template_id=template.id,
            sequence_number=1,
            name="无效数量",
            quantity=0,
        )
    with pytest.raises(ValueError, match="total_amount_cents"):
        service.create_item(
            batch_id=batch_id,
            template_id=template.id,
            sequence_number=1,
            name="无效金额",
            total_amount_cents=-1,
        )

    service.create_item(
        batch_id=batch_id,
        template_id=template.id,
        sequence_number=1,
        name="第一个物品",
    )
    with pytest.raises(ItemSequenceAlreadyExistsError):
        service.create_item(
            batch_id=batch_id,
            template_id=template.id,
            sequence_number=1,
            name="重复序号",
        )


def test_requirement_copy_failure_rolls_back_item_and_requirements(
    database: DatabaseManager, monkeypatch: pytest.MonkeyPatch
) -> None:
    template = TemplateService(database).ensure_default_template()
    batch_id = create_batch(database)
    original_create_requirement = ItemRepository.create_requirement
    call_count = 0

    def fail_on_second_requirement(
        repository: ItemRepository, requirement: MaterialRequirement
    ) -> MaterialRequirement:
        nonlocal call_count
        call_count += 1
        if call_count == 2:
            raise RuntimeError("simulated requirement copy failure")
        return original_create_requirement(repository, requirement)

    monkeypatch.setattr(
        ItemRepository, "create_requirement", fail_on_second_requirement
    )

    with pytest.raises(RuntimeError, match="simulated requirement copy failure"):
        ItemService(database).create_item(
            batch_id=batch_id,
            template_id=template.id,
            sequence_number=1,
            name="必须整体回滚",
        )

    with database.transaction() as session:
        item_count = session.scalar(select(func.count()).select_from(Item))
        requirement_count = session.scalar(
            select(func.count()).select_from(MaterialRequirement)
        )
    assert item_count == 0
    assert requirement_count == 0


def test_search_items_matches_name_merchant_and_order_number(
    database: DatabaseManager,
) -> None:
    template = TemplateService(database).ensure_default_template()
    first_batch_id = create_batch(database, "实验耗材")
    second_batch_id = create_batch(database, "办公用品")
    service = ItemService(database)
    service.create_item(
        batch_id=first_batch_id,
        template_id=template.id,
        sequence_number=1,
        name="树莓派 Zero 2 W",
        merchant="电子器材店",
        order_number="ORDER-001",
    )
    service.create_item(
        batch_id=second_batch_id,
        template_id=template.id,
        sequence_number=1,
        name="HDMI 转接头",
        merchant="办公商城",
        order_number="ORDER-002",
    )

    assert [item.name for item in service.search_items("树莓派")] == [
        "树莓派 Zero 2 W"
    ]
    assert [item.name for item in service.search_items("电子器材")] == [
        "树莓派 Zero 2 W"
    ]
    assert [item.name for item in service.search_items("order-002")] == [
        "HDMI 转接头"
    ]
    assert [item.name for item in service.search_items()] == [
        "树莓派 Zero 2 W",
        "HDMI 转接头",
    ]


def test_delete_item_without_attachments_removes_item_and_requirements(
    database: DatabaseManager,
) -> None:
    template = TemplateService(database).ensure_default_template()
    item = ItemService(database).create_item(
        batch_id=create_batch(database),
        template_id=template.id,
        sequence_number=1,
        name="无附件物品",
    )

    ItemService(database).delete_item(item.id)

    with database.transaction() as session:
        assert session.get(Item, item.id) is None
        requirement_count = session.scalar(
            select(func.count()).select_from(MaterialRequirement)
        )
    assert requirement_count == 0


def test_delete_item_moves_attachments_to_trash(
    database: DatabaseManager, tmp_path
) -> None:
    template = TemplateService(database).ensure_default_template()
    batch_id = create_batch(database)
    storage = StoragePathService(tmp_path / "archive")
    attachments = AttachmentService(database, storage)
    items = ItemService(database, attachments)
    item = items.create_item(
        batch_id=batch_id,
        template_id=template.id,
        sequence_number=1,
        name="含附件物品",
    )
    with database.transaction() as session:
        invoice = MaterialTypeRepository(session).get_by_code("invoice")
        assert invoice is not None
        invoice_id = invoice.id
    source = tmp_path / "invoice.pdf"
    source.write_bytes(b"invoice")
    attachment = attachments.add_attachment(
        item_id=item.id, material_type_id=invoice_id, source_path=source
    )
    original_path = storage.resolve_relative_path(attachment.relative_path)
    trash_path = storage.get_attachment_trash_path(
        attachment_id=attachment.id, relative_path=attachment.relative_path
    )

    items.delete_item(item.id)

    assert not original_path.exists()
    assert trash_path.read_bytes() == b"invoice"
    with database.transaction() as session:
        assert session.get(Item, item.id) is None
        assert session.get(Attachment, attachment.id) is None


def test_delete_item_restores_files_when_item_database_delete_fails(
    database: DatabaseManager, tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    template = TemplateService(database).ensure_default_template()
    storage = StoragePathService(tmp_path / "archive")
    attachments = AttachmentService(database, storage)
    items = ItemService(database, attachments)
    item = items.create_item(
        batch_id=create_batch(database),
        template_id=template.id,
        sequence_number=1,
        name="回滚物品",
    )
    with database.transaction() as session:
        invoice = MaterialTypeRepository(session).get_by_code("invoice")
        assert invoice is not None
        invoice_id = invoice.id
    source = tmp_path / "invoice.pdf"
    source.write_bytes(b"invoice")
    attachment = attachments.add_attachment(
        item_id=item.id, material_type_id=invoice_id, source_path=source
    )
    original_path = storage.resolve_relative_path(attachment.relative_path)
    trash_path = storage.get_attachment_trash_path(
        attachment_id=attachment.id, relative_path=attachment.relative_path
    )

    def fail_item_delete(repository: ItemRepository, entity: Item) -> None:
        del repository, entity
        raise RuntimeError("simulated item database delete failure")

    monkeypatch.setattr(ItemRepository, "delete", fail_item_delete)

    with pytest.raises(RuntimeError, match="simulated item database delete failure"):
        items.delete_item(item.id)

    assert original_path.read_bytes() == b"invoice"
    assert not trash_path.exists()
    with database.transaction() as session:
        assert session.get(Item, item.id) is not None
        assert session.get(Attachment, attachment.id) is not None


def add_invoice_attachment(
    database: DatabaseManager,
    attachments: AttachmentService,
    *,
    item_id: int,
    source_path: Path,
) -> Attachment:
    with database.transaction() as session:
        invoice = MaterialTypeRepository(session).get_by_code("invoice")
        assert invoice is not None
        invoice_id = invoice.id
    source_path.write_bytes(b"invoice")
    return attachments.add_attachment(
        item_id=item_id, material_type_id=invoice_id, source_path=source_path
    )


def test_delete_item_compacts_following_sequence_numbers(
    database: DatabaseManager, tmp_path
) -> None:
    template = TemplateService(database).ensure_default_template()
    batch_id = create_batch(database)
    storage = StoragePathService(tmp_path / "archive")
    items = ItemService(database, AttachmentService(database, storage))
    items.create_item(
        batch_id=batch_id,
        template_id=template.id,
        sequence_number=1,
        name="第一个物品",
    )
    second = items.create_item(
        batch_id=batch_id,
        template_id=template.id,
        sequence_number=2,
        name="第二个物品",
    )
    items.create_item(
        batch_id=batch_id,
        template_id=template.id,
        sequence_number=3,
        name="第三个物品",
    )

    items.delete_item(second.id)

    assert [
        (item.name, item.sequence_number)
        for item in items.list_items_by_batch(batch_id)
    ] == [("第一个物品", 1), ("第三个物品", 2)]
    assert items.allocate_sequence(batch_id) == 3


def test_allocate_sequence_closes_old_gaps_before_adding_an_item(
    database: DatabaseManager, tmp_path
) -> None:
    template = TemplateService(database).ensure_default_template()
    batch_id = create_batch(database)
    storage = StoragePathService(tmp_path / "archive")
    attachments = AttachmentService(database, storage)
    items = ItemService(database, attachments)
    items.create_item(
        batch_id=batch_id,
        template_id=template.id,
        sequence_number=1,
        name="第一个物品",
    )
    third = items.create_item(
        batch_id=batch_id,
        template_id=template.id,
        sequence_number=3,
        name="第三个物品",
    )
    attachment = add_invoice_attachment(
        database,
        attachments,
        item_id=third.id,
        source_path=tmp_path / "invoice.pdf",
    )
    original_path = storage.resolve_relative_path(attachment.relative_path)

    assert items.allocate_sequence(batch_id) == 3

    assert [
        (item.name, item.sequence_number)
        for item in items.list_items_by_batch(batch_id)
    ] == [("第一个物品", 1), ("第三个物品", 2)]
    refreshed = attachments.list_attachments(third.id)[0]
    assert refreshed.stored_filename == "002_第三个物品_发票_01.pdf"
    assert storage.resolve_relative_path(refreshed.relative_path).exists()
    assert not original_path.exists()


def test_delete_item_moves_archive_files_to_the_compacted_sequence(
    database: DatabaseManager, tmp_path
) -> None:
    template = TemplateService(database).ensure_default_template()
    batch_id = create_batch(database)
    storage = StoragePathService(tmp_path / "archive")
    attachments = AttachmentService(database, storage)
    items = ItemService(database, attachments)
    first = items.create_item(
        batch_id=batch_id,
        template_id=template.id,
        sequence_number=1,
        name="第一个物品",
    )
    second = items.create_item(
        batch_id=batch_id,
        template_id=template.id,
        sequence_number=2,
        name="第二个物品",
    )
    attachment = add_invoice_attachment(
        database,
        attachments,
        item_id=second.id,
        source_path=tmp_path / "invoice.pdf",
    )
    original_path = storage.resolve_relative_path(attachment.relative_path)
    assert original_path.parent.name == "002_第二个物品"
    assert original_path.name == "002_第二个物品_发票_01.pdf"

    items.delete_item(first.id)

    refreshed = attachments.list_attachments(second.id)[0]
    assert refreshed.stored_filename == "001_第二个物品_发票_01.pdf"
    new_path = storage.resolve_relative_path(refreshed.relative_path)
    assert new_path.parent.name == "001_第二个物品"
    assert new_path.read_bytes() == b"invoice"
    assert not original_path.exists()
    assert items.get_item(second.id).sequence_number == 1


def test_compact_sequences_restores_files_when_a_storage_rename_fails(
    database: DatabaseManager, tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    template = TemplateService(database).ensure_default_template()
    batch_id = create_batch(database)
    storage = StoragePathService(tmp_path / "archive")
    attachments = AttachmentService(database, storage)
    items = ItemService(database, attachments)
    original_paths: list[Path] = []
    for sequence_number, name in ((2, "甲"), (3, "乙"), (4, "丙")):
        item = items.create_item(
            batch_id=batch_id,
            template_id=template.id,
            sequence_number=sequence_number,
            name=name,
        )
        attachment = add_invoice_attachment(
            database,
            attachments,
            item_id=item.id,
            source_path=tmp_path / f"{sequence_number}.pdf",
        )
        original_paths.append(
            storage.resolve_relative_path(attachment.relative_path)
        )

    original_rename = AttachmentService.rename_item_storage
    call_count = 0

    def fail_on_second_rename(
        service: AttachmentService,
        session,
        *,
        item: Item,
        batch,
        new_sequence_number: int,
    ) -> list:
        nonlocal call_count
        call_count += 1
        if call_count == 2:
            raise OSError("simulated storage rename failure")
        return original_rename(
            service,
            session,
            item=item,
            batch=batch,
            new_sequence_number=new_sequence_number,
        )

    monkeypatch.setattr(
        AttachmentService, "rename_item_storage", fail_on_second_rename
    )

    with pytest.raises(OSError, match="simulated storage rename failure"):
        items.compact_sequences(batch_id)

    assert [
        (item.name, item.sequence_number)
        for item in items.list_items_by_batch(batch_id)
    ] == [("甲", 2), ("乙", 3), ("丙", 4)]
    for original_path in original_paths:
        assert original_path.read_bytes() == b"invoice"


def test_edit_renames_archived_file_atomically_and_preserves_status(
    database: DatabaseManager, tmp_path: Path
) -> None:
    template = TemplateService(database).ensure_default_template()
    storage = StoragePathService(tmp_path / "archive")
    attachments = AttachmentService(database, storage)
    items = ItemService(database, attachments)
    item = items.create_item(batch_id=create_batch(database), template_id=template.id,
                             sequence_number=1, name="配件", quantity=2, unit_price_cents=19999)
    source = tmp_path / "invoice.pdf"
    invoice = add_invoice_attachment(database, attachments, item_id=item.id, source_path=source)
    original = storage.resolve_relative_path(invoice.relative_path)
    with database.transaction() as session:
        session.get(Item, item.id).status = ReimbursementStatus.SUBMITTED

    def save() -> Item:
        return items.update_item(
            item.id, name="零件", quantity=3, unit_price_cents=20001, template_id=template.id,
            purchase_date=date(2026, 12, 3), platform="网店", merchant="商户",
            order_number="P12", notes="说明",
        )

    def fail_commit(session: Session) -> None:
        raise RuntimeError("injected commit failure")

    event.listen(Session, "before_commit", fail_commit)
    try:
        with pytest.raises(RuntimeError, match="injected commit failure"):
            save()
    finally:
        event.remove(Session, "before_commit", fail_commit)
    assert original.read_bytes() == b"invoice"
    assert items.get_item(item.id).name == "配件"
    assert attachments.list_attachments(item.id)[0].relative_path == invoice.relative_path
    updated = save()
    assert updated.status is ReimbursementStatus.SUBMITTED
    assert (updated.total_amount_cents, updated.order_number, updated.purchase_date) == (60003, "P12", date(2026, 12, 3))
    assert "入库单" not in [r.material_type.name for r in updated.requirements if r.required]
    archived = attachments.get_attachment_path(invoice.id)
    assert archived.name == "001_零件_发票_01.pdf"
    assert archived.parent.name == "001_零件" and archived.read_bytes() == source.read_bytes()
    assert not original.exists()


def test_edit_unlinked_legacy_item_preserves_amount_and_materials(database: DatabaseManager) -> None:
    templates = TemplateService(database)
    template = templates.ensure_default_template()
    items = ItemService(database)
    item = items.create_item(batch_id=create_batch(database), template_id=template.id, sequence_number=1,
                             name="旧物品", quantity=3, total_amount_cents=100)
    templates.delete_template(template.id)
    updated = items.update_item(item.id, name=item.name, quantity=3, unit_price_cents=None,
                                template_id=None, purchase_date=None, merchant=None, platform=None,
                                order_number=None, notes="新备注")
    assert updated.unit_price_cents is None and updated.total_amount_cents == 100
    assert updated.template_id is None and len(updated.requirements) == 4
