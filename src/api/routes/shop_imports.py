"""闲鱼店铺批量导入 API。"""
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status
from pydantic import BaseModel, HttpUrl

from src.api.dependencies import get_shop_import_service
from src.domain.models.shop_import import ShopImportBatch
from src.infrastructure.external.xianyu_listing_collector import (
    InvalidXianyuUrlError,
    extract_xianyu_seller_id,
)
from src.services.shop_import_service import ShopImportNotFoundError, ShopImportService


router = APIRouter(prefix="/api/shop-imports", tags=["shop-imports"])


class CreateShopImportRequest(BaseModel):
    url: HttpUrl


@router.post("", response_model=ShopImportBatch, status_code=status.HTTP_202_ACCEPTED)
async def create_shop_import(
    request: CreateShopImportRequest,
    background_tasks: BackgroundTasks,
    service: ShopImportService = Depends(get_shop_import_service),
):
    url = str(request.url)
    try:
        extract_xianyu_seller_id(url)
    except InvalidXianyuUrlError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    batch = await service.create(url)
    background_tasks.add_task(service.run, batch.id)
    return batch


@router.get("/{batch_id}", response_model=ShopImportBatch)
async def get_shop_import(
    batch_id: str,
    service: ShopImportService = Depends(get_shop_import_service),
):
    try:
        return await service.get(batch_id)
    except ShopImportNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
