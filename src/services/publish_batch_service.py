"""人工确认批量发布编排服务。"""
from __future__ import annotations

import asyncio
import os

from src.domain.models.listing_draft import ListingDraft
from src.domain.models.publish_batch import PublishBatch
from src.domain.repositories.listing_draft_repository import ListingDraftRepository
from src.domain.repositories.publish_batch_repository import PublishBatchRepository
from src.infrastructure.external.xianyu_publish_browser import (
    PublishAutomationAttentionError,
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
        self, account_name: str, draft_ids: list[int], mode: str = "manual"
    ) -> PublishBatch:
        if mode not in {"manual", "automatic"}:
            raise ValueError("无效的发布模式")
        _resolve_account_state_path(account_name)
        return await self.repository.create(account_name, draft_ids, mode)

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

        try:
            await self._prepare_job(batch, job.id, job.draft_id, manual_review=True)
        except Exception as exc:
            await self.repository.set_job_status(
                job.id, "failed", error=str(exc), draft_status="failed"
            )
            await self.browser_manager.close(batch_id)
            raise
        await self.repository.set_job_status(job.id, "awaiting_confirmation")
        return await self.get_batch(batch_id)

    async def run_automatic(self, batch_id: int) -> PublishBatch:
        batch = await self.get_batch(batch_id)
        if batch.mode != "automatic":
            raise ValueError("只有自动发布批次可以直接执行")
        if batch.status != "active":
            return batch
        await self.repository.set_automation_status(batch_id, "running")
        current_job_id: int | None = None
        try:
            while True:
                batch = await self.get_batch(batch_id)
                if batch.status != "active":
                    if batch.status == "completed":
                        await self.repository.set_automation_status(
                            batch_id, "completed"
                        )
                    await self.browser_manager.close(batch_id)
                    return await self.get_batch(batch_id)
                job = await self.repository.find_next_actionable_job(batch_id)
                if job is None:
                    await self.repository.set_automation_status(batch_id, "completed")
                    await self.browser_manager.close(batch_id)
                    return await self.get_batch(batch_id)
                jobs = [
                    candidate
                    for candidate in batch.jobs
                    if candidate.status in {"queued", "preparing"}
                ][: self._automatic_prepare_concurrency()]
                for candidate in jobs:
                    await self.repository.set_job_status(candidate.id, "preparing")
                drafts = [
                    await self.draft_repository.find_by_id(candidate.draft_id)
                    for candidate in jobs
                ]
                prepare_results = await asyncio.gather(
                    *(
                        self._prepare_loaded_draft(
                            batch,
                            candidate.id,
                            draft,
                            manual_review=False,
                        )
                        for candidate, draft in zip(jobs, drafts)
                    ),
                    return_exceptions=True,
                )
                preparation_failures = [
                    (candidate, result)
                    for candidate, result in zip(jobs, prepare_results)
                    if isinstance(result, BaseException)
                ]
                if preparation_failures:
                    for failed_job, failure in preparation_failures:
                        await self.repository.set_job_status(
                            failed_job.id,
                            "failed",
                            error=str(failure),
                            draft_status="ready",
                        )
                    raise PublishPreparationError(str(preparation_failures[0][1]))
                if (await self.get_batch(batch_id)).status != "active":
                    await self.browser_manager.close(batch_id)
                    return await self.get_batch(batch_id)
                for prepared_job in jobs:
                    current_job_id = prepared_job.id
                    if (await self.get_batch(batch_id)).status != "active":
                        await self.browser_manager.close(batch_id)
                        return await self.get_batch(batch_id)
                    published_url, published_item_id = (
                        await self.browser_manager.auto_publish(
                            batch_id, prepared_job.id
                        )
                    )
                    await self.repository.set_job_status(
                        prepared_job.id,
                        "published",
                        published_url=published_url,
                        published_item_id=published_item_id,
                        draft_status="published",
                    )
                    current_job_id = None
                    delay = self._automatic_interval_seconds()
                    if delay:
                        await asyncio.sleep(delay)
        except (PublishPreparationError, PublishAutomationAttentionError) as exc:
            error = str(exc)
            if current_job_id is not None:
                await self.repository.set_job_status(
                    current_job_id, "failed", error=error, draft_status="ready"
                )
            await self.repository.cancel(batch_id)
            await self.repository.set_automation_status(
                batch_id, "needs_attention", error
            )
            await self.browser_manager.close(batch_id)
            return await self.get_batch(batch_id)
        except Exception as exc:
            error = f"自动发布异常：{exc}"
            if current_job_id is not None:
                await self.repository.set_job_status(
                    current_job_id, "failed", error=error, draft_status="ready"
                )
            await self.repository.cancel(batch_id)
            await self.repository.set_automation_status(
                batch_id, "needs_attention", error
            )
            await self.browser_manager.close(batch_id)
            return await self.get_batch(batch_id)

    async def _prepare_job(
        self,
        batch: PublishBatch,
        job_id: int,
        draft_id: int,
        *,
        manual_review: bool,
    ) -> None:
        await self.repository.set_job_status(job_id, "preparing")
        draft = await self.draft_repository.find_by_id(draft_id)
        await self._prepare_loaded_draft(
            batch, job_id, draft, manual_review=manual_review
        )

    async def _prepare_loaded_draft(
        self,
        batch: PublishBatch,
        job_id: int,
        draft: ListingDraft | None,
        *,
        manual_review: bool,
    ) -> None:
        if draft is None:
            raise PublishPreparationError("商品草稿不存在")
        try:
            await self.browser_manager.prepare(
                batch_id=batch.id,
                job_id=job_id,
                account_name=batch.account_name,
                draft=draft,
                manual_review=manual_review,
            )
        except PublishPreparationError:
            raise
        except Exception as exc:
            raise PublishPreparationError(str(exc)) from exc

    @staticmethod
    def _automatic_interval_seconds() -> int:
        try:
            return max(0, int(os.getenv("AUTO_PUBLISH_INTERVAL_SECONDS", "5")))
        except ValueError:
            return 5

    @staticmethod
    def _automatic_prepare_concurrency() -> int:
        try:
            configured = int(os.getenv("AUTO_PUBLISH_PREPARE_CONCURRENCY", "2"))
        except ValueError:
            configured = 2
        return min(3, max(1, configured))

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
        # 人工发布完成后只断开 Playwright 控制，不关闭用户正在查看的窗口。
        await self.browser_manager.detach(batch_id)
        updated = await self.get_batch(batch_id)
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
        await self.browser_manager.close(batch_id)
        updated = await self.get_batch(batch_id)
        return updated

    async def cancel_batch(self, batch_id: int) -> PublishBatch:
        await self.get_batch(batch_id)
        result = await self.repository.cancel(batch_id)
        await self.browser_manager.close(batch_id)
        return result


__all__ = [
    "PublishBatchNotFoundError",
    "PublishBatchService",
    "PublishAutomationAttentionError",
    "PublishConfirmationError",
    "PublishPreparationError",
]
