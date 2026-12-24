"""Unit and workbench integration tests for 2D-spatial e-invoice PDF parsing."""
from __future__ import annotations

from collections.abc import Iterator, Sequence
from datetime import date
from pathlib import Path

import pytest
from PySide6.QtWidgets import QApplication

from reimbursement_manager.app import initialize_runtime_database
from reimbursement_manager.database import DatabaseManager
from reimbursement_manager.services.invoice_service import (
    PageLayout,
    TextSpan,
    chinese_rmb_to_cents,
    parse_invoice,
    parse_invoice_layouts,
    read_invoice,
)
from reimbursement_manager.services.workbench_service import WorkbenchService
from reimbursement_manager.ui.workbench.window import Workbench


# ── Synthetic raw-coordinate PDF builders (privacy-safe, zero real files) ────


def build_coordinate_pdf(
    entries: Sequence[tuple[float, float, str, float]],
    *,
    width: float = 595.0,
    height: float = 397.0,
    use_td: bool = False,
) -> bytes:
    """Build a valid PDF with raw Tm/Td/Tj text coordinate operators and ToUnicode CMap.

    Coordinates ``(x, y)`` follow standard PDF bottom-left origin (``y=0`` at bottom,
    ``y=height`` at top), matching real Chinese digital invoice PDFs.
    """
    char_to_cid: dict[str, int] = {}
    for _, _, text, _ in entries:
        for ch in text:
            if ch not in char_to_cid:
                char_to_cid[ch] = len(char_to_cid) + 1

    bfchars = "\n".join(f"<{cid:04X}> <{ord(ch):04X}>" for ch, cid in char_to_cid.items())
    cmap = (
        "/CIDInit /ProcSet findresource begin\n"
        "12 dict begin\n"
        "begincmap\n"
        "/CIDSystemInfo << /Registry (Adobe) /Ordering (UCS) /Supplement 0 >> def\n"
        "/CMapName /Adobe-Identity-UCS def\n"
        "/CMapType 2 def\n"
        "1 begincodespacerange\n<0000> <FFFF>\nendcodespacerange\n"
        f"{len(char_to_cid)} beginbfchar\n{bfchars}\nendbfchar\n"
        "endcmap\nCMapName currentdict /CMap defineresource pop\nend\nend\n"
    ).encode("ascii")

    stream_lines: list[str] = []
    if use_td and entries:
        stream_lines.append("BT")
        prev_x, prev_y = 0.0, 0.0
        for x, y, text, size in entries:
            hex_str = "".join(f"{char_to_cid[ch]:04X}" for ch in text)
            dx, dy = x - prev_x, y - prev_y
            stream_lines.append(f"/F1 {size:.1f} Tf {dx:.2f} {dy:.2f} Td <{hex_str}> Tj")
            prev_x, prev_y = x, y
        stream_lines.append("ET")
    else:
        for x, y, text, size in entries:
            hex_str = "".join(f"{char_to_cid[ch]:04X}" for ch in text)
            stream_lines.append(f"BT /F1 {size:.1f} Tf 1 0 0 1 {x:.2f} {y:.2f} Tm <{hex_str}> Tj ET")

    content = "\n".join(stream_lines).encode("ascii")
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        (
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {width:.0f} {height:.0f}] "
            f"/Resources << /Font << /F1 4 0 R >> >> /Contents 7 0 R >>"
        ).encode("ascii"),
        b"<< /Type /Font /Subtype /Type0 /BaseFont /SimSun /Encoding /Identity-H /DescendantFonts [5 0 R] /ToUnicode 6 0 R >>",
        b"<< /Type /Font /Subtype /CIDFontType2 /BaseFont /SimSun /CIDSystemInfo << /Registry (Adobe) /Ordering (Identity) /Supplement 0 >> /DW 1000 /FontDescriptor 8 0 R >>",
        f"<< /Length {len(cmap)} >>\nstream\n".encode("ascii") + cmap + b"\nendstream",
        f"<< /Length {len(content)} >>\nstream\n".encode("ascii") + content + b"\nendstream",
        b"<< /Type /FontDescriptor /FontName /SimSun /Flags 4 /FontBBox [0 -140 1000 860] /ItalicAngle 0 /Ascent 860 /Descent -140 /CapHeight 860 /StemV 80 >>",
    ]
    return _assemble_pdf(objs)


def build_scanned_blank_pdf(*, width: float = 595.0, height: float = 397.0) -> bytes:
    """Build a valid PDF with vector/image graphics only and zero text operators."""
    content = b"0.95 0.95 0.95 rg 10 10 575 377 re f\n"
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {width:.0f} {height:.0f}] /Contents 4 0 R >>".encode("ascii"),
        f"<< /Length {len(content)} >>\nstream\n".encode("ascii") + content + b"\nendstream",
    ]
    return _assemble_pdf(objs)


def _assemble_pdf(objs: list[bytes]) -> bytes:
    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = [0]
    for idx, body in enumerate(objs, 1):
        offsets.append(len(out))
        out.extend(f"{idx} 0 obj\n".encode("ascii") + body + b"\nendobj\n")
    xref_pos = len(out)
    out.extend(f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode("ascii"))
    for off in offsets[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    out.extend(
        f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("ascii")
    )
    return bytes(out)


def _vector_template_shudian_pdf() -> bytes:
    """Pure vector-template 数电票: zero static labels in text layer, only dynamic data."""
    entries = [
        # Top-right header (no '发票号码'/'开票日期' labels!)
        (430, 365, "24312000000123456789", 8),
        (430, 350, "2026年08月15日", 8),
        # Top-left Buyer (x < 0.48 * 595 = 285.6)
        (65, 315, "星河大学智能硬件实验室", 8.5),
        (110, 295, "12100000400000001X", 8.5),
        # Top-right Seller (x >= 285.6)
        (355, 315, "深圳微光精密电子有限公司", 8.5),
        (400, 295, "91440300MA5D99887K", 8.5),
        # Wrapped 2-line product item + spec + tax-exclusive amounts
        (25, 225, "*其他电子设备*其他未列", 8.5),
        (25, 213, "明开发板套件", 8.5),
        (190, 225, "8GB", 8.5),
        (265, 225, "套", 8.5),
        (315, 225, "1", 8.5),
        (365, 225, "555.75", 8.5),
        (435, 225, "555.75", 8.5),
        (495, 225, "13%", 8.5),
        (535, 225, "72.25", 8.5),
        # Unlabeled subtotal row
        (430, 145, "¥555.75", 8.5),
        (530, 145, "¥72.25", 8.5),
        # Unlabeled total row (no '价税合计', no '小写')
        (165, 118, "⊗ 陆佰贰拾捌元整", 9),
        (460, 118, "¥628.00", 9),
        # Unlabeled remarks
        (55, 72, "订单号：JD20260815009988", 8),
        (65, 28, "王五", 8),
    ]
    return build_coordinate_pdf(entries)


@pytest.fixture
def workbench_window(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Workbench]:
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "isolated"))
    application = QApplication.instance() or QApplication([])
    settings, _ = initialize_runtime_database(tmp_path)
    database = DatabaseManager.from_sqlite_path(settings.database_path)
    services = WorkbenchService(database, settings)
    batch = services.batches.create_batch(name="发票建项测试批次")
    window = Workbench(services, settings.paths.config_dir, lambda: None)
    window.switch(batch.id)
    window.resize(1366, 768)
    window.show()
    application.processEvents()
    try:
        yield window
    finally:
        window.editor.dirty = False
        window.close()
        window.deleteLater()
        application.processEvents()
        database.dispose()


# ── 1. Chinese uppercase RMB parser tests ────────────────────────────────────


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("陆佰贰拾捌元整", 62800),
        ("陆佰贰拾捌圆整", 62800),
        ("⊗ 陆佰贰拾捌元整", 62800),
        ("壹佰零伍元零角捌分", 10508),
        ("壹佰零伍元零捌分", 10508),
        ("叁拾元伍角整", 3050),
        ("叁拾元伍角", 3050),
        ("壹仟陆佰贰拾捌圆伍角", 162850),
        ("拾伍元整", 1500),
        ("拾元正", 1000),
        ("壹万零贰拾元伍角叁分", 1002053),
        ("贰拾万零伍仟元整", 20500000),
        ("零元零角伍分", 5),
        ("零元整", 0),
        ("", None),
        ("万元", None),
        ("负壹佰元整", None),
        ("普通中文", None),
    ],
)
def test_chinese_rmb_to_cents(text: str, expected: int | None) -> None:
    assert chinese_rmb_to_cents(text) == expected


# ── 2. Sample 1: Pure vector-template 数电票 (unit + workbench integration) ──


def test_pure_vector_template_shudian_pdf_unit(tmp_path: Path) -> None:
    QApplication.instance() or QApplication([])
    pdf = tmp_path / "24312000000123456789.pdf"
    pdf.write_bytes(_vector_template_shudian_pdf())

    hints = read_invoice(pdf)

    assert hints.total == "628.00"
    assert hints.unit_price == "628.00"
    assert hints.quantity == 1
    assert hints.name == "其他未列明开发板套件 (8GB)"
    assert hints.merchant == "深圳微光精密电子有限公司"
    assert hints.order_number == "JD20260815009988"
    assert hints.purchase_date == "2026-08-15"
    assert "*其他电子设备*其他未列明开发板套件" in hints.details


def test_pure_vector_template_shudian_pdf_workbench_integration(
    workbench_window: Workbench,
    tmp_path: Path,
) -> None:
    w = workbench_window
    pdf = tmp_path / "24312000000123456789.pdf"
    pdf.write_bytes(_vector_template_shudian_pdf())

    w.invoices([pdf])

    assert w.creating is True
    assert w.editor.invoice == pdf
    assert w.editor.price.text() == "628.00"
    assert w.editor.quantity.text() == "1"
    assert w.editor.total.text() == "¥628.00"
    assert w.editor.name.text() == "其他未列明开发板套件 (8GB)"
    assert w.editor.merchant.text() == "深圳微光精密电子有限公司"
    assert w.editor.order.text() == "JD20260815009988"
    assert w.editor.purchased.text() == "2026-08-15"
    assert "已按价税合计预填" in w.editor.hints.text()
    assert not w.editor.reminder.isHidden()

    assert w.flush(explicit=True)
    assert w.current_id is not None
    saved = w.services.items.get_item(w.current_id)
    assert saved.name == "其他未列明开发板套件 (8GB)"
    assert saved.total_amount_cents == 62800
    assert saved.unit_price_cents == 62800
    assert saved.quantity == 1
    assert saved.merchant == "深圳微光精密电子有限公司"
    assert saved.order_number == "JD20260815009988"
    assert saved.purchase_date == date(2026, 8, 15)


# ── 3. Sample 2: Out-of-order text stream PDF (labels first, values last) ────


def test_out_of_order_stream_pdf_and_quantity_division(tmp_path: Path) -> None:
    QApplication.instance() or QApplication([])
    # All template labels (including split single-char labels & vertical sidebars) come FIRST;
    # all dynamic data values come LAST at their 2D coordinates!
    entries = [
        # Template labels emitted first
        (370, 365, "发票号码：", 8),
        (370, 350, "开票日期：", 8),
        (22, 322, "购", 8),
        (22, 310, "买", 8),
        (22, 298, "方", 8),
        (45, 318, "名", 8),
        (58, 318, "称", 8),
        (68, 318, "：", 8),
        (45, 296, "统一社会信用代码/纳税人识别号：", 7.5),
        (305, 322, "销", 8),
        (305, 310, "售", 8),
        (305, 298, "方", 8),
        (325, 318, "名", 8),
        (338, 318, "称", 8),
        (348, 318, "：", 8),
        (325, 296, "统一社会信用代码/纳税人识别号：", 7.5),
        (25, 252, "项目名称", 8),
        (190, 252, "规格型号", 8),
        (260, 252, "单位", 8),
        (305, 252, "数量", 8),
        (355, 252, "单价", 8),
        (425, 252, "金额", 8),
        (485, 252, "税率/征收率", 8),
        (540, 252, "税额", 8),
        (40, 145, "合", 8),
        (60, 145, "计", 8),
        (40, 118, "价", 8.5),
        (52, 118, "税", 8.5),
        (64, 118, "合", 8.5),
        (76, 118, "计", 8.5),
        (88, 118, "（大写）", 8.5),
        (400, 118, "（小", 8.5),
        (418, 118, "写）", 8.5),
        # Dynamic values emitted LAST (completely out of stream order)
        (430, 365, "26112000000987654321", 8),
        (430, 350, "2026年09月03日", 8),
        (82, 318, "某某学院采购部", 8.5),
        (180, 296, "12110000400000009Y", 8),
        (362, 318, "杭州智创物联科技有限公司", 8.5),
        (455, 296, "91330100MA2888881A", 8),
        (25, 225, "*电子元件*树莓派5", 8.5),
        (25, 213, "开发主板", 8.5),
        (190, 225, "8GB版本", 8.5),
        (262, 225, "块", 8.5),
        (312, 225, "2", 8.5),
        # Tax-exclusive unit price 277.88 must NEVER be used!
        (355, 225, "277.88", 8.5),
        (425, 225, "555.75", 8.5),
        (495, 225, "13%", 8.5),
        (540, 225, "72.25", 8.5),
        (425, 145, "￥555.75", 8.5),
        (535, 145, "￥72.25", 8.5),
        (165, 118, "陆佰贰拾捌元整", 9),
        (445, 118, "￥628.00", 9),
    ]
    pdf = tmp_path / "out_of_order.pdf"
    pdf.write_bytes(build_coordinate_pdf(entries, use_td=True))

    hints = read_invoice(pdf)

    assert hints.total == "628.00"
    # Single item qty=2 divides 62800 evenly -> unit_price = 314.00 (tax-inclusive!), qty = 2
    assert hints.quantity == 2
    assert hints.unit_price == "314.00"
    assert hints.name == "树莓派5开发主板 (8GB版本)"
    assert hints.merchant == "杭州智创物联科技有限公司"
    assert hints.purchase_date == "2026-09-03"


def test_indivisible_quantity_falls_back_to_qty_one(tmp_path: Path) -> None:
    QApplication.instance() or QApplication([])
    entries = [
        (355, 315, "苏州测试科技有限公司", 8.5),
        (355, 295, "91320500MA1234567X", 8.5),
        (25, 225, "*电子元件*温度探头", 8.5),
        (265, 225, "支", 8.5),
        (315, 225, "3", 8.5),
        (365, 225, "29.50", 8.5),
        (435, 225, "88.50", 8.5),
        (495, 225, "13%", 8.5),
        (535, 225, "11.50", 8.5),
        (165, 118, "壹佰元整", 9),
        (460, 118, "¥100.00", 9),
    ]
    pdf = tmp_path / "indivisible.pdf"
    pdf.write_bytes(build_coordinate_pdf(entries))

    hints = read_invoice(pdf)

    assert hints.total == "100.00"
    # 10000 % 3 != 0 -> must keep quantity=1 and unit_price=100.00 so total stays exact
    assert hints.quantity == 1
    assert hints.unit_price == "100.00"


# ── 4. Sample 3: Traditional top-bottom VAT invoice (multi-item + discount) ──


def test_traditional_top_bottom_vat_invoice_multi_item_discount_and_order(tmp_path: Path) -> None:
    QApplication.instance() or QApplication([])
    entries = [
        (420, 365, "开票日期：2026年08月20日", 8),
        # Top-left Buyer + Top-right Password Zone
        (20, 330, "购", 8),
        (20, 314, "买", 8),
        (20, 298, "方", 8),
        (45, 330, "名 称：北方理工大学材料学院", 8.5),
        (45, 312, "纳税人识别号：12100000400009999B", 8),
        (345, 330, "<+*/0123456789>-<>+*/012345", 8),
        (345, 316, "9876543210<+*/->0123456789>", 8),
        # Item table header
        (25, 265, "货物或应税劳务、服务名称", 8),
        (190, 265, "规格型号", 8),
        (258, 265, "单位", 8),
        (298, 265, "数量", 8),
        (350, 265, "单价", 8),
        (425, 265, "金额", 8),
        (490, 265, "税率", 8),
        (540, 265, "税额", 8),
        # Item 1 (wrapped across 2 lines)
        (25, 240, "*电子元件*高精度温湿度", 8.5),
        (25, 228, "采集传感器", 8.5),
        (190, 240, "SHT35", 8.5),
        (260, 240, "个", 8.5),
        (305, 240, "2", 8.5),
        (350, 240, "500.00", 8.5),
        (425, 240, "1000.00", 8.5),
        (492, 240, "13%", 8.5),
        (540, 240, "130.00", 8.5),
        # Discount row for Item 1 (must be excluded from positive item count!)
        (25, 206, "*电子元件*高精度温湿度采集传感器", 8.5),
        (425, 206, "-100.00", 8.5),
        (492, 206, "13%", 8.5),
        (540, 206, "-13.00", 8.5),
        # Item 2
        (25, 184, "*电线电缆*屏蔽信号线", 8.5),
        (190, 184, "2m", 8.5),
        (260, 184, "根", 8.5),
        (305, 184, "5", 8.5),
        (350, 184, "108.23", 8.5),
        (425, 184, "541.15", 8.5),
        (492, 184, "13%", 8.5),
        (540, 184, "70.35", 8.5),
        # Subtotal & Total rows
        (55, 152, "合 计", 8.5),
        (420, 152, "￥1,441.15", 8.5),
        (532, 152, "￥187.35", 8.5),
        (35, 126, "价税合计（大写）", 8.5),
        (165, 126, "⊗ 壹仟陆佰贰拾捌圆伍角", 8.5),
        (405, 126, "（小写）", 8.5),
        (455, 126, "￥1,628.50", 8.5),
        # Bottom-left Seller + Bottom-right Remarks (below total row y=126)
        (20, 96, "销", 8),
        (20, 80, "售", 8),
        (20, 64, "方", 8),
        (45, 96, "名 称：北京博识传感技术有限公司", 8.5),
        (45, 80, "纳税人识别号：91110108MA01234567", 8),
        (355, 96, "订单编号：TB-20260820-778899", 8),
    ]
    pdf = tmp_path / "vat_traditional.pdf"
    pdf.write_bytes(build_coordinate_pdf(entries))

    hints = read_invoice(pdf)

    assert hints.total == "1628.50"
    assert hints.unit_price == "1628.50"
    assert hints.quantity == 1
    assert hints.merchant == "北京博识传感技术有限公司"
    assert hints.order_number == "TB-20260820-778899"
    assert hints.purchase_date == "2026-08-20"
    assert hints.name == "高精度温湿度采集传感器 (SHT35) 等"
    assert len(hints.details.splitlines()) == 2


# ── 5. Sample 4: Pure scanned image PDF (0 text spans) ───────────────────────


def test_scanned_zero_text_pdf_graceful_fallback(
    workbench_window: Workbench,
    tmp_path: Path,
) -> None:
    pdf = tmp_path / "扫描发票样本.pdf"
    pdf.write_bytes(build_scanned_blank_pdf())

    hints = read_invoice(pdf)
    assert hints.name == "扫描发票样本"
    assert hints.total == ""
    assert hints.unit_price == ""
    assert hints.quantity == 1
    assert hints.merchant == ""
    assert hints.order_number == ""

    w = workbench_window
    w.invoices([pdf])
    assert w.creating is True
    assert w.editor.name.text() == "扫描发票样本"
    assert w.editor.price.text() == ""
    assert "未读出合计，请手动填写单价。" in w.editor.hints.text()


# ── 6. Edge cases: uppercase-only, accounting identity, fake-bold, generic ───


def test_uppercase_only_when_arabic_number_garbled() -> None:
    layout = PageLayout(
        width=595.0,
        height=397.0,
        spans=(
            TextSpan("深圳星光科技有限公司", 350, 75, 480, 85),
            TextSpan("91440300MA5D00001X", 350, 95, 480, 105),
            TextSpan("*其他电子设备*其他未列", 25, 165, 155, 175),
            TextSpan("明电子设备", 25, 178, 95, 188),
            TextSpan("树莓派5 8GB", 185, 165, 250, 175),
            TextSpan("壹佰零伍元零角捌分", 160, 280, 290, 290),
            # Garbled right-side amount (missing digits)
            TextSpan("¥???", 460, 280, 495, 290),
        ),
    )

    hints = parse_invoice_layouts([layout], "invoice_001")

    assert hints.total == "105.08"
    assert hints.unit_price == "105.08"
    assert hints.name == "其他未列明电子设备 (树莓派5 8GB)"
    assert hints.merchant == "深圳星光科技有限公司"


def test_accounting_identity_distinguishes_tax_inclusive_from_net() -> None:
    # No '价税合计', no '小写', no Chinese uppercase! Only net + tax == total!
    layout = PageLayout(
        width=595.0,
        height=397.0,
        spans=(
            TextSpan("上海精密仪器厂", 360, 75, 470, 85),
            TextSpan("*仪器仪表*示波器探头", 25, 165, 150, 175),
            TextSpan("¥555.75", 430, 245, 475, 255),
            TextSpan("¥72.25", 530, 245, 570, 255),
            TextSpan("¥628.00", 460, 280, 510, 290),
        ),
    )

    hints = parse_invoice_layouts([layout], "probe")

    assert hints.total == "628.00"
    assert hints.merchant == "上海精密仪器厂"


def test_fake_bold_duplicate_glyphs_and_vertically_centered_row(tmp_path: Path) -> None:
    QApplication.instance() or QApplication([])
    entries = [
        (355, 315, "广州创客电子商行", 8.5),
        (355, 295, "92440101MA59123456", 8.5),
        # Wrapped name with vertically-centered right-side columns at y=219 (between 225 and 213)
        (25, 225, "*其他电子设备*其他未列", 8.5),
        (190, 219, "Type-C模块", 8.5),
        (435, 219, "88.50", 8.5),
        (495, 219, "13%", 8.5),
        (535, 219, "11.50", 8.5),
        (25, 213, "明电源转换器", 8.5),
        # Fake-bold double-drawn total line (0.3pt offset)
        (165, 118, "壹佰元整", 9),
        (165.3, 118, "壹佰元整", 9),
        (460, 118, "¥100.00", 9),
        (460.3, 118, "¥100.00", 9),
    ]
    pdf = tmp_path / "fake_bold.pdf"
    pdf.write_bytes(build_coordinate_pdf(entries))

    hints = read_invoice(pdf)

    assert hints.total == "100.00"
    assert hints.name == "其他未列明电源转换器 (Type-C模块)"
    assert hints.merchant == "广州创客电子商行"


def test_generic_item_uses_meaningful_filename_hint_but_ignores_numeric_stem() -> None:
    layout = PageLayout(
        width=595.0,
        height=397.0,
        spans=(
            TextSpan("*其他电子设备*其他未列", 25, 165, 155, 175),
            TextSpan("明电子设备", 25, 178, 95, 188),
            TextSpan("陆佰贰拾捌元整", 160, 280, 260, 290),
            TextSpan("¥628.00", 460, 280, 510, 290),
        ),
    )

    with_keyword = parse_invoice_layouts([layout], "树莓派5_电子发票_24312000000123456789")
    assert with_keyword.name == "其他未列明电子设备 (树莓派5)"

    numeric_only = parse_invoice_layouts([layout], "24312000000123456789")
    assert numeric_only.name == "其他未列明电子设备"


def test_plain_text_parse_invoice_backwards_compatibility() -> None:
    hints = parse_invoice("销售方名称：商家甲\n*类别*探头 2 件\n价税合计（小写）￥159.00", "文件")
    assert (hints.name, hints.merchant, hints.total) == ("探头", "商家甲", "159.00")
    assert hints.quantity == 2
    assert hints.unit_price == "79.50"


def test_three_line_wrapped_item_two_line_seller_and_tax_exempt(tmp_path: Path) -> None:
    QApplication.instance() or QApplication([])
    entries = [
        (65, 315, "星河大学物理学院", 8.5),
        (110, 295, "12100000400000001X", 8.5),
        # 2-line wrapped seller name above tax ID (unlabeled vector template)
        (355, 322, "深圳市南山区微光精密电子科技", 8.5),
        (355, 310, "有限公司", 8.5),
        (400, 292, "91440300MA5D99887K", 8.5),
        # 3-line wrapped item name, tax-exempt '***'
        (25, 225, "*电子设备*高性能嵌入式", 8.5),
        (25, 213, "边缘计算核心", 8.5),
        (25, 201, "开发套件", 8.5),
        (265, 225, "套", 8.5),
        (315, 225, "1", 8.5),
        (365, 225, "320.00", 8.5),
        (435, 225, "320.00", 8.5),
        (495, 225, "免税", 8.5),
        (535, 225, "***", 8.5),
        # Subtotal & total (exempt tax == 0, no uppercase RMB, no labels)
        (430, 145, "¥320.00", 8.5),
        (530, 145, "***", 8.5),
        (460, 118, "¥320.00", 9),
    ]
    pdf = tmp_path / "wrapped_exempt.pdf"
    pdf.write_bytes(build_coordinate_pdf(entries))

    hints = read_invoice(pdf)

    assert hints.total == "320.00"
    assert hints.name == "高性能嵌入式边缘计算核心开发套件"
    assert hints.merchant == "深圳市南山区微光精密电子科技有限公司"
