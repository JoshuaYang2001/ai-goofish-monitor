"""按店铺批量导入商品草稿。"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Protocol
from uuid import uuid4

from src.domain.models.shop_import import (
    ShopCatalog,
    ShopImportBatch,
    ShopImportItem,
    ShopImportItemStatus,
    ShopImportStatus,
)
from src.domain.repositories.shop_import_repository import ShopImportRepository
from src.scraper import LoginRequiredError, RiskControlError
from src.services.listing_draft_service import DuplicateListingError, ListingDraftService


class ShopCollector(Protocol):
    async def collect(self, url: str) -> ShopCatalog: ...


class AutomaticPublisher(Protocol):
    async def create_batch(
        self, account_name: str, draft_ids: list[int], mode: str = "manual"
    ): ...

    async def run_automatic(self, batch_id: int): ...


class ShopImportNotFoundError(LookupError):
    pass


class ShopImportService:
    def __init__(
        self,
        repository: ShopImportRepository,
        shop_collector: ShopCollector,
        listing_service: ListingDraftService,
        publish_service: AutomaticPublisher | None = None,
    ):
        self.repository = repository
        self.shop_collector = shop_collector
        self.listing_service = listing_service
        self.publish_service = publish_service

    async def create(
        self,
        shop_url: str,
        *,
        publish_mode: str = "manual",
        publish_account_name: str | None = None,
    ) -> ShopImportBatch:
        now = datetime.now(timezone.utc)
        return await self.repository.create(
            ShopImportBatch(
                id=uuid4().hex,
                source_shop_url=shop_url,
                publish_mode=publish_mode,
                publish_account_name=publish_account_name,
                created_at=now,
                updated_at=now,
            )
        )

    async def get(self, batch_id: str) -> ShopImportBatch:
        batch = await self.repository.find_by_id(batch_id)
        if not batch:
            raise ShopImportNotFoundError("店铺导入任务不存在")
        return batch

    async def run(self, batch_id: str) -> ShopImportBatch:
        batch = await self.get(batch_id)
        batch = await self._save(batch, status=ShopImportStatus.RUNNING, error=None)
        try:
            catalog = await self.shop_collector.collect(batch.source_shop_url)
            batch = await self._save(
                batch,
                source_seller_id=catalog.source_seller_id,
                source_shop_name=catalog.source_shop_name,
                total=len(catalog.items),
            )
        except (LoginRequiredError, RiskControlError, FileNotFoundError) as exc:
            return await self._save(
                batch,
                status=ShopImportStatus.NEEDS_ATTENTION,
                error=self._attention_message(exc),
            )
        except Exception as exc:
            return await self._save(
                batch,
                status=ShopImportStatus.FAILED,
                error=str(exc) or "店铺商品列表读取失败",
            )

        for catalog_item in catalog.items:
            try:
                draft = await self.listing_service.import_from_url(
                    catalog_item.source_url,
                    import_source_type="shop",
                    import_batch_id=batch.id,
                    source_shop_url=catalog.source_shop_url,
                    source_seller_id=catalog.source_seller_id,
                    source_shop_name=catalog.source_shop_name,
                    source_snapshot_context={
                        "shop_listing": catalog_item.source_snapshot
                    },
                )
                await self.repository.add_item(
                    ShopImportItem(
                        batch_id=batch.id,
                        source_item_id=catalog_item.source_item_id,
                        source_url=catalog_item.source_url,
                        status=ShopImportItemStatus.IMPORTED,
                        draft_id=draft.id,
                    )
                )
                batch = await self._save(batch, imported=batch.imported + 1)
            except DuplicateListingError as exc:
                await self.repository.add_item(
                    ShopImportItem(
                        batch_id=batch.id,
                        source_item_id=catalog_item.source_item_id,
                        source_url=catalog_item.source_url,
                        status=ShopImportItemStatus.SKIPPED,
                        draft_id=exc.draft.id,
                        error="该商品已存在",
                    )
                )
                batch = await self._save(batch, skipped=batch.skipped + 1)
            except (LoginRequiredError, RiskControlError, FileNotFoundError) as exc:
                message = self._attention_message(exc)
                await self._record_failure(batch, catalog_item.source_item_id, catalog_item.source_url, message)
                return await self._save(
                    batch,
                    failed=batch.failed + 1,
                    status=ShopImportStatus.NEEDS_ATTENTION,
                    error=message,
                )
            except Exception as exc:
                await self._record_failure(
                    batch,
                    catalog_item.source_item_id,
                    catalog_item.source_url,
                    str(exc) or "商品详情读取失败",
                )
                batch = await self._save(batch, failed=batch.failed + 1)

        imported_draft_ids = [
            item.draft_id
            for item in (await self.get(batch.id)).items
            if item.status == "imported" and item.draft_id is not None
        ]
        if batch.publish_mode == "automatic" and imported_draft_ids:
            if not self.publish_service or not batch.publish_account_name:
                return await self._save(
                    batch,
                    status=ShopImportStatus.NEEDS_ATTENTION,
                    error="店铺导入已完成，但自动发布账号未配置",
                )
            try:
                publish_batch = await self.publish_service.create_batch(
                    batch.publish_account_name,
                    imported_draft_ids,
                    "automatic",
                )
                batch = await self._save(
                    batch,
                    publish_batch_id=publish_batch.id,
                    status=ShopImportStatus.COMPLETED,
                )
                await self.publish_service.run_automatic(publish_batch.id)
                return batch
            except Exception as exc:
                return await self._save(
                    batch,
                    status=ShopImportStatus.NEEDS_ATTENTION,
                    error=f"店铺导入已完成，但自动发布启动失败：{exc}",
                )

        return await self._save(batch, status=ShopImportStatus.COMPLETED)

    async def _record_failure(
        self, batch: ShopImportBatch, item_id: str, url: str, error: str
    ) -> None:
        await self.repository.add_item(
            ShopImportItem(
                batch_id=batch.id,
                source_item_id=item_id,
                source_url=url,
                status=ShopImportItemStatus.FAILED,
                error=error,
            )
        )

    async def _save(self, batch: ShopImportBatch, **changes) -> ShopImportBatch:
        changes["updated_at"] = datetime.now(timezone.utc)
        batch = batch.model_copy(update=changes)
        await self.repository.save(batch)
        return batch

    @staticmethod
    def _attention_message(exc: Exception) -> str:
        if isinstance(exc, FileNotFoundError):
            return "当前账号尚未配置闲鱼登录状态，请先人工登录后重新同步"
        return f"闲鱼要求登录或人工验证，导入已停止：{exc}"
