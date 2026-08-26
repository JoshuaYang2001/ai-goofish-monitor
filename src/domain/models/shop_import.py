"""闲鱼店铺批量导入任务领域模型。"""
from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, Field


class ShopImportStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    NEEDS_ATTENTION = "needs_attention"
    FAILED = "failed"


class ShopImportItemStatus(str, Enum):
    IMPORTED = "imported"
    SKIPPED = "skipped"
    FAILED = "failed"


class ShopImportItem(BaseModel):
    model_config = ConfigDict(use_enum_values=True)

    id: Optional[int] = None
    batch_id: str
    source_item_id: str
    source_url: str
    status: ShopImportItemStatus
    draft_id: Optional[int] = None
    error: Optional[str] = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class ShopImportBatch(BaseModel):
    model_config = ConfigDict(use_enum_values=True)

    id: str
    source_shop_url: str
    source_seller_id: Optional[str] = None
    source_shop_name: Optional[str] = None
    publish_mode: str = "manual"
    publish_account_name: Optional[str] = None
    publish_batch_id: Optional[int] = None
    status: ShopImportStatus = ShopImportStatus.PENDING
    total: int = 0
    imported: int = 0
    skipped: int = 0
    failed: int = 0
    error: Optional[str] = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    items: list[ShopImportItem] = Field(default_factory=list)


class ShopCatalogItem(BaseModel):
    source_item_id: str
    source_url: str
    source_snapshot: dict[str, Any] = Field(default_factory=dict)


class ShopCatalog(BaseModel):
    source_shop_url: str
    source_seller_id: str
    source_shop_name: Optional[str] = None
    items: list[ShopCatalogItem] = Field(default_factory=list)
