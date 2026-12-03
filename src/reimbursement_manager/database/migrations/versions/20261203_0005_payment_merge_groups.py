"""Store the ordered screenshot groups used for submission."""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa


revision: str = "20261203_0005"
down_revision: str | None = "20261203_0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # sqlite3 starts its write transaction on DML. Keep both ALTERs and the
    # revision stamp atomic even when upgrading in the legacy transaction mode.
    op.execute("UPDATE alembic_version SET version_num = version_num WHERE 0")
    op.add_column("items", sa.Column("payment_merge_plan", sa.JSON(), nullable=True))
    op.add_column("attachments", sa.Column("merge_group_key", sa.String(64), nullable=True))


def downgrade() -> None:
    op.execute("UPDATE alembic_version SET version_num = version_num WHERE 0")
    op.drop_column("attachments", "merge_group_key")
    op.drop_column("items", "payment_merge_plan")
