"""SQLite 人工确认发布批次仓储。"""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from typing import Optional

from src.domain.models.publish_batch import PublishBatch, PublishJob
from src.domain.repositories.publish_batch_repository import PublishBatchRepository
from src.infrastructure.persistence.sqlite_bootstrap import bootstrap_sqlite_storage
from src.infrastructure.persistence.sqlite_connection import sqlite_connection


ACTIVE_JOB_STATUSES = ("queued", "preparing", "awaiting_confirmation")


class SqlitePublishBatchRepository(PublishBatchRepository):
    def __init__(self, db_path: str | None = None):
        self.db_path = db_path

    async def create(
        self, account_name: str, draft_ids: list[int], mode: str = "manual"
    ) -> PublishBatch:
        return await asyncio.to_thread(self._create_sync, account_name, draft_ids, mode)

    async def find_by_id(self, batch_id: int) -> Optional[PublishBatch]:
        return await asyncio.to_thread(self._find_by_id_sync, batch_id)

    async def find_job(self, job_id: int) -> Optional[PublishJob]:
        return await asyncio.to_thread(self._find_job_sync, job_id)

    async def find_next_actionable_job(self, batch_id: int) -> Optional[PublishJob]:
        return await asyncio.to_thread(self._find_next_actionable_job_sync, batch_id)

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
        return await asyncio.to_thread(
            self._set_job_status_sync,
            job_id,
            status,
            error,
            published_url,
            published_item_id,
            draft_status,
        )

    async def cancel(self, batch_id: int) -> PublishBatch:
        return await asyncio.to_thread(self._cancel_sync, batch_id)

    async def set_automation_status(
        self, batch_id: int, status: str, error: Optional[str] = None
    ) -> PublishBatch:
        return await asyncio.to_thread(
            self._set_automation_status_sync, batch_id, status, error
        )

    def _prepare(self) -> None:
        bootstrap_sqlite_storage(self.db_path, legacy_config_file=None)

    def _create_sync(
        self, account_name: str, draft_ids: list[int], mode: str
    ) -> PublishBatch:
        self._prepare()
        unique_ids = list(dict.fromkeys(draft_ids))
        if not unique_ids:
            raise ValueError("请至少选择一个准备发布的草稿")
        placeholders = ",".join("?" for _ in unique_ids)
        now = datetime.now(timezone.utc).isoformat()
        with sqlite_connection(self.db_path) as conn:
            conn.execute("BEGIN IMMEDIATE")
            active_batch = conn.execute(
                """
                SELECT id FROM publish_batches
                WHERE account_name=? AND status='active'
                ORDER BY id DESC LIMIT 1
                """,
                (account_name,),
            ).fetchone()
            if active_batch is not None:
                raise ValueError(
                    f"该账号已有进行中的发布批次 #{int(active_batch['id'])}"
                )
            rows = conn.execute(
                f"SELECT id, status FROM listing_drafts WHERE id IN ({placeholders})",
                tuple(unique_ids),
            ).fetchall()
            states = {int(row["id"]): str(row["status"]) for row in rows}
            missing = [draft_id for draft_id in unique_ids if draft_id not in states]
            allowed_states = {"draft", "ready"} if mode == "automatic" else {"ready"}
            invalid = [
                draft_id
                for draft_id in unique_ids
                if states.get(draft_id) not in allowed_states
            ]
            if missing:
                raise LookupError(f"商品草稿不存在：{missing}")
            if invalid:
                if mode == "automatic":
                    raise ValueError(
                        f"只有 draft/ready 草稿可以自动发布：{invalid}"
                    )
                raise ValueError(f"只有 ready 草稿可以加入人工发布批次：{invalid}")

            cursor = conn.execute(
                """
                INSERT INTO publish_batches(
                    account_name, mode, automation_status, status, created_at, updated_at
                ) VALUES (?, ?, 'idle', 'active', ?, ?)
                """,
                (account_name, mode, now, now),
            )
            batch_id = int(cursor.lastrowid)
            for position, draft_id in enumerate(unique_ids, start=1):
                conn.execute(
                    """
                    INSERT INTO publish_jobs(
                        batch_id, draft_id, position, status, created_at, updated_at
                    ) VALUES (?, ?, ?, 'queued', ?, ?)
                    """,
                    (batch_id, draft_id, position, now, now),
                )
            conn.execute(
                f"UPDATE listing_drafts SET status='publishing', updated_at=? "
                f"WHERE id IN ({placeholders})",
                (now, *unique_ids),
            )
            conn.commit()
        batch = self._find_by_id_sync(batch_id)
        if batch is None:
            raise RuntimeError("发布批次创建失败")
        return batch

    def _find_by_id_sync(self, batch_id: int) -> Optional[PublishBatch]:
        self._prepare()
        with sqlite_connection(self.db_path) as conn:
            batch_row = conn.execute(
                "SELECT * FROM publish_batches WHERE id = ?", (batch_id,)
            ).fetchone()
            if batch_row is None:
                return None
            job_rows = conn.execute(
                _JOB_SELECT + " WHERE jobs.batch_id = ? ORDER BY jobs.position",
                (batch_id,),
            ).fetchall()
        return _row_to_batch(batch_row, [_row_to_job(row) for row in job_rows])

    def _find_job_sync(self, job_id: int) -> Optional[PublishJob]:
        self._prepare()
        with sqlite_connection(self.db_path) as conn:
            row = conn.execute(
                _JOB_SELECT + " WHERE jobs.id = ?", (job_id,)
            ).fetchone()
        return _row_to_job(row) if row else None

    def _find_next_actionable_job_sync(self, batch_id: int) -> Optional[PublishJob]:
        self._prepare()
        with sqlite_connection(self.db_path) as conn:
            row = conn.execute(
                _JOB_SELECT
                + " WHERE jobs.batch_id = ? "
                + "AND jobs.status IN ('awaiting_confirmation', 'preparing', 'queued') "
                + "ORDER BY CASE jobs.status "
                + "WHEN 'awaiting_confirmation' THEN 0 WHEN 'preparing' THEN 1 ELSE 2 END, "
                + "jobs.position LIMIT 1",
                (batch_id,),
            ).fetchone()
        return _row_to_job(row) if row else None

    def _set_job_status_sync(
        self,
        job_id: int,
        status: str,
        error: Optional[str],
        published_url: Optional[str],
        published_item_id: Optional[str],
        draft_status: Optional[str],
    ) -> PublishJob:
        self._prepare()
        now = datetime.now(timezone.utc).isoformat()
        with sqlite_connection(self.db_path) as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT batch_id, draft_id FROM publish_jobs WHERE id = ?", (job_id,)
            ).fetchone()
            if row is None:
                raise LookupError("发布任务不存在")
            conn.execute(
                """
                UPDATE publish_jobs SET status=?, error=?, published_url=?,
                    published_item_id=?, updated_at=? WHERE id=?
                """,
                (status, error, published_url, published_item_id, now, job_id),
            )
            if draft_status:
                conn.execute(
                    "UPDATE listing_drafts SET status=?, last_error=?, updated_at=? WHERE id=?",
                    (
                        draft_status,
                        error if draft_status == "failed" else None,
                        now,
                        int(row["draft_id"]),
                    ),
                )
            batch_id = int(row["batch_id"])
            remaining = conn.execute(
                """
                SELECT COUNT(1) AS total FROM publish_jobs
                WHERE batch_id=? AND status IN ('queued', 'preparing', 'awaiting_confirmation')
                """,
                (batch_id,),
            ).fetchone()
            if remaining and int(remaining["total"]) == 0:
                conn.execute(
                    "UPDATE publish_batches SET status='completed', updated_at=? WHERE id=?",
                    (now, batch_id),
                )
            else:
                conn.execute(
                    "UPDATE publish_batches SET updated_at=? WHERE id=?", (now, batch_id)
                )
            conn.commit()
        job = self._find_job_sync(job_id)
        if job is None:
            raise RuntimeError("发布任务更新失败")
        return job

    def _cancel_sync(self, batch_id: int) -> PublishBatch:
        self._prepare()
        now = datetime.now(timezone.utc).isoformat()
        with sqlite_connection(self.db_path) as conn:
            conn.execute("BEGIN IMMEDIATE")
            batch = conn.execute(
                "SELECT status FROM publish_batches WHERE id=?", (batch_id,)
            ).fetchone()
            if batch is None:
                raise LookupError("发布批次不存在")
            rows = conn.execute(
                """
                SELECT draft_id FROM publish_jobs
                WHERE batch_id=? AND status IN ('queued', 'preparing', 'awaiting_confirmation')
                """,
                (batch_id,),
            ).fetchall()
            draft_ids = [int(row["draft_id"]) for row in rows]
            conn.execute(
                """
                UPDATE publish_jobs SET status='skipped', error='批次已取消', updated_at=?
                WHERE batch_id=? AND status IN ('queued', 'preparing', 'awaiting_confirmation')
                """,
                (now, batch_id),
            )
            if draft_ids:
                placeholders = ",".join("?" for _ in draft_ids)
                conn.execute(
                    f"UPDATE listing_drafts SET status='ready', last_error=NULL, updated_at=? "
                    f"WHERE id IN ({placeholders})",
                    (now, *draft_ids),
                )
            conn.execute(
                "UPDATE publish_batches SET status='cancelled', updated_at=? WHERE id=?",
                (now, batch_id),
            )
            conn.commit()
        result = self._find_by_id_sync(batch_id)
        if result is None:
            raise RuntimeError("发布批次取消失败")
        return result

    def _set_automation_status_sync(
        self, batch_id: int, status: str, error: Optional[str]
    ) -> PublishBatch:
        self._prepare()
        now = datetime.now(timezone.utc).isoformat()
        with sqlite_connection(self.db_path) as conn:
            cursor = conn.execute(
                """
                UPDATE publish_batches
                SET automation_status=?, automation_error=?, updated_at=?
                WHERE id=?
                """,
                (status, error, now, batch_id),
            )
            if cursor.rowcount == 0:
                raise LookupError("发布批次不存在")
            conn.commit()
        result = self._find_by_id_sync(batch_id)
        if result is None:
            raise RuntimeError("发布批次更新失败")
        return result


_JOB_SELECT = """
SELECT jobs.*, drafts.title AS draft_title, drafts.price AS draft_price,
       json_extract(drafts.images_json, '$[0]') AS draft_image
FROM publish_jobs AS jobs
JOIN listing_drafts AS drafts ON drafts.id = jobs.draft_id
"""


def _row_to_job(row) -> PublishJob:
    return PublishJob.model_validate(dict(row))


def _row_to_batch(row, jobs: list[PublishJob]) -> PublishBatch:
    values = dict(row)
    values["jobs"] = jobs
    return PublishBatch.model_validate(values)
