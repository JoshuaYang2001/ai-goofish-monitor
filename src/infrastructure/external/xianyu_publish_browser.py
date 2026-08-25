"""闲鱼发布页自动预填；永远不会点击最终发布按钮。"""
from __future__ import annotations

import hashlib
import ipaddress
import json
import os
import re
import socket
from decimal import Decimal, InvalidOperation
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import aiofiles
import httpx
from playwright.async_api import Browser, BrowserContext, Page, Playwright, async_playwright

from src.domain.models.listing_draft import ListingDraft
from src.infrastructure.config.env_manager import env_manager
from src.scraper import (
    _build_context_overrides,
    _build_extra_headers,
    _clean_kwargs,
    _default_context_options,
    _is_login_url,
)
from src.tenancy.paths import tenant_path


PUBLISH_URL = "https://www.goofish.com/publish"
ACCOUNT_NAME_RE = re.compile(r"^[a-zA-Z0-9_-]{1,50}$")
DEFAULT_IMAGE_HOST_SUFFIXES = ("alicdn.com", "tbcdn.cn", "taobaocdn.com")
MAX_IMAGE_BYTES = 15 * 1024 * 1024
MAX_IMAGES = 9


class PublishPreparationError(RuntimeError):
    pass


class PublishConfirmationError(RuntimeError):
    pass


@dataclass
class PublishBrowserSession:
    playwright: Playwright
    browser: Browser
    context: BrowserContext
    page: Page
    job_id: int | None = None


class XianyuPublishBrowserManager:
    def __init__(self):
        self._sessions: dict[int, PublishBrowserSession] = {}

    def has_active_job(self, batch_id: int, job_id: int) -> bool:
        session = self._sessions.get(batch_id)
        return bool(
            session
            and session.job_id == job_id
            and not session.page.is_closed()
            and session.browser.is_connected()
        )

    async def prepare(
        self,
        *,
        batch_id: int,
        job_id: int,
        account_name: str,
        draft: ListingDraft,
    ) -> None:
        image_paths = await _download_draft_images(batch_id, draft)
        session = await self._get_or_create_session(batch_id, account_name)
        page = session.page
        try:
            await page.goto(PUBLISH_URL, wait_until="domcontentloaded", timeout=60000)
            await page.wait_for_timeout(2500)
            if _is_login_url(page.url):
                raise PublishPreparationError("闲鱼账号登录状态已失效，请更新账号后重试")

            file_input = page.locator('input[type="file"][accept*="image"]').first
            editor = page.locator('[contenteditable="true"]').first
            price_input = page.locator('input[placeholder="0.00"]').first
            await file_input.wait_for(state="attached", timeout=20000)
            await editor.wait_for(state="visible", timeout=20000)
            await price_input.wait_for(state="visible", timeout=20000)

            image_count_before = await page.locator("img").count()
            await file_input.set_input_files([str(path) for path in image_paths])
            description = _build_publish_description(draft)
            await editor.fill(description)
            if draft.price:
                await price_input.fill(str(draft.price).strip())
            await page.wait_for_timeout(3500)
            image_count_after = await page.locator("img").count()
            if image_count_after - image_count_before < len(image_paths):
                raise PublishPreparationError("商品图片未能完整写入发布页")
            if draft.title.strip() not in (await editor.inner_text()):
                raise PublishPreparationError("商品描述未能写入发布页")
            if draft.price:
                try:
                    written_price = Decimal((await price_input.input_value()).strip())
                    expected_price = Decimal(str(draft.price).strip())
                except InvalidOperation as exc:
                    raise PublishPreparationError("商品价格未能写入发布页") from exc
                if written_price != expected_price:
                    raise PublishPreparationError("商品价格未能写入发布页")
            session.job_id = job_id
            await page.bring_to_front()
        except PublishPreparationError:
            raise
        except Exception as exc:
            raise PublishPreparationError(f"发布页预填失败：{exc}") from exc

    async def verify_human_published(
        self, batch_id: int, job_id: int
    ) -> tuple[str | None, str | None]:
        session = self._sessions.get(batch_id)
        if not session or session.job_id != job_id or session.page.is_closed():
            raise PublishConfirmationError("发布窗口已关闭，请重新打开并完成发布")
        page = session.page
        current_url = page.url
        body_text = await page.locator("body").inner_text(timeout=10000)
        parsed = urlparse(current_url)
        item_id = (parse_qs(parsed.query).get("id") or [None])[0]
        navigated_to_item = "/item" in parsed.path and bool(item_id)
        success_visible = "发布成功" in body_text
        if not navigated_to_item and not success_visible:
            raise PublishConfirmationError(
                "尚未检测到发布成功；请先在闲鱼窗口检查内容并手动点击“发布”"
            )
        return current_url if current_url != PUBLISH_URL else None, item_id

    async def clear_current_job(self, batch_id: int) -> None:
        session = self._sessions.get(batch_id)
        if session:
            session.job_id = None

    async def close(self, batch_id: int) -> None:
        session = self._sessions.pop(batch_id, None)
        if not session:
            return
        try:
            await session.context.close()
        finally:
            try:
                await session.browser.close()
            finally:
                await session.playwright.stop()

    async def close_all(self) -> None:
        for batch_id in list(self._sessions):
            await self.close(batch_id)

    async def _get_or_create_session(
        self, batch_id: int, account_name: str
    ) -> PublishBrowserSession:
        existing = self._sessions.get(batch_id)
        if existing and existing.browser.is_connected() and not existing.page.is_closed():
            return existing
        if existing:
            await self.close(batch_id)

        state_path = _resolve_account_state_path(account_name)
        try:
            async with aiofiles.open(state_path, "r", encoding="utf-8") as file:
                snapshot = json.loads(await file.read())
        except (OSError, json.JSONDecodeError) as exc:
            raise PublishPreparationError(f"无法读取闲鱼账号状态：{account_name}") from exc

        playwright = await async_playwright().start()
        try:
            launch_args = [
                "--disable-blink-features=AutomationControlled",
                "--disable-dev-shm-usage",
                "--no-sandbox",
            ]
            browser = await playwright.chromium.launch(
                channel="chrome", headless=False, args=launch_args
            )
            context_options = _default_context_options()
            storage_state: str | dict = state_path
            if isinstance(snapshot, dict) and any(
                key in snapshot for key in ("env", "headers", "page", "storage")
            ):
                storage_state = {"cookies": snapshot.get("cookies", [])}
                context_options.update(_build_context_overrides(snapshot))
                headers = _build_extra_headers(snapshot.get("headers"))
                if headers:
                    context_options["extra_http_headers"] = headers
            context = await browser.new_context(
                storage_state=storage_state, **_clean_kwargs(context_options)
            )
            page = await context.new_page()
        except Exception:
            await playwright.stop()
            raise
        session = PublishBrowserSession(playwright, browser, context, page)
        self._sessions[batch_id] = session
        return session


def _resolve_account_state_path(account_name: str) -> str:
    if not ACCOUNT_NAME_RE.fullmatch(account_name):
        raise PublishPreparationError("闲鱼账号名称无效")
    configured = env_manager.get_value("ACCOUNT_STATE_DIR", "state") or "state"
    configured = configured.strip().strip("\"'") or "state"
    state_dir = configured if os.path.isabs(configured) else tenant_path(configured)
    path = str(Path(state_dir) / f"{account_name}.json")
    if not os.path.isfile(path):
        raise PublishPreparationError(f"闲鱼账号不存在：{account_name}")
    return path


def _build_publish_description(draft: ListingDraft) -> str:
    parts = [draft.title.strip()]
    description = draft.description.strip()
    if description and description != parts[0]:
        parts.append(description)
    return "\n\n".join(parts)[:1500]


async def _download_draft_images(batch_id: int, draft: ListingDraft) -> list[Path]:
    urls = draft.images[:MAX_IMAGES]
    if not urls:
        raise PublishPreparationError("草稿至少需要一张商品图片")
    target_dir = Path(
        tenant_path(f"images/publish_batches/{batch_id}/{draft.id}")
    )
    target_dir.mkdir(parents=True, exist_ok=True)
    paths: list[Path] = []
    async with httpx.AsyncClient(
        follow_redirects=True,
        timeout=httpx.Timeout(30.0),
        headers={"User-Agent": "Mozilla/5.0", "Referer": "https://www.goofish.com/"},
    ) as client:
        for index, url in enumerate(urls, start=1):
            _validate_image_url(url)
            response = await client.get(url)
            response.raise_for_status()
            _validate_image_url(str(response.url))
            content = response.content
            if not content or len(content) > MAX_IMAGE_BYTES:
                raise PublishPreparationError(f"第 {index} 张图片为空或超过 15MB")
            content_type = response.headers.get("content-type", "").split(";", 1)[0]
            extension = _image_extension(content_type)
            if extension is None:
                raise PublishPreparationError(f"第 {index} 张图片格式不受支持")
            digest = hashlib.sha256(url.encode("utf-8")).hexdigest()[:12]
            path = target_dir / f"{index:02d}-{digest}{extension}"
            async with aiofiles.open(path, "wb") as file:
                await file.write(content)
            paths.append(path)
    return paths


def _validate_image_url(url: str) -> None:
    parsed = urlparse(str(url))
    hostname = (parsed.hostname or "").lower()
    if parsed.scheme not in {"http", "https"} or not hostname:
        raise PublishPreparationError("商品图片链接无效")
    configured = os.getenv("PUBLISH_IMAGE_HOSTS", "")
    suffixes = tuple(
        value.strip().lower().lstrip(".")
        for value in configured.split(",")
        if value.strip()
    ) or DEFAULT_IMAGE_HOST_SUFFIXES
    if not any(hostname == suffix or hostname.endswith(f".{suffix}") for suffix in suffixes):
        raise PublishPreparationError(f"暂不允许从该图片域名下载：{hostname}")
    for info in socket.getaddrinfo(hostname, parsed.port or 443, type=socket.SOCK_STREAM):
        address = ipaddress.ip_address(info[4][0])
        if not address.is_global:
            raise PublishPreparationError("商品图片地址不能指向内网或本机")


def _image_extension(content_type: str) -> str | None:
    return {
        "image/jpeg": ".jpg",
        "image/png": ".png",
        "image/webp": ".webp",
        "image/heic": ".heic",
    }.get(content_type.lower())


publish_browser_manager = XianyuPublishBrowserManager()
