"""Exercise the real workbench, SQLAlchemy services and local file store together."""
from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from threading import Event
from time import monotonic
from zipfile import ZipFile

import pytest
from PySide6.QtCore import QEventLoop, QMimeData, QPoint, QPointF, QTimer, Qt, QUrl
from PySide6.QtGui import QColor, QDropEvent, QImage, QPainter, QPdfWriter
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QDialog, QDialogButtonBox, QFileDialog, QInputDialog, QPushButton,
)

from reimbursement_manager.app import initialize_runtime_database
from reimbursement_manager.database import DatabaseManager
from reimbursement_manager.domain import ReimbursementStatus
from reimbursement_manager.domain.enums import WarehouseReceiptChoice
from reimbursement_manager.domain.payment_merge import MergeGroup
from reimbursement_manager.services.attachment_service import AttachmentServiceError
from reimbursement_manager.services.export_service import (
    ExportTargetExistsError, SubmissionMaterialsIncompleteError,
)
from reimbursement_manager.services.invoice_service import parse_invoice
from reimbursement_manager.services.workbench_service import WorkbenchService
from reimbursement_manager.ui.workbench import media, windows_frame
from reimbursement_manager.ui.workbench.library import ALL, PENDING, ROLE
from reimbursement_manager.ui.workbench.listing import material_tag
from reimbursement_manager.ui.workbench.materials import MaterialTile
from reimbursement_manager.ui.workbench.window import Workbench


@pytest.fixture
def window(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Workbench]:
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "isolated"))
    application = QApplication.instance() or QApplication([])
    settings, _ = initialize_runtime_database(tmp_path)
    database = DatabaseManager.from_sqlite_path(settings.database_path)
    services = WorkbenchService(database, settings)
    services.batches.create_batch(name="实验元件")
    w = Workbench(services, settings.paths.config_dir, lambda: None)
    w.resize(1366, 768)
    w.show()
    application.processEvents()
    try:
        yield w
    finally:
        w.editor.dirty = False
        w.close()
        w.deleteLater()
        application.processEvents()
        database.dispose()


@pytest.mark.parametrize("width", [780, 1366])
def test_title_row_tracks_panes_and_separates_controls(window: Workbench, width: int) -> None:
    w = window
    w.resize(width, 570)
    w.splitter.setSizes([176, 670, 360])
    w.lib.sum.setText("¥12,345.67")
    QApplication.processEvents()
    bar = w.lib.bar
    assert w.windowTitle() == bar.brand.text() == "BaoGo"
    assert not bar.logo.pixmap().isNull()
    assert bar.brand_panel.width() == w.lib.rail.width()
    assert bar.tools.x() == w.right.x()
    assert abs(bar.search.geometry().center().x() - w.lib.middle.geometry().center().x()) <= 1
    assert w.lib.sum.width() >= w.lib.sum.sizeHint().width()
    assert w.lib.options.width() >= w.lib.options.sizeHint().width()
    assert w.lib.add_button.geometry().right() < w.lib.export_button.x()

    hit = windows_frame.hit_test
    assert hit(bar, QPoint(130, 18), False) == windows_frame.HTCAPTION
    assert hit(bar, QPoint(2, 1), False) == windows_frame.HTTOPLEFT
    assert hit(bar, QPoint(width // 2, 1), False) == windows_frame.HTTOP
    assert hit(bar, QPoint(width - 1, 1), False) == windows_frame.HTTOPRIGHT
    assert hit(bar, QPoint(width - 1, 1), True) == windows_frame.HTCLIENT
    assert hit(bar, QPoint(130, bar.height()), False) is None
    last = bar.brand.mapTo(bar, bar.brand.rect().topRight()).x()
    for control in (bar.search, bar.theme, bar.settings_btn, *bar.buttons):
        start = control.mapTo(bar, QPoint())
        assert start.x() > last
        last = start.x() + control.width() - 1
        assert last < width
        center = control.mapTo(bar, control.rect().center())
        assert abs(center.y() - bar.rect().center().y()) <= 1
        expected = windows_frame.HTMAXBUTTON if control is bar.maximize else windows_frame.HTCLIENT
        assert hit(bar, center, False) == expected

    if QApplication.platformName() == "windows":
        _assert_native_frame(w)


def _assert_native_frame(w: Workbench) -> None:
    """Test the actual HWND, including non-client geometry and physical DPI."""
    import ctypes
    from ctypes import wintypes

    api = ctypes.windll.user32
    hwnd = wintypes.HWND(w.winId())
    origin = wintypes.POINT()
    rect = wintypes.RECT()
    assert api.ClientToScreen(hwnd, ctypes.byref(origin))
    assert api.GetWindowRect(hwnd, ctypes.byref(rect))
    assert origin.y == rect.top and origin.x > rect.left
    style = api.GetWindowLongW(hwnd, -16)
    assert style & 0x00070000 == 0x00070000  # Thick frame, maximize and minimize.
    bar = w.lib.bar
    for pos, expected in (
        (QPoint(120, 20), windows_frame.HTCAPTION),
        (bar.search.geometry().center(), windows_frame.HTCLIENT),
        (bar.maximize.mapTo(bar, bar.maximize.rect().center()), windows_frame.HTMAXBUTTON),
    ):
        x = origin.x + round(pos.x() * w.devicePixelRatioF())
        y = origin.y + round(pos.y() * w.devicePixelRatioF())
        screen = ((y & 0xffff) << 16) | (x & 0xffff)
        assert api.SendMessageW(hwnd, windows_frame.WM_NCHITTEST, 0, screen) == expected


def test_caption_actions_respect_editor_validation(
    window: Workbench, monkeypatch: pytest.MonkeyPatch,
) -> None:
    w = window
    bar = w.lib.bar
    bar.maximize.click()
    QApplication.processEvents()
    assert w.isMaximized() and bar.maximize.accessibleName() == "还原"
    bar.maximize.click()
    QApplication.processEvents()
    assert not w.isMaximized() and bar.maximize.toolTip() == "最大化"
    bar.minimize.click()
    assert w.isMinimized()
    w.showNormal()
    bar.theme.click()
    assert w.dark and all(button.colors.dark for button in bar.buttons)

    w.begin()
    w.editor.name.setText("未完成的录入")
    prompts: list[str] = []
    monkeypatch.setattr(w.commands, "confirm", lambda title, text: prompts.append(title) or False)
    bar.close_button.click()
    assert prompts == ["尚未保存"]
    assert w.isVisible() and w.watch.isActive() and w.editor.dirty
    assert w.editor.name.text() == "未完成的录入" and not w.rows
    w.cancel()
    bar.close_button.click()
    assert not w.isVisible() and not w.watch.isActive()


def test_caption_search_shortcut_and_clear(window: Workbench) -> None:
    w = window
    create(w, "模块A")
    create(w, "模块B")
    QTest.keyClick(w.lib.list, Qt.Key.Key_F, Qt.KeyboardModifier.ControlModifier)
    assert w.scope == ALL and w.focusWidget() is w.lib.search
    QTest.keyClicks(w.lib.search, "B")
    assert w.lib.list.count() == 1 and w.lib.list.item(0).text() == "模块B"
    bar = w.lib.bar
    clear = bar.search.mapTo(bar, QPoint(bar.search.width() - 12, 14))
    assert windows_frame.hit_test(bar, clear, False) == windows_frame.HTCLIENT
    w.lib.search.clear()
    assert w.lib.list.count() == 2


def png(root: Path, color: str, *, height: int = 250) -> Path:
    image = QImage(80, height, QImage.Format.Format_RGB32)
    image.fill(QColor(color))
    target = root / (color + ".png")
    assert image.save(str(target))
    return target


def create(w: Workbench, name: str = "同名模块", price: str = "79.50") -> int:
    w.begin()
    w.editor.name.setText(name)
    w.editor.price.setText(price)
    assert w.flush(explicit=True)
    assert w.current_id is not None
    return w.current_id


def types(w: Workbench) -> dict[str, int]:
    return {r.material_type.code: r.material_type_id for r in w.editor.item.requirements}


def settle() -> None:
    loop = QEventLoop()
    QTimer.singleShot(100, loop.quit)
    loop.exec()


@pytest.fixture
def proofs(window: Workbench, tmp_path: Path) -> dict[int, dict[str, Path]]:
    """Same basenames, distinct files per item and material. Only the second lacks an invoice."""
    sources: dict[int, dict[str, Path]] = {}
    for name, price, colors in (
        ("数据采集模块", "159.00", ("navy", "blue", "teal", "purple")),
        ("电源适配器", "18.00", ("maroon", "red", "orange", "brown")),
    ):
        key = create(window, name, price)
        folder = tmp_path / name
        folder.mkdir()
        sources[key] = {}
        for code, color in zip(("physical_photo", "order_screenshot", "payment_screenshot", "invoice"),
                               colors, strict=True):
            path = folder / f"{code}.png"
            image = QImage(240, 160, QImage.Format.Format_RGB32)
            image.fill(QColor(color))
            painter = QPainter(image)
            painter.setPen(QColor("white"))
            painter.drawText(16, 60, f"{name} ¥{price}")
            painter.drawText(16, 100, code)
            painter.end()
            assert image.save(str(path))
            sources[key][code] = path
            if code != "invoice" or len(sources) == 1:
                assert not window.services.attach(key, types(window)[code], [path]).messages
    window.reload(window.scope)
    return sources


def material(w: Workbench, code: str) -> MaterialTile:
    kind = types(w)[code]
    return next(t for t in w.materials.content.findChildren(MaterialTile) if t.kind == kind)


def check_thumbnails(w: Workbench, key: int, sources: dict[str, Path], *, invoice: bool) -> None:
    assert w.pool.waitForDone(5000)
    QApplication.processEvents()
    assert w.current_id == w.lib.list.currentItem().data(ROLE) == w.editor.item.id == key
    for code, path in sources.items():
        tile = material(w, code)
        assert tile.item_id == key
        canvas = tile.findChild(media.Canvas)
        if code == "invoice" and not invoice:
            assert canvas is None
        else:
            assert canvas.pixmap().toImage().pixelColor(2, 2) == QImage(str(path)).pixelColor(2, 2)


def test_distinct_proofs_across_selection_undo_and_exports(
    window: Workbench, proofs: dict[int, dict[str, Path]], tmp_path: Path,
) -> None:
    w = window
    bid = w.scope
    first, second = proofs
    for index, key in ((0, first), (1, second), (0, first)):
        w.lib.list.setCurrentRow(index)
        check_thumbnails(w, key, proofs[key], invoice=key == first)
        material(w, "physical_photo").findChild(QPushButton, "tile").click()
        assert w.pool.waitForDone(5000)
        QApplication.processEvents()
        assert w.proof.path.read_bytes() == proofs[key]["physical_photo"].read_bytes()
        assert w.proof.canvas.pixmap().toImage().pixelColor(2, 2) == QColor("navy" if key == first else "maroon")
        w.collapse()

    w.switch(PENDING)
    for undo in (True, False):
        w.attach(second, types(w)["invoice"], [proofs[second]["invoice"]])
        assert not w.rows[second].pending and w.finish.isVisible()
        check_thumbnails(w, second, proofs[second], invoice=True)
        if undo:
            w.preview_first()
            assert w.proof.path.read_bytes() == proofs[second]["invoice"].read_bytes()
            assert w.pages.currentWidget() is w.proof
            w.undo_button.click()
            assert w.rows[second].missing == ("发票",)
            assert w.pages.currentWidget() is w.scroll and not w.preview_sizes
            check_thumbnails(w, second, proofs[second], invoice=False)
            assert w.proof.path is None and w.proof.canvas.pixmap().isNull()

    expected: dict[str, bytes] = {}
    for key, sources in reversed(proofs.items()):
        if key == first:
            w.switch(bid)
        item = w.rows[key].item
        folder = f"{item.sequence_number:03d}_{item.name}"
        check_thumbnails(w, key, sources, invoice=True)
        next(b for b in w.materials.content.findChildren(QPushButton, "mergedBadge")
             if "已合成" in b.text()).click()
        assert w.pool.waitForDone(5000)
        QApplication.processEvents()
        assert item.name in w.proof.heading.text() and w.proof.path.parent.name == folder
        merged = QImage(str(w.proof.path))
        preview = w.proof.canvas.pixmap().toImage()
        for i, code in enumerate(("order_screenshot", "payment_screenshot")):
            source = QImage(str(sources[code]))
            assert merged.copy(i * 240, 0, 240, 160) == source.convertToFormat(merged.format())
            assert preview.pixelColor(i * preview.width() // 2 + 2, 2) == source.pixelColor(2, 2)
        for title, path in (("实物图", sources["physical_photo"]), ("发票", sources["invoice"]),
                            ("支付截图", w.proof.path)):
            expected[f"{folder}/{folder}_{title}_01.png"] = path.read_bytes()
        w.collapse()

    directory, _ = w.services.export_batch(bid, tmp_path / "folder", zipped=False, force=False)
    assert {p.relative_to(directory).as_posix(): p.read_bytes()
            for p in directory.rglob("*") if p.is_file()} == expected
    archive, _ = w.services.export_batch(bid, tmp_path / "zip", zipped=True, force=False)
    with ZipFile(archive) as bundle:
        assert {n.split("/", 1)[1]: bundle.read(n) for n in bundle.namelist()} == expected


def test_late_thumbnail_and_full_preview_cannot_replace_new_selection(
    window: Workbench, proofs: dict[int, dict[str, Path]], monkeypatch: pytest.MonkeyPatch,
) -> None:
    w = window
    first, second = proofs
    w.lib.list.setCurrentRow(1)
    check_thumbnails(w, second, proofs[second], invoice=False)
    decode = media.decode
    started = {True: Event(), False: Event()}
    release = Event()
    returned: list[bool] = []

    def delay_first(path: Path, width: int, page: int, thumb: bool) -> tuple[QImage, int]:
        result = decode(path, width, page, thumb)
        if "数据采集模块_实物照片" in path.name:
            started[thumb].set()
            if release.wait(10):
                returned.append(thumb)
        return result

    monkeypatch.setattr(media, "decode", delay_first)
    try:
        w.lib.list.setCurrentRow(0)
        assert w.current_id == first and started[True].wait(5)
        material(w, "physical_photo").findChild(QPushButton, "tile").click()
        assert started[False].wait(5)
        w.lib.list.setCurrentRow(1)
        assert w.current_id == second and not w.preview_sizes
        material(w, "physical_photo").findChild(QPushButton, "tile").click()
        thumb = material(w, "physical_photo").findChild(media.Canvas)
        deadline = monotonic() + 5
        while (thumb.text() or w.proof.canvas.text()) and monotonic() < deadline:
            QTest.qWait(10)
        for canvas in (thumb, w.proof.canvas):
            assert canvas.pixmap().toImage().pixelColor(2, 2) == QColor("maroon")
        assert not returned
    finally:
        release.set()
    check_thumbnails(w, second, proofs[second], invoice=False)
    assert sorted(returned) == [False, True]
    assert "电源适配器" in w.proof.heading.text() and "18.00" in w.proof.heading.text()
    assert w.proof.path.read_bytes() == proofs[second]["physical_photo"].read_bytes()
    assert w.proof.canvas.pixmap().toImage().pixelColor(2, 2) == QColor("maroon")


def test_readiness_text_and_keyboard_file_menus(
    window: Workbench, proofs: dict[int, dict[str, Path]], tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    w = window
    first, second = proofs
    role = Qt.ItemDataRole.AccessibleTextRole
    assert not material_tag(w.rows[first], compact=False)
    assert "材料齐备" in w.lib.list.item(0).data(role)
    assert material_tag(w.rows[second], compact=True) == "缺发票"
    assert "缺发票" in w.lib.list.item(1).data(role)
    assert w.lib.export_button.isVisible() and w.lib.export_button.isEnabled()
    opened: list[Path] = []
    monkeypatch.setattr(w.commands.desktop, "open_file", opened.append)

    extra = png(tmp_path, "green")
    for count in (1, 2):
        if count == 2:
            w.attach(first, types(w)["physical_photo"], [extra])
        QApplication.processEvents()
        tile = material(w, "physical_photo")
        buttons = tile.findChildren(QPushButton, "fileMenu")
        assert len(buttons) == count
        for button in buttons:
            assert "PNG" not in button.text() and "实物照片" in button.accessibleName()
            assert button.focusPolicy() & Qt.FocusPolicy.TabFocus
            w.activateWindow()
            QApplication.processEvents()
            button.setFocus()
            assert button.isVisible() and button.hasFocus()
            QTest.keyClick(button, Qt.Key.Key_Space)
            menu = button.menu()
            assert menu is QApplication.activePopupWidget()
            if menu.activeAction() is None:
                QTest.keyClick(menu, Qt.Key.Key_Down)
            QTest.keyClick(menu, Qt.Key.Key_Return)
            assert "PNG" in button.toolTip() and str(opened[-1]) in button.toolTip()
    photo = proofs[first]["physical_photo"].read_bytes()
    assert [p.read_bytes() for p in opened] == [photo, photo, extra.read_bytes()]


def test_continuous_entry_selection_validation_and_template(window: Workbench) -> None:
    w = window
    w.begin()
    for number in range(12):
        w.editor.name.setText("采集模块" if number < 2 else f"物品{number}")
        w.editor.price.setText("79.50")
        w.editor.quantity.setText("2")
        w.editor.merchant.setText("本地商家")
        w.editor.order.setText(f"采购{number:02d}")
        assert w.editor.total.text() == "¥159.00"
        QTest.keyClick(w.editor.quantity, Qt.Key.Key_Return)
        assert w.creating and not w.editor.name.text()
    w.cancel()
    assert len(w.rows) == w.lib.list.count() == 12
    first, second, *_ = w.rows
    assert w.current_id == first
    w.editor.price.clear()
    w.lib.list.setCurrentRow(1)
    w.switch(PENDING)
    assert w.current_id == first and w.scope > 0
    assert w.editor.error.text() and w.services.items.get_item(first).unit_price_cents == 7950
    w.editor.price.setText("200")
    assert w.editor.reminder.isHidden()
    w.editor.price.setText("200.01")
    assert not w.editor.reminder.isHidden()
    assert w.editor.receipt.currentData() == "template"
    w.editor.receipt.setCurrentIndex(2)
    w.lib.list.setCurrentRow(1)
    assert w.current_id == second and w.editor.price.text() == "79.50"
    assert w.services.items.get_item(first).total_amount_cents == 40002
    w.switch(PENDING)
    w.lib.search.setText("采购01")
    assert w.lib.list.count() == 1 and w.current_id == second
    assert w.rows[second].item.sequence_number == 2
    assert w.lib.list.item(0).data(ROLE) == second
    template = w.services.templates.create_template(
        "入库", materials={"warehouse_receipt": True, "invoice": True})
    w.reload(ALL, first)
    w.editor.template.setCurrentIndex(w.editor.template.findData(template.id))
    assert w.flush()
    item = w.services.items.get_item(first)
    assert item.warehouse_receipt_choice == WarehouseReceiptChoice.EXCLUDED
    assert [r.material_type.code for r in item.requirements] == ["invoice"]
    w.editor.name.setFocus()
    QTest.keyClick(w.editor.name, Qt.Key.Key_Space)
    assert " " in w.editor.name.text() and not w.preview_sizes


def test_pending_undo_export_and_optional_submission(
    window: Workbench, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    w, s = window, window.services
    bid = w.scope
    key = create(w)
    kinds = types(w)
    for code, color in zip(("physical_photo", "invoice", "order_screenshot"), ("red", "blue", "green")):
        w.attach(key, kinds[code], [png(tmp_path, color)])
    assert len(s.export.preflight(bid)) == 1
    w.switch(PENDING)
    assert material_tag(w.rows[key], compact=False) == "缺支付图"
    payment = png(tmp_path, "yellow")
    sizes = w.splitter.sizes()
    w.attach(key, kinds["payment_screenshot"], [payment])
    assert w.current_id == key and w.lib.list.count() == 1 and not w.rows[key].pending
    assert "同名模块" in w.message.text() and "0" in w.lib.pending.text()
    assert len(s.attachments.list_attachments(key)) == 5
    w.undo_button.click()
    assert "1" in w.lib.pending.text() and w.rows[key].pending
    assert len(s.attachments.list_attachments(key)) == 3
    assert s.items.get_item(key).payment_merge_plan is None
    assert w.splitter.sizes() == sizes
    w.attach(key, kinds["payment_screenshot"], [payment])
    w.lib.pending.click()
    assert not w.lib.list.count()
    assert "实验元件" in w.lib.empty.widget().findChildren(type(w.message))[1].text()
    seen = []

    def accept() -> None:
        dialog = QApplication.activeModalWidget()
        if isinstance(dialog, QDialog):
            checkbox = dialog.findChild(QCheckBox)
            seen.append(checkbox.isChecked())
            dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Ok).click()

    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *args: str(tmp_path / "zip"))
    QTimer.singleShot(0, accept)
    w.commands.export(bid)
    assert seen == [False]
    archive = next((tmp_path / "zip").glob("*.zip"))
    with ZipFile(archive) as bundle:
        assert len([n for n in bundle.namelist() if "支付截图" in n]) == 1
    with pytest.raises(ExportTargetExistsError):
        s.export_batch(bid, archive.parent, zipped=True, force=False, submit=True)
    assert s.items.get_item(key).status == ReimbursementStatus.COLLECTING
    s.export_batch(bid, tmp_path / "other", zipped=False, force=False, submit=True)
    assert s.items.get_item(key).status == ReimbursementStatus.SUBMITTED
    assert s.batches.list_batches()[0].status == ReimbursementStatus.SUBMITTED


def test_multiple_payments_expiry_and_force_export(window: Workbench, tmp_path: Path) -> None:
    w, s = window, window.services
    key = create(w, "控制板", "628.00")
    kinds = types(w)
    for code, color in zip(("physical_photo", "invoice", "order_screenshot", "payment_screenshot"),
                           ("red", "green", "yellow", "blue")):
        w.attach(key, kinds[code], [png(tmp_path, color)])
    assert s.submission.calculate(key).is_ready
    for _ in range(2):
        assert s.merge.auto_generate(key)
    assert len(s.attachments.list_attachments(key)) == 5
    w.attach(key, kinds["payment_screenshot"], [png(tmp_path, "cyan")])
    assert material_tag(w.rows[key], compact=True) == "待拼图"
    assert "缺" not in w.lib.list.currentItem().data(Qt.ItemDataRole.AccessibleTextRole)
    assert not s.submission.calculate(key).is_ready
    assert not s.merge.auto_generate(key)
    forced = s.export.export_batch(w.scope, tmp_path / "force", force=True)
    assert not list(forced.output_path.rglob("*支付截图*"))
    assert "新增截图" in forced.report_path.read_text(encoding="utf-8")
    inputs = s.merge.get_inputs(key)
    combined = inputs.combined_group()
    group = MergeGroup(combined.orders, tuple(reversed(combined.payments)))
    s.merge.generate_groups(key, [group])
    assert s.submission.calculate(key).is_ready
    assert s.merge.get_inputs(key).saved_groups == (group,)
    source = inputs.payments[0].path
    original = source.read_bytes()
    source.write_bytes(png(tmp_path, "black").read_bytes())
    w.check_files()
    assert w.rows[key].pending
    with pytest.raises(SubmissionMaterialsIncompleteError):
        s.export.export_item(key, tmp_path / "invalid")
    source.write_bytes(original)
    source.unlink()
    assert not s.submission.calculate(key).is_ready
    w.refresh_item(key)
    assert w.rows[key].pending
    original_record = next(a for a in s.attachments.list_attachments(key)
                           if a.sha256 == combined.payments[0])
    s.attachments.remove_attachment(original_record.id)
    assert not s.submission.calculate(key).is_ready
    w.attach(key, kinds["payment_screenshot"], [png(tmp_path, "orange")])
    assert not s.submission.calculate(key).is_ready


def test_cross_batch_rolls_back_files_and_database(
    window: Workbench, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    w, s = window, window.services
    bid = w.scope
    first = create(w)
    w.attach(first, types(w)["invoice"], [png(tmp_path, "orange")])
    second = create(w)
    w.attach(second, types(w)["invoice"], [png(tmp_path, "black")])
    target = s.batches.create_batch(name="另一批次").id
    before = {p: p.read_bytes() for p in s.storage.archive_root.rglob("*.png")}
    rename = s.attachments.rename_item_attachments

    def broken(session: object, item: object, name: str) -> list:
        if item.id == second:
            raise OSError("locked")
        return rename(session, item, name)

    with monkeypatch.context() as patch:
        patch.setattr(s.attachments, "rename_item_attachments", broken)
        with pytest.raises(OSError, match="locked"):
            s.items.move_item(first, target)
    assert before == {p: p.read_bytes() for p in s.storage.archive_root.rglob("*.png")}
    assert s.items.get_item(first).batch_id == bid
    assert s.items.get_item(second).sequence_number == 2
    s.items.move_item(first, target)
    assert s.items.get_item(first).batch_id == target
    assert s.items.get_item(second).sequence_number == 1
    attachment = s.attachments.list_attachments(first)[0]
    assert "另一批次" in attachment.relative_path
    path = s.attachments.get_attachment_path(attachment.id)
    assert path.is_file()
    path.unlink()
    with pytest.raises(AttachmentServiceError):
        s.items.move_item(first, bid)
    assert s.items.get_item(first).batch_id == target


def test_pdf_import_preview_paste_and_reopen(
    window: Workbench, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    w = window
    hints = parse_invoice("销售方名称：商家甲\n*类别*探头 2 件\n价税合计（小写）￥159.00", "文件")
    assert (hints.name, hints.merchant, hints.total) == ("探头", "商家甲", "159.00")
    pdf = tmp_path / "票据.pdf"
    writer = QPdfWriter(str(pdf))
    writer.setResolution(90)
    painter = QPainter(writer)
    painter.fillRect(0, 0, 500, 300, QColor("blue"))
    painter.end()
    del writer
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(pdf))])
    event = QDropEvent(QPointF(2, 3), Qt.DropAction.CopyAction, mime,
                       Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    w.lib.list.dropEvent(event)
    assert event.isAccepted() and w.editor.invoice == pdf
    assert not w.editor.price.text()
    w.editor.price.setText("10.25")
    assert w.flush(explicit=True)
    key = w.current_id
    assert w.services.attachments.list_attachments(key)[0].original_filename == pdf.name
    second = create(w, "物品 B")
    w.attach(key, types(w)["payment_screenshot"], [png(tmp_path, "green")])
    assert not w.services.attachments.list_attachments(second)
    monkeypatch.setattr(QInputDialog, "getItem", lambda *args: ("实物照片", True))
    QApplication.clipboard().setImage(QImage(str(png(tmp_path, "red"))))
    w.lib.list.setFocus()
    QTest.keyClick(w.lib.list, Qt.Key.Key_V, Qt.KeyboardModifier.ControlModifier)
    assert len(w.services.attachments.list_attachments(second)) == 1
    w.resize(930, 600)
    w.splitter.setSizes([178, 405, 341])
    settle()
    sizes = w.splitter.sizes()
    w.choose(key)
    w.lib.list.setFocus()
    QTest.keyClick(w.lib.list, Qt.Key.Key_Space)
    assert w.preview_sizes and "10.25" in w.proof.heading.text()
    w.choose(second)
    w.preview_first()
    settle()
    assert "物品 B" in w.proof.heading.text()
    assert w.proof.canvas.pixmap().toImage().pixelColor(1, 1) == QColor("red")
    QTest.keyClick(w.proof.area, Qt.Key.Key_Escape)
    assert w.splitter.sizes() == sizes
    w.toggle_theme()
    w.close()
    reopened = Workbench(w.services, tmp_path / "data" / "config", lambda: None)
    reopened.resize(930, 600)
    reopened.show()
    settle()
    try:
        assert reopened.dark
        assert max(abs(x - y) for x, y in zip(reopened.splitter.sizes(), sizes)) < 4
        assert reopened.rows[key].item.total_amount_cents == 1025
    finally:
        reopened.close()


def test_same_name_drop_blocked_by_bad_price_and_disk_change(
    window: Workbench, tmp_path: Path,
) -> None:
    w = window
    first = create(w)
    second = create(w)
    w.choose(first)
    invoice = types(w)["invoice"]
    tile = next(t for t in w.materials.content.findChildren(MaterialTile) if t.kind == invoice)
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(png(tmp_path, "green")))])
    event = QDropEvent(QPointF(2, 3), Qt.DropAction.CopyAction, mime,
                       Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    w.editor.price.clear()
    tile.dropEvent(event)
    assert not w.services.attachments.list_attachments(first)
    w.editor.price.setText("3.50")
    tile.dropEvent(event)
    assert w.services.items.get_item(first).unit_price_cents == 350
    assert not w.services.attachments.list_attachments(second)
    record, = w.services.attachments.list_attachments(first)
    path = w.services.attachments.get_attachment_path(record.id)
    path.write_bytes(b"external edits")
    with pytest.raises(AttachmentServiceError, match="外部修改"):
        w.services.undo(w.undo_record)
    assert path.read_bytes() == b"external edits"
    path.unlink()
    w.check_files()
    assert "发票" in w.rows[first].missing


def test_packaged_reopen_preserves_chinese_path_with_spaces_and_percent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    root = tmp_path / "中文 路径 100% 试用"
    monkeypatch.setenv("LOCALAPPDATA", str(root))
    settings, _ = initialize_runtime_database(tmp_path, frozen=True)
    database = DatabaseManager.from_sqlite_path(settings.database_path)
    services = WorkbenchService(database, settings)
    batch = services.batches.create_batch(name="旧报销批次")
    item = services.items.create_item(batch_id=batch.id, template_id=services.templates.list_templates()[0].id,
                                      sequence_number=1, name="测试样本", quantity=2, unit_price_cents=7950)
    database.dispose()
    reopened, _ = initialize_runtime_database(tmp_path, frozen=True)
    db = DatabaseManager.from_sqlite_path(reopened.database_path)
    try:
        assert WorkbenchService(db, reopened).items.get_item(item.id).total_amount_cents == 15900
        assert list(root.rglob("*.db")) == [settings.database_path]
    finally:
        db.dispose()


def test_v2_browse_inline_edit_and_warehouse_rule_buttons(window: Workbench) -> None:
    w = window
    key = create(w, "开发板套件", "628.00")
    assert w.current_id == key
    assert not w.editor.editing
    assert w.editor.summary.isVisible()
    assert w.editor.edit_card.isHidden()
    assert w.editor.reminder.isVisible()

    w.editor.summary.click()
    assert w.editor.editing
    assert w.editor.edit_card.isVisible()
    assert w.editor.save.isVisible() and w.editor.discard.isVisible()

    w.editor.price.clear()
    assert not w.flush(explicit=True)
    assert w.editor.editing and w.editor.error.isVisible()
    assert w.services.items.get_item(key).unit_price_cents == 62800

    w.editor.price.setText("650.00")
    w.editor.merchant.setText("天猫旗舰店")
    assert w.flush(explicit=True)
    assert not w.editor.editing
    assert w.editor.summary.isVisible() and w.editor.edit_card.isHidden()
    assert w.services.items.get_item(key).unit_price_cents == 65000

    assert w.editor.reminder.isVisible()
    w.editor.reminder_yes.click()
    assert w.services.items.get_item(key).warehouse_receipt_choice == WarehouseReceiptChoice.REQUIRED
    assert w.editor.reminder.isHidden()
    assert any(r.material_type.code == "warehouse_receipt" for r in w.editor.item.requirements)
