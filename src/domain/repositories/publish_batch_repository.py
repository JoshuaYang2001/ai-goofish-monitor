"""人工确认发布批次仓储接口。"""
from abc import ABC, abstractmethod
from typing import Optional

from src.domain.models.publish_batch import PublishBatch, PublishJob


class PublishBatchRepository(ABC):
    @abstractmethod
    async def create(
        self, account_name: str, draft_ids: list[int], mode: str = "manual"
    ) -> PublishBatch:
        pass

    @abstractmethod
    async def find_by_id(self, batch_id: int) -> Optional[PublishBatch]:
        pass

    @abstractmethod
    async def find_job(self, job_id: int) -> Optional[PublishJob]:
        pass

    @abstractmethod
    async def find_next_actionable_job(self, batch_id: int) -> Optional[PublishJob]:
        pass

    @abstractmethod
    async def set_job_status(
        self,
        job_id: int,
        status: str,
        *,
        error: Optional[str] = None,
        published_url: Optional[str] = None,
        published_item_id: Optional[str] = None,
        draft_status: Optional[str] = None,
    ) -> PublishJob:
        pass

    @abstractmethod
    async def cancel(self, batch_id: int) -> PublishBatch:
        pass

    @abstractmethod
    async def set_automation_status(
        self, batch_id: int, status: str, error: Optional[str] = None
    ) -> PublishBatch:
        pass
