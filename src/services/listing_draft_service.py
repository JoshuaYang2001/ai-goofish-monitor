"""商品导入与待发布草稿服务。"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional, Protocol

from src.domain.models.listing_draft import (
    ListingDraft,
    ListingDraftStatus,
    ListingDraftUpdate,
    SourceListing,
)
from src.domain.repositories.listing_draft_repository import ListingDraftRepository


class ListingCollector(Protocol):
    async def collect(self, url: str) -> SourceListing: ...


class DuplicateListingError(ValueError):
    def __init__(self, draft: ListingDraft):
        self.draft = draft
        super().__init__(f"该商品已导入为草稿 #{draft.id}")


class ListingDraftNotFoundError(LookupError):
    pass


class ListingDraftService:
    def __init__(self, repository: ListingDraftRepository, collector: ListingCollector):
        self.repository = repository
        self.collector = collector

    async def import_from_url(
        self,
        url: str,
        *,
        import_source_type: str = "item",
        import_batch_id: str | None = None,
        source_shop_url: str | None = None,
        source_seller_id: str | None = None,
        source_shop_name: str | None = None,
        source_snapshot_context: dict[str, Any] | None = None,
    ) -> ListingDraft:
        source = await self.collector.collect(url)
        source = source.model_copy(
            update={
                "source_shop_url": source_shop_url or source.source_shop_url,
                "source_seller_id": source_seller_id or source.source_seller_id,
                "source_shop_name": source_shop_name or source.source_shop_name,
                "source_snapshot": {
                    **source.source_snapshot,
                    **(source_snapshot_context or {}),
                },
            }
        )
        return await self.create_from_source(
            source,
            import_source_type=import_source_type,
            import_batch_id=import_batch_id,
        )

    async def create_from_source(
        self,
        source: SourceListing,
        *,
        import_source_type: str = "item",
        import_batch_id: str | None = None,
    ) -> ListingDraft:
        """由标准采集结果建草稿；未来整店导入可逐项复用此入口。"""
        existing = await self.repository.find_by_source(
            source.source_platform, source.source_item_id
        )
        if existing:
            raise DuplicateListingError(existing)
        now = datetime.now(timezone.utc)
        draft = ListingDraft(
            **source.model_dump(),
            import_source_type=import_source_type,
            import_batch_id=import_batch_id,
            status=ListingDraftStatus.DRAFT,
            created_at=now,
            updated_at=now,
        )
        try:
            return await self.repository.save(draft)
        except Exception:
            # 数据库唯一约束是并发同步时的最终防线；若另一任务刚刚写入，
            # 仍统一转换为业务层的“已存在”，避免被错误计为导入失败。
            existing = await self.repository.find_by_source(
                source.source_platform, source.source_item_id
            )
            if existing:
                raise DuplicateListingError(existing)
            raise

    async def list_drafts(self, status: Optional[str] = None) -> list[ListingDraft]:
        if status and status not in {value.value for value in ListingDraftStatus}:
            raise ValueError("无效的草稿状态")
        return await self.repository.find_all(status)

    async def get_draft(self, draft_id: int) -> ListingDraft:
        draft = await self.repository.find_by_id(draft_id)
        if not draft:
            raise ListingDraftNotFoundError("商品草稿不存在")
        return draft

    async def update_draft(
        self, draft_id: int, update: ListingDraftUpdate
    ) -> ListingDraft:
        draft = await self.get_draft(draft_id)
        changes = update.model_dump(exclude_unset=True)
        changes["updated_at"] = datetime.now(timezone.utc)
        return await self.repository.save(draft.model_copy(update=changes))
