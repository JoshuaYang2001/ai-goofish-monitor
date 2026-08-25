from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.api.dependencies import get_listing_draft_service
from src.api.routes import listing_drafts
from src.domain.models.listing_draft import SourceListing
from src.infrastructure.persistence.sqlite_listing_draft_repository import (
    SqliteListingDraftRepository,
)
from src.services.listing_draft_service import ListingDraftService


class FakeCollector:
    async def collect(self, url: str) -> SourceListing:
        return SourceListing(
            source_url="https://www.goofish.com/item?id=10001",
            source_item_id="10001",
            source_seller_id="seller-100",
            source_seller_name="卖家 A",
            title="测试商品",
            description="商品文案",
            price="99.50",
            images=["https://example.com/image.jpg"],
            source_snapshot={"original": True},
        )


def test_listing_draft_api_import_list_and_update(tmp_path):
    service = ListingDraftService(
        SqliteListingDraftRepository(str(tmp_path / "drafts.sqlite3")),
        FakeCollector(),
    )
    app = FastAPI()
    app.include_router(listing_drafts.router)
    app.dependency_overrides[get_listing_draft_service] = lambda: service
    client = TestClient(app)

    response = client.post(
        "/api/listing-drafts/import",
        json={"url": "https://www.goofish.com/item?id=10001"},
    )
    assert response.status_code == 201
    draft = response.json()
    assert draft["status"] == "draft"
    assert draft["source_snapshot"] == {"original": True}

    duplicate = client.post(
        "/api/listing-drafts/import",
        json={"url": "https://www.goofish.com/item?id=10001"},
    )
    assert duplicate.status_code == 409

    updated = client.patch(
        f"/api/listing-drafts/{draft['id']}",
        json={"title": "编辑后的商品", "status": "ready"},
    )
    assert updated.status_code == 200
    assert updated.json()["title"] == "编辑后的商品"
    assert updated.json()["status"] == "ready"
    assert updated.json()["source_snapshot"] == {"original": True}

    listed = client.get("/api/listing-drafts", params={"status": "ready"})
    assert listed.status_code == 200
    assert [item["id"] for item in listed.json()] == [draft["id"]]
