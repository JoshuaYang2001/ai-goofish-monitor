"""待发布商品草稿领域模型。"""
from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator


class ListingDraftStatus(str, Enum):
    DRAFT = "draft"
    READY = "ready"
    PUBLISHING = "publishing"
    PUBLISHED = "published"
    FAILED = "failed"


class SourceListing(BaseModel):
    """采集器返回的标准商品结构，可被单品或未来整店导入复用。"""

    source_platform: str = "xianyu"
    source_url: str
    source_item_id: str
    source_seller_id: Optional[str] = None
    source_seller_name: Optional[str] = None
    source_shop_url: Optional[str] = None
    source_shop_name: Optional[str] = None
    title: str
    description: str = ""
    price: Optional[str] = None
    images: list[str] = Field(default_factory=list)
    source_snapshot: dict[str, Any] = Field(default_factory=dict)

    @field_validator("title")
    @classmethod
    def validate_title(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("采集结果缺少商品标题")
        return value


class ListingDraft(BaseModel):
    model_config = ConfigDict(use_enum_values=True)

    id: Optional[int] = None
    source_platform: str = "xianyu"
    source_url: str
    source_item_id: str
    source_seller_id: Optional[str] = None
    source_seller_name: Optional[str] = None
    source_shop_url: Optional[str] = None
    source_shop_name: Optional[str] = None
    import_source_type: str = "item"
    import_batch_id: Optional[str] = None
    source_snapshot: dict[str, Any] = Field(default_factory=dict)
    title: str
    description: str = ""
    price: Optional[str] = None
    images: list[str] = Field(default_factory=list)
    status: ListingDraftStatus = ListingDraftStatus.DRAFT
    last_error: Optional[str] = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class ListingDraftUpdate(BaseModel):
    title: Optional[str] = None
    description: Optional[str] = None
    price: Optional[str] = None
    images: Optional[list[str]] = None
    status: Optional[ListingDraftStatus] = None

    @field_validator("title")
    @classmethod
    def validate_title(cls, value: Optional[str]) -> Optional[str]:
        if value is not None and not value.strip():
            raise ValueError("商品标题不能为空")
        return value.strip() if value is not None else value

    @field_validator("images")
    @classmethod
    def clean_images(cls, value: Optional[list[str]]) -> Optional[list[str]]:
        if value is None:
            return None
        return list(dict.fromkeys(url.strip() for url in value if url.strip()))
