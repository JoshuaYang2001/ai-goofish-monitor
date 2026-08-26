import asyncio

from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.api.dependencies import get_publish_batch_service
from src.api.routes import publish_batches
from src.domain.models.listing_draft import ListingDraft
from src.infrastructure.persistence.sqlite_listing_draft_repository import (
    SqliteListingDraftRepository,
)
from src.infrastructure.persistence.sqlite_publish_batch_repository import (
    SqlitePublishBatchRepository,
)
from src.services.publish_batch_service import PublishBatchService


class FakeBrowserManager:
    def __init__(self):
        self.active = set()

    def has_active_job(self, batch_id, job_id):
        return (batch_id, job_id) in self.active

    async def prepare(self, *, batch_id, job_id, account_name, draft, manual_review=True):
        self.active.add((batch_id, job_id))

    async def auto_publish(self, batch_id, job_id):
        return "https://www.goofish.com/item?id=30001", "30001"

    async def verify_human_published(self, batch_id, job_id):
        return "https://www.goofish.com/item?id=30001", "30001"

    async def clear_current_job(self, batch_id):
        self.active = {value for value in self.active if value[0] != batch_id}

    async def close(self, batch_id):
        await self.clear_current_job(batch_id)

    async def detach(self, batch_id):
        await self.clear_current_job(batch_id)


def test_publish_batch_api_human_confirmation_flow(tmp_path, monkeypatch):
    monkeypatch.setenv("TENANT_DATA_ROOT", str(tmp_path / "tenants"))
    account_dir = tmp_path / "tenants" / "default" / "state"
    account_dir.mkdir(parents=True)
    (account_dir / "acc.json").write_text('{"cookies": []}', encoding="utf-8")

    db_path = str(tmp_path / "app.sqlite3")
    draft_repository = SqliteListingDraftRepository(db_path)
    saved = asyncio.run(
        draft_repository.save(
            ListingDraft(
                source_url="https://www.goofish.com/item?id=3000",
                source_item_id="3000",
                source_snapshot={},
                title="API 发布商品",
                price="19.90",
                images=["https://img.alicdn.com/test.jpg"],
                status="ready",
            )
        )
    )
    service = PublishBatchService(
        SqlitePublishBatchRepository(db_path),
        draft_repository,
        FakeBrowserManager(),
    )
    app = FastAPI()
    app.include_router(publish_batches.router)
    app.dependency_overrides[get_publish_batch_service] = lambda: service
    client = TestClient(app)

    created = client.post(
        "/api/publish-batches",
        json={"account_name": "acc", "draft_ids": [saved.id]},
    )
    assert created.status_code == 201
    batch = created.json()

    prepared = client.post(f"/api/publish-batches/{batch['id']}/prepare-next")
    assert prepared.status_code == 200
    job = prepared.json()["jobs"][0]
    assert job["status"] == "awaiting_confirmation"

    confirmed = client.post(
        f"/api/publish-batches/{batch['id']}/jobs/{job['id']}/confirm"
    )
    assert confirmed.status_code == 200
    assert confirmed.json()["status"] == "completed"
    assert confirmed.json()["jobs"][0]["published_item_id"] == "30001"


def test_publish_batch_api_automatic_mode_runs_in_background(tmp_path, monkeypatch):
    monkeypatch.setenv("TENANT_DATA_ROOT", str(tmp_path / "tenants"))
    monkeypatch.setenv("AUTO_PUBLISH_INTERVAL_SECONDS", "0")
    account_dir = tmp_path / "tenants" / "default" / "state"
    account_dir.mkdir(parents=True)
    (account_dir / "acc.json").write_text('{"cookies": []}', encoding="utf-8")

    db_path = str(tmp_path / "app.sqlite3")
    draft_repository = SqliteListingDraftRepository(db_path)
    saved = asyncio.run(
        draft_repository.save(
            ListingDraft(
                source_url="https://www.goofish.com/item?id=3100",
                source_item_id="3100",
                source_snapshot={},
                title="API 自动发布商品",
                price="29.90",
                images=["https://img.alicdn.com/test.jpg"],
                status="ready",
            )
        )
    )
    service = PublishBatchService(
        SqlitePublishBatchRepository(db_path),
        draft_repository,
        FakeBrowserManager(),
    )
    app = FastAPI()
    app.include_router(publish_batches.router)
    app.dependency_overrides[get_publish_batch_service] = lambda: service
    client = TestClient(app)

    created = client.post(
        "/api/publish-batches",
        json={
            "account_name": "acc",
            "draft_ids": [saved.id],
            "mode": "automatic",
        },
    )
    assert created.status_code == 201
    batch_id = created.json()["id"]
    result = client.get(f"/api/publish-batches/{batch_id}").json()
    assert result["mode"] == "automatic"
    assert result["automation_status"] == "completed"
    assert result["jobs"][0]["status"] == "published"
