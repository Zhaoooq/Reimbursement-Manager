from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from zipfile import ZipFile

import pytest
from PySide6.QtGui import QColor, QImage

from reimbursement_manager.database import DatabaseManager
from reimbursement_manager.database.models import Item
from reimbursement_manager.domain.payment_merge import MergeGroup
from reimbursement_manager.database.models import Base
from reimbursement_manager.database.repositories import MaterialTypeRepository
from reimbursement_manager.domain.enums import WarehouseReceiptChoice
from reimbursement_manager.services import (
    AttachmentService,
    BatchService,
    CompletenessService,
    ExportService,
    ExportTargetExistsError,
    ItemService,
    PaymentScreenshotMergeService,
    StoragePathService,
    SubmissionMaterialsIncompleteError,
    SubmissionReadinessService,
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


def write_image(path: Path, *, color: str) -> Path:
    image = QImage(3, 2, QImage.Format.Format_RGB32)
    image.fill(QColor(color))
    assert image.save(str(path), "PNG")
    return path


def create_collected_item(
    database: DatabaseManager, tmp_path: Path
) -> tuple[int, AttachmentService, StoragePathService]:
    batch = BatchService(database).create_batch(name="实验耗材报销")
    template = TemplateService(database).ensure_default_template()
    item = ItemService(database).create_item(
        batch_id=batch.id,
        template_id=template.id,
        sequence_number=1,
        name="树莓派 Zero 2 W",
    )
    with database.transaction() as session:
        material_types = MaterialTypeRepository(session)
        material_type_ids = {
            code: material_types.get_by_code(code).id  # type: ignore[union-attr]
            for code in (
                "physical_photo",
                "invoice",
                "order_screenshot",
                "payment_screenshot",
            )
        }

    storage = StoragePathService(tmp_path / "archive")
    attachments = AttachmentService(database, storage)
    source_paths = {
        "physical_photo": write_image(tmp_path / "photo.png", color="red"),
        "invoice": tmp_path / "invoice.pdf",
        "order_screenshot": write_image(tmp_path / "order.png", color="green"),
        "payment_screenshot": write_image(
            tmp_path / "payment.png", color="blue"
        ),
    }
    source_paths["invoice"].write_bytes(b"invoice one")
    for code, source_path in source_paths.items():
        attachments.add_attachment(
            item_id=item.id,
            material_type_id=material_type_ids[code],
            source_path=source_path,
        )
    return item.id, attachments, storage


def material_type_id(database: DatabaseManager, code: str) -> int:
    with database.transaction() as session:
        material_type = MaterialTypeRepository(session).get_by_code(code)
        assert material_type is not None
        return material_type.id


def make_ready_export_service(
    database: DatabaseManager, tmp_path: Path
) -> tuple[int, AttachmentService, StoragePathService, ExportService]:
    item_id, attachments, storage = create_collected_item(database, tmp_path)
    PaymentScreenshotMergeService(database, storage).generate(item_id)
    return item_id, attachments, storage, ExportService(database, storage)


def test_exports_only_final_submission_materials_and_renames_merge(
    database: DatabaseManager, tmp_path: Path
) -> None:
    item_id, _, _, exporter = make_ready_export_service(database, tmp_path)

    result = exporter.export_item(item_id, tmp_path / "export")

    names = sorted(path.name for path in result.exported_files)
    assert len(names) == 3
    assert any("实物图_01.png" in name for name in names)
    assert any("发票_01.pdf" in name for name in names)
    assert any("支付截图_01.png" in name for name in names)
    assert not any("订单截图" in name for name in names)
    assert not any("合并" in name for name in names)
    assert all(path.is_file() for path in result.exported_files)


def test_regrouping_exports_only_current_groups_and_reports_missing_group(
    database: DatabaseManager, tmp_path: Path
) -> None:
    item_id, attachments, storage = create_collected_item(database, tmp_path)
    merge = PaymentScreenshotMergeService(database, storage)
    export = ExportService(database, storage)
    readiness = SubmissionReadinessService(database, storage)
    batch_id = ItemService(database).get_item(item_id).batch_id
    for code, color in (("order_screenshot", "yellow"), ("payment_screenshot", "black")):
        attachments.add_attachment(
            item_id=item_id, material_type_id=material_type_id(database, code),
            source_path=write_image(tmp_path / f"{color}.png", color=color),
        )
    inputs = merge.get_inputs(item_id)
    groups = [MergeGroup((o.sha256,), (p.sha256,)) for o, p in zip(inputs.orders, inputs.payments)]
    first, old_second = merge.generate_groups(item_id, groups)
    extra = attachments.add_attachment(
        item_id=item_id, material_type_id=material_type_id(database, "payment_screenshot"),
        source_path=write_image(tmp_path / "more.png", color="magenta"),
    )
    assert "新增截图待拼接" in readiness.calculate(item_id).missing[0].name
    groups[1] = MergeGroup(groups[1].orders, (extra.sha256, *groups[1].payments))
    kept, second = merge.generate_groups(item_id, groups)
    assert kept.id == first.id and second.id != old_second.id
    expected = [storage.resolve_relative_path(a.relative_path).read_bytes() for a in (first, second)]
    image = QImage(str(storage.resolve_relative_path(second.relative_path)))
    assert image.pixelColor(3, 0) == QColor("magenta")
    assert image.pixelColor(3, 2) == QColor("black")
    result = export.export_item(item_id, tmp_path / "item")
    assert [p.read_bytes() for p in result.exported_files if "支付截图" in p.name] == expected
    directory = export.export_batch(batch_id, tmp_path / "batch").output_path
    assert [p.read_bytes() for p in sorted(directory.rglob("*支付截图*.png"))] == expected
    archive = export.export_batch_zip(batch_id, tmp_path / "zip").output_path
    with ZipFile(archive) as bundle:
        assert [bundle.read(n) for n in sorted(bundle.namelist()) if "支付截图" in n] == expected

    storage.resolve_relative_path(second.relative_path).unlink()
    assert readiness.calculate(item_id).missing[0].name == "合并支付截图（第 2 组）"
    forced = export.export_batch(batch_id, tmp_path / "forced", force=True)
    assert len(list(forced.output_path.rglob("*支付截图*.png"))) == 1
    assert "第 2 组" in forced.report_path.read_text(encoding="utf-8")
    merge.generate_groups(item_id, [merge.get_inputs(item_id).combined_group()])
    combined = export.export_item(item_id, tmp_path / "regrouped")
    assert len([p for p in combined.exported_files if "支付截图" in p.name]) == 1


def test_ungrouped_legacy_certificates_still_export_the_latest(
    database: DatabaseManager, tmp_path: Path
) -> None:
    item_id, _, storage, export = make_ready_export_service(database, tmp_path)
    latest = PaymentScreenshotMergeService(database, storage).generate(item_id)
    with database.transaction() as session:
        item = session.get(Item, item_id)
        item.payment_merge_plan = None
        for record in item.attachments:
            record.merge_group_key = None
    result = export.export_item(item_id, tmp_path / "legacy")
    certificates = [p.read_bytes() for p in result.exported_files if "支付截图" in p.name]
    assert certificates == [storage.resolve_relative_path(latest.relative_path).read_bytes()]


def test_item_receipt_choice_controls_missing_materials_and_export(
    database: DatabaseManager, tmp_path: Path
) -> None:
    templates = TemplateService(database)
    templates.ensure_default_template()
    template = templates.create_template("设备", materials={"warehouse_receipt": False})
    items = ItemService(database)
    batch = BatchService(database).create_batch(name="设备")
    storage = StoragePathService(tmp_path / "archive")
    readiness = SubmissionReadinessService(database, storage)
    follow = items.create_item(batch_id=batch.id, template_id=template.id, sequence_number=1,
                               name="设备", unit_price_cents=20_001, quantity=3)
    required = items.create_item(batch_id=batch.id, template_id=template.id, sequence_number=2,
                                 name="配件", unit_price_cents=500,
                                 warehouse_receipt_choice=WarehouseReceiptChoice.REQUIRED)
    excluded = items.create_item(batch_id=batch.id, template_id=template.id, sequence_number=3,
                                 name="器材", unit_price_cents=50_000,
                                 warehouse_receipt_choice=WarehouseReceiptChoice.EXCLUDED)
    assert follow.total_amount_cents == 60_003
    assert readiness.calculate(follow.id).is_ready
    templates.set_material_required(template.id, "warehouse_receipt", required=True)
    assert [m.code for m in readiness.calculate(follow.id).missing] == ["warehouse_receipt"]
    assert readiness.calculate(excluded.id).is_ready
    templates.remove_material(template.id, "warehouse_receipt")
    assert readiness.calculate(follow.id).is_ready
    assert [m.code for m in readiness.calculate(required.id).missing] == ["warehouse_receipt"]
    source = tmp_path / "收货.pdf"
    source.write_bytes(b"receipt")
    attachments = AttachmentService(database, storage)
    receipt = attachments.add_attachment(
        item_id=required.id, material_type_id=material_type_id(database, "warehouse_receipt"),
        source_path=source,
    )
    assert readiness.calculate(required.id).is_ready
    result = ExportService(database, storage).export_item(required.id, tmp_path / "export")
    assert [(path.name, path.read_bytes()) for path in result.exported_files] == [
        ("002_配件_入库单_01.pdf", b"receipt")
    ]
    second = templates.create_template("无入库单", materials={})
    items.assign_template(required.id, second.id)
    assert items.get_item(required.id).requirements[0].required
    updated = items.update_item(
        required.id, name="配件", quantity=2, unit_price_cents=30_000, template_id=second.id,
        purchase_date=None, merchant=None, platform=None, order_number=None, notes=None,
        warehouse_receipt_choice=WarehouseReceiptChoice.FOLLOW_TEMPLATE,
    )
    assert updated.requirements == []
    assert readiness.calculate(required.id).required_count == 0
    assert attachments.get_attachment_path(receipt.id).read_bytes() == b"receipt"


def test_exports_all_physical_photos_in_deterministic_order(
    database: DatabaseManager, tmp_path: Path
) -> None:
    item_id, attachments, _, exporter = make_ready_export_service(database, tmp_path)
    attachments.add_attachment(
        item_id=item_id,
        material_type_id=material_type_id(database, "physical_photo"),
        source_path=write_image(tmp_path / "photo-two.png", color="yellow"),
    )

    result = exporter.export_item(item_id, tmp_path / "export")

    physical_names = [
        path.name for path in result.exported_files if "实物图" in path.name
    ]
    assert [name[-6:] for name in physical_names] == ["01.png", "02.png"]


def test_exports_all_invoices_in_deterministic_order(
    database: DatabaseManager, tmp_path: Path
) -> None:
    item_id, attachments, _, exporter = make_ready_export_service(database, tmp_path)
    second_invoice = tmp_path / "invoice-two.pdf"
    second_invoice.write_bytes(b"invoice two")
    attachments.add_attachment(
        item_id=item_id,
        material_type_id=material_type_id(database, "invoice"),
        source_path=second_invoice,
    )

    result = exporter.export_item(item_id, tmp_path / "export")

    invoice_names = [
        path.name for path in result.exported_files if "发票" in path.name
    ]
    assert [name[-6:] for name in invoice_names] == ["01.pdf", "02.pdf"]


def test_exports_only_the_latest_merged_payment_screenshot(
    database: DatabaseManager, tmp_path: Path
) -> None:
    item_id, _, storage, exporter = make_ready_export_service(database, tmp_path)
    latest = PaymentScreenshotMergeService(database, storage).generate(item_id)

    result = exporter.export_item(item_id, tmp_path / "export")

    payment_file = next(
        path for path in result.exported_files if "支付截图" in path.name
    )
    assert payment_file.name.endswith("支付截图_01.png")
    assert payment_file.read_bytes() == storage.resolve_relative_path(
        latest.relative_path
    ).read_bytes()


def test_incomplete_submission_is_rejected_before_creating_export_directory(
    database: DatabaseManager, tmp_path: Path
) -> None:
    item_id, _, storage = create_collected_item(database, tmp_path)
    destination = tmp_path / "export"

    with pytest.raises(
        SubmissionMaterialsIncompleteError,
        match="当前提交材料不完整：缺少合并支付截图",
    ):
        ExportService(database, storage).export_item(item_id, destination)

    assert not destination.exists()


def test_missing_export_source_fails_without_leaving_final_directory(
    database: DatabaseManager, tmp_path: Path
) -> None:
    item_id, _, storage, exporter = make_ready_export_service(database, tmp_path)
    merged = next(
        attachment
        for attachment in AttachmentService(database, storage).list_attachments(item_id)
        if attachment.is_derived
    )
    storage.resolve_relative_path(merged.relative_path).unlink()
    destination = tmp_path / "export"

    with pytest.raises(SubmissionMaterialsIncompleteError):
        exporter.export_item(item_id, destination)

    assert not destination.joinpath("001_树莓派 Zero 2 W").exists()
    assert list(destination.glob(".tmp_*")) == [] if destination.exists() else True


def test_existing_item_export_directory_is_not_overwritten(
    database: DatabaseManager, tmp_path: Path
) -> None:
    item_id, _, _, exporter = make_ready_export_service(database, tmp_path)
    destination = tmp_path / "export"
    first = exporter.export_item(item_id, destination)

    with pytest.raises(ExportTargetExistsError):
        exporter.export_item(item_id, destination)

    assert all(path.is_file() for path in first.exported_files)


def test_export_does_not_change_business_state_or_attachment_records(
    database: DatabaseManager, tmp_path: Path
) -> None:
    item_id, attachments, storage, exporter = make_ready_export_service(database, tmp_path)
    completeness = CompletenessService(database, storage).calculate(item_id)
    readiness = SubmissionReadinessService(database, storage).calculate(item_id)
    before_attachments = [
        (attachment.id, attachment.relative_path, attachment.stored_filename)
        for attachment in attachments.list_attachments(item_id)
    ]

    exporter.export_item(item_id, tmp_path / "export")

    assert CompletenessService(database, storage).calculate(item_id) == completeness
    assert SubmissionReadinessService(database, storage).calculate(item_id) == readiness
    assert [
        (attachment.id, attachment.relative_path, attachment.stored_filename)
        for attachment in attachments.list_attachments(item_id)
    ] == before_attachments


def test_exports_original_payment_screenshot_when_merge_is_not_applicable(
    database: DatabaseManager, tmp_path: Path
) -> None:
    batch = BatchService(database).create_batch(name="打印店报销")
    templates = TemplateService(database)
    templates.ensure_default_template()
    template = templates.create_template("打印店")
    checklist = templates.create_material_type("清单")
    for sort_order, code in enumerate(
        ("physical_photo", "payment_screenshot", "invoice", checklist.code), start=1
    ):
        templates.add_material(template.id, code, sort_order=sort_order)
    item = ItemService(database).create_item(
        batch_id=batch.id,
        template_id=template.id,
        sequence_number=1,
        name="墙报",
    )

    storage = StoragePathService(tmp_path / "archive")
    attachments = AttachmentService(database, storage)
    invoice_path = tmp_path / "invoice.pdf"
    invoice_path.write_bytes(b"invoice")
    sources = {
        "physical_photo": write_image(tmp_path / "photo.png", color="red"),
        "payment_screenshot": write_image(tmp_path / "payment.png", color="blue"),
        "invoice": invoice_path,
        "custom": write_image(tmp_path / "checklist.png", color="yellow"),
    }
    for code, source_path in sources.items():
        attachments.add_attachment(
            item_id=item.id,
            material_type_id=material_type_id(database, code),
            source_path=source_path,
        )

    result = ExportService(database, storage).export_item(item.id, tmp_path / "export")

    names = sorted(path.name for path in result.exported_files)
    assert len(names) == 4
    assert any("实物图_01.png" in name for name in names)
    assert any("发票_01.pdf" in name for name in names)
    assert any("支付截图_01.png" in name for name in names)
    assert any("清单_01.png" in name for name in names)
    assert not any("订单截图" in name for name in names)
    assert not any("合并" in name for name in names)


def test_exports_original_payment_screenshot_when_merge_is_not_applicable(
    database: DatabaseManager, tmp_path: Path
) -> None:
    batch = BatchService(database).create_batch(name="打印店报销")
    templates = TemplateService(database)
    templates.ensure_default_template()
    template = templates.create_template("打印店")
    checklist = templates.create_material_type("清单")
    for sort_order, code in enumerate(
        ("physical_photo", "payment_screenshot", "invoice", checklist.code), start=1
    ):
        templates.add_material(template.id, code, sort_order=sort_order)
    item = ItemService(database).create_item(
        batch_id=batch.id,
        template_id=template.id,
        sequence_number=1,
        name="墙报",
    )

    storage = StoragePathService(tmp_path / "archive")
    attachments = AttachmentService(database, storage)
    invoice_path = tmp_path / "invoice.pdf"
    invoice_path.write_bytes(b"invoice")
    sources = {
        "physical_photo": write_image(tmp_path / "photo.png", color="red"),
        "payment_screenshot": write_image(tmp_path / "payment.png", color="blue"),
        "invoice": invoice_path,
        "custom": write_image(tmp_path / "checklist.png", color="yellow"),
    }
    for code, source_path in sources.items():
        attachments.add_attachment(
            item_id=item.id,
            material_type_id=material_type_id(database, code),
            source_path=source_path,
        )

    result = ExportService(database, storage).export_item(item.id, tmp_path / "export")

    names = sorted(path.name for path in result.exported_files)
    assert len(names) == 4
    assert any("实物图_01.png" in name for name in names)
    assert any("发票_01.pdf" in name for name in names)
    assert any("支付截图_01.png" in name for name in names)
    assert any("清单_01.png" in name for name in names)
    assert not any("订单截图" in name for name in names)
    assert not any("合并" in name for name in names)
