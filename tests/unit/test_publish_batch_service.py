import asyncio

import pytest

from src.domain.models.listing_draft import ListingDraft
from src.infrastructure.persistence.sqlite_listing_draft_repository import (
    SqliteListingDraftRepository,
)
from src.infrastructure.persistence.sqlite_publish_batch_repository import (
    SqlitePublishBatchRepository,
)
from src.services.publish_batch_service import PublishBatchService
from src.infrastructure.external.xianyu_publish_browser import PublishAutomationAttentionError


class FakeBrowserManager:
    def __init__(self):
        self.prepared = []
        self.closed = []
        self.detached = []
        self.current_jobs = set()
        self.auto_published = []
        self.fail_auto_at = None
        self.prepare_active = 0
        self.max_prepare_active = 0

    def has_active_job(self, batch_id, job_id):
        return (batch_id, job_id) in self.current_jobs

    async def prepare(self, *, batch_id, job_id, account_name, draft, manual_review=True):
        self.prepare_active += 1
        self.max_prepare_active = max(self.max_prepare_active, self.prepare_active)
        self.prepared.append((batch_id, job_id, account_name, draft.id, manual_review))
        self.current_jobs.add((batch_id, job_id))
        await asyncio.sleep(0)
        self.prepare_active -= 1

    async def auto_publish(self, batch_id, job_id):
        self.auto_published.append((batch_id, job_id))
        if self.fail_auto_at == len(self.auto_published):
            raise PublishAutomationAttentionError("需要人工验证")
        return f"https://www.goofish.com/item?id=auto-{job_id}", f"auto-{job_id}"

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


def _save_ready_draft(repository, item_id: str, title: str, status="ready"):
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
                status=status,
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
    assert browser.prepared == [(batch.id, current.id, "acc", first.id, True)]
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


def test_automatic_publish_runs_sequentially_without_manual_confirmation(tmp_path, monkeypatch):
    monkeypatch.setenv("AUTO_PUBLISH_INTERVAL_SECONDS", "0")
    db_path = str(tmp_path / "app.sqlite3")
    draft_repository = SqliteListingDraftRepository(db_path)
    batch_repository = SqlitePublishBatchRepository(db_path)
    first = _save_ready_draft(draft_repository, "4001", "自动商品一")
    second = _save_ready_draft(draft_repository, "4002", "自动商品二")
    batch = asyncio.run(
        batch_repository.create("acc", [first.id, second.id], "automatic")
    )
    browser = FakeBrowserManager()
    service = PublishBatchService(batch_repository, draft_repository, browser)

    completed = asyncio.run(service.run_automatic(batch.id))

    assert completed.status == "completed"
    assert completed.automation_status == "completed"
    assert [job.status for job in completed.jobs] == ["published", "published"]
    assert [entry[-1] for entry in browser.prepared] == [False, False]
    assert browser.max_prepare_active == 2
    assert [job_id for _, job_id in browser.auto_published] == [
        completed.jobs[0].id,
        completed.jobs[1].id,
    ]
    assert browser.detached == []
    assert browser.closed == [batch.id]


def test_automatic_publish_stops_and_restores_remaining_drafts_on_verification(tmp_path, monkeypatch):
    monkeypatch.setenv("AUTO_PUBLISH_INTERVAL_SECONDS", "0")
    db_path = str(tmp_path / "app.sqlite3")
    draft_repository = SqliteListingDraftRepository(db_path)
    batch_repository = SqlitePublishBatchRepository(db_path)
    first = _save_ready_draft(draft_repository, "5001", "验证商品一")
    second = _save_ready_draft(draft_repository, "5002", "验证商品二")
    batch = asyncio.run(
        batch_repository.create("acc", [first.id, second.id], "automatic")
    )
    browser = FakeBrowserManager()
    browser.fail_auto_at = 1
    service = PublishBatchService(batch_repository, draft_repository, browser)

    stopped = asyncio.run(service.run_automatic(batch.id))

    assert stopped.status == "cancelled"
    assert stopped.automation_status == "needs_attention"
    assert "人工验证" in stopped.automation_error
    assert [job.status for job in stopped.jobs] == ["failed", "skipped"]
    assert asyncio.run(draft_repository.find_by_id(first.id)).status == "ready"
    assert asyncio.run(draft_repository.find_by_id(second.id)).status == "ready"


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


def test_account_cannot_start_parallel_publish_batches(tmp_path):
    db_path = str(tmp_path / "app.sqlite3")
    draft_repository = SqliteListingDraftRepository(db_path)
    batch_repository = SqlitePublishBatchRepository(db_path)
    first = _save_ready_draft(draft_repository, "6001", "批次一")
    second = _save_ready_draft(draft_repository, "6002", "批次二")
    active = asyncio.run(batch_repository.create("acc", [first.id], "automatic"))

    with pytest.raises(ValueError, match=f"#{active.id}"):
        asyncio.run(batch_repository.create("acc", [second.id], "automatic"))


def test_automatic_batch_accepts_draft_but_manual_batch_requires_ready(tmp_path):
    db_path = str(tmp_path / "app.sqlite3")
    draft_repository = SqliteListingDraftRepository(db_path)
    batch_repository = SqlitePublishBatchRepository(db_path)
    automatic_draft = _save_ready_draft(
        draft_repository, "7001", "直接自动发布", status="draft"
    )
    automatic = asyncio.run(
        batch_repository.create("auto-acc", [automatic_draft.id], "automatic")
    )
    assert automatic.jobs[0].status == "queued"

    manual_draft = _save_ready_draft(
        draft_repository, "7002", "人工流程草稿", status="draft"
    )
    with pytest.raises(ValueError, match="人工发布批次"):
        asyncio.run(batch_repository.create("manual-acc", [manual_draft.id], "manual"))
