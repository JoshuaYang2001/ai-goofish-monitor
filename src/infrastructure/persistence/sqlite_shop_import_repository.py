"""SQLite 店铺导入任务仓储。"""
from __future__ import annotations

import asyncio
from datetime import datetime

from src.domain.models.shop_import import ShopImportBatch, ShopImportItem
from src.domain.repositories.shop_import_repository import ShopImportRepository
from src.infrastructure.persistence.sqlite_bootstrap import bootstrap_sqlite_storage
from src.infrastructure.persistence.sqlite_connection import sqlite_connection


class SqliteShopImportRepository(ShopImportRepository):
    def __init__(self, db_path: str | None = None):
        self.db_path = db_path

    async def create(self, batch: ShopImportBatch) -> ShopImportBatch:
        return await asyncio.to_thread(self._create_sync, batch)

    async def find_by_id(self, batch_id: str) -> ShopImportBatch | None:
        return await asyncio.to_thread(self._find_by_id_sync, batch_id)

    async def save(self, batch: ShopImportBatch) -> ShopImportBatch:
        return await asyncio.to_thread(self._save_sync, batch)

    async def add_item(self, item: ShopImportItem) -> ShopImportItem:
        return await asyncio.to_thread(self._add_item_sync, item)

    def _prepare(self) -> None:
        bootstrap_sqlite_storage(self.db_path, legacy_config_file=None)

    def _create_sync(self, batch: ShopImportBatch) -> ShopImportBatch:
        self._prepare()
        values = batch.model_dump(mode="json", exclude={"items"})
        with sqlite_connection(self.db_path) as conn:
            conn.execute(
                """
                INSERT INTO shop_import_batches (
                    id, source_shop_url, source_seller_id, source_shop_name,
                    publish_mode, publish_account_name, publish_batch_id,
                    status, total, imported, skipped, failed, error,
                    created_at, updated_at
                ) VALUES (
                    :id, :source_shop_url, :source_seller_id, :source_shop_name,
                    :publish_mode, :publish_account_name, :publish_batch_id,
                    :status, :total, :imported, :skipped, :failed, :error,
                    :created_at, :updated_at
                )
                """,
                values,
            )
            conn.commit()
        return batch

    def _find_by_id_sync(self, batch_id: str) -> ShopImportBatch | None:
        self._prepare()
        with sqlite_connection(self.db_path) as conn:
            row = conn.execute(
                "SELECT * FROM shop_import_batches WHERE id = ?", (batch_id,)
            ).fetchone()
            if not row:
                return None
            item_rows = conn.execute(
                "SELECT * FROM shop_import_items WHERE batch_id = ? ORDER BY id",
                (batch_id,),
            ).fetchall()
        values = dict(row)
        values["created_at"] = datetime.fromisoformat(values["created_at"])
        values["updated_at"] = datetime.fromisoformat(values["updated_at"])
        values["items"] = [_row_to_item(item) for item in item_rows]
        return ShopImportBatch.model_validate(values)

    def _save_sync(self, batch: ShopImportBatch) -> ShopImportBatch:
        self._prepare()
        values = batch.model_dump(mode="json", exclude={"items", "created_at"})
        with sqlite_connection(self.db_path) as conn:
            conn.execute(
                """
                UPDATE shop_import_batches SET
                    source_seller_id=:source_seller_id,
                    source_shop_name=:source_shop_name,
                    publish_mode=:publish_mode,
                    publish_account_name=:publish_account_name,
                    publish_batch_id=:publish_batch_id,
                    status=:status, total=:total, imported=:imported,
                    skipped=:skipped, failed=:failed, error=:error,
                    updated_at=:updated_at
                WHERE id=:id
                """,
                values,
            )
            conn.commit()
        return batch

    def _add_item_sync(self, item: ShopImportItem) -> ShopImportItem:
        self._prepare()
        values = item.model_dump(mode="json")
        values.pop("id", None)
        with sqlite_connection(self.db_path) as conn:
            cursor = conn.execute(
                """
                INSERT INTO shop_import_items (
                    batch_id, source_item_id, source_url, status,
                    draft_id, error, created_at
                ) VALUES (
                    :batch_id, :source_item_id, :source_url, :status,
                    :draft_id, :error, :created_at
                )
                """,
                values,
            )
            conn.commit()
        return item.model_copy(update={"id": int(cursor.lastrowid)})


def _row_to_item(row) -> ShopImportItem:
    values = dict(row)
    values["created_at"] = datetime.fromisoformat(values["created_at"])
    return ShopImportItem.model_validate(values)
