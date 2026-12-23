"""Local 2D-spatial e-invoice PDF parser for Chinese digital and VAT invoices."""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
import logging
from pathlib import Path
import re

from PySide6.QtPdf import QPdfDocument

logger = logging.getLogger(__name__)

# ── Normalization tables ──────────────────────────────────────────────────────

_FULLWIDTH_MAP = str.maketrans(
    {
        "￥": "¥",
        "（": "(",
        "）": ")",
        "：": ":",
        "，": ",",
        "．": ".",
        "＊": "*",
        "－": "-",
        "　": " ",
        "\u00a0": " ",
        "\u200b": "",
        "\ufeff": "",
        **{chr(0xFF10 + i): str(i) for i in range(10)},
        **{chr(0xFF21 + i): chr(ord("A") + i) for i in range(26)},
        **{chr(0xFF41 + i): chr(ord("a") + i) for i in range(26)},
    }
)

# ── Chinese financial uppercase RMB regex & tables ────────────────────────────

_RMB_DIGITS: dict[str, int] = {
    "零": 0,
    "壹": 1,
    "贰": 2,
    "貳": 2,
    "叁": 3,
    "參": 3,
    "肆": 4,
    "伍": 5,
    "陆": 6,
    "陸": 6,
    "柒": 7,
    "捌": 8,
    "玖": 9,
}
_RMB_SMALL_UNITS: dict[str, int] = {"拾": 10, "佰": 100, "仟": 1000}
_RMB_BIG_UNITS: dict[str, int] = {"万": 10_000, "萬": 10_000, "亿": 100_000_000, "億": 100_000_000}

_RMB_DIGIT_CLS = "零壹贰貳叁參肆伍陆陸柒捌玖"
_RMB_INT_CLS = _RMB_DIGIT_CLS + "拾佰仟万萬亿億"

RMB_UPPER_RE = re.compile(
    rf"[{_RMB_INT_CLS}]+(?:元|圆|圓)"
    rf"(?:整|正|零?[{_RMB_DIGIT_CLS}]角(?:整|正|[{_RMB_DIGIT_CLS}]分)?|"
    rf"零?[{_RMB_DIGIT_CLS}]分)?"
)

# ── Field patterns ────────────────────────────────────────────────────────────

_TAX_ID_RE = re.compile(r"(?<![0-9A-Za-z])[0-9A-HJ-NPQRTUWXY]{18}(?![0-9A-Za-z])")
_FALLBACK_TAX_ID_RE = re.compile(r"(?<![0-9A-Za-z])[0-9A-Z]{15,20}(?![0-9A-Za-z])")
_CURRENCY_AMOUNT_RE = re.compile(r"(?:¥|RMB|CNY)\s*(-?\d[\d,]*\.\d{1,2})(?!\d)", re.IGNORECASE)
_DECIMAL_AMOUNT_RE = re.compile(r"(?<![0-9A-Za-z\-])(-?\d[\d,]*\.\d{1,2})(?![0-9A-Za-z])")
_PURE_NUMBER_RE = re.compile(r"^-?\d[\d,]*(?:\.\d+)?$")
_TAX_RATE_RE = re.compile(r"^(?:\d{1,2}(?:\.\d+)?%|免税|不征税|\*{2,3})$")
_ITEM_CATEGORY_RE = re.compile(r"^\*[^*\n]{1,40}\*")
_ORDER_NUMBER_RE = re.compile(
    r"订单(?:编?号)?\s*[:：]?\s*([A-Za-z0-9][A-Za-z0-9\-_]{5,31})(?![A-Za-z0-9\-_])"
)
_CN_DATE_RE = re.compile(r"(20\d{2})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日")
_ORG_SUFFIX_RE = re.compile(
    r"(?:公司|企业|店|商行|经营部|中心|厂|工作室|集团|研究院|事务所|局|院|"
    r"大学|学院|学校|医院|合作社|农场|餐饮|超市|药房|书店|商城|部|行)"
    r"(?:\([^)]{1,16}\))?$"
)
_UNIT_WORDS = frozenset(
    {
        "个", "台", "套", "件", "块", "批", "项", "根", "米", "盒", "张", "瓶", "袋",
        "支", "把", "卷", "组", "次", "副", "只", "条", "片", "包", "箱", "本", "册",
        "份", "颗", "粒", "斤", "两", "升", "千克", "克", "毫升", "平米", "平方米",
        "公斤", "吨", "对", "双", "盘", "节", "盏", "扇", "辆", "架", "艘", "座",
        "栋", "间", "户", "人", "年", "月", "日", "天", "小时", "分钟", "套/件",
        "pcs", "pc", "set", "box", "kg", "g", "m", "cm", "mm",
    }
)
_STRICT_GENERIC_ITEM_RE = re.compile(
    r"^(?:其他未列(?:明(?:电子|办公|通用|电气|机械|计算机|通信)?(?:设备|用品|商品|器材|材料|器件|配件)?)?|"
    r"其他(?:电子|办公|通用)?(?:设备|用品|商品|器材|材料|器件|配件)|"
    r"办公用品|研发耗材|实验耗材|实验材料|日用品|配件|电子元件|电子元器件|元器件|五金|五金配件|耗材|材料|服务费|技术服务|信息技术服务)$"
)
_NOISE_SPEC_VALUES = frozenset({"-", "--", "/", "\\", "—", "无", "详见清单", "详见明细", "见清单"})
_NOISE_STEM_TOKENS = re.compile(
    r"(?:电子)?(?:普通|专用)?发票|数电票|全电票|dzfp|fp|invoice|receipt|scan|img|pdf|下载|download|票据|文件|副本",
    re.IGNORECASE,
)
_VERTICAL_SIDEBAR_CHARS = frozenset({"购", "买", "销", "售", "方", "信", "息", "备", "注", "密", "码", "区"})
_SELLER_STOP_PREFIXES = (
    "统一社会信用代码",
    "纳税人识别号",
    "识别号",
    "税号",
    "地址",
    "电话",
    "开户行",
    "账号",
    "备注",
    "密码区",
    "开票人",
    "收款人",
    "复核",
    "订单",
    "发票代码",
    "发票号码",
    "开票日期",
    "机器编号",
    "校验码",
)


# ── Public data models ────────────────────────────────────────────────────────


@dataclass(frozen=True)
class TextSpan:
    """One positioned text fragment in top-down PDF point coordinates."""

    text: str
    x0: float
    y0: float
    x1: float
    y1: float
    page: int = 0

    @property
    def width(self) -> float:
        return max(0.0, self.x1 - self.x0)

    @property
    def height(self) -> float:
        return max(0.0, self.y1 - self.y0)

    @property
    def cy(self) -> float:
        return (self.y0 + self.y1) / 2.0

    @property
    def baseline(self) -> float:
        return self.y1


@dataclass(frozen=True)
class TextLine:
    """Horizontal baseline group of spans ordered left-to-right."""

    spans: tuple[TextSpan, ...]
    y: float
    y0: float
    y1: float
    page: int = 0

    @property
    def x0(self) -> float:
        return self.spans[0].x0

    @property
    def x1(self) -> float:
        return self.spans[-1].x1

    @property
    def text(self) -> str:
        return " ".join(s.text for s in self.spans if s.text)

    @property
    def compact(self) -> str:
        return "".join(compact_label(s.text) for s in self.spans)


@dataclass(frozen=True)
class PageLayout:
    """Positioned text spans and page dimensions (in PDF points) for one page."""

    width: float
    height: float
    spans: tuple[TextSpan, ...]
    page: int = 0


@dataclass(frozen=True)
class ParsedItem:
    """One reconstructed invoice line item."""

    raw_name: str
    clean_name: str
    spec: str = ""
    quantity: int | None = None
    net_cents: int | None = None
    is_discount: bool = False


@dataclass(frozen=True)
class InvoiceHints:
    """Structured suggestions extracted locally from an invoice PDF."""

    name: str
    merchant: str = ""
    total: str = ""
    details: str = ""
    quantity: int = 1
    unit_price: str = ""
    order_number: str = ""
    purchase_date: str = ""


# ── Normalization & numeric helpers ───────────────────────────────────────────


def normalize_text(text: str) -> str:
    """Normalize fullwidth symbols/digits and strip zero-width noise."""
    return text.translate(_FULLWIDTH_MAP)


def compact_label(text: str) -> str:
    """Normalize text and remove internal whitespace for resilient label matching."""
    return re.sub(r"\s+", "", normalize_text(text))


def format_cents(cents: int) -> str:
    """Format non-negative integer cents as a fixed two-decimal yuan string."""
    return f"{cents // 100}.{cents % 100:02d}"


def parse_amount_cents(text: str) -> int | None:
    """Parse an Arabic currency/decimal string into exact integer cents via Decimal."""
    cleaned = normalize_text(text).strip()
    cleaned = re.sub(r"^(?:¥|RMB|CNY)\s*", "", cleaned, flags=re.IGNORECASE)
    cleaned = cleaned.replace(",", "").strip()
    if not cleaned:
        return None
    try:
        value = Decimal(cleaned)
    except InvalidOperation:
        return None
    if not value.is_finite():
        return None
    exponent = value.as_tuple().exponent
    if isinstance(exponent, int) and exponent < -2:
        return None
    return int((value * 100).to_integral_value())


def chinese_rmb_to_cents(text: str) -> int | None:
    """Convert Chinese uppercase RMB text (e.g. '陆佰贰拾捌元整') to integer cents."""
    cleaned = compact_label(text)
    cleaned = cleaned.lstrip("⊗Ⓧⓧ☒×xX人民币大写()")
    if not cleaned or cleaned.startswith("负"):
        return None

    m_unit = re.search(r"[元圆圓]", cleaned)
    if m_unit is None:
        return None

    int_part = cleaned[: m_unit.start()]
    frac_part = cleaned[m_unit.end() :]
    if not int_part:
        return None

    yuan = _parse_rmb_integer(int_part)
    if yuan is None:
        return None

    frac_cents = _parse_rmb_fraction(frac_part)
    if frac_cents is None:
        return None

    return yuan * 100 + frac_cents


def _parse_rmb_integer(text: str) -> int | None:
    total = 0
    section = 0
    number = 0
    has_digit = False
    has_section_value = False

    for ch in text:
        if ch in _RMB_DIGITS:
            digit = _RMB_DIGITS[ch]
            if digit == 0:
                number = 0
            else:
                number = digit
                has_section_value = True
            has_digit = True
        elif ch in _RMB_SMALL_UNITS:
            unit = _RMB_SMALL_UNITS[ch]
            if unit == 10 and number == 0 and not has_section_value:
                # Allow '拾元' / '拾伍元' (implicit leading 1)
                number = 1
            elif number == 0:
                return None
            section += number * unit
            number = 0
            has_digit = True
            has_section_value = True
        elif ch in _RMB_BIG_UNITS:
            big = _RMB_BIG_UNITS[ch]
            section += number
            if section == 0:
                return None
            total += section * big
            section = 0
            number = 0
            has_section_value = False
        else:
            return None

    if not has_digit:
        return None
    return total + section + number


def _parse_rmb_fraction(text: str) -> int | None:
    if not text or text in ("整", "正"):
        return 0
    rest = text
    if rest.endswith(("整", "正")):
        rest = rest[:-1]
    if not rest:
        return 0

    jiao = 0
    fen = 0
    idx = 0
    n = len(rest)
    seen_jiao = False
    seen_fen = False

    while idx < n:
        ch = rest[idx]
        if ch == "零":
            idx += 1
            if idx < n and rest[idx] == "角":
                if seen_jiao or seen_fen:
                    return None
                seen_jiao = True
                idx += 1
            elif idx < n and rest[idx] == "分":
                if seen_fen:
                    return None
                seen_fen = True
                idx += 1
            continue
        if ch in _RMB_DIGITS:
            digit = _RMB_DIGITS[ch]
            if idx + 1 >= n:
                return None
            unit = rest[idx + 1]
            if unit == "角":
                if seen_jiao or seen_fen:
                    return None
                jiao = digit
                seen_jiao = True
                idx += 2
            elif unit == "分":
                if seen_fen:
                    return None
                fen = digit
                seen_fen = True
                idx += 2
            else:
                return None
        else:
            return None

    return jiao * 10 + fen


# ── PDF 2D character/span extraction via QPdfDocument (PDFium) ────────────────


@dataclass(frozen=True)
class _CharBox:
    ch: str
    x0: float
    y0: float
    x1: float
    y1: float
    idx: int = -1

    @property
    def width(self) -> float:
        return max(0.0, self.x1 - self.x0)

    @property
    def height(self) -> float:
        return max(0.0, self.y1 - self.y0)

    @property
    def cy(self) -> float:
        return (self.y0 + self.y1) / 2.0


def extract_pdf_layouts(path: Path, *, max_pages: int = 5) -> list[PageLayout]:
    """Extract 2D positioned text spans from a PDF using PySide6's PDFium backend."""
    document = QPdfDocument(None)
    try:
        if document.load(str(path)) != QPdfDocument.Error.None_:
            return []
        page_count = min(max_pages, document.pageCount())
        layouts: list[PageLayout] = []
        for page_index in range(page_count):
            layouts.append(_extract_page_layout(document, page_index))
        return layouts
    finally:
        document.close()


def _extract_page_layout(document: QPdfDocument, page_index: int) -> PageLayout:
    size = document.pagePointSize(page_index)
    width = float(size.width()) if size.width() > 0 else 595.0
    height = float(size.height()) if size.height() > 0 else 397.0

    full_text = document.getAllText(page_index).text()
    if not full_text or not full_text.strip():
        return PageLayout(width=width, height=height, spans=(), page=page_index)

    raw_boxes: list[tuple[int, str, _CharBox | None]] = []
    for idx, ch in enumerate(full_text):
        if ch in ("\r", "\n"):
            raw_boxes.append((idx, ch, None))
            continue
        if ch.isspace():
            continue
        sel = document.getSelectionAtIndex(page_index, idx, 1)
        rect = sel.boundingRectangle()
        if rect.width() > 0.01 or rect.height() > 0.01:
            raw_boxes.append(
                (
                    idx,
                    ch,
                    _CharBox(
                        ch=ch,
                        x0=float(rect.x()),
                        y0=float(rect.y()),
                        x1=float(rect.x() + rect.width()),
                        y1=float(rect.y() + rect.height()),
                        idx=idx,
                    ),
                )
            )
        else:
            raw_boxes.append((idx, ch, None))

    # Interpolate any missing char boxes from adjacent valid chars in the same run.
    chars = _resolve_missing_char_boxes(raw_boxes)
    if not chars:
        return PageLayout(width=width, height=height, spans=(), page=page_index)

    chars = _deduplicate_fake_bold(chars)
    spans = _chars_to_spans(chars, page_index)
    return PageLayout(width=width, height=height, spans=tuple(spans), page=page_index)


def _resolve_missing_char_boxes(
    raw_boxes: list[tuple[int, str, _CharBox | None]],
) -> list[_CharBox]:
    resolved: list[_CharBox] = []
    # Split into runs separated by line breaks.
    run: list[tuple[int, str, _CharBox | None]] = []

    def flush_run() -> None:
        if not run:
            return
        valid_indices = [i for i, (_, _, b) in enumerate(run) if b is not None]
        if not valid_indices:
            return
        for i, (orig_idx, ch, box) in enumerate(run):
            if box is not None:
                resolved.append(box)
                continue
            prev_i = next((vi for vi in reversed(valid_indices) if vi < i), None)
            next_i = next((vi for vi in valid_indices if vi > i), None)
            if prev_i is not None:
                anchor = run[prev_i][2]
                assert anchor is not None
                step = max(anchor.width, anchor.height * 0.75, 4.0)
                delta = i - prev_i
                x0 = anchor.x1 + (delta - 1) * step
                resolved.append(_CharBox(ch, x0, anchor.y0, x0 + step, anchor.y1, orig_idx))
            elif next_i is not None:
                anchor = run[next_i][2]
                assert anchor is not None
                step = max(anchor.width, anchor.height * 0.75, 4.0)
                delta = next_i - i
                x1 = anchor.x0 - (delta - 1) * step
                resolved.append(_CharBox(ch, max(0.0, x1 - step), anchor.y0, x1, anchor.y1, orig_idx))

    for item in raw_boxes:
        if item[1] in ("\r", "\n"):
            flush_run()
            run = []
        else:
            run.append(item)
    flush_run()
    return resolved


def _deduplicate_fake_bold(chars: list[_CharBox]) -> list[_CharBox]:
    """Remove duplicate glyphs drawn twice within 0.8pt to simulate bold weight."""
    ordered = sorted(chars, key=lambda c: (round(c.cy, 1), round(c.x0, 1)))
    result: list[_CharBox] = []
    for box in ordered:
        duplicate = False
        for prev in reversed(result[-12:]):
            if abs(box.cy - prev.cy) > 1.2:
                break
            if box.ch == prev.ch and abs(box.x0 - prev.x0) <= 0.85 and abs(box.cy - prev.cy) <= 0.85:
                duplicate = True
                break
        if not duplicate:
            result.append(box)
    return result


@dataclass
class _MutableRow:
    boxes: list[_CharBox]
    cy_sum: float
    cy_weight: float
    y0: float
    y1: float

    @property
    def cy(self) -> float:
        return self.cy_sum / self.cy_weight

    def add(self, box: _CharBox) -> None:
        self.boxes.append(box)
        weight = 1.0 if box.height >= 4.5 else 0.15
        self.cy_sum += box.cy * weight
        self.cy_weight += weight
        self.y0 = min(self.y0, box.y0)
        self.y1 = max(self.y1, box.y1)


def _chars_to_spans(chars: list[_CharBox], page_index: int) -> list[TextSpan]:
    """Group positioned glyphs into horizontal lines (|dy|<=3.5pt) and merge fragments."""
    # Process taller glyphs first so baseline anchors aren't pulled by small punctuation.
    ordered = sorted(chars, key=lambda c: (0 if c.height >= 4.5 else 1, c.cy, c.x0))
    rows: list[_MutableRow] = []

    for box in ordered:
        best_row: _MutableRow | None = None
        best_dist = 999.0
        for row in rows:
            cy_diff = abs(box.cy - row.cy)
            if cy_diff <= 3.5:
                if cy_diff < best_dist:
                    best_dist = cy_diff
                    best_row = row
            elif box.height < 4.5:
                # Punctuation like '.', ',', ':', '-' sits near the row's baseline or vertical band.
                base_diff = abs(box.y1 - row.y1)
                in_band = (row.y0 - 1.5) <= box.cy <= (row.y1 + 1.5)
                if base_diff <= 3.5 or in_band:
                    dist = min(cy_diff, base_diff)
                    if dist < best_dist:
                        best_dist = dist
                        best_row = row
        if best_row is not None:
            best_row.add(box)
        else:
            weight = 1.0 if box.height >= 4.5 else 0.15
            rows.append(_MutableRow([box], box.cy * weight, weight, box.y0, box.y1))

    rows.sort(key=lambda r: r.cy)
    spans: list[TextSpan] = []

    for row in rows:
        row_boxes = sorted(row.boxes, key=lambda b: b.x0)
        row_em = max(
            (b.height if _is_cjk(b.ch) else b.height * 1.45 for b in row_boxes),
            default=8.0,
        )
        row_em = max(row_em, 6.0)
        group: list[_CharBox] = []
        parts: list[str] = []

        def flush_group() -> None:
            if not group:
                return
            text = normalize_text("".join(parts)).strip()
            if text:
                spans.append(
                    TextSpan(
                        text=text,
                        x0=min(b.x0 for b in group),
                        y0=min(b.y0 for b in group),
                        x1=max(b.x1 for b in group),
                        y1=max(b.y1 for b in group),
                        page=page_index,
                    )
                )

        for box in row_boxes:
            if not group:
                group = [box]
                parts = [box.ch]
                continue
            prev = group[-1]
            gap = box.x0 - prev.x1
            pitch = box.x0 - prev.x0
            unit = max(prev.height, box.height, row_em)
            is_consecutive_stream = prev.idx >= 0 and box.idx == prev.idx + 1
            max_column_gap = max(unit * 1.15, 9.5)

            if is_consecutive_stream and pitch <= unit * 1.55 and gap <= max_column_gap:
                # Contiguous characters in the same PDF string (including monospace CJK DW=1000 ASCII/digits).
                group.append(box)
                parts.append(box.ch)
            elif gap <= max(unit * 0.30, 2.2):
                group.append(box)
                parts.append(box.ch)
            elif gap <= max_column_gap:
                if _is_cjk(prev.ch) and _is_cjk(box.ch) and gap <= unit * 0.55:
                    parts.append(box.ch)
                else:
                    parts.append(" " + box.ch)
                group.append(box)
            else:
                flush_group()
                group = [box]
                parts = [box.ch]
        flush_group()

    return spans


def _is_cjk(ch: str) -> bool:
    code = ord(ch)
    return 0x4E00 <= code <= 0x9FFF or 0x3400 <= code <= 0x4DBF


# ── Line assembly from PageLayout (works for PDFium spans & unit-test spans) ──


def build_lines(layout: PageLayout, *, y_tolerance: float = 3.5) -> list[TextLine]:
    """Cluster PageLayout spans into horizontal baselines and merge adjacent fragments."""
    normalized = [
        TextSpan(
            text=normalize_text(s.text).strip(),
            x0=s.x0,
            y0=s.y0,
            x1=s.x1,
            y1=s.y1,
            page=s.page,
        )
        for s in layout.spans
        if normalize_text(s.text).strip()
    ]
    if not normalized:
        return []

    ordered = sorted(normalized, key=lambda s: (s.cy, s.x0))
    clusters: list[list[TextSpan]] = []
    cluster_ys: list[float] = []

    for span in ordered:
        best_idx: int | None = None
        best_dist = 999.0
        for idx, cy in enumerate(cluster_ys):
            dist = abs(span.cy - cy)
            if dist <= y_tolerance and dist < best_dist:
                best_dist = dist
                best_idx = idx
        if best_idx is not None:
            clusters[best_idx].append(span)
            cluster_ys[best_idx] = sum(s.cy for s in clusters[best_idx]) / len(clusters[best_idx])
        else:
            clusters.append([span])
            cluster_ys.append(span.cy)

    lines: list[TextLine] = []
    for cluster in clusters:
        cluster.sort(key=lambda s: s.x0)
        merged = _merge_adjacent_spans(cluster)
        y_avg = sum(s.cy for s in merged) / len(merged)
        lines.append(
            TextLine(
                spans=tuple(merged),
                y=y_avg,
                y0=min(s.y0 for s in merged),
                y1=max(s.y1 for s in merged),
                page=layout.page,
            )
        )
    lines.sort(key=lambda ln: ln.y)
    return lines


def _merge_adjacent_spans(spans: list[TextSpan]) -> list[TextSpan]:
    """Merge tightly adjacent fragment spans on the same horizontal line."""
    if len(spans) <= 1:
        return spans
    merged: list[TextSpan] = [spans[0]]
    for span in spans[1:]:
        prev = merged[-1]
        gap = span.x0 - prev.x1
        unit = max(prev.height, span.height, 6.0)
        # Merge touching character fragments (e.g. split single CJK glyphs '价''税''合''计').
        if gap <= max(unit * 0.35, 2.5):
            joiner = ""
            merged[-1] = TextSpan(
                text=prev.text + joiner + span.text,
                x0=min(prev.x0, span.x0),
                y0=min(prev.y0, span.y0),
                x1=max(prev.x1, span.x1),
                y1=max(prev.y1, span.y1),
                page=prev.page,
            )
        elif (
            len(prev.text) == 1
            and len(span.text) == 1
            and _is_cjk(prev.text)
            and _is_cjk(span.text)
            and gap <= max(unit * 1.1, 9.0)
        ):
            merged[-1] = TextSpan(
                text=prev.text + span.text,
                x0=min(prev.x0, span.x0),
                y0=min(prev.y0, span.y0),
                x1=max(prev.x1, span.x1),
                y1=max(prev.y1, span.y1),
                page=prev.page,
            )
        else:
            merged.append(span)
    return merged


# ── Compact-text to spatial-span mapping helper ───────────────────────────────


def _compact_with_span_map(spans: Sequence[TextSpan]) -> tuple[str, list[TextSpan]]:
    """Return compact text for spans and a per-character reference to its source TextSpan."""
    chars: list[str] = []
    owners: list[TextSpan] = []
    for span in spans:
        c = compact_label(span.text)
        for ch in c:
            chars.append(ch)
            owners.append(span)
    return "".join(chars), owners


# ── Core 2D spatial parser ────────────────────────────────────────────────────


def parse_invoice_layouts(layouts: Sequence[PageLayout], fallback: str) -> InvoiceHints:
    """Parse structured invoice hints from 2D positioned PageLayouts."""
    non_empty = [layout for layout in layouts if layout.spans]
    if not non_empty:
        return InvoiceHints(fallback)

    pages_lines: list[tuple[PageLayout, list[TextLine]]] = [
        (layout, build_lines(layout)) for layout in non_empty
    ]
    pages_lines = [(layout, lines) for layout, lines in pages_lines if lines]
    if not pages_lines:
        return InvoiceHints(fallback)

    # 1. Extract tax-inclusive total (价税合计) across all pages (often on page 0 or last page).
    total_cents, total_y, total_page = _extract_total_cents(pages_lines)

    # 2. Extract wrapped items, specs, and quantities.
    items, item_top_y_by_page = _extract_items(pages_lines, total_y=total_y, total_page=total_page)

    # 3. Extract seller (商家) using spatial region partitioning (never confuses buyer with seller).
    merchant = _extract_merchant(
        pages_lines,
        item_top_y_by_page=item_top_y_by_page,
        total_y=total_y,
        total_page=total_page,
    )

    # 4. Extract order number (备注) & issue date (开票日期).
    order_number = _extract_order_number(pages_lines, total_y=total_y, total_page=total_page)
    purchase_date = _extract_issue_date(pages_lines)

    # 5. Compose title, details, quantity & unit price.
    name, details = _build_title_and_details(items, fallback)
    total_str, unit_price_str, quantity = _compute_pricing(total_cents, items)

    return InvoiceHints(
        name=name,
        merchant=merchant,
        total=total_str,
        details=details,
        quantity=quantity,
        unit_price=unit_price_str,
        order_number=order_number,
        purchase_date=purchase_date,
    )


# ── (B) High-reliability total (价税合计) extraction ──────────────────────────


def _extract_total_cents(
    pages_lines: list[tuple[PageLayout, list[TextLine]]],
) -> tuple[int | None, float | None, int]:
    """Multi-tier extraction of tax-inclusive total (价税合计) in integer cents."""
    # Collect subtotal (net, tax) candidates for cross-validation & Tier 3 fallback.
    subtotals = _find_subtotal_pairs(pages_lines)

    # Tier 1: Spatial same-line label match ('价税合计' / '小写').
    tier1_candidates: list[tuple[int, float, int, int]] = []  # (priority, y, page, cents)
    for layout, lines in pages_lines:
        for line in lines:
            compact, owners = _compact_with_span_map(line.spans)
            for pattern, prio in (
                (r"小写\)?:?", 100),
                (r"价税合计(?:\(大写\))?", 90),
            ):
                for match in re.finditer(pattern, compact):
                    label_end_span = owners[match.end() - 1]
                    label_x0 = owners[match.start()].x0
                    label_y = line.y
                    # Check remainder of the same compact string right after the match.
                    after_compact = compact[match.end() :]
                    amount = _extract_first_monetary_cents(
                        after_compact, require_currency=(prio == 90)
                    )
                    if amount is None:
                        # Check spatially adjacent spans on y ± 6pt to the right of the label.
                        right_spans = _spans_in_band(
                            lines,
                            y_center=label_y,
                            y_tol=6.0,
                            min_x=label_x0 - 2.0,
                        )
                        right_after = [s for s in right_spans if s.x0 >= label_end_span.x0 - 2.0]
                        right_text = " ".join(s.text for s in right_after)
                        amount = _extract_first_monetary_cents(
                            right_text, require_currency=(prio == 90)
                        )
                    if amount is not None and amount > 0:
                        tier1_candidates.append((prio, label_y, layout.page, amount))

    # Tier 2: Chinese RMB uppercase amount + same-line right-side pairing.
    tier2_paired: list[tuple[int, float, int, int]] = []  # (priority, y, page, cents)
    tier2_upper_only: list[tuple[int, float, int, int]] = []
    for layout, lines in pages_lines:
        for line in lines:
            compact, owners = _compact_with_span_map(line.spans)
            for match in RMB_UPPER_RE.finditer(compact):
                upper_cents = chinese_rmb_to_cents(match.group(0))
                if upper_cents is None or upper_cents <= 0:
                    continue
                upper_x0 = owners[match.start()].x0
                upper_x1 = owners[match.end() - 1].x1
                upper_y = line.y

                # Search right side of uppercase on y ± 8pt.
                right_spans = _spans_in_band(
                    lines,
                    y_center=upper_y,
                    y_tol=8.0,
                    min_x=upper_x0 - 2.0,
                )
                right_amounts: list[int] = []
                # First check remainder in the same line after match.
                tail = compact[match.end() :]
                right_amounts.extend(_all_monetary_cents(tail))
                for s in right_spans:
                    if s.x0 >= upper_x1 - 5.0:
                        right_amounts.extend(_all_monetary_cents(s.text))

                matched_num = next(
                    (c for c in right_amounts if abs(c - upper_cents) <= 1),
                    None,
                )
                if matched_num is not None:
                    tier2_paired.append((120, upper_y, layout.page, matched_num))
                else:
                    # Uppercase alone is deterministic even if Arabic number is missing/garbled.
                    tier2_upper_only.append((110, upper_y, layout.page, upper_cents))

    # Cross-validate Tier 2 paired (highest confidence), Tier 1, Tier 2 upper-only, and subtotals.
    if tier2_paired:
        # Prefer last page / lowest row if multiple, and check accounting identity bonus.
        best = _pick_best_total(tier2_paired, subtotals)
        return best[3], best[1], best[2]

    if tier1_candidates and tier2_upper_only:
        # If Tier 1 agrees with Tier 2 uppercase, that's a confirmed match.
        upper_set = {c[3] for c in tier2_upper_only}
        agreed = [c for c in tier1_candidates if any(abs(c[3] - u) <= 1 for u in upper_set)]
        if agreed:
            best = _pick_best_total(agreed, subtotals)
            return best[3], best[1], best[2]
        # If Tier 1 picked net instead of total while uppercase matches net+tax, trust uppercase!
        best_upper = _pick_best_total(tier2_upper_only, subtotals)
        if _matches_any_subtotal_sum(best_upper[3], subtotals):
            return best_upper[3], best_upper[1], best_upper[2]
        best_t1 = _pick_best_total(tier1_candidates, subtotals)
        if _matches_any_subtotal_sum(best_t1[3], subtotals):
            return best_t1[3], best_t1[1], best_t1[2]
        # Default to uppercase (it specifically represents 价税合计大写).
        return best_upper[3], best_upper[1], best_upper[2]

    if tier2_upper_only:
        best = _pick_best_total(tier2_upper_only, subtotals)
        return best[3], best[1], best[2]

    if tier1_candidates:
        best = _pick_best_total(tier1_candidates, subtotals)
        # Guard: if Tier 1 somehow grabbed net_cents and a separate ¥ total == net+tax exists below,
        # prefer the verified tax-inclusive sum.
        verified = _find_identity_total(pages_lines, subtotals)
        if verified is not None and verified[0] != best[3]:
            for net, tax, _y, _p in subtotals:
                if tax > 0 and abs(best[3] - net) <= 1 and abs(verified[0] - (net + tax)) <= 1:
                    return verified
        return best[3], best[1], best[2]

    # Tier 3: Accounting identity check (net + tax == total) without labels or uppercase.
    verified = _find_identity_total(pages_lines, subtotals)
    if verified is not None:
        return verified

    # Fallback: secondary labels like 实付金额 / 合计金额 (non-standard receipts).
    for layout, lines in pages_lines:
        for line in lines:
            compact = line.compact
            m = re.search(
                r"(?:实付金额|实付款|应付金额|合计金额|总计)[:：]?[¥￥]?(\d[\d,]*\.\d{1,2})(?!\d)",
                compact,
            )
            if m:
                cents = parse_amount_cents(m.group(1))
                if cents is not None and cents > 0:
                    return cents, line.y, layout.page

    # Last resort: tax-free invoice where only subtotal row has ¥net and '***'/'免税' tax.
    for net, tax, y, page in reversed(subtotals):
        if tax == 0 and net > 0:
            return net, y, page

    return None, None, 0


def _pick_best_total(
    candidates: list[tuple[int, float, int, int]],
    subtotals: list[tuple[int, int, float, int]],
) -> tuple[int, float, int, int]:
    def score(item: tuple[int, float, int, int]) -> tuple[int, int, int, float]:
        prio, y, page, cents = item
        id_bonus = 1 if _matches_any_subtotal_sum(cents, subtotals) else 0
        return (id_bonus, prio, page, y)

    return max(candidates, key=score)


def _matches_any_subtotal_sum(
    cents: int,
    subtotals: list[tuple[int, int, float, int]],
) -> bool:
    return any(abs((net + tax) - cents) <= 1 for net, tax, _y, _p in subtotals)


def _find_subtotal_pairs(
    pages_lines: list[tuple[PageLayout, list[TextLine]]],
) -> list[tuple[int, int, float, int]]:
    """Find (net_cents, tax_cents, y, page) rows from subtotal ('合计') or dual-amount rows."""
    pairs: list[tuple[int, int, float, int]] = []
    for layout, lines in pages_lines:
        for line in lines:
            compact = line.compact
            if "价税合计" in compact or "小写" in compact:
                continue
            is_subtotal_label = "合计" in compact and "价税合计" not in compact
            has_item_markers = "*" in compact or "%" in compact
            # Gather monetary amounts in the right half of the page on this line.
            right_amounts: list[tuple[float, int]] = []
            right_decimals: list[tuple[float, int]] = []
            has_exempt_marker = False
            for span in line.spans:
                if span.x0 < layout.width * 0.45:
                    continue
                if re.search(r"(?:免税|不征税|\*{2,3})", span.text):
                    has_exempt_marker = True
                for m in _CURRENCY_AMOUNT_RE.finditer(span.text):
                    c = parse_amount_cents(m.group(1))
                    if c is not None and c >= 0:
                        right_amounts.append((span.x0, c))
                if not _CURRENCY_AMOUNT_RE.search(span.text):
                    for m in _DECIMAL_AMOUNT_RE.finditer(span.text):
                        c = parse_amount_cents(m.group(1))
                        if c is not None and c >= 0:
                            right_decimals.append((span.x0, c))

            if len(right_amounts) < 2 and (
                is_subtotal_label or (not has_item_markers and len(right_decimals) == 2 and all(x >= layout.width * 0.55 for x, _ in right_decimals))
            ):
                right_amounts.extend(right_decimals)

            if len(right_amounts) >= 2:
                # Two right-side amounts on the same line: (net, tax).
                right_amounts.sort(key=lambda pair: pair[0])
                net_c = right_amounts[-2][1]
                tax_c = right_amounts[-1][1]
                if net_c > 0 and tax_c <= net_c:
                    pairs.append((net_c, tax_c, line.y, layout.page))
            elif len(right_amounts) == 1 and (is_subtotal_label or has_exempt_marker):
                net_c = right_amounts[0][1]
                if net_c > 0 and has_exempt_marker:
                    pairs.append((net_c, 0, line.y, layout.page))
    return pairs


def _find_identity_total(
    pages_lines: list[tuple[PageLayout, list[TextLine]]],
    subtotals: list[tuple[int, int, float, int]],
) -> tuple[int, float, int] | None:
    """Find a currency/decimal amount satisfying net_cents + tax_cents == total_cents (±1c)."""
    if not subtotals:
        return None
    for net_c, tax_c, sub_y, sub_page in reversed(subtotals):
        expected = net_c + tax_c
        for layout, lines in pages_lines:
            if layout.page != sub_page:
                continue
            for line in lines:
                if line.y <= sub_y + 3.0:
                    continue
                for span in line.spans:
                    for c in _all_monetary_cents(span.text):
                        if abs(c - expected) <= 1:
                            return c, line.y, layout.page
    return None


def _spans_in_band(
    lines: list[TextLine],
    *,
    y_center: float,
    y_tol: float,
    min_x: float,
) -> list[TextSpan]:
    matched: list[TextSpan] = []
    for line in lines:
        if abs(line.y - y_center) <= y_tol + 4.0:
            for span in line.spans:
                if abs(span.cy - y_center) <= y_tol and span.x0 >= min_x:
                    matched.append(span)
    matched.sort(key=lambda s: s.x0)
    return matched


def _extract_first_monetary_cents(text: str, *, require_currency: bool = False) -> int | None:
    norm = normalize_text(text)
    m = _CURRENCY_AMOUNT_RE.search(norm)
    if m:
        return parse_amount_cents(m.group(1))
    if not require_currency:
        m = _DECIMAL_AMOUNT_RE.search(norm)
        if m:
            return parse_amount_cents(m.group(1))
    return None


def _all_monetary_cents(text: str) -> list[int]:
    norm = normalize_text(text)
    results: list[int] = []
    seen_spans: list[tuple[int, int]] = []
    for m in _CURRENCY_AMOUNT_RE.finditer(norm):
        c = parse_amount_cents(m.group(1))
        if c is not None and c > 0:
            results.append(c)
            seen_spans.append(m.span(1))
    for m in _DECIMAL_AMOUNT_RE.finditer(norm):
        if any(s <= m.start(1) and m.end(1) <= e for s, e in seen_spans):
            continue
        c = parse_amount_cents(m.group(1))
        if c is not None and c > 0:
            results.append(c)
    return results


# ── (C) Wrapped *category*item name, spec & quantity extraction ───────────────


@dataclass(frozen=True)
class _TableColumns:
    header_y: float | None = None
    name_x0: float = 0.0
    name_max_x: float | None = None
    spec_x0: float | None = None
    unit_x0: float | None = None
    qty_x0: float | None = None
    price_x0: float | None = None
    amount_x0: float | None = None


def _detect_table_columns(layout: PageLayout, lines: list[TextLine]) -> _TableColumns:
    for line in lines:
        compact = line.compact
        hits = sum(
            1
            for kw in ("项目名称", "货物或应税劳务", "商品名称", "规格型号", "单位", "数量", "单价", "金额", "税率", "税额")
            if kw in compact
        )
        if hits < 3:
            continue
        name_x0 = 0.0
        spec_x0: float | None = None
        unit_x0: float | None = None
        qty_x0: float | None = None
        price_x0: float | None = None
        amount_x0: float | None = None
        for span in line.spans:
            c = compact_label(span.text)
            if any(k in c for k in ("项目名称", "货物或应税劳务", "商品名称")):
                name_x0 = span.x0
            elif "规格" in c or "型号" in c:
                spec_x0 = span.x0
            elif c == "单位" or "单位" in c:
                unit_x0 = span.x0
            elif c == "数量" or "数量" in c:
                qty_x0 = span.x0
            elif c == "单价" or "单价" in c:
                price_x0 = span.x0
            elif c == "金额" and "合计" not in c:
                amount_x0 = span.x0

        name_max_x = next(
            (x - 4.0 for x in (spec_x0, unit_x0, qty_x0, price_x0, amount_x0) if x is not None),
            None,
        )
        return _TableColumns(
            header_y=line.y,
            name_x0=name_x0,
            name_max_x=name_max_x,
            spec_x0=spec_x0,
            unit_x0=unit_x0,
            qty_x0=qty_x0,
            price_x0=price_x0,
            amount_x0=amount_x0,
        )
    return _TableColumns()


def _extract_items(
    pages_lines: list[tuple[PageLayout, list[TextLine]]],
    *,
    total_y: float | None,
    total_page: int,
) -> tuple[list[ParsedItem], dict[int, float]]:
    items: list[ParsedItem] = []
    item_top_y_by_page: dict[int, float] = {}

    for layout, lines in pages_lines:
        cols = _detect_table_columns(layout, lines)
        if cols.header_y is not None:
            item_top_y_by_page[layout.page] = cols.header_y

        # Locate all line indices that start a *category*item entry.
        item_starts: list[tuple[int, TextSpan]] = []
        for idx, line in enumerate(lines):
            if cols.header_y is not None and line.y <= cols.header_y + 2.0:
                continue
            if total_y is not None and layout.page == total_page and line.y >= total_y - 2.0:
                continue
            # Look for a span starting with *category* in the left portion of the page.
            for span in line.spans:
                if span.x0 < layout.width * 0.45 and _ITEM_CATEGORY_RE.match(span.text):
                    item_starts.append((idx, span))
                    break

        if not item_starts:
            continue

        if layout.page not in item_top_y_by_page:
            item_top_y_by_page[layout.page] = lines[item_starts[0][0]].y

        # Determine the right edge of the 项目名称 column if header wasn't in text layer.
        name_col_x0 = min(span.x0 for _, span in item_starts)
        name_max_x = cols.name_max_x
        if name_max_x is None:
            right_edges: list[float] = []
            for idx, start_span in item_starts:
                line = lines[idx]
                next_span = next((s for s in line.spans if s.x0 > start_span.x1 + 6.0), None)
                if next_span is not None:
                    right_edges.append(next_span.x0 - 3.0)
                elif idx + 1 < len(lines) and 0.0 < (lines[idx + 1].y - line.y) <= 12.0:
                    # Also inspect vertically-centered right-side columns directly below line 1.
                    centered_next = next(
                        (s for s in lines[idx + 1].spans if s.x0 > start_span.x1 + 12.0),
                        None,
                    )
                    if centered_next is not None:
                        right_edges.append(centered_next.x0 - 3.0)
            if right_edges:
                name_max_x = min(right_edges)
            else:
                name_max_x = min(max(s.x1 for _, s in item_starts) + 24.0, layout.width * 0.36)

        for pos, (start_idx, start_span) in enumerate(item_starts):
            start_line = lines[start_idx]
            next_item_idx = item_starts[pos + 1][0] if pos + 1 < len(item_starts) else len(lines)

            # Separate name-column spans from right-side column spans on the starting line.
            name_spans = [s for s in start_line.spans if s.x0 < name_max_x and s.x0 >= name_col_x0 - 12.0]
            right_spans = [s for s in start_line.spans if s.x0 >= name_max_x]

            raw_name_parts = [_join_same_line_spans(name_spans)]
            spec_text, qty, net_cents, has_negative = _parse_row_right_columns(
                right_spans, cols=cols, page_width=layout.width
            )
            spec_parts = [spec_text] if spec_text else []

            # Infer spec x-range if we saw a spec span on the starting line.
            spec_x_range: tuple[float, float] | None = None
            if cols.spec_x0 is not None:
                spec_upper = next(
                    (x - 3.0 for x in (cols.unit_x0, cols.qty_x0, cols.price_x0, cols.amount_x0) if x is not None),
                    layout.width * 0.48,
                )
                spec_x_range = (cols.spec_x0 - 10.0, spec_upper)
            elif spec_text:
                spec_span = next((s for s in right_spans if spec_text in s.text), None)
                if spec_span is not None:
                    spec_x_range = (spec_span.x0 - 10.0, spec_span.x1 + 20.0)

            # Walk downward through tightly-spaced wrapped continuation lines.
            prev_y = start_line.y
            has_right_numerics = net_cents is not None or has_negative
            for cont_idx in range(start_idx + 1, next_item_idx):
                cont_line = lines[cont_idx]
                if total_y is not None and layout.page == total_page and cont_line.y >= total_y - 2.0:
                    break
                if cont_line.y - prev_y > 24.0:
                    break

                cont_name_spans = [
                    s
                    for s in cont_line.spans
                    if s.x0 >= name_col_x0 - 12.0
                    and s.x0 < name_max_x
                    and s.x1 <= name_max_x + 14.0
                ]

                # Handle vertically-centered row values sitting between wrapped name lines.
                if not has_right_numerics and not cont_name_spans and cont_line.y - prev_y <= 16.0:
                    cont_right = [s for s in cont_line.spans if s.x0 >= name_max_x]
                    if cont_right and not _is_keyword_stop_line(cont_line):
                        c_spec, c_qty, c_net, c_neg = _parse_row_right_columns(
                            cont_right, cols=cols, page_width=layout.width
                        )
                        if c_net is not None or c_spec or c_qty is not None or c_neg:
                            if c_spec and not spec_parts:
                                spec_parts.append(c_spec)
                            if c_qty is not None and qty is None:
                                qty = c_qty
                            if c_net is not None:
                                net_cents = c_net
                                has_right_numerics = True
                            if c_neg:
                                has_negative = True
                                has_right_numerics = True
                            prev_y = cont_line.y
                            continue

                if _is_item_stop_line(cont_line, page_width=layout.width):
                    break

                cont_spec_spans: list[TextSpan] = []
                if spec_x_range is not None:
                    cont_spec_spans = [
                        s
                        for s in cont_line.spans
                        if spec_x_range[0] <= s.x0 <= spec_x_range[1]
                        and not _PURE_NUMBER_RE.match(s.text.replace(",", ""))
                    ]

                if not cont_name_spans and not cont_spec_spans:
                    break

                if cont_name_spans:
                    chunk = _join_same_line_spans(cont_name_spans)
                    if chunk:
                        raw_name_parts.append(chunk)
                if cont_spec_spans:
                    spec_chunk = _join_same_line_spans(cont_spec_spans)
                    if spec_chunk and spec_chunk not in _NOISE_SPEC_VALUES:
                        spec_parts.append(spec_chunk)
                prev_y = cont_line.y

            full_raw = _join_wrapped_lines(raw_name_parts)
            full_spec = _clean_spec(_join_wrapped_lines(spec_parts))
            clean_name = _strip_category_prefix(full_raw)
            is_discount = (
                has_negative
                or "折扣" in full_raw
                or "折让" in full_raw
                or (net_cents is not None and net_cents < 0)
            )
            items.append(
                ParsedItem(
                    raw_name=full_raw,
                    clean_name=clean_name,
                    spec=full_spec,
                    quantity=qty,
                    net_cents=net_cents,
                    is_discount=is_discount,
                )
            )

    return items, item_top_y_by_page


def _is_keyword_stop_line(line: TextLine) -> bool:
    compact = line.compact
    if not compact:
        return True
    if any(
        kw in compact
        for kw in (
            "合计",
            "价税合计",
            "大写",
            "小写",
            "备注",
            "折扣",
            "折让",
            "销售方",
            "购买方",
            "开票人",
            "收款人",
            "复核",
            "纳税人识别号",
            "统一社会信用代码",
        )
    ):
        return True
    if RMB_UPPER_RE.search(compact):
        return True
    if any(_ITEM_CATEGORY_RE.match(s.text) for s in line.spans):
        return True
    return False


def _is_item_stop_line(line: TextLine, *, page_width: float) -> bool:
    if _is_keyword_stop_line(line):
        return True
    # A new numeric/tax-rate entry on the right half indicates a different table row or subtotal.
    for span in line.spans:
        if span.x0 >= page_width * 0.55:
            if (
                "¥" in span.text
                or _TAX_RATE_RE.match(span.text.strip())
                or _DECIMAL_AMOUNT_RE.search(span.text)
            ):
                return True
    return False


def _parse_row_right_columns(
    right_spans: list[TextSpan],
    *,
    cols: _TableColumns,
    page_width: float,
) -> tuple[str, int | None, int | None, bool]:
    """Extract (spec, integer_qty, net_cents, has_negative) from spans right of item name."""
    if not right_spans:
        return "", None, None, False

    has_negative = any(
        re.search(r"-\d[\d,]*(?:\.\d+)?", s.text) is not None for s in right_spans
    )

    # Path A: Use explicit header column bounds when present.
    if cols.header_y is not None and any(
        x is not None for x in (cols.spec_x0, cols.qty_x0, cols.amount_x0)
    ):
        spec_spans: list[TextSpan] = []
        qty: int | None = None
        net_cents: int | None = None

        spec_upper = next(
            (x - 3.0 for x in (cols.unit_x0, cols.qty_x0, cols.price_x0, cols.amount_x0) if x is not None),
            page_width * 0.48,
        )
        qty_upper = next(
            (x - 3.0 for x in (cols.price_x0, cols.amount_x0) if x is not None),
            page_width * 0.65,
        )

        for span in right_spans:
            cx = (span.x0 + span.x1) / 2.0
            if cols.spec_x0 is not None and (cols.spec_x0 - 12.0) <= cx < spec_upper:
                spec_spans.append(span)
            elif cols.qty_x0 is not None and (cols.qty_x0 - 12.0) <= cx < qty_upper:
                qty = _parse_positive_int(span.text)
            elif cols.amount_x0 is not None and abs(cx - (cols.amount_x0 + 18.0)) <= 45.0:
                c = parse_amount_cents(span.text)
                if c is not None:
                    net_cents = c

        spec = _clean_spec(_join_same_line_spans(spec_spans))
        return spec, qty, net_cents, has_negative

    # Path B: Headerless / vector template — peel known right-to-left numeric columns.
    tokens = list(right_spans)
    net_cents = None
    qty = None

    # 1. Peel 税额 (rightmost decimal or '***' / '免税').
    if tokens and (
        _PURE_NUMBER_RE.match(tokens[-1].text.replace(",", "").lstrip("¥"))
        or _TAX_RATE_RE.match(tokens[-1].text.strip())
    ):
        tokens.pop()

    # 2. Peel 税率 (e.g. '13%', '免税', '***').
    if tokens and _TAX_RATE_RE.match(tokens[-1].text.strip()):
        tokens.pop()

    # 3. Peel 金额 (net amount).
    if tokens and _PURE_NUMBER_RE.match(tokens[-1].text.replace(",", "").lstrip("¥")):
        net_cents = parse_amount_cents(tokens[-1].text)
        tokens.pop()

    # 4. Peel 单价 + 数量 (if two numbers remain on the right, right is 单价, left is 数量).
    numeric_tail: list[TextSpan] = []
    while tokens and _PURE_NUMBER_RE.match(tokens[-1].text.replace(",", "").lstrip("¥")):
        numeric_tail.insert(0, tokens.pop())

    if len(numeric_tail) >= 2:
        qty = _parse_positive_int(numeric_tail[-2].text)
    elif len(numeric_tail) == 1:
        # Single number before 金额: if it's a small integer and sits in qty band, treat as qty.
        cand_qty = _parse_positive_int(numeric_tail[0].text)
        if cand_qty is not None and numeric_tail[0].x0 < page_width * 0.58:
            qty = cand_qty

    # 5. Peel 单位 (unit word like '个'/'套'/'台').
    if tokens and _is_unit_token(tokens[-1].text):
        if len(tokens) >= 2 or tokens[-1].x0 >= page_width * 0.38:
            tokens.pop()

    spec = _clean_spec(_join_same_line_spans(tokens))
    return spec, qty, net_cents, has_negative


def _parse_positive_int(text: str) -> int | None:
    cleaned = normalize_text(text).replace(",", "").strip()
    if not cleaned:
        return None
    try:
        value = Decimal(cleaned)
    except InvalidOperation:
        return None
    if not value.is_finite() or value <= 0 or value != value.to_integral_value():
        return None
    return int(value)


def _is_unit_token(text: str) -> bool:
    t = normalize_text(text).strip().lower()
    return t in _UNIT_WORDS


def _clean_spec(text: str) -> str:
    cleaned = re.sub(r"\s+", " ", normalize_text(text)).strip()
    if cleaned in _NOISE_SPEC_VALUES:
        return ""
    return cleaned


def _strip_category_prefix(raw: str) -> str:
    stripped = _ITEM_CATEGORY_RE.sub("", raw, count=1).strip()
    return stripped or raw.strip()


def _join_same_line_spans(spans: Sequence[TextSpan]) -> str:
    if not spans:
        return ""
    parts = [spans[0].text]
    for prev, curr in zip(spans, spans[1:]):
        if prev.text and curr.text and _is_cjk(prev.text[-1]) and _is_cjk(curr.text[0]):
            parts.append(curr.text)
        else:
            parts.append(" " + curr.text)
    return "".join(parts).strip()


def _join_wrapped_lines(parts: Sequence[str]) -> str:
    filtered = [p.strip() for p in parts if p.strip()]
    if not filtered:
        return ""
    result = filtered[0]
    for nxt in filtered[1:]:
        if result[-1].isascii() and result[-1].isalnum() and nxt[0].isascii() and nxt[0].isalnum():
            result += " " + nxt
        else:
            result += nxt
    return result


# ── (D) Seller (商家), order number & issue date extraction ───────────────────


def _extract_merchant(
    pages_lines: list[tuple[PageLayout, list[TextLine]]],
    *,
    item_top_y_by_page: dict[int, float],
    total_y: float | None,
    total_page: int,
) -> str:
    """Extract seller name (商家), strictly separating seller from buyer."""
    # Pass 1: Explicit labeled extraction across pages.
    for layout, lines in pages_lines:
        item_top_y = item_top_y_by_page.get(layout.page, layout.height * 0.36)
        page_total_y = total_y if layout.page == total_page and total_y is not None else layout.height * 0.72
        labeled = _extract_labeled_seller(layout, lines, item_top_y=item_top_y, total_y=page_total_y)
        if labeled:
            return labeled

    # Pass 2: Unlabeled spatial extraction (pure vector-template 数电票 / traditional VAT).
    for layout, lines in pages_lines:
        item_top_y = item_top_y_by_page.get(layout.page, layout.height * 0.36)
        page_total_y = total_y if layout.page == total_page and total_y is not None else layout.height * 0.72
        unlabeled = _extract_unlabeled_seller(layout, lines, item_top_y=item_top_y, total_y=page_total_y)
        if unlabeled:
            return unlabeled

    return ""


def _extract_labeled_seller(
    layout: PageLayout,
    lines: list[TextLine],
    *,
    item_top_y: float,
    total_y: float,
) -> str:
    # 1a. Inline explicit label like '销售方名称: XXX' or '销方名称: XXX'.
    for line in lines:
        compact = line.compact
        m = re.search(
            r"(?:销售方(?:信息)?|销方|收款方|商家)(?:名称)?[:：]([^:：\n]{2,60})",
            compact,
        )
        if m:
            candidate = _trim_seller_candidate(m.group(1))
            if _is_valid_seller_name(candidate):
                return candidate

    # 1b. Detect '销售方' horizontal or vertical label region, then find '名称:' inside that region.
    seller_anchor = _find_seller_anchor(layout, lines)
    if seller_anchor is None:
        return ""

    anchor_x, anchor_y_top, anchor_y_bottom = seller_anchor
    mid_x = layout.width * 0.48
    if anchor_y_top >= total_y - 8.0:
        # Bottom-block traditional VAT invoice seller (below 价税合计, left of 备注).
        x_min, x_max = anchor_x - 5.0, layout.width * 0.56
        y_min, y_max = total_y + 2.0, layout.height * 0.94
    elif anchor_x >= mid_x - 30.0:
        # Right-column 数电票 seller (above item table).
        x_min, x_max = max(mid_x - 10.0, anchor_x - 5.0), layout.width
        y_min, y_max = layout.height * 0.12, item_top_y - 2.0
    else:
        x_min, x_max = anchor_x - 5.0, layout.width * 0.60
        y_min, y_max = anchor_y_top - 24.0, anchor_y_bottom + 45.0

    region_lines = _slice_lines_in_region(lines, x_min=x_min, x_max=x_max, y_min=y_min, y_max=y_max)

    # Search for '名称:' inside the seller region.
    for idx, rline in enumerate(region_lines):
        compact, owners = _compact_with_span_map(rline.spans)
        m = re.search(r"名称:?", compact)
        if not m:
            continue
        # Ensure we didn't accidentally match '项目名称' or '商品名称'.
        if m.start() > 0 and compact[max(0, m.start() - 2) : m.start()] in ("项目", "商品", "服务"):
            continue
        after = compact[m.end() :]
        if not after:
            label_x1 = owners[m.end() - 1].x1
            right = [s for s in rline.spans if s.x0 >= label_x1 - 2.0]
            after = _join_same_line_spans(right)
        candidate = _trim_seller_candidate(after)
        # Check wrapped second line of company name.
        if candidate and idx + 1 < len(region_lines):
            candidate = _append_wrapped_seller_line(candidate, rline, region_lines[idx + 1])
        if _is_valid_seller_name(candidate):
            return candidate

    # Even if '名称:' itself was vector, we know the seller region — extract entity from it!
    return _extract_entity_from_region(region_lines)


def _find_seller_anchor(
    layout: PageLayout,
    lines: list[TextLine],
) -> tuple[float, float, float] | None:
    """Locate '销售方' / '销方' whether written horizontally or vertically."""
    for line in lines:
        compact, owners = _compact_with_span_map(line.spans)
        m = re.search(r"销售方|销方", compact)
        if m:
            span = owners[m.start()]
            # Ignore footer stamp label '销售方:(章)' at very bottom.
            if line.y > layout.height * 0.91 and "章" in compact:
                continue
            return (span.x0, line.y0, line.y1)

    # Detect vertical '销' -> '售' -> '方' stacked in the same column (|dx| <= 12pt).
    xiao_spans: list[TextSpan] = []
    shou_spans: list[TextSpan] = []
    fang_spans: list[TextSpan] = []
    for line in lines:
        for span in line.spans:
            t = compact_label(span.text)
            if t == "销":
                xiao_spans.append(span)
            elif t == "售":
                shou_spans.append(span)
            elif t == "方":
                fang_spans.append(span)

    for x_s in xiao_spans:
        for s_s in shou_spans:
            if abs(s_s.x0 - x_s.x0) <= 12.0 and 3.0 <= (s_s.cy - x_s.cy) <= 35.0:
                y_bottom = s_s.y1
                for f_s in fang_spans:
                    if abs(f_s.x0 - x_s.x0) <= 12.0 and 3.0 <= (f_s.cy - s_s.cy) <= 35.0:
                        y_bottom = f_s.y1
                        break
                return (x_s.x0, x_s.y0, y_bottom)
    return None


def _extract_unlabeled_seller(
    layout: PageLayout,
    lines: list[TextLine],
    *,
    item_top_y: float,
    total_y: float,
) -> str:
    """Extract seller from vector-template invoices using spatial zones (bottom vs top-right)."""
    mid_x = layout.width * 0.48

    # Zone C: Below 价税合计 (traditional top-bottom VAT invoice, left of 备注).
    bottom_lines = _slice_lines_in_region(
        lines,
        x_min=0.0,
        x_max=layout.width * 0.56,
        y_min=total_y + 4.0,
        y_max=layout.height * 0.93,
    )
    bottom_seller = _extract_entity_from_region(bottom_lines)
    if bottom_seller:
        return bottom_seller

    # Zone B: Above item table, right half (dual-column 数电票).
    top_right_lines = _slice_lines_in_region(
        lines,
        x_min=mid_x,
        x_max=layout.width,
        y_min=layout.height * 0.12,
        y_max=item_top_y - 2.0,
    )
    top_right_seller = _extract_entity_from_region(top_right_lines)
    if top_right_seller:
        return top_right_seller

    return ""


def _slice_lines_in_region(
    lines: list[TextLine],
    *,
    x_min: float,
    x_max: float,
    y_min: float,
    y_max: float,
) -> list[TextLine]:
    result: list[TextLine] = []
    for line in lines:
        if not (y_min <= line.y <= y_max):
            continue
        selected = [
            s
            for s in line.spans
            if x_min <= s.x0 < x_max
            and not (len(compact_label(s.text)) == 1 and compact_label(s.text) in _VERTICAL_SIDEBAR_CHARS)
        ]
        if selected:
            result.append(
                TextLine(
                    spans=tuple(selected),
                    y=line.y,
                    y0=min(s.y0 for s in selected),
                    y1=max(s.y1 for s in selected),
                    page=line.page,
                )
            )
    return result


def _extract_entity_from_region(region_lines: list[TextLine]) -> str:
    """Find a merchant/organization name inside a spatial party block."""
    if not region_lines:
        return ""

    # Clean each line into candidate text, skipping header/tax/noise lines.
    cleaned_lines: list[tuple[int, TextLine, str, bool]] = []
    tax_id_indices: list[int] = []

    for idx, line in enumerate(region_lines):
        raw = _join_same_line_spans(line.spans)
        compact = compact_label(raw)
        has_tax_id = bool(_TAX_ID_RE.search(compact)) and not re.search(
            r"发票号码|发票代码|订单|日期|20\d{2}年", compact
        )
        if has_tax_id:
            tax_id_indices.append(idx)
            continue
        if _is_party_noise_line(compact):
            continue
        cleaned = _trim_seller_candidate(raw)
        is_org = bool(_ORG_SUFFIX_RE.search(cleaned))
        if cleaned:
            cleaned_lines.append((idx, line, cleaned, is_org))

    # Priority 1: Candidate immediately above an 18-char tax ID in the same region.
    for tax_idx in tax_id_indices:
        tax_line = region_lines[tax_idx]
        above = [
            entry
            for entry in cleaned_lines
            if entry[0] < tax_idx and 0.0 < (tax_line.y - entry[1].y) <= 55.0
        ]
        if above:
            # Merge wrapped 2-line company names directly above the tax ID.
            primary = above[-1]
            name = primary[2]
            if len(above) >= 2:
                prev = above[-2]
                is_pure_suffix = primary[2] in ("公司", "有限公司", "有限责任公司", "股份有限公司", "分公司", "经营部", "工作室")
                if (
                    0.0 < (primary[1].y - prev[1].y) <= 20.0
                    and (is_pure_suffix or (not prev[3] and (primary[3] or len(primary[2]) <= 10)))
                ):
                    name = prev[2] + primary[2]
            if _is_valid_seller_name(name):
                return name

    # Priority 2: Explicit organization-suffix line in the region.
    for pos, (idx, line, text, is_org) in enumerate(cleaned_lines):
        if is_org and _is_valid_seller_name(text):
            return text
        if pos + 1 < len(cleaned_lines):
            next_idx, next_line, next_text, next_org = cleaned_lines[pos + 1]
            if next_org and 0.0 < (next_line.y - line.y) <= 20.0:
                combined = text + next_text
                if _is_valid_seller_name(combined):
                    return combined

    return ""


def _append_wrapped_seller_line(candidate: str, current: TextLine, nxt: TextLine) -> str:
    if nxt.y - current.y > 20.0:
        return candidate
    raw_next = _join_same_line_spans(nxt.spans)
    compact_next = compact_label(raw_next)
    if _TAX_ID_RE.search(compact_next) or _is_party_noise_line(compact_next):
        return candidate
    if any(compact_next.startswith(p) for p in _SELLER_STOP_PREFIXES):
        return candidate
    cleaned_next = _trim_seller_candidate(raw_next)
    if not cleaned_next:
        return candidate
    # Append if current line isn't yet a complete org suffix or next line finishes it.
    if not _ORG_SUFFIX_RE.search(candidate) and (_ORG_SUFFIX_RE.search(candidate + cleaned_next) or len(cleaned_next) <= 10):
        return candidate + cleaned_next
    return candidate


def _is_party_noise_line(compact: str) -> bool:
    if not compact or len(compact) < 2:
        return True
    if any(compact.startswith(p) for p in _SELLER_STOP_PREFIXES):
        return True
    if any(
        kw in compact
        for kw in (
            "电子发票",
            "普通发票",
            "专用发票",
            "增值税",
            "国家税务总局",
            "发票号码",
            "发票代码",
            "开票日期",
            "开票人",
            "收款人",
            "复核",
            "密码区",
            "校验码",
        )
    ):
        return True
    # Pure digits / dates / password-zone symbols (<>+-*/).
    if re.fullmatch(r"[\d\-/:.年月日]+", compact):
        return True
    symbol_ratio = sum(1 for ch in compact if ch in "<>+-*/0123456789") / len(compact)
    if symbol_ratio > 0.75:
        return True
    return False


def _trim_seller_candidate(text: str) -> str:
    cleaned = normalize_text(text).strip()
    cleaned = re.sub(r"^(?:名称|名\s*称|销售方(?:信息)?|销方|收款方|商家)\s*[:：]\s*", "", cleaned)
    cleaned = re.sub(
        r"(?:统一社会信用代码|纳税人识别号|识别号|税号|地址|电话|开户行|账号|备注|密码区|订单(?:编?号)?).*$",
        "",
        cleaned,
    )
    cleaned = re.sub(r"\s+", "", cleaned).strip(":： ")
    return cleaned


def _is_valid_seller_name(text: str) -> bool:
    if not text or len(text) < 2 or len(text) > 64:
        return False
    if _TAX_ID_RE.search(text) or _FALLBACK_TAX_ID_RE.fullmatch(text):
        return False
    if _is_party_noise_line(text):
        return False
    # Must contain at least two Chinese or alphabetic characters.
    letters = sum(1 for ch in text if _is_cjk(ch) or ch.isalpha())
    return letters >= 2


def _extract_order_number(
    pages_lines: list[tuple[PageLayout, list[TextLine]]],
    *,
    total_y: float | None,
    total_page: int,
) -> str:
    # Prefer lines below 价税合计 (备注 section), then scan all lines.
    ordered_lines: list[TextLine] = []
    other_lines: list[TextLine] = []
    for layout, lines in pages_lines:
        for line in lines:
            if total_y is not None and layout.page == total_page and line.y >= total_y - 2.0:
                ordered_lines.append(line)
            else:
                other_lines.append(line)

    for line in (*ordered_lines, *other_lines):
        for candidate in (line.text, line.compact):
            m = _ORDER_NUMBER_RE.search(normalize_text(candidate))
            if m:
                return m.group(1)
    return ""


def _extract_issue_date(pages_lines: list[tuple[PageLayout, list[TextLine]]]) -> str:
    # Prefer lines mentioning 开票日期 or near the top of page 0.
    prioritized: list[tuple[int, str]] = []
    for layout, lines in pages_lines:
        for line in lines:
            norm = normalize_text(line.text)
            m = _CN_DATE_RE.search(norm)
            if not m:
                continue
            iso = _validate_cn_date(m.group(1), m.group(2), m.group(3))
            if not iso:
                continue
            prio = 0
            if "开票日期" in line.compact:
                prio += 20
            if layout.page == 0 and line.y < layout.height * 0.25:
                prio += 10
            prioritized.append((prio, iso))

    if not prioritized:
        return ""
    prioritized.sort(key=lambda pair: pair[0], reverse=True)
    return prioritized[0][1]


def _validate_cn_date(year_s: str, month_s: str, day_s: str) -> str:
    try:
        parsed = date(int(year_s), int(month_s), int(day_s))
    except ValueError:
        return ""
    return parsed.isoformat()


# ── Title, details & tax-inclusive pricing composition ────────────────────────


def _is_generic_item_name(name: str) -> bool:
    compact = compact_label(name)
    return bool(_STRICT_GENERIC_ITEM_RE.match(compact))


def _meaningful_stem_hint(fallback: str) -> str:
    cleaned = normalize_text(fallback).strip()
    # Strip dates, long invoice numbers (8+ digits), and generic words.
    cleaned = re.sub(r"\b20\d{2}[-_.]?\d{2}[-_.]?\d{2}\b", " ", cleaned)
    cleaned = re.sub(r"[0-9A-Fa-f]{8}-[0-9A-Fa-f\-]{20,}", " ", cleaned)
    cleaned = re.sub(r"\d{8,}", " ", cleaned)
    cleaned = _NOISE_STEM_TOKENS.sub(" ", cleaned)
    cleaned = re.sub(r"[_\-\s()（）【】\[\]]+", " ", cleaned).strip()
    if len(cleaned) < 2:
        return ""
    if not any(_is_cjk(ch) or ch.isalpha() for ch in cleaned):
        return ""
    return cleaned[:24]


def _build_title_and_details(items: list[ParsedItem], fallback: str) -> tuple[str, str]:
    positive_items = [it for it in items if not it.is_discount]
    display_items = positive_items or items
    if not display_items:
        return fallback, ""

    first = display_items[0]
    title = first.clean_name or fallback

    if first.spec and first.spec.casefold() not in title.casefold():
        if _is_generic_item_name(title) or len(first.spec) <= 28:
            title = f"{title} ({first.spec})"
    elif not first.spec and _is_generic_item_name(title):
        stem_hint = _meaningful_stem_hint(fallback)
        if stem_hint and stem_hint.casefold() not in title.casefold():
            title = f"{title} ({stem_hint})"

    if len(positive_items) > 1:
        title = f"{title} 等"

    detail_lines: list[str] = []
    for item in display_items[:12]:
        line = item.raw_name
        if item.spec and item.spec.casefold() not in line.casefold():
            line = f"{line} ({item.spec})"
        detail_lines.append(line)

    return title, "\n".join(detail_lines)


def _compute_pricing(
    total_cents: int | None,
    items: list[ParsedItem],
) -> tuple[str, str, int]:
    """Always use tax-inclusive total; split unit_price only when single item divides evenly."""
    if total_cents is None or total_cents < 0:
        return "", "", 1

    total_str = format_cents(total_cents)
    positive_items = [it for it in items if not it.is_discount]
    if (
        len(positive_items) == 1
        and positive_items[0].quantity is not None
        and positive_items[0].quantity > 1
        and total_cents % positive_items[0].quantity == 0
    ):
        qty = positive_items[0].quantity
        unit_str = format_cents(total_cents // qty)
        return total_str, unit_str, qty

    return total_str, total_str, 1


# ── Plain-text fallback & main entrypoint ─────────────────────────────────────


def parse_invoice(text: str, fallback: str) -> InvoiceHints:
    """Parse plain extracted invoice text (fallback & unit-testable text API)."""
    norm = normalize_text(text)
    lines = [" ".join(row.split()) for row in norm.splitlines() if row.strip()]
    compact = re.sub(r"\s+", "", norm)

    # Total: (1) explicit label -> (2) Chinese uppercase RMB -> (3) secondary labels.
    total_cents: int | None = None
    m_total = re.search(
        r"(?:小写\)?:?|价税合计(?:\(大写\))?[^¥\d]{0,24})¥?(\d[\d,]*\.\d{1,2})(?!\d)",
        compact,
    )
    if m_total:
        total_cents = parse_amount_cents(m_total.group(1))

    if total_cents is None:
        m_upper = RMB_UPPER_RE.search(compact)
        if m_upper:
            total_cents = chinese_rmb_to_cents(m_upper.group(0))

    if total_cents is None:
        m_fallback = re.search(
            r"(?:实付金额|合计金额)[:：]?¥?(\d[\d,]*\.\d{1,2})(?!\d)",
            compact,
        )
        if m_fallback:
            total_cents = parse_amount_cents(m_fallback.group(1))

    # Merchant.
    merchant = ""
    m_merchant = re.search(
        r"(?:销售方(?:信息)?|销方|商家|收款方)(?:名称)?[:：]([^:：\n]{2,60})",
        re.sub(r"[ \t]", "", norm),
    )
    if m_merchant:
        merchant = _trim_seller_candidate(m_merchant.group(1))

    # Order number & date.
    m_order = _ORDER_NUMBER_RE.search(norm)
    order_number = m_order.group(1) if m_order else ""
    m_date = _CN_DATE_RE.search(norm)
    purchase_date = _validate_cn_date(m_date.group(1), m_date.group(2), m_date.group(3)) if m_date else ""

    # Items.
    items: list[ParsedItem] = []
    for line in lines:
        if "*" in line or re.match(r"(?:品名|商品名称|项目名称):", line):
            raw = line
            after = re.split(r"[:*]", line)[-1].strip()
            parts = after.split()
            clean = parts[0] if parts else after
            qty = None
            if len(parts) >= 2:
                qty = _parse_positive_int(parts[1])
            is_discount = "折扣" in line or bool(re.search(r"-\d+\.\d{2}", line))
            items.append(ParsedItem(raw_name=raw, clean_name=clean, quantity=qty, is_discount=is_discount))

    name, details = _build_title_and_details(items, fallback)
    total_str, unit_price_str, quantity = _compute_pricing(total_cents, items)
    return InvoiceHints(
        name=name,
        merchant=merchant,
        total=total_str,
        details=details,
        quantity=quantity,
        unit_price=unit_price_str,
        order_number=order_number,
        purchase_date=purchase_date,
    )


def read_invoice(path: Path) -> InvoiceHints:
    """Read an invoice PDF using 2D spatial extraction with graceful fallback."""
    try:
        layouts = extract_pdf_layouts(path)
    except Exception:
        logger.exception("Failed to read invoice PDF layout: %s", path)
        return InvoiceHints(path.stem)

    if any(layout.spans for layout in layouts):
        return parse_invoice_layouts(layouts, path.stem)

    # Scanned image PDF or empty text layer: never crash, return filename fallback cleanly.
    return InvoiceHints(path.stem)
