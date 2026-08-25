"""商品草稿仓储接口。"""
from abc import ABC, abstractmethod
from typing import Optional

from src.domain.models.listing_draft import ListingDraft


class ListingDraftRepository(ABC):
    @abstractmethod
    async def find_all(self, status: Optional[str] = None) -> list[ListingDraft]:
        pass

    @abstractmethod
    async def find_by_id(self, draft_id: int) -> Optional[ListingDraft]:
        pass

    @abstractmethod
    async def find_by_source(self, platform: str, item_id: str) -> Optional[ListingDraft]:
        pass

    @abstractmethod
    async def save(self, draft: ListingDraft) -> ListingDraft:
        pass
