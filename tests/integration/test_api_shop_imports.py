from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.api.dependencies import get_shop_import_service
from src.api.routes import shop_imports
from src.domain.models.listing_draft import SourceListing
from src.domain.models.shop_import import ShopCatalog, ShopCatalogItem
from src.infrastructure.persistence.sqlite_listing_draft_repository import SqliteListingDraftRepository
from src.infrastructure.persistence.sqlite_shop_import_repository import SqliteShopImportRepository
from src.services.listing_draft_service import ListingDraftService
from src.services.shop_import_service import ShopImportService


class FakeListingCollector:
    async def collect(self, url: str) -> SourceListing:
        return SourceListing(
            source_url=url,
            source_item_id="9001",
            title="店铺商品",
            source_snapshot={"detail": True},
        )


class FakeShopCollector:
    async def collect(self, url: str) -> ShopCatalog:
        return ShopCatalog(
            source_shop_url=url,
            source_seller_id="seller-900",
            source_shop_name="API 店铺",
            items=[ShopCatalogItem(source_item_id="9001", source_url="https://www.goofish.com/item?id=9001")],
        )


def test_create_and_read_shop_import(tmp_path):
    db_path = str(tmp_path / "api.sqlite3")
    service = ShopImportService(
        SqliteShopImportRepository(db_path),
        FakeShopCollector(),
        ListingDraftService(SqliteListingDraftRepository(db_path), FakeListingCollector()),
    )
    app = FastAPI()
    app.include_router(shop_imports.router)
    app.dependency_overrides[get_shop_import_service] = lambda: service
    client = TestClient(app)

    response = client.post(
        "/api/shop-imports",
        json={"url": "https://www.goofish.com/personal?userId=seller-900"},
    )
    assert response.status_code == 202
    batch_id = response.json()["id"]
    result = client.get(f"/api/shop-imports/{batch_id}")
    assert result.status_code == 200
    payload = result.json()
    assert payload["status"] == "completed"
    assert payload["source_shop_name"] == "API 店铺"
    assert payload["imported"] == 1
    assert payload["items"][0]["draft_id"] is not None


def test_rejects_non_shop_url(tmp_path):
    service = ShopImportService(
        SqliteShopImportRepository(str(tmp_path / "api.sqlite3")),
        FakeShopCollector(),
        ListingDraftService(SqliteListingDraftRepository(str(tmp_path / "api.sqlite3")), FakeListingCollector()),
    )
    app = FastAPI()
    app.include_router(shop_imports.router)
    app.dependency_overrides[get_shop_import_service] = lambda: service
    response = TestClient(app).post(
        "/api/shop-imports", json={"url": "https://example.com/personal?userId=seller-900"}
    )
    assert response.status_code == 422

    missing_account = TestClient(app).post(
        "/api/shop-imports",
        json={
            "url": "https://www.goofish.com/personal?userId=seller-900",
            "publish_mode": "automatic",
        },
    )
    assert missing_account.status_code == 422
