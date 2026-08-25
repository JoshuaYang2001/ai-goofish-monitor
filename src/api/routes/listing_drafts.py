"""待发布商品草稿 API。"""
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, HttpUrl

from src.api.dependencies import get_listing_draft_service
from src.domain.models.listing_draft import ListingDraft, ListingDraftUpdate
from src.infrastructure.external.xianyu_listing_collector import InvalidXianyuUrlError
from src.scraper import LoginRequiredError, RiskControlError
from src.services.listing_draft_service import (
    DuplicateListingError,
    ListingDraftNotFoundError,
    ListingDraftService,
)


router = APIRouter(prefix="/api/listing-drafts", tags=["listing-drafts"])


class ImportListingRequest(BaseModel):
    url: HttpUrl


@router.post("/import", response_model=ListingDraft, status_code=status.HTTP_201_CREATED)
async def import_listing(
    request: ImportListingRequest,
    service: ListingDraftService = Depends(get_listing_draft_service),
):
    try:
        return await service.import_from_url(str(request.url))
    except InvalidXianyuUrlError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except DuplicateListingError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except LoginRequiredError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(
            status_code=409,
            detail="当前租户尚未配置闲鱼登录状态，请先完成账号登录",
        ) from exc
    except RiskControlError as exc:
        raise HTTPException(
            status_code=429,
            detail="闲鱼要求验证，导入已停止；请在完成正常验证后重试",
        ) from exc
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("", response_model=list[ListingDraft])
async def list_drafts(
    status_filter: Optional[str] = Query(default=None, alias="status"),
    service: ListingDraftService = Depends(get_listing_draft_service),
):
    try:
        return await service.list_drafts(status_filter)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/{draft_id}", response_model=ListingDraft)
async def get_draft(
    draft_id: int,
    service: ListingDraftService = Depends(get_listing_draft_service),
):
    try:
        return await service.get_draft(draft_id)
    except ListingDraftNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.patch("/{draft_id}", response_model=ListingDraft)
async def update_draft(
    draft_id: int,
    update: ListingDraftUpdate,
    service: ListingDraftService = Depends(get_listing_draft_service),
):
    try:
        return await service.update_draft(draft_id, update)
    except ListingDraftNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
