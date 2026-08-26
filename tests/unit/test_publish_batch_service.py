import asyncio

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
        self.prepared = []
        self.closed = []
        self.detached = []
        self.current_jobs = set()

    def has_active_job(self, batch_id, job_id):
        return (batch_id, job_id) in self.current_jobs

    async def prepare(self, *, batch_id, job_id, account_name, draft):
        self.prepared.append((batch_id, job_id, account_name, draft.id))
        self.current_jobs.add((batch_id, job_id))

    async def verify_human_published(self, batch_id, job_id):
        assert (batch_id, job_id) in self.current_jobs
        return "https://www.goofish.com/item?id=90001", "90001"

    async def clear_current_job(self, batch_id):
        self.current_jobs = {
            value for value in self.current_jobs if value[0] != batch_id
        }

    async def close(self, batch_id):
        self.closed.append(batch_id)
        await self.clear_current_job(batch_id)

    async def detach(self, batch_id):
        self.detached.append(batch_id)
        await self.clear_current_job(batch_id)


def _save_ready_draft(repository, item_id: str, title: str):
    return asyncio.run(
        repository.save(
            ListingDraft(
                source_url=f"https://www.goofish.com/item?id={item_id}",
                source_item_id=item_id,
                source_snapshot={"item_id": item_id},
                title=title,
                description="测试描述",
                price="99.00",
                images=["https://img.alicdn.com/test.jpg"],
                status="ready",
            )
        )
    )


def test_publish_batch_prepare_confirm_and_skip(tmp_path):
    db_path = str(tmp_path / "app.sqlite3")
    draft_repository = SqliteListingDraftRepository(db_path)
    batch_repository = SqlitePublishBatchRepository(db_path)
    first = _save_ready_draft(draft_repository, "1001", "商品一")
    second = _save_ready_draft(draft_repository, "1002", "商品二")
    batch = asyncio.run(batch_repository.create("acc", [first.id, second.id]))
    browser = FakeBrowserManager()
    service = PublishBatchService(batch_repository, draft_repository, browser)

    prepared = asyncio.run(service.prepare_next(batch.id))
    current = next(job for job in prepared.jobs if job.status == "awaiting_confirmation")
    assert current.draft_id == first.id
    assert browser.prepared == [(batch.id, current.id, "acc", first.id)]
    assert browser.closed == []

    confirmed = asyncio.run(service.confirm_published(batch.id, current.id))
    assert confirmed.jobs[0].status == "published"
    assert confirmed.jobs[0].published_item_id == "90001"
    assert asyncio.run(draft_repository.find_by_id(first.id)).status == "published"
    assert browser.detached == [batch.id]
    assert browser.closed == []

    prepared = asyncio.run(service.prepare_next(batch.id))
    current = next(job for job in prepared.jobs if job.status == "awaiting_confirmation")
    completed = asyncio.run(service.skip_job(batch.id, current.id))
    assert completed.status == "completed"
    assert completed.jobs[1].status == "skipped"
    assert asyncio.run(draft_repository.find_by_id(second.id)).status == "ready"
    assert browser.closed == [batch.id]


def test_cancel_publish_batch_restores_unprocessed_drafts(tmp_path):
    db_path = str(tmp_path / "app.sqlite3")
    draft_repository = SqliteListingDraftRepository(db_path)
    batch_repository = SqlitePublishBatchRepository(db_path)
    draft = _save_ready_draft(draft_repository, "2001", "待取消商品")
    batch = asyncio.run(batch_repository.create("acc", [draft.id]))
    browser = FakeBrowserManager()
    service = PublishBatchService(batch_repository, draft_repository, browser)

    cancelled = asyncio.run(service.cancel_batch(batch.id))
    assert cancelled.status == "cancelled"
    assert cancelled.jobs[0].status == "skipped"
    assert asyncio.run(draft_repository.find_by_id(draft.id)).status == "ready"
    assert browser.closed == [batch.id]
