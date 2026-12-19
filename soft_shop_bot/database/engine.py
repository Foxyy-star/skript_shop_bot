from collections.abc import AsyncIterator

from sqlalchemy import event
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from config import settings
from database.models import Base


engine = create_async_engine(
    settings.DATABASE_URL,
    echo=False,
    pool_pre_ping=True,
)


if settings.DATABASE_URL.startswith("sqlite"):

    @event.listens_for(engine.sync_engine, "connect")
    def enable_sqlite_foreign_keys(
        dbapi_connection: object,
        connection_record: object,
    ) -> None:
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()


async_session_maker = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autoflush=False,
)


async def init_db() -> None:
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
        if settings.DATABASE_URL.startswith("sqlite"):
            # create_all не меняет существующие таблицы. Добавляем новые поля
            # идемпотентно, не трогая исторические покупки и заказы.
            await connection.exec_driver_sql(
                "CREATE TABLE IF NOT EXISTS _schema_migrations "
                "(version VARCHAR(64) PRIMARY KEY, applied_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL)"
            )
            result = await connection.exec_driver_sql(
                "PRAGMA table_info(purchases)"
            )
            columns = {row[1] for row in result.fetchall()}
            additions = {
                "status": "VARCHAR(32) NOT NULL DEFAULT 'paid'",
                "payment_method": "VARCHAR(32) NOT NULL DEFAULT 'balance'",
                "receipt_file_id": "VARCHAR(256)",
                "receipt_file_name": "VARCHAR(256)",
            }
            for name, definition in additions.items():
                if name not in columns:
                    await connection.exec_driver_sql(
                        f"ALTER TABLE purchases ADD COLUMN {name} {definition}"
                    )

            result = await connection.exec_driver_sql(
                "PRAGMA table_info(custom_orders)"
            )
            columns = {row[1] for row in result.fetchall()}
            if "base_product_id" not in columns:
                await connection.exec_driver_sql(
                    "ALTER TABLE custom_orders ADD COLUMN base_product_id INTEGER REFERENCES products(id) ON DELETE SET NULL"
                )

            result = await connection.exec_driver_sql(
                "PRAGMA table_info(crypto_invoices)"
            )
            columns = {row[1] for row in result.fetchall()}
            if "purchase_id" not in columns:
                await connection.exec_driver_sql(
                    "ALTER TABLE crypto_invoices ADD COLUMN purchase_id INTEGER REFERENCES purchases(id) ON DELETE SET NULL"
                )

            await connection.exec_driver_sql(
                "CREATE INDEX IF NOT EXISTS ix_purchases_status ON purchases(status)"
            )
            await connection.exec_driver_sql(
                "CREATE INDEX IF NOT EXISTS ix_custom_orders_base_product_id "
                "ON custom_orders(base_product_id)"
            )
            await connection.exec_driver_sql(
                "CREATE INDEX IF NOT EXISTS ix_crypto_invoices_purchase_id "
                "ON crypto_invoices(purchase_id)"
            )
            await connection.exec_driver_sql(
                "INSERT OR IGNORE INTO _schema_migrations(version) "
                "VALUES ('2026_08_manual_product_payments')"
            )


async def get_session() -> AsyncIterator[AsyncSession]:
    async with async_session_maker() as session:
        yield session


async def close_db() -> None:
    await engine.dispose()