"""Replace mandatory price-based receipts with an item preference."""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa


revision: str = "20261203_0004"
down_revision: str | None = "20261203_0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Only the old price rule could have changed these snapshots. A detached
    # item has no template to consult, so leave the receipt available as optional.
    high_price = """(i.unit_price_cents > 20000 OR
        (i.unit_price_cents IS NULL AND i.total_amount_cents > 20000 * i.quantity))"""
    receipt_id = "(SELECT id FROM material_types WHERE code = 'warehouse_receipt')"
    op.execute(f"""
        DELETE FROM material_requirements
        WHERE material_type_id = {receipt_id} AND item_id IN (
            SELECT i.id FROM items i
            WHERE {high_price} AND i.template_id IS NOT NULL AND NOT EXISTS (
                SELECT 1 FROM template_materials tm
                WHERE tm.template_id = i.template_id AND tm.material_type_id = {receipt_id}
            )
        )
    """)
    op.execute(f"""
        UPDATE material_requirements AS r SET required = COALESCE(tm.required, 0)
        FROM items i LEFT JOIN template_materials tm
          ON tm.template_id = i.template_id AND tm.material_type_id = {receipt_id}
        WHERE r.item_id = i.id AND r.material_type_id = {receipt_id} AND {high_price}
    """)
    op.add_column("items", sa.Column(
        "warehouse_receipt_choice", sa.String(8), nullable=False, server_default="template",
    ))


def downgrade() -> None:
    # The old schema can still read the item's last saved material checklist.
    op.drop_column("items", "warehouse_receipt_choice")
