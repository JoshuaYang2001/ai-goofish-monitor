import asyncio
from types import SimpleNamespace

from src.domain.models.listing_draft import SourceListing
from src.domain.models.shop_import import ShopCatalog, ShopCatalogItem
from src.infrastructure.persistence.sqlite_listing_draft_repository import SqliteListingDraftRepository
from src.infrastructure.persistence.sqlite_shop_import_repository import SqliteShopImportRepository
from src.scraper import RiskControlError
from src.services.listing_draft_service import ListingDraftService
from src.services.shop_import_service import ShopImportService


class FakeListingCollector:
    async def collect(self, url: str) -> SourceListing:
        item_id = url.rsplit("=", 1)[-1]
        return SourceListing(
            source_url=url,
            source_item_id=item_id,
            title=f"商品 {item_id}",
            source_snapshot={"id": item_id, "raw": True},
        )


class FakeShopCollector:
    async def collect(self, url: str) -> ShopCatalog:
        return ShopCatalog(
            source_shop_url=url,
            source_seller_id="seller-1",
            source_shop_name="测试店铺",
            items=[
                ShopCatalogItem(source_item_id="1001", source_url="https://www.goofish.com/item?id=1001", source_snapshot={"position": 1}),
                ShopCatalogItem(source_item_id="1002", source_url="https://www.goofish.com/item?id=1002"),
            ],
        )


class RiskShopCollector:
    async def collect(self, url: str) -> ShopCatalog:
        raise RiskControlError("需要验证")


class FakePublisher:
    def __init__(self):
        self.created = []
        self.ran = []

    async def create_batch(self, account_name, draft_ids, mode="manual"):
        self.created.append((account_name, draft_ids, mode))
        return SimpleNamespace(id=77)

    async def run_automatic(self, batch_id):
        self.ran.append(batch_id)


def _service(tmp_path, shop_collector, publisher=None):
    db_path = str(tmp_path / "shop.sqlite3")
    listing_service = ListingDraftService(
        SqliteListingDraftRepository(db_path), FakeListingCollector()
    )
    return ShopImportService(
        SqliteShopImportRepository(db_path), shop_collector, listing_service, publisher
    ), listing_service


def test_shop_sync_imports_new_and_skips_existing_items(tmp_path):
    service, listing_service = _service(tmp_path, FakeShopCollector())
    first = asyncio.run(service.create("https://www.goofish.com/personal?userId=seller-1"))
    result = asyncio.run(service.run(first.id))
    assert result.status == "completed"
    assert (result.total, result.imported, result.skipped, result.failed) == (2, 2, 0, 0)

    drafts = asyncio.run(listing_service.list_drafts())
    assert {draft.source_item_id for draft in drafts} == {"1001", "1002"}
    assert all(draft.import_source_type == "shop" for draft in drafts)
    assert all(draft.source_shop_name == "测试店铺" for draft in drafts)
    assert all(draft.source_snapshot["raw"] is True for draft in drafts)
    first_draft = next(draft for draft in drafts if draft.source_item_id == "1001")
    assert first_draft.source_snapshot["shop_listing"] == {"position": 1}

    second = asyncio.run(service.create("https://www.goofish.com/personal?userId=seller-1"))
    synced = asyncio.run(service.run(second.id))
    assert (synced.total, synced.imported, synced.skipped, synced.failed) == (2, 0, 2, 0)
    persisted = asyncio.run(service.get(second.id))
    assert [item.status for item in persisted.items] == ["skipped", "skipped"]
    assert all(item.draft_id is not None for item in persisted.items)


def test_shop_sync_stops_for_manual_verification(tmp_path):
    service, _ = _service(tmp_path, RiskShopCollector())
    batch = asyncio.run(service.create("https://www.goofish.com/personal?userId=seller-1"))
    result = asyncio.run(service.run(batch.id))
    assert result.status == "needs_attention"
    assert "人工验证" in result.error


def test_shop_sync_can_start_automatic_publish_for_new_drafts(tmp_path):
    publisher = FakePublisher()
    service, _ = _service(tmp_path, FakeShopCollector(), publisher)
    batch = asyncio.run(
        service.create(
            "https://www.goofish.com/personal?userId=seller-1",
            publish_mode="automatic",
            publish_account_name="acc",
        )
    )

    result = asyncio.run(service.run(batch.id))

    assert result.status == "completed"
    assert result.publish_batch_id == 77
    assert publisher.created[0][0] == "acc"
    assert publisher.created[0][2] == "automatic"
    assert len(publisher.created[0][1]) == 2
    assert publisher.ran == [77]
