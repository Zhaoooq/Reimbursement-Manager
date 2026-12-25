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
    QApplication, QCheckBox, QDialog, QDialogButtonBox, QFileDialog, QInputDialog, QMenu, QPushButton,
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
from reimbursement_manager.ui.workbench.chrome import FontSize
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
    batch = services.batches.create_batch(name="实验元件")
    w = Workbench(services, settings.paths.config_dir, lambda: None)
    assert w.scope == ALL and w.lib.title.text() == "全部物品"
    w.switch(batch.id)  # Existing creation and batch tests start in a concrete batch.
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
    logo = bar.logo.pixmap()
    image = logo.toImage()
    rows = [y for y in range(image.height())
            if any(image.pixelColor(x, y).alpha() > 100 for x in range(image.width()))]
    assert 22 <= (max(rows) - min(rows) + 1) / logo.devicePixelRatio() <= 24
    assert abs(bar.logo.geometry().center().y() - bar.brand.geometry().center().y()) <= 1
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


def test_all_items_badge_filters_search_and_validation(
    window: Workbench, proofs: dict[int, dict[str, Path]],
) -> None:
    w, lib = window, window.lib
    complete, pending = proofs
    other = w.services.batches.create_batch(name="试制材料")
    w.services.items.move_item(pending, other.id)
    w.reload(w.scope)
    lib.search.setText("采集")
    w.editor.price.clear()
    QTest.mouseClick(lib.pending, Qt.MouseButton.LeftButton)
    assert w.scope > 0 and lib.search.text() == "采集"
    assert w.current_id == complete and w.editor.error.text()
    w.editor.price.setText("159.01")
    jumps: list[int] = []
    lib.scope_changed.connect(jumps.append)
    QTest.mouseClick(lib.pending, Qt.MouseButton.LeftButton)
    assert jumps == [PENDING] and lib.all.isChecked() and not lib.search.text()
    assert w.current_id == pending and lib.list.count() == 1
    assert lib.filters.pending.isChecked() and lib.filters.subtotal.text() == "待补小计  ¥18.00"
    assert lib.overview.values[ReimbursementStatus.COLLECTING].text() == "¥177.01"
    assert lib.pending.text() == "1" and lib.pending.isVisible()
    assert lib.filters.all.text() == "全部  2" and lib.filters.pending.text() == "待补齐  1"
    assert "试制材料" in lib.list.item(0).toolTip()
    lib.search.setText("采集")
    assert w.current_id is None and lib.pending.text() == "1"
    assert lib.filters.pending.text() == "待补齐  0"
    assert not lib.filters.review.isVisible()
    assert lib.empty.widget().findChild(QPushButton).text() == "清空搜索"
    lib.filters.all.click()
    assert lib.search.text() == "采集" and w.current_id == complete
    assert lib.filters.subtotal.text() == "结果小计  ¥159.01"
    lib.filters.pending.click()
    assert w.current_id is None and not lib.list.count()
    lib.empty.widget().findChild(QPushButton).click()
    assert w.current_id == pending
    lib.all.click()
    assert w.scope == ALL and lib.list.count() == 2
    assert lib.filters.subtotal.text() == "合计  ¥177.01"
    lib.batches.setCurrentRow(0)
    assert w.scope == other.id and not lib.overview.isVisible() and not lib.filters.isVisible()
    assert lib.export_button.isVisible() and lib.options.isVisible()
    lib.pending.setFocus()
    QTest.keyClick(lib.pending, Qt.Key.Key_Return)
    assert w.scope == PENDING and lib.overview.isVisible()
    lib.filters.all.click()
    w.attach(pending, types(w)["invoice"], [proofs[pending]["invoice"]])
    assert lib.filters.review.isVisible() and "试制材料" in lib.filters.ready_text.text()
    assert lib.filters.subtotal.text() == "合计  ¥177.01"
    lib.filters.pending.click()
    assert not lib.list.count() and w.current_id is None


def test_home_overview_persistence_and_compact_layout(window: Workbench) -> None:
    w, lib = window, window.lib
    bid = w.scope
    create(w, "设备配件", "12345.67")
    w.services.workflow.advance_batch(bid, ReimbursementStatus.SUBMITTED, allow_unready_submission=True)
    w.reload(ALL)
    w.resize(780, 490)
    w.splitter.setSizes([170, 300, 306])
    QApplication.processEvents()
    assert not hasattr(lib.bar, "overview_button")
    assert lib.overview.isVisible() and not lib.pending.isVisible()
    assert lib.overview.values[ReimbursementStatus.SUBMITTED].text() == "¥12,345.67"
    assert lib.overview.values[ReimbursementStatus.COLLECTING].text() == "¥0.00"
    assert lib.list.height() > 200
    assert lib.title.width() >= lib.title.fontMetrics().horizontalAdvance(lib.title.text())
    assert lib.filters.pending.geometry().right() < lib.filters.subtotal.x()
    assert lib.overview_button.geometry().right() < lib.header_frame.width()
    w.rows[w.current_id].item.status = ReimbursementStatus.ARCHIVED
    w.render_rows()
    assert lib.overview.archived.isVisible() and "¥12,345.67" in lib.overview.archived.text()
    assert lib.overview.values[ReimbursementStatus.SUBMITTED].text() == "¥0.00"
    lib.overview_button.click()
    lib.theme.click()
    assert w.dark and lib.filters.isVisible() and not lib.overview.isVisible()
    w.switch(bid)
    lib.all.click()
    assert not lib.overview_button.isChecked()
    w.switch(bid)
    w.settings.setValue("scope", bid)  # An old saved batch must not override the new home.
    w.close()
    reopened = Workbench(w.services, w.services.settings.paths.config_dir, trial=True)
    reopened.show()
    try:
        assert reopened.scope == ALL and reopened.dark and not reopened.lib.overview.isVisible()
        reopened.lib.overview_button.click()
        assert reopened.lib.overview.isVisible()
    finally:
        reopened.close()


def test_batch_status_menu_and_independent_preflight(window: Workbench) -> None:
    w = window
    menus: list[list[tuple[str, bool]]] = []

    def inspect_menu() -> None:
        menu = QApplication.activePopupWidget()
        if isinstance(menu, QMenu):
            menus.append([(action.text(), action.isEnabled()) for action in menu.actions()])
            menu.close()

    assert w.lib.options.text() == "收集中 ▾"
    QTimer.singleShot(0, inspect_menu)
    w.lib.options.click()
    assert menus.pop() == [("删除空批次", True)]
    create(w)
    QTimer.singleShot(0, inspect_menu)
    w.lib.options.click()
    assert menus.pop() == [("整批标记已提交", True)]
    reviews: list[str] = []

    def cancel_review() -> None:
        dialog = QApplication.activeModalWidget()
        if isinstance(dialog, QDialog):
            reviews.append(dialog.windowTitle())
            dialog.reject()

    QTimer.singleShot(0, cancel_review)
    w.lib.export_button.click()
    assert reviews == ["核对批次导出"]
    for status, expected in (
        (ReimbursementStatus.SUBMITTED, ("整批标记已报销", True)),
        (ReimbursementStatus.REIMBURSED, ("当前无整批可推进的步骤", False)),
    ):
        w.services.workflow.advance_batch(w.scope, status, allow_unready_submission=True)
        w.reload(w.scope)
        assert w.lib.options.property("status") == status.value
        QTimer.singleShot(0, inspect_menu)
        w.lib.options.click()
        assert menus.pop() == [expected]


def test_batch_ready_is_display_only_and_uses_unfiltered_rows(
    window: Workbench, proofs: dict[int, dict[str, Path]], tmp_path: Path,
) -> None:
    w, lib, s = window, window.lib, window.services
    first, second = proofs
    bid = w.scope
    lib.search.setText("数据采集")
    assert lib.list.count() == 1 and lib.sum.text() == "¥159.00"
    assert lib.options.text() == "收集中 ▾"
    lib.search.clear()
    w.choose(second)
    invoice = types(w)["invoice"]
    w.attach(second, invoice, [proofs[second]["invoice"]])
    assert lib.options.text() == "待提交 ▾" and lib.options.property("status") == "ready"
    assert "待提交 · 2/2 齐备" in lib.batches.currentItem().toolTip()
    assert "待提交" in lib.list.currentItem().toolTip()
    assert lib.can_create and lib.sum.text() == "¥177.00"
    overview = lib.overview.values[ReimbursementStatus.COLLECTING]
    assert overview.text() == "¥177.00"
    assert "未提交" in overview.toolTip() and "1 个待提交" in overview.accessibleName()
    assert s.export.preflight(bid) == ()
    s.export_batch(bid, tmp_path / "export", zipped=False, force=False)
    batch = s.batches.list_batches()[0]
    assert batch.status == ReimbursementStatus.COLLECTING and batch.submitted_at is None
    assert all(i.status == ReimbursementStatus.COLLECTING for i in s.items.list_items_by_batch(bid))

    w.undo()
    assert lib.options.text() == "收集中 ▾" and len(s.export.preflight(bid)) == 1
    w.attach(second, invoice, [proofs[second]["invoice"]])
    assert lib.options.text() == "待提交 ▾"
    menus: list[list[str]] = []

    def close_menu() -> None:
        menu = QApplication.activePopupWidget()
        if isinstance(menu, QMenu):
            menus.append([a.text() for a in menu.actions()])
            menu.close()

    QTimer.singleShot(0, close_menu)
    lib.options.click()
    assert menus == [["整批标记已提交"]]
    s.workflow.advance_item(first)
    w.reload(bid)
    assert lib.options.text() == "部分提交 ▾" and "待提交" not in overview.toolTip()
    assert lib.sum.text() == "¥177.00"


def test_batch_ready_respects_receipt_reminder_merge_and_explicit_progress(
    window: Workbench, tmp_path: Path,
) -> None:
    w, s = window, window.services
    bid = w.scope
    key = create(w, "开发板", "201.00")
    kinds = types(w)
    for code, color in zip(("physical_photo", "invoice", "order_screenshot", "payment_screenshot"),
                           ("red", "green", "yellow", "blue"), strict=True):
        w.attach(key, kinds[code], [png(tmp_path, color)])
    assert not s.export.preflight(bid)  # A reminder never makes a receipt mandatory.
    assert w.lib.options.text() == "收集中 ▾" and "入库待定" in w.lib.list.currentItem().toolTip()
    w.editor.reminder_no.click()
    assert w.lib.options.text() == "待提交 ▾"
    w.attach(key, kinds["payment_screenshot"], [png(tmp_path, "cyan")])
    assert not w.rows[key].missing and w.rows[key].final_missing
    assert w.lib.options.text() == "收集中 ▾" and s.export.preflight(bid)
    w.undo()
    assert w.lib.options.text() == "待提交 ▾"
    s.workflow.advance_batch(bid, ReimbursementStatus.SUBMITTED)
    w.reload(bid)
    assert w.lib.options.text() == "已提交 ▾"
    attachment = next(a for a in s.attachments.list_attachments(key)
                      if a.material_type_id == kinds["invoice"])
    s.storage.resolve_relative_path(attachment.relative_path).unlink()
    w.check_files()
    assert w.rows[key].missing and w.lib.options.text() == "已提交 ▾"
    s.workflow.advance_batch(bid, ReimbursementStatus.REIMBURSED)
    w.reload(bid)
    assert w.lib.options.text() == "已报销 ▾"
    assert w.lib.overview.values[ReimbursementStatus.REIMBURSED].text() == "¥201.00"


def test_font_controls_keep_draft_and_restore_on_restart(window: Workbench, tmp_path: Path) -> None:
    w, lib = window, window.lib
    key = create(w, "记录仪", "12345.67")
    w.switch(ALL)
    w.editor.open_inline_edit()
    w.editor.merchant.setText("未保存的商家")
    QApplication.processEvents()
    initial = lib.list.sizeHintForRow(0), w.editor.price.font().pixelSize()
    grid = w.splitter.sizes()
    visited: list[tuple[FontSize, int, int]] = []

    def choose_sizes() -> None:
        dialog = w._active_settings_dialog
        if dialog is None:
            return
        for size in (FontSize.SMALL, FontSize.LARGE, FontSize.EXTRA_LARGE):
            dialog.font_buttons[size].click()
            QApplication.processEvents()
            visited.append((w.font_size, lib.list.sizeHintForRow(0), w.editor.price.font().pixelSize()))
        dialog.reset_font_button.click()
        QApplication.processEvents()
        visited.append((w.font_size, lib.list.sizeHintForRow(0), w.editor.price.font().pixelSize()))
        dialog.font_buttons[FontSize.EXTRA_LARGE].click()
        dialog.accept()

    QTimer.singleShot(0, choose_sizes)
    QTest.mouseClick(lib.settings_btn, Qt.MouseButton.LeftButton)
    QApplication.processEvents()
    assert visited == [
        (FontSize.SMALL, initial[0], initial[1] - 1),
        (FontSize.LARGE, initial[0] + 8, initial[1] + 2),
        (FontSize.EXTRA_LARGE, initial[0] + 16, initial[1] + 4),
        (FontSize.STANDARD, *initial),
    ]
    assert w.splitter.sizes() == grid and w.current_id == key
    assert w.editor.editing and w.editor.dirty and w.editor.merchant.text() == "未保存的商家"
    assert not w.services.items.get_item(key).merchant
    assert lib.overview.values[ReimbursementStatus.COLLECTING].font().pixelSize() == 23
    w.set_dark(True)
    w.resize(780, 490)
    w.splitter.setSizes([170, 300, 306])
    settle()  # The scroll area relays width and height changes in separate layout passes.
    assert w.editor.price.width() > w.editor.price.fontMetrics().horizontalAdvance("12345.67") + 20
    assert lib.overview_button.geometry().right() < lib.header_frame.width()
    assert w.editor.edit_card.rect().contains(w.editor.save.geometry())
    w.editor.discard.click()
    sample = png(tmp_path, "green")
    w.expand(sample, "凭证预览")
    w.proof.scale(1.25)
    token = w.proof.canvas.token
    w.set_font_size(FontSize.LARGE)
    assert w.proof.path == sample and w.proof.zoom == 1.25 and w.proof.canvas.token == token
    w.set_font_size(FontSize.EXTRA_LARGE)
    w.collapse()
    w.close()
    reopened = Workbench(w.services, w.services.settings.paths.config_dir, trial=True)
    try:
        reopened.show()
        QApplication.processEvents()
        assert reopened.dark and reopened.font_size == FontSize.EXTRA_LARGE
        assert reopened.editor.price.font().pixelSize() == initial[1] + 4
        assert reopened.create_settings_dialog().font_buttons[FontSize.EXTRA_LARGE].isChecked()
    finally:
        reopened.close()


def test_pending_completion_leaves_list_on_row_change(
    window: Workbench, proofs: dict[int, dict[str, Path]],
) -> None:
    w = window
    _, second = proofs
    third = create(w, "多项缺失", "0.01")
    w.switch(PENDING)
    assert w.lib.pending.text() == "2" and w.current_id == second
    w.attach(second, types(w)["invoice"], [proofs[second]["invoice"]])
    assert w.lib.list.count() == 2 and w.lib.pending.text() == "1"
    assert w.lib.filters.subtotal.text() == "待补小计  ¥0.01"
    assert not w.lib.filters.review.isVisible()
    w.lib.list.setCurrentRow(1)
    assert w.current_id == third and w.lib.list.count() == 1 and not w.undo_record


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
    assert "同名模块" in w.message.text() and not w.lib.pending.isVisible()
    assert w.lib.filters.pending.text() == "待补齐  0"
    assert w.lib.filters.subtotal.text() == "待补小计  ¥0.00"
    assert w.lib.filters.review.isVisible() and "实验元件" in w.lib.filters.ready_text.text()
    assert s.items.get_item(key).status == ReimbursementStatus.COLLECTING
    assert len(s.attachments.list_attachments(key)) == 5
    checks: list[str] = []

    def cancel_review() -> None:
        dialog = QApplication.activeModalWidget()
        if isinstance(dialog, QDialog):
            checks.append(dialog.windowTitle())
            dialog.reject()

    QTimer.singleShot(0, cancel_review)
    w.lib.filters.review_button.click()
    assert checks == ["核对批次导出"] and w.undo_record is not None
    w.undo_button.click()
    assert w.lib.pending.isVisible() and w.lib.pending.text() == "1" and w.rows[key].pending
    assert w.lib.filters.subtotal.text() == "待补小计  ¥79.50"
    assert not w.lib.filters.review.isVisible()
    assert len(s.attachments.list_attachments(key)) == 3
    assert s.items.get_item(key).payment_merge_plan is None
    assert w.splitter.sizes() == sizes
    # A second undo can reuse both SQLite IDs. The first pair must stay in Trash.
    trash = s.settings.archive_root / ".trash"
    originals = {path: path.read_bytes() for path in trash.rglob("*.png")}
    assert len(originals) == 2
    w.attach(key, kinds["payment_screenshot"], [png(tmp_path, "cyan")])
    w.undo()
    assert w.rows[key].pending and len(list(trash.rglob("*.png"))) == 4
    assert all(path.read_bytes() == data for path, data in originals.items())
    w.attach(key, kinds["payment_screenshot"], [payment])
    w.finish.click()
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
    w.lib.empty.widget().findChild(QPushButton).click()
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
    # The drop schedules a thumbnail read. On Windows it can still hold the
    # file open when this test simulates an external edit and deletion.
    assert w.pool.waitForDone(5000)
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


def test_mixed_batch_reconciliation_search_and_restart(window: Workbench) -> None:
    w, s, lib = window, window.services, window.lib
    bid = w.scope
    ids = [create(w, f"物品{n}", price) for n, price in enumerate(
        ("180", "1848.24", "568.89", "225", "777")
    )]
    for index, key in enumerate(ids):
        s.workflow.advance_item(key, allow_unready_submission=True)
        if index < 3:
            s.workflow.advance_item(key)
    for n, prices in enumerate((("187.06",), ("24.23", "405"), ("155.40", "40"))):
        other = s.batches.create_batch(name=f"其他{n}").id
        w.reload(other)
        for price in prices:
            create(w, "其他", price)
        s.workflow.advance_batch(other, ReimbursementStatus.SUBMITTED, allow_unready_submission=True)
        s.workflow.advance_batch(other, ReimbursementStatus.REIMBURSED)
    w.reload(ALL)
    assert lib.filters.subtotal.text().endswith("¥4,410.82")
    assert lib.list.count() == 10
    amounts = ["¥0.00", "¥1,002.00", "¥3,408.82"]
    assert [v.text() for v in lib.overview.values.values()] == amounts
    for keyword, count, total in (("未提交", 0, "¥0.00"), ("已提交", 2, amounts[1]),
                                  ("已报销", 8, amounts[2])):
        lib.search.setText(keyword)
        assert lib.list.count() == count and lib.filters.subtotal.text().endswith(total)
        assert [v.text() for v in lib.overview.values.values()] == amounts
    w.switch(bid)
    assert w.batches[bid].status == ReimbursementStatus.COLLECTING
    assert lib.options.text() == "部分报销 ▾" and "已提交 2 项" in lib.options.toolTip()
    assert lib.sum.text() == "¥3,599.13" and not lib.can_create
    assert lib.list.renderer.mixed_batch
    assert "已提交" in lib.list.item(4).toolTip() and "缺" in lib.list.item(4).toolTip()
    lib.search.setText("已报销")
    assert lib.list.count() == 3 and lib.sum.text() == "¥2,597.13"
    assert lib.options.text() == "部分报销 ▾"
    seen: list[tuple[str, bool]] = []

    def inspect_menu() -> None:
        menu = QApplication.activePopupWidget()
        if isinstance(menu, QMenu):
            seen.extend((a.text(), a.isEnabled()) for a in menu.actions())
            menu.close()

    QTimer.singleShot(0, inspect_menu)
    lib.options.click()
    assert len(seen) == 1 and not seen[0][1] and "逐项" in seen[0][0]
    reopened = Workbench(s, s.settings.paths.config_dir, trial=True)
    try:
        assert [v.text() for v in reopened.lib.overview.values.values()] == amounts
        reopened.switch(bid)
        assert reopened.lib.options.text() == "部分报销 ▾"
    finally:
        reopened.close()
        reopened.deleteLater()


def test_moving_last_unsubmitted_item_and_refreshing_progress(window: Workbench) -> None:
    w, s = window, window.services
    source = w.scope
    one, two = create(w, "甲", "12"), create(w, "乙", "34")
    target = s.batches.create_batch(name="新批次").id
    s.workflow.advance_item(one, allow_unready_submission=True)
    w.reload(source)
    assert w.lib.options.text() == "部分提交 ▾" and w.lib.can_create
    s.items.move_item(two, target)
    w.reload(source)
    assert w.lib.options.text() == "已提交 ▾" and not w.lib.can_create
    assert w.lib.open_batches == {target}
    from reimbursement_manager.services.item_service import ItemServiceError

    with pytest.raises(ItemServiceError):
        s.items.move_item(two, source)
    s.workflow.advance_item(one)
    w.refresh_item(one)
    assert w.lib.options.text() == "已报销 ▾"
    assert w.lib.overview.values[ReimbursementStatus.REIMBURSED].text() == "¥12.00"
    w.switch(target)
    assert w.lib.options.text() == "收集中 ▾" and w.lib.sum.text() == "¥34.00"
    assert w.lib.overview.values[ReimbursementStatus.COLLECTING].text() == "¥34.00"


def test_archived_and_reimbursed_amounts_remain_disjoint(window: Workbench) -> None:
    w, s = window, window.services
    first = create(w, "甲", "100.02")
    second = create(w, "乙", "0.03")
    for item_id in (first, second):
        s.workflow.advance_item(item_id, allow_unready_submission=True)
    w.reload(w.scope)
    assert w.lib.options.text() == "已提交 ▾"
    for item_id in (first, second):
        s.workflow.advance_item(item_id)
    w.reload(w.scope)
    assert w.lib.options.text() == "已报销 ▾"
    s.workflow.advance_item(first)
    w.reload(w.scope)
    assert w.lib.options.text() == "部分归档 ▾"
    w.switch(ALL)
    assert "¥100.02" in w.lib.overview.archived.text()
    assert w.lib.overview.values[ReimbursementStatus.REIMBURSED].text() == "¥0.03"
    assert w.lib.filters.subtotal.text().endswith("¥100.05")
    w.lib.search.setText("已归档")
    assert w.lib.list.count() == 1 and w.current_id == first
    s.workflow.advance_item(second)
    w.reload(w.rows[first].item.batch_id)
    assert w.lib.options.text() == "已归档 ▾" and not w.lib.can_create
