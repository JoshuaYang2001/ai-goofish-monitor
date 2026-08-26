import asyncio

import pytest

from src.domain.models.listing_draft import ListingDraftUpdate, SourceListing
from src.infrastructure.external.xianyu_listing_collector import (
    InvalidXianyuUrlError,
    extract_xianyu_item_id,
    extract_xianyu_seller_id,
)
from src.infrastructure.persistence.sqlite_listing_draft_repository import (
    SqliteListingDraftRepository,
)
from src.services.listing_draft_service import DuplicateListingError, ListingDraftService


class FakeCollector:
    async def collect(self, url: str) -> SourceListing:
        return SourceListing(
            source_url="https://www.goofish.com/item?id=123456",
            source_item_id="123456",
            source_seller_id="seller-1",
            source_seller_name="测试卖家",
            source_shop_url="https://www.goofish.com/personal?userId=seller-1",
            title="原始标题",
            description="原始文案",
            price="199.00",
            images=["https://example.com/1.jpg"],
            source_snapshot={"商品标题": "原始标题", "raw_only": "保留"},
        )


def test_extract_xianyu_item_id_only_accepts_supported_hosts():
    assert extract_xianyu_item_id("https://www.goofish.com/item?id=123456") == "123456"
    assert extract_xianyu_item_id("https://2.taobao.com/item.htm?id=987") == "987"
    with pytest.raises(InvalidXianyuUrlError):
        extract_xianyu_item_id("https://example.com/item?id=123456")


def test_extract_xianyu_seller_id_from_shop_url():
    assert extract_xianyu_seller_id(
        "https://www.goofish.com/personal?userId=seller_123"
    ) == "seller_123"
    with pytest.raises(InvalidXianyuUrlError):
        extract_xianyu_seller_id("https://www.goofish.com/personal")


def test_import_update_and_preserve_source_snapshot(tmp_path):
    service = ListingDraftService(
        SqliteListingDraftRepository(str(tmp_path / "drafts.sqlite3")),
        FakeCollector(),
    )

    draft = asyncio.run(service.import_from_url("https://www.goofish.com/item?id=123456"))
    assert draft.id is not None
    assert draft.status == "draft"
    assert draft.source_seller_id == "seller-1"

    saved = asyncio.run(
        service.update_draft(
            draft.id,
            ListingDraftUpdate(
                title="修改后的标题",
                description="修改后的文案",
                price="188.00",
                images=["https://example.com/2.jpg"],
                status="ready",
            ),
        )
    )
    assert saved.title == "修改后的标题"
    assert saved.status == "ready"
    assert saved.source_snapshot["商品标题"] == "原始标题"
    assert saved.source_snapshot["raw_only"] == "保留"

    with pytest.raises(DuplicateListingError):
        asyncio.run(service.import_from_url("https://www.goofish.com/item?id=123456"))


def test_future_shop_import_reuses_create_from_source(tmp_path):
    service = ListingDraftService(
        SqliteListingDraftRepository(str(tmp_path / "drafts.sqlite3")),
        FakeCollector(),
    )
    source = asyncio.run(FakeCollector().collect("unused"))
    draft = asyncio.run(
        service.create_from_source(
            source,
            import_source_type="shop",
            import_batch_id="shop-batch-1",
        )
    )
    assert draft.import_source_type == "shop"
    assert draft.import_batch_id == "shop-batch-1"
