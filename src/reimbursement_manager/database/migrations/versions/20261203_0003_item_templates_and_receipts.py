"""Track each item's template and add price-based warehouse receipts."""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa


revision: str = "20261203_0003"
down_revision: str | None = "20260829_0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Start with DML so SQLite also rolls back subsequent DDL on failure.
    op.execute("""
        UPDATE items SET unit_price_cents = total_amount_cents / quantity
        WHERE unit_price_cents IS NULL AND total_amount_cents % quantity = 0
    """)
    with op.batch_alter_table("items") as batch:
        batch.add_column(sa.Column("template_id", sa.Integer(), nullable=True))
        batch.create_foreign_key(
            "fk_items_template_id", "templates", ["template_id"], ["id"], ondelete="SET NULL"
        )
    op.create_index("ix_items_template_id", "items", ["template_id"])

    # Match the original snapshot before adding conditional requirements.
    # If multiple (or zero) templates fit, leave the choice to the user.
    op.execute("""
        UPDATE items AS i SET template_id = (
            SELECT CASE WHEN COUNT(*) = 1 THEN MIN(t.id) END
            FROM templates AS t WHERE t.created_at <= i.created_at
            AND NOT EXISTS (
                SELECT material_type_id, required, sort_order
                FROM template_materials WHERE template_id = t.id
                EXCEPT
                SELECT material_type_id, required, sort_order
                FROM material_requirements WHERE item_id = i.id
            ) AND NOT EXISTS (
                SELECT material_type_id, required, sort_order
                FROM material_requirements WHERE item_id = i.id
                EXCEPT
                SELECT material_type_id, required, sort_order
                FROM template_materials WHERE template_id = t.id
            )
        )
    """)
    # Adopt a user-created 入库单 in place, keeping attachment and template IDs.
    op.execute("""
        UPDATE material_types SET code = 'warehouse_receipt' WHERE name = '入库单'
        AND NOT EXISTS (SELECT 1 FROM material_types WHERE code = 'warehouse_receipt')
    """)
    op.execute("""
        INSERT INTO material_types (code, name, description)
        SELECT 'warehouse_receipt', '入库单', '报销物品办理入库的凭证。'
        WHERE EXISTS (SELECT 1 FROM items)
        AND NOT EXISTS (SELECT 1 FROM material_types WHERE code = 'warehouse_receipt')
    """)
    op.execute("""
        INSERT INTO material_requirements (item_id, material_type_id, required, sort_order)
        SELECT i.id, m.id, 1, (
            SELECT COALESCE(MAX(sort_order), 0) + 1 FROM material_requirements
            WHERE item_id = i.id
        )
        FROM items AS i CROSS JOIN material_types AS m
        WHERE m.code = 'warehouse_receipt' AND (
            i.unit_price_cents > 20000 OR
            (i.unit_price_cents IS NULL AND i.total_amount_cents > 20000 * i.quantity)
        )
        ON CONFLICT (item_id, material_type_id) DO UPDATE SET required = 1
    """)


def downgrade() -> None:
    # The old schema can still display receipts and their uploaded attachments.
    op.drop_index("ix_items_template_id", table_name="items")
    with op.batch_alter_table("items") as batch:
        batch.drop_constraint("fk_items_template_id", type_="foreignkey")
        batch.drop_column("template_id")
