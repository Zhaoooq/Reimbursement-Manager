from pathlib import Path
from contextlib import closing
import sqlite3

from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import URL, create_engine, inspect, text

from reimbursement_manager.database.models import Base


PROJECT_ROOT = Path(__file__).resolve().parents[3]
MIGRATION_ROOT = (
    PROJECT_ROOT / "src" / "reimbursement_manager" / "database" / "migrations"
)
BUSINESS_TABLES = {
    "attachments",
    "items",
    "material_requirements",
    "material_types",
    "reimbursement_batches",
    "template_materials",
    "templates",
}


def migration_config(database_path: Path) -> Config:
    config = Config(str(PROJECT_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(MIGRATION_ROOT))
    database_url = URL.create(
        "sqlite+pysqlite", database=str(database_path.resolve())
    ).render_as_string(hide_password=False)
    config.set_main_option("sqlalchemy.url", database_url.replace("%", "%%"))
    return config


def test_upgrade_head_creates_all_business_tables(tmp_path: Path) -> None:
    database_path = tmp_path / "fresh.db"
    config = migration_config(database_path)

    command.upgrade(config, "head")

    engine = create_engine(config.get_main_option("sqlalchemy.url"))
    try:
        assert BUSINESS_TABLES <= set(inspect(engine).get_table_names())
    finally:
        engine.dispose()


def test_upgrade_head_is_repeatable_and_records_current_revision(
    tmp_path: Path,
) -> None:
    database_path = tmp_path / "repeat.db"
    config = migration_config(database_path)

    command.upgrade(config, "head")
    command.upgrade(config, "head")

    engine = create_engine(config.get_main_option("sqlalchemy.url"))
    try:
        with engine.connect() as connection:
            current_revision = connection.scalar(
                text("SELECT version_num FROM alembic_version")
            )
        expected_revision = ScriptDirectory.from_config(config).get_current_head()
        assert current_revision == expected_revision
    finally:
        engine.dispose()


def test_migrated_schema_matches_model_metadata(tmp_path: Path) -> None:
    database_path = tmp_path / "compare.db"
    config = migration_config(database_path)
    command.upgrade(config, "head")

    engine = create_engine(config.get_main_option("sqlalchemy.url"))
    try:
        with engine.connect() as connection:
            context = MigrationContext.configure(connection)
            differences = compare_metadata(context, Base.metadata)

        assert differences == []
    finally:
        engine.dispose()


def test_upgrade_links_unique_snapshots_and_reuses_existing_receipt(tmp_path: Path) -> None:
    path = tmp_path / "legacy.db"
    config = migration_config(path)
    command.upgrade(config, "20260829_0002")
    with closing(sqlite3.connect(path)) as db:
        db.executescript("""
            INSERT INTO reimbursement_batches(id, name, status) VALUES (1, '批次', 'collecting');
            INSERT INTO material_types(id, name, code) VALUES
                (1, '发票', 'invoice'), (2, '入库单', 'custom');
            INSERT INTO templates(id, name) VALUES (1, 'A'), (2, 'B'), (3, 'C');
            INSERT INTO template_materials(template_id, material_type_id, required, sort_order)
                VALUES (1, 2, 0, 1), (2, 1, 1, 1), (3, 1, 1, 1);
            INSERT INTO items(id, batch_id, sequence_number, name, quantity, total_amount_cents, status)
                VALUES (1, 1, 1, '唯一', 2, 40002, 'submitted'),
                       (2, 1, 2, '歧义', 2, 40000, 'collecting'),
                       (3, 1, 3, '模板已变更', 1, 30000, 'collecting');
            INSERT INTO material_requirements(item_id, material_type_id, required, sort_order)
                VALUES (1, 2, 0, 1), (2, 1, 1, 1);
            INSERT INTO attachments(item_id, material_type_id, original_filename, stored_filename,
                                    relative_path, file_extension, file_size, sha256, health)
                VALUES (1, 2, '收据.pdf', '收据.pdf', '001/收据.pdf', '.pdf', 1, 'abc', 'ok');
        """)
    command.upgrade(config, "head")
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("SELECT template_id, unit_price_cents, status FROM items ORDER BY id").fetchall() == [
            (1, 20001, "submitted"), (None, 20000, "collecting"), (None, 30000, "collecting"),
        ]
        assert db.execute("SELECT id FROM material_types WHERE code = 'warehouse_receipt'").fetchall() == [(2,)]
        assert db.execute(
            "SELECT item_id, required FROM material_requirements WHERE material_type_id = 2 ORDER BY item_id"
        ).fetchall() == [(1, 0), (3, 0)]
        assert db.execute("SELECT item_id, material_type_id, relative_path FROM attachments").fetchone() == (
            1, 2, "001/收据.pdf",
        )
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []


def test_upgrade_removes_only_price_based_receipts_and_keeps_uploads(tmp_path: Path) -> None:
    path = tmp_path / "price-rule.db"
    config = migration_config(path)
    command.upgrade(config, "20261203_0003")
    with closing(sqlite3.connect(path)) as db:
        db.executescript("""
            INSERT INTO reimbursement_batches(id, name, status) VALUES (1, '批次', 'submitted');
            INSERT INTO material_types(id, name, code) VALUES (1, '入库单', 'warehouse_receipt');
            INSERT INTO templates(id, name) VALUES (1, '无需入库'), (2, '需要入库');
            INSERT INTO template_materials(template_id, material_type_id, required, sort_order)
                VALUES (2, 1, 1, 1);
            INSERT INTO items(id, batch_id, sequence_number, name, template_id, quantity,
                              unit_price_cents, total_amount_cents, status) VALUES
                (1, 1, 1, '高价', 1, 1, 20001, 20001, 'submitted'),
                (2, 1, 2, '模板要求', 2, 1, 30000, 30000, 'collecting'),
                (3, 1, 3, '历史金额', 1, 3, NULL, 60001, 'reimbursed'),
                (4, 1, 4, '原有清单', NULL, 2, 20000, 40000, 'collecting');
            INSERT INTO material_requirements(item_id, material_type_id, required, sort_order)
                VALUES (1, 1, 1, 2), (2, 1, 1, 1), (3, 1, 1, 2), (4, 1, 1, 1);
            INSERT INTO attachments(item_id, material_type_id, original_filename, stored_filename,
                                    relative_path, file_extension, file_size, sha256, health)
                VALUES (1, 1, '入库.pdf', '入库.pdf', '001/入库.pdf', '.pdf', 4, 'abc', 'ok');
        """)
    command.upgrade(config, "head")
    command.upgrade(config, "head")
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("SELECT item_id, required FROM material_requirements ORDER BY item_id").fetchall() == [
            (2, 1), (4, 1),
        ]
        assert db.execute("SELECT DISTINCT warehouse_receipt_choice FROM items").fetchall() == [("template",)]
        assert db.execute("SELECT status FROM items ORDER BY id").fetchall() == [
            ("submitted",), ("collecting",), ("reimbursed",), ("collecting",),
        ]
        assert db.execute("SELECT item_id, relative_path FROM attachments").fetchall() == [(1, "001/入库.pdf")]
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []


def test_initial_revision_can_downgrade_to_base(tmp_path: Path) -> None:
    database_path = tmp_path / "downgrade.db"
    config = migration_config(database_path)
    command.upgrade(config, "head")

    command.downgrade(config, "base")

    engine = create_engine(config.get_main_option("sqlalchemy.url"))
    try:
        remaining_tables = set(inspect(engine).get_table_names())
        assert BUSINESS_TABLES.isdisjoint(remaining_tables)
    finally:
        engine.dispose()
