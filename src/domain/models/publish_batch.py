"""人工确认发布批次领域模型。"""
from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field


class PublishBatchStatus(str, Enum):
    ACTIVE = "active"
    COMPLETED = "completed"
    CANCELLED = "cancelled"


class PublishJobStatus(str, Enum):
    QUEUED = "queued"
    PREPARING = "preparing"
    AWAITING_CONFIRMATION = "awaiting_confirmation"
    PUBLISHED = "published"
    SKIPPED = "skipped"
    FAILED = "failed"


class PublishJob(BaseModel):
    model_config = ConfigDict(use_enum_values=True)

    id: int
    batch_id: int
    draft_id: int
    position: int
    status: PublishJobStatus = PublishJobStatus.QUEUED
    error: Optional[str] = None
    published_url: Optional[str] = None
    published_item_id: Optional[str] = None
    draft_title: str
    draft_price: Optional[str] = None
    draft_image: Optional[str] = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class PublishBatch(BaseModel):
    model_config = ConfigDict(use_enum_values=True)

    id: int
    account_name: str
    status: PublishBatchStatus = PublishBatchStatus.ACTIVE
    created_at: datetime
    updated_at: datetime
    jobs: list[PublishJob] = Field(default_factory=list)
