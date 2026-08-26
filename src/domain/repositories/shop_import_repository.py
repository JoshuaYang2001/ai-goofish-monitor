from abc import ABC, abstractmethod

from src.domain.models.shop_import import ShopImportBatch, ShopImportItem


class ShopImportRepository(ABC):
    @abstractmethod
    async def create(self, batch: ShopImportBatch) -> ShopImportBatch: ...

    @abstractmethod
    async def find_by_id(self, batch_id: str) -> ShopImportBatch | None: ...

    @abstractmethod
    async def save(self, batch: ShopImportBatch) -> ShopImportBatch: ...

    @abstractmethod
    async def add_item(self, item: ShopImportItem) -> ShopImportItem: ...
