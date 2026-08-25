"""人工确认批量发布编排服务。"""
from __future__ import annotations

from src.domain.models.publish_batch import PublishBatch
from src.domain.repositories.listing_draft_repository import ListingDraftRepository
from src.domain.repositories.publish_batch_repository import PublishBatchRepository
from src.infrastructure.external.xianyu_publish_browser import (
    PublishConfirmationError,
    PublishPreparationError,
    XianyuPublishBrowserManager,
    _resolve_account_state_path,
)


class PublishBatchNotFoundError(LookupError):
    pass


class PublishBatchService:
    def __init__(
        self,
        repository: PublishBatchRepository,
        draft_repository: ListingDraftRepository,
        browser_manager: XianyuPublishBrowserManager,
    ):
        self.repository = repository
        self.draft_repository = draft_repository
        self.browser_manager = browser_manager

    async def create_batch(
        self, account_name: str, draft_ids: list[int]
    ) -> PublishBatch:
        _resolve_account_state_path(account_name)
        return await self.repository.create(account_name, draft_ids)

    async def get_batch(self, batch_id: int) -> PublishBatch:
        batch = await self.repository.find_by_id(batch_id)
        if batch is None:
            raise PublishBatchNotFoundError("发布批次不存在")
        return batch

    async def prepare_next(self, batch_id: int) -> PublishBatch:
        batch = await self.get_batch(batch_id)
        if batch.status != "active":
            raise ValueError("该发布批次已经结束")
        job = await self.repository.find_next_actionable_job(batch_id)
        if job is None:
            return batch
        if job.status == "awaiting_confirmation" and self.browser_manager.has_active_job(
            batch_id, job.id
        ):
            return batch

        await self.repository.set_job_status(job.id, "preparing")
        draft = await self.draft_repository.find_by_id(job.draft_id)
        if draft is None:
            await self.repository.set_job_status(
                job.id, "failed", error="商品草稿不存在", draft_status="failed"
            )
            raise PublishPreparationError("商品草稿不存在")
        try:
            await self.browser_manager.prepare(
                batch_id=batch_id,
                job_id=job.id,
                account_name=batch.account_name,
                draft=draft,
            )
        except Exception as exc:
            error = str(exc)
            await self.repository.set_job_status(
                job.id, "failed", error=error, draft_status="failed"
            )
            await self.browser_manager.clear_current_job(batch_id)
            updated = await self.get_batch(batch_id)
            if updated.status == "completed":
                await self.browser_manager.close(batch_id)
            raise
        await self.repository.set_job_status(job.id, "awaiting_confirmation")
        return await self.get_batch(batch_id)

    async def confirm_published(self, batch_id: int, job_id: int) -> PublishBatch:
        batch = await self.get_batch(batch_id)
        job = await self.repository.find_job(job_id)
        if not job or job.batch_id != batch_id:
            raise LookupError("发布任务不存在")
        if job.status != "awaiting_confirmation":
            raise ValueError("该商品当前不在等待人工确认状态")
        published_url, published_item_id = await self.browser_manager.verify_human_published(
            batch_id, job_id
        )
        await self.repository.set_job_status(
            job_id,
            "published",
            published_url=published_url,
            published_item_id=published_item_id,
            draft_status="published",
        )
        await self.browser_manager.clear_current_job(batch_id)
        updated = await self.get_batch(batch_id)
        if updated.status == "completed":
            await self.browser_manager.close(batch_id)
        return updated

    async def skip_job(self, batch_id: int, job_id: int) -> PublishBatch:
        await self.get_batch(batch_id)
        job = await self.repository.find_job(job_id)
        if not job or job.batch_id != batch_id:
            raise LookupError("发布任务不存在")
        if job.status not in {"queued", "preparing", "awaiting_confirmation"}:
            raise ValueError("该商品不能跳过")
        await self.repository.set_job_status(
            job_id, "skipped", error="用户跳过", draft_status="ready"
        )
        await self.browser_manager.clear_current_job(batch_id)
        updated = await self.get_batch(batch_id)
        if updated.status == "completed":
            await self.browser_manager.close(batch_id)
        return updated

    async def cancel_batch(self, batch_id: int) -> PublishBatch:
        await self.get_batch(batch_id)
        result = await self.repository.cancel(batch_id)
        await self.browser_manager.close(batch_id)
        return result


__all__ = [
    "PublishBatchNotFoundError",
    "PublishBatchService",
    "PublishConfirmationError",
    "PublishPreparationError",
]
