"""SQLite 商品草稿仓储。"""
from __future__ import annotations

import asyncio
import json
from datetime import datetime
from typing import Optional

from src.domain.models.listing_draft import ListingDraft
from src.domain.repositories.listing_draft_repository import ListingDraftRepository
from src.infrastructure.persistence.sqlite_bootstrap import bootstrap_sqlite_storage
from src.infrastructure.persistence.sqlite_connection import sqlite_connection


class SqliteListingDraftRepository(ListingDraftRepository):
    def __init__(self, db_path: str | None = None):
        self.db_path = db_path

    async def find_all(self, status: Optional[str] = None) -> list[ListingDraft]:
        return await asyncio.to_thread(self._find_all_sync, status)

    async def find_by_id(self, draft_id: int) -> Optional[ListingDraft]:
        return await asyncio.to_thread(self._find_by_id_sync, draft_id)

    async def find_by_source(self, platform: str, item_id: str) -> Optional[ListingDraft]:
        return await asyncio.to_thread(self._find_by_source_sync, platform, item_id)

    async def save(self, draft: ListingDraft) -> ListingDraft:
        return await asyncio.to_thread(self._save_sync, draft)

    def _prepare(self) -> None:
        bootstrap_sqlite_storage(self.db_path, legacy_config_file=None)

    def _find_all_sync(self, status: Optional[str]) -> list[ListingDraft]:
        self._prepare()
        query = "SELECT * FROM listing_drafts"
        params: tuple[object, ...] = ()
        if status:
            query += " WHERE status = ?"
            params = (status,)
        query += " ORDER BY updated_at DESC, id DESC"
        with sqlite_connection(self.db_path) as conn:
            rows = conn.execute(query, params).fetchall()
        return [_row_to_draft(row) for row in rows]

    def _find_by_id_sync(self, draft_id: int) -> Optional[ListingDraft]:
        self._prepare()
        with sqlite_connection(self.db_path) as conn:
            row = conn.execute(
                "SELECT * FROM listing_drafts WHERE id = ?", (draft_id,)
            ).fetchone()
        return _row_to_draft(row) if row else None

    def _find_by_source_sync(self, platform: str, item_id: str) -> Optional[ListingDraft]:
        self._prepare()
        with sqlite_connection(self.db_path) as conn:
            row = conn.execute(
                "SELECT * FROM listing_drafts WHERE source_platform = ? AND source_item_id = ?",
                (platform, item_id),
            ).fetchone()
        return _row_to_draft(row) if row else None

    def _save_sync(self, draft: ListingDraft) -> ListingDraft:
        self._prepare()
        values = draft.model_dump(mode="json")
        values["source_snapshot_json"] = json.dumps(
            values.pop("source_snapshot"), ensure_ascii=False
        )
        values["images_json"] = json.dumps(values.pop("images"), ensure_ascii=False)
        with sqlite_connection(self.db_path) as conn:
            if draft.id is None:
                values.pop("id", None)
                cursor = conn.execute(
                    """
                    INSERT INTO listing_drafts (
                        source_platform, source_url, source_item_id,
                        source_seller_id, source_seller_name, source_shop_url,
                        source_shop_name,
                        import_source_type, import_batch_id, source_snapshot_json,
                        title, description, price, images_json, status, last_error,
                        created_at, updated_at
                    ) VALUES (
                        :source_platform, :source_url, :source_item_id,
                        :source_seller_id, :source_seller_name, :source_shop_url,
                        :source_shop_name,
                        :import_source_type, :import_batch_id, :source_snapshot_json,
                        :title, :description, :price, :images_json, :status, :last_error,
                        :created_at, :updated_at
                    )
                    """,
                    values,
                )
                draft_id = int(cursor.lastrowid)
            else:
                conn.execute(
                    """
                    UPDATE listing_drafts SET
                        source_url=:source_url, source_seller_id=:source_seller_id,
                        source_seller_name=:source_seller_name, source_shop_url=:source_shop_url,
                        source_shop_name=:source_shop_name,
                        source_snapshot_json=:source_snapshot_json, title=:title,
                        description=:description, price=:price, images_json=:images_json,
                        status=:status, last_error=:last_error, updated_at=:updated_at
                    WHERE id=:id
                    """,
                    values,
                )
                draft_id = draft.id
            conn.commit()
        return draft.model_copy(update={"id": draft_id})


def _row_to_draft(row) -> ListingDraft:
    values = dict(row)
    values["source_snapshot"] = json.loads(values.pop("source_snapshot_json"))
    values["images"] = json.loads(values.pop("images_json"))
    values["created_at"] = datetime.fromisoformat(values["created_at"])
    values["updated_at"] = datetime.fromisoformat(values["updated_at"])
    return ListingDraft.model_validate(values)
