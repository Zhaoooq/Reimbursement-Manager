"""Item prices and totals are stored as integer cents in SQLite."""

WAREHOUSE_RECEIPT_REMINDER_CENTS = 20_000
MAX_SQLITE_INTEGER = 2**63 - 1


def calculate_total_cents(unit_price_cents: int, quantity: int) -> int:
    if type(quantity) is not int or quantity <= 0:
        raise ValueError("quantity（数量）必须为正整数。")
    if type(unit_price_cents) is not int or unit_price_cents < 0:
        raise ValueError("unit_price_cents（单价）必须为非负整数分。")
    total = unit_price_cents * quantity
    if max(total, quantity) > MAX_SQLITE_INTEGER:
        raise ValueError("金额或数量超出可保存范围。")
    return total
