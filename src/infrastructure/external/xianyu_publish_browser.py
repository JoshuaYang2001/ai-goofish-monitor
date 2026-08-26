"""闲鱼发布页预填，以及用户明确选择后的顺序自动发布。"""
from __future__ import annotations

import hashlib
import ipaddress
import json
import os
import re
import shutil
import socket
import subprocess
import uuid
from asyncio import Lock, sleep
from contextlib import suppress
from decimal import Decimal, InvalidOperation
from dataclasses import dataclass, field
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
    _default_context_options,
    _is_login_url,
)
from src.tenancy.paths import tenant_path
from src.tenancy.context import current_tenant_id, tenant_scope


PUBLISH_URL = "https://www.goofish.com/publish"
ACCOUNT_NAME_RE = re.compile(r"^[a-zA-Z0-9_-]{1,50}$")
DEFAULT_IMAGE_HOST_SUFFIXES = ("alicdn.com", "tbcdn.cn", "taobaocdn.com")
MAX_IMAGE_BYTES = 15 * 1024 * 1024
MAX_IMAGES = 9
DEVTOOLS_START_TIMEOUT_SECONDS = 15


class PublishPreparationError(RuntimeError):
    pass


class PublishConfirmationError(RuntimeError):
    pass


class PublishAutomationAttentionError(RuntimeError):
    """自动发布遇到登录、验证或无法安全确认的页面状态。"""


@dataclass
class PublishBrowserSession:
    playwright: Playwright
    browser: Browser
    context: BrowserContext
    page: Page
    process: subprocess.Popen
    profile_dir: Path
    job_id: int | None = None
    manual_review: bool = False
    job_pages: dict[int, Page] = field(default_factory=dict)


class XianyuPublishBrowserManager:
    def __init__(self):
        self._sessions: dict[tuple[str, int], PublishBrowserSession] = {}
        self._session_locks: dict[tuple[str, int], Lock] = {}

    @staticmethod
    def _session_key(batch_id: int) -> tuple[str, int]:
        return current_tenant_id(required=False), batch_id

    def has_active_job(self, batch_id: int, job_id: int) -> bool:
        session = self._sessions.get(self._session_key(batch_id))
        return bool(
            session
            and session.job_id == job_id
            and not session.page.is_closed()
            and session.browser.is_connected()
            and session.process.poll() is None
        )

    async def prepare(
        self,
        *,
        batch_id: int,
        job_id: int,
        account_name: str,
        draft: ListingDraft,
        manual_review: bool = True,
    ) -> None:
        image_paths = await _download_draft_images(batch_id, draft)
        session = await self._get_or_create_session(batch_id, account_name)
        page = session.page if manual_review else await session.context.new_page()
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
            session.manual_review = manual_review
            if not manual_review:
                session.job_pages[job_id] = page
            await page.bring_to_front()
        except PublishPreparationError:
            raise
        except Exception as exc:
            raise PublishPreparationError(f"发布页预填失败：{exc}") from exc

    async def auto_publish(
        self, batch_id: int, job_id: int
    ) -> tuple[str | None, str | None]:
        session = self._sessions.get(self._session_key(batch_id))
        page = session.job_pages.get(job_id) if session else None
        if not session or not page or page.is_closed():
            raise PublishAutomationAttentionError("自动发布窗口已关闭")
        if _is_login_url(page.url):
            raise PublishAutomationAttentionError("闲鱼登录状态已失效")

        publish_button = page.get_by_role(
            "button", name=re.compile(r"^发布(?:商品)?$")
        ).last
        try:
            await publish_button.wait_for(state="visible", timeout=15000)
            if await publish_button.is_disabled():
                raise PublishAutomationAttentionError(
                    "发布按钮不可用，请检查草稿必填项"
                )
            await publish_button.click()
            await page.wait_for_timeout(1000)

            confirm_button = page.get_by_role(
                "button", name=re.compile(r"^确认发布$")
            ).last
            if await confirm_button.count() and await confirm_button.is_visible():
                await confirm_button.click()
        except PublishAutomationAttentionError:
            raise
        except Exception as exc:
            raise PublishAutomationAttentionError(
                f"无法安全点击闲鱼发布按钮：{exc}"
            ) from exc

        for _ in range(60):
            if page.is_closed():
                raise PublishAutomationAttentionError("发布窗口已关闭")
            if _is_login_url(page.url):
                raise PublishAutomationAttentionError("闲鱼要求重新登录")
            body_text = await page.locator("body").inner_text(timeout=10000)
            if any(
                marker in body_text
                for marker in (
                    "安全验证",
                    "请完成验证",
                    "验证码",
                    "滑块验证",
                    "账号存在风险",
                    "操作过于频繁",
                )
            ):
                raise PublishAutomationAttentionError(
                    "闲鱼要求人工验证，自动发布已停止"
                )
            try:
                return await self._verify_published_page(page)
            except PublishConfirmationError:
                await sleep(1)
        raise PublishAutomationAttentionError(
            "未在限定时间内检测到发布成功，自动发布已停止"
        )

    async def verify_human_published(
        self, batch_id: int, job_id: int
    ) -> tuple[str | None, str | None]:
        session = self._sessions.get(self._session_key(batch_id))
        if not session or session.job_id != job_id or session.page.is_closed():
            raise PublishConfirmationError("发布窗口已关闭，请重新打开并完成发布")
        return await self._verify_published_page(session.page)

    async def _verify_published_page(
        self, page: Page
    ) -> tuple[str | None, str | None]:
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
        session = self._sessions.get(self._session_key(batch_id))
        if session:
            session.job_id = None

    async def close(self, batch_id: int) -> None:
        session_key = self._session_key(batch_id)
        session = self._sessions.pop(session_key, None)
        self._session_locks.pop(session_key, None)
        if not session:
            return
        with suppress(Exception):
            await session.context.close()
        with suppress(Exception):
            await session.browser.close()
        with suppress(Exception):
            await session.playwright.stop()
        _terminate_process(session.process)
        shutil.rmtree(session.profile_dir, ignore_errors=True)

    async def detach(self, batch_id: int) -> None:
        """停止自动化控制，但保留已交给用户人工审核的浏览器窗口。"""
        session_key = self._session_key(batch_id)
        session = self._sessions.pop(session_key, None)
        self._session_locks.pop(session_key, None)
        if session:
            with suppress(Exception):
                await session.playwright.stop()

    async def close_all(self, *, preserve_manual_review: bool = True) -> None:
        for tenant_id, batch_id in list(self._sessions):
            session = self._sessions.get((tenant_id, batch_id))
            if not session:
                continue
            with tenant_scope(tenant_id):
                if preserve_manual_review and session.manual_review:
                    await self.detach(batch_id)
                else:
                    await self.close(batch_id)

    async def _get_or_create_session(
        self, batch_id: int, account_name: str
    ) -> PublishBrowserSession:
        session_key = self._session_key(batch_id)
        lock = self._session_locks.setdefault(session_key, Lock())
        async with lock:
            return await self._get_or_create_session_locked(
                batch_id, account_name, session_key
            )

    async def _get_or_create_session_locked(
        self,
        batch_id: int,
        account_name: str,
        session_key: tuple[str, int],
    ) -> PublishBrowserSession:
        existing = self._sessions.get(session_key)
        if (
            existing
            and existing.browser.is_connected()
            and not existing.page.is_closed()
            and existing.process.poll() is None
        ):
            return existing
        if existing:
            await self.close(batch_id)

        state_path = _resolve_account_state_path(account_name)
        try:
            async with aiofiles.open(state_path, "r", encoding="utf-8") as file:
                snapshot = json.loads(await file.read())
        except (OSError, json.JSONDecodeError) as exc:
            raise PublishPreparationError(f"无法读取闲鱼账号状态：{account_name}") from exc
        if not isinstance(snapshot, dict):
            raise PublishPreparationError(f"闲鱼账号状态格式无效：{account_name}")

        profile_dir = Path(
            tenant_path(
                f"state/publish_browser_profiles/{batch_id}-{uuid.uuid4().hex}"
            )
        )
        profile_dir.mkdir(parents=True, exist_ok=False)
        try:
            playwright = await async_playwright().start()
        except Exception:
            shutil.rmtree(profile_dir, ignore_errors=True)
            raise
        process: subprocess.Popen | None = None
        try:
            context_options = _default_context_options()
            if any(
                key in snapshot for key in ("env", "headers", "page", "storage")
            ):
                context_options.update(_build_context_overrides(snapshot))
            launch_args = [
                "--disable-dev-shm-usage",
                "--no-sandbox",
                "--no-first-run",
                "--no-default-browser-check",
                "--remote-debugging-address=127.0.0.1",
                "--remote-debugging-port=0",
                f"--user-data-dir={profile_dir}",
            ]
            if context_options.get("user_agent"):
                launch_args.append(f"--user-agent={context_options['user_agent']}")
            if context_options.get("locale"):
                launch_args.append(f"--lang={context_options['locale']}")
            viewport = context_options.get("viewport") or {}
            if viewport.get("width") and viewport.get("height"):
                launch_args.append(
                    f"--window-size={viewport['width']},{viewport['height']}"
                )
            process = _launch_detached_browser(
                _resolve_browser_executable(playwright), launch_args
            )
            devtools_url = await _wait_for_devtools_url(profile_dir, process)
            browser = await playwright.chromium.connect_over_cdp(
                devtools_url, timeout=DEVTOOLS_START_TIMEOUT_SECONDS * 1000
            )
            if not browser.contexts:
                raise PublishPreparationError("无法连接持久化发布浏览器上下文")
            context = browser.contexts[0]
            await _restore_browser_state(context, snapshot)
            headers = _build_extra_headers(snapshot.get("headers"))
            if headers:
                await context.set_extra_http_headers(headers)
            if context_options.get("geolocation"):
                await context.set_geolocation(context_options["geolocation"])
            if context_options.get("permissions"):
                await context.grant_permissions(context_options["permissions"])
            pages = [candidate for candidate in context.pages if not candidate.is_closed()]
            page = pages[0] if pages else await context.new_page()
            if viewport.get("width") and viewport.get("height"):
                await page.set_viewport_size(viewport)
        except Exception:
            try:
                await playwright.stop()
            finally:
                if process is not None:
                    _terminate_process(process)
                shutil.rmtree(profile_dir, ignore_errors=True)
            raise
        session = PublishBrowserSession(
            playwright, browser, context, page, process, profile_dir
        )
        self._sessions[session_key] = session
        return session


def _resolve_browser_executable(playwright: Playwright) -> str:
    configured = os.getenv("PUBLISH_BROWSER_EXECUTABLE_PATH", "").strip()
    candidates = [
        configured,
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        str(
            Path.home()
            / "Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
        ),
        shutil.which("google-chrome") or "",
        shutil.which("google-chrome-stable") or "",
        shutil.which("chromium") or "",
        shutil.which("chromium-browser") or "",
        playwright.chromium.executable_path,
    ]
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            return candidate
    raise PublishPreparationError(
        "未找到可用的 Chrome/Chromium，请设置 PUBLISH_BROWSER_EXECUTABLE_PATH"
    )


def _launch_detached_browser(executable: str, args: list[str]) -> subprocess.Popen:
    kwargs: dict = {
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
        "close_fds": True,
    }
    if os.name == "nt":
        kwargs["creationflags"] = (
            getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
            | getattr(subprocess, "DETACHED_PROCESS", 0)
        )
    else:
        kwargs["start_new_session"] = True
    return subprocess.Popen([executable, *args], **kwargs)


async def _wait_for_devtools_url(
    profile_dir: Path, process: subprocess.Popen
) -> str:
    port_file = profile_dir / "DevToolsActivePort"
    for _ in range(DEVTOOLS_START_TIMEOUT_SECONDS * 10):
        if process.poll() is not None:
            raise PublishPreparationError("发布浏览器启动失败")
        try:
            port = int(port_file.read_text(encoding="utf-8").splitlines()[0])
            return f"http://127.0.0.1:{port}"
        except (OSError, ValueError, IndexError):
            await sleep(0.1)
    raise PublishPreparationError("等待发布浏览器启动超时")


async def _restore_browser_state(
    context: BrowserContext, snapshot: dict
) -> None:
    cookies = snapshot.get("cookies", []) if isinstance(snapshot, dict) else []
    if cookies:
        await context.add_cookies(cookies)
    origins = snapshot.get("origins", []) if isinstance(snapshot, dict) else []
    storage_by_origin = {
        origin.get("origin"): origin.get("localStorage", [])
        for origin in origins
        if origin.get("origin") and origin.get("localStorage")
    }
    if storage_by_origin:
        serialized = json.dumps(storage_by_origin, ensure_ascii=False)
        await context.add_init_script(
            script=f"""
                const storageByOrigin = {serialized};
                for (const item of storageByOrigin[location.origin] || []) {{
                    localStorage.setItem(item.name, item.value);
                }}
            """
        )


def _terminate_process(process: subprocess.Popen) -> None:
    if process.poll() is not None:
        return
    process.terminate()
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=5)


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
