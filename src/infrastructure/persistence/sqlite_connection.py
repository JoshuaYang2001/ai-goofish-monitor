"""
SQLite 连接与 schema 初始化。
"""
from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from src.infrastructure.persistence.storage_names import DEFAULT_DATABASE_PATH
from src.tenancy.context import current_tenant_id
from src.tenancy.paths import tenant_database_path


BUSY_TIMEOUT_MS = 5000

SCHEMA_STATEMENTS = (
    """
    CREATE TABLE IF NOT EXISTS app_metadata (
        key TEXT PRIMARY KEY,
        value TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS tasks (
        id INTEGER PRIMARY KEY,
        task_name TEXT NOT NULL,
        task_type TEXT NOT NULL DEFAULT 'keyword',
        enabled INTEGER NOT NULL,
        keyword TEXT,
        item_id_list_json TEXT NOT NULL DEFAULT '[]',
        max_pages INTEGER NOT NULL,
        personal_only INTEGER NOT NULL,
        min_price TEXT,
        max_price TEXT,
        cron TEXT,
        account_state_file TEXT,
        account_strategy TEXT NOT NULL,
        free_shipping INTEGER NOT NULL,
        new_publish_option TEXT,
        region TEXT,
        keyword_rules_json TEXT NOT NULL,
        is_running INTEGER NOT NULL,
        is_paused INTEGER NOT NULL DEFAULT 0
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS result_items (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        result_filename TEXT NOT NULL,
        keyword TEXT NOT NULL,
        task_name TEXT NOT NULL,
        crawl_time TEXT NOT NULL,
        publish_time TEXT,
        price REAL,
        price_display TEXT,
        item_id TEXT,
        title TEXT,
        link TEXT,
        link_unique_key TEXT NOT NULL,
        seller_nickname TEXT,
        is_recommended INTEGER NOT NULL,
        analysis_source TEXT,
        keyword_hit_count INTEGER NOT NULL,
        raw_json TEXT NOT NULL,
        UNIQUE(result_filename, link_unique_key)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS price_snapshots (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        keyword_slug TEXT NOT NULL,
        keyword TEXT NOT NULL,
        task_name TEXT NOT NULL,
        snapshot_time TEXT NOT NULL,
        snapshot_day TEXT NOT NULL,
        run_id TEXT NOT NULL,
        item_id TEXT NOT NULL,
        title TEXT,
        price REAL NOT NULL,
        price_display TEXT,
        tags_json TEXT NOT NULL,
        region TEXT,
        seller TEXT,
        publish_time TEXT,
        link TEXT,
        UNIQUE(keyword_slug, run_id, item_id)
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_tasks_name ON tasks(task_name)",
    """
    CREATE INDEX IF NOT EXISTS idx_results_filename_crawl
    ON result_items(result_filename, crawl_time DESC)
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_results_filename_publish
    ON result_items(result_filename, publish_time DESC)
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_results_filename_price
    ON result_items(result_filename, price DESC)
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_results_filename_recommended
    ON result_items(result_filename, is_recommended, analysis_source, crawl_time DESC)
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_snapshots_keyword_time
    ON price_snapshots(keyword_slug, snapshot_time DESC)
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_snapshots_keyword_item_time
    ON price_snapshots(keyword_slug, item_id, snapshot_time DESC)
    """,
    # ===== 新增表：卖家信息表 =====
    """
    CREATE TABLE IF NOT EXISTS seller_info (
        seller_id TEXT PRIMARY KEY,
        seller_nickname TEXT,
        seller_avatar TEXT,
        zhima_credit TEXT,
        registration_days INTEGER,
        good_rate TEXT,
        total_items INTEGER,
        total_ratings INTEGER,
        last_updated TEXT NOT NULL
    )
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_seller_info_nickname ON seller_info(seller_nickname)
    """,
    # ===== 新增表：商品指标历史记录表 =====
    """
    CREATE TABLE IF NOT EXISTS item_metrics_history (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        task_name TEXT NOT NULL DEFAULT '',
        item_id TEXT NOT NULL,
        title TEXT NOT NULL,
        snapshot_time TEXT NOT NULL,
        price REAL,
        price_display TEXT,
        want_count INTEGER,
        browse_count INTEGER,
        seller_id TEXT,
        link TEXT,
        UNIQUE(item_id, snapshot_time)
    )
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_metrics_item_time ON item_metrics_history(item_id, snapshot_time DESC)
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_metrics_seller_time ON item_metrics_history(seller_id, snapshot_time DESC)
    """,
    # ===== 新增表：卖家黑名单/白名单 =====
    """
    CREATE TABLE IF NOT EXISTS seller_list (
        seller_id TEXT PRIMARY KEY,
        list_type TEXT NOT NULL CHECK(list_type IN ('blacklist', 'whitelist')),
        reason TEXT,
        created_at TEXT NOT NULL,
        expires_at TEXT
    )
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_seller_list_type ON seller_list(list_type)
    """,
    # ===== 新增表：商品 ID 搜索历史 =====
    """
    CREATE TABLE IF NOT EXISTS search_history (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        search_type TEXT NOT NULL DEFAULT 'item_id',
        search_value TEXT NOT NULL,
        result_json TEXT,
        searched_at TEXT NOT NULL
    )
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_search_history_type_time ON search_history(search_type, searched_at DESC)
    """,
    # ===== 新增表：应用设置表 =====
    """
    CREATE TABLE IF NOT EXISTS app_settings (
        key TEXT PRIMARY KEY,
        value TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_app_settings_key ON app_settings(key)
    """,
    """
    CREATE TABLE IF NOT EXISTS listing_drafts (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        source_platform TEXT NOT NULL,
        source_url TEXT NOT NULL,
        source_item_id TEXT NOT NULL,
        source_seller_id TEXT,
        source_seller_name TEXT,
        source_shop_url TEXT,
        source_shop_name TEXT,
        import_source_type TEXT NOT NULL DEFAULT 'item',
        import_batch_id TEXT,
        source_snapshot_json TEXT NOT NULL,
        title TEXT NOT NULL,
        description TEXT NOT NULL DEFAULT '',
        price TEXT,
        images_json TEXT NOT NULL DEFAULT '[]',
        status TEXT NOT NULL DEFAULT 'draft'
            CHECK(status IN ('draft', 'ready', 'publishing', 'published', 'failed')),
        last_error TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        UNIQUE(source_platform, source_item_id)
    )
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_listing_drafts_status_updated
    ON listing_drafts(status, updated_at DESC)
    """,
    """
    CREATE TABLE IF NOT EXISTS shop_import_batches (
        id TEXT PRIMARY KEY,
        source_shop_url TEXT NOT NULL,
        source_seller_id TEXT,
        source_shop_name TEXT,
        publish_mode TEXT NOT NULL DEFAULT 'manual',
        publish_account_name TEXT,
        publish_batch_id INTEGER,
        status TEXT NOT NULL DEFAULT 'pending'
            CHECK(status IN ('pending', 'running', 'completed', 'needs_attention', 'failed')),
        total INTEGER NOT NULL DEFAULT 0,
        imported INTEGER NOT NULL DEFAULT 0,
        skipped INTEGER NOT NULL DEFAULT 0,
        failed INTEGER NOT NULL DEFAULT 0,
        error TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS shop_import_items (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        batch_id TEXT NOT NULL,
        source_item_id TEXT NOT NULL,
        source_url TEXT NOT NULL,
        status TEXT NOT NULL CHECK(status IN ('imported', 'skipped', 'failed')),
        draft_id INTEGER,
        error TEXT,
        created_at TEXT NOT NULL,
        FOREIGN KEY(batch_id) REFERENCES shop_import_batches(id) ON DELETE CASCADE,
        FOREIGN KEY(draft_id) REFERENCES listing_drafts(id),
        UNIQUE(batch_id, source_item_id)
    )
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_shop_import_batches_created
    ON shop_import_batches(created_at DESC)
    """,
    """
    CREATE TABLE IF NOT EXISTS publish_batches (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        account_name TEXT NOT NULL,
        mode TEXT NOT NULL DEFAULT 'manual'
            CHECK(mode IN ('manual', 'automatic')),
        automation_status TEXT NOT NULL DEFAULT 'idle'
            CHECK(automation_status IN ('idle', 'running', 'completed', 'needs_attention')),
        automation_error TEXT,
        status TEXT NOT NULL DEFAULT 'active'
            CHECK(status IN ('active', 'completed', 'cancelled')),
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS publish_jobs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        batch_id INTEGER NOT NULL,
        draft_id INTEGER NOT NULL,
        position INTEGER NOT NULL,
        status TEXT NOT NULL DEFAULT 'queued'
            CHECK(status IN (
                'queued', 'preparing', 'awaiting_confirmation',
                'published', 'skipped', 'failed'
            )),
        error TEXT,
        published_url TEXT,
        published_item_id TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        FOREIGN KEY(batch_id) REFERENCES publish_batches(id) ON DELETE CASCADE,
        FOREIGN KEY(draft_id) REFERENCES listing_drafts(id),
        UNIQUE(batch_id, draft_id),
        UNIQUE(batch_id, position)
    )
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_publish_jobs_batch_status_position
    ON publish_jobs(batch_id, status, position)
    """,
)


def get_database_path() -> str:
    explicit_path = os.getenv("APP_DATABASE_FILE")
    tenant_id = os.getenv("TENANT_ID")
    if tenant_id:
        return tenant_database_path(tenant_id)
    try:
        return tenant_database_path(current_tenant_id())
    except RuntimeError:
        return explicit_path or DEFAULT_DATABASE_PATH


def _prepare_database_file(path: str) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)


def _apply_pragmas(conn: sqlite3.Connection) -> None:
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute(f"PRAGMA busy_timeout={BUSY_TIMEOUT_MS}")


def init_schema(conn: sqlite3.Connection) -> None:
    for statement in SCHEMA_STATEMENTS:
        conn.execute(statement)
    conn.commit()


@contextmanager
def sqlite_connection(
    db_path: str | None = None,
) -> Iterator[sqlite3.Connection]:
    path = db_path or get_database_path()
    _prepare_database_file(path)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    try:
        _apply_pragmas(conn)
        yield conn
    finally:
        conn.close()
