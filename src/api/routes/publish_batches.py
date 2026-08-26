"""自动预填、人工确认的发布批次 API。"""
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status
from pydantic import BaseModel, Field

from src.api.dependencies import get_publish_batch_service
from src.domain.models.publish_batch import PublishBatch
from src.services.publish_batch_service import (
    PublishBatchNotFoundError,
    PublishBatchService,
    PublishConfirmationError,
    PublishPreparationError,
)


router = APIRouter(prefix="/api/publish-batches", tags=["publish-batches"])


class CreatePublishBatchRequest(BaseModel):
    account_name: str = Field(min_length=1, max_length=50)
    draft_ids: list[int] = Field(min_length=1, max_length=100)
    mode: Literal["manual", "automatic"] = "manual"


@router.post("", response_model=PublishBatch, status_code=status.HTTP_201_CREATED)
async def create_batch(
    request: CreatePublishBatchRequest,
    background_tasks: BackgroundTasks,
    service: PublishBatchService = Depends(get_publish_batch_service),
):
    try:
        batch = await service.create_batch(
            request.account_name, request.draft_ids, request.mode
        )
        if request.mode == "automatic":
            background_tasks.add_task(service.run_automatic, batch.id)
        return batch
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except (ValueError, PublishPreparationError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/{batch_id}", response_model=PublishBatch)
async def get_batch(
    batch_id: int,
    service: PublishBatchService = Depends(get_publish_batch_service),
):
    try:
        return await service.get_batch(batch_id)
    except PublishBatchNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/{batch_id}/prepare-next", response_model=PublishBatch)
async def prepare_next(
    batch_id: int,
    service: PublishBatchService = Depends(get_publish_batch_service),
):
    try:
        return await service.prepare_next(batch_id)
    except PublishBatchNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except PublishPreparationError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.post("/{batch_id}/jobs/{job_id}/confirm", response_model=PublishBatch)
async def confirm_published(
    batch_id: int,
    job_id: int,
    service: PublishBatchService = Depends(get_publish_batch_service),
):
    try:
        return await service.confirm_published(batch_id, job_id)
    except PublishBatchNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except (ValueError, PublishConfirmationError) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/{batch_id}/jobs/{job_id}/skip", response_model=PublishBatch)
async def skip_job(
    batch_id: int,
    job_id: int,
    service: PublishBatchService = Depends(get_publish_batch_service),
):
    try:
        return await service.skip_job(batch_id, job_id)
    except (PublishBatchNotFoundError, LookupError) as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/{batch_id}/cancel", response_model=PublishBatch)
async def cancel_batch(
    batch_id: int,
    service: PublishBatchService = Depends(get_publish_batch_service),
):
    try:
        return await service.cancel_batch(batch_id)
    except PublishBatchNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
