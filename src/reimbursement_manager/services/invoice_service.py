"""Conservative, local suggestions from an invoice's embedded text layer."""
from dataclasses import dataclass
from pathlib import Path
import re

from PySide6.QtPdf import QPdfDocument


@dataclass(frozen=True)
class InvoiceHints:
    name: str
    merchant: str = ""
    total: str = ""
    details: str = ""


def parse_invoice(text: str, fallback: str) -> InvoiceHints:
    lines = [" ".join(row.split()) for row in text.splitlines() if row.strip()]
    compact = re.sub(r"\s+", "", text).replace(",", "").replace("，", "")
    total = re.search(r"(?:小写[）)]?|价税合计|实付金额|合计金额)[:：]?[¥￥]?(\d+\.\d{2})(?!\d)", compact)
    merchant = re.search(r"(?:销售方(?:信息)?|销方|商家|收款方)(?:名称)?[:：]([^:：\n]{2,60})",
                         re.sub(r"[ \t]", "", text))
    details = [line for line in lines if "*" in line or re.match(r"(?:品名|商品名称|项目名称)[:：]", line)]
    name = fallback
    if details:
        candidate = re.split(r"[:：*]", details[0])[-1].strip().split(" ")[0]
        if candidate:
            name = candidate + (" 等" if len(details) > 1 else "")
    return InvoiceHints(name, merchant.group(1).strip() if merchant else "",
                        total.group(1) if total else "", "\n".join(details[:12]))


def read_invoice(path: Path) -> InvoiceHints:
    document = QPdfDocument(None)
    try:
        if document.load(str(path)) != QPdfDocument.Error.None_:
            return InvoiceHints(path.stem)
        return parse_invoice("\n".join(document.getAllText(i).text()
                                        for i in range(min(5, document.pageCount()))), path.stem)
    finally:
        document.close()
