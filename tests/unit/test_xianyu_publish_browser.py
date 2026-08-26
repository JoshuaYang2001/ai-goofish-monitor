import asyncio

from src.infrastructure.external.xianyu_publish_browser import (
    PublishBrowserSession,
    XianyuPublishBrowserManager,
)


class FakePlaywright:
    def __init__(self):
        self.stop_calls = 0

    async def stop(self):
        self.stop_calls += 1


class FakeBrowser:
    def __init__(self):
        self.close_calls = 0

    def is_connected(self):
        return True

    async def close(self):
        self.close_calls += 1


class FakeContext:
    def __init__(self):
        self.close_calls = 0

    async def close(self):
        self.close_calls += 1


class FakePage:
    def is_closed(self):
        return False


class FakeProcess:
    def poll(self):
        return None


class FakeButton:
    def __init__(self, page, *, exists=True):
        self.page = page
        self.exists = exists
        self.clicks = 0

    @property
    def last(self):
        return self

    async def wait_for(self, **kwargs):
        return None

    async def is_disabled(self):
        return False

    async def click(self):
        self.clicks += 1
        self.page.url = "https://www.goofish.com/item?id=88001"

    async def count(self):
        return int(self.exists)

    async def is_visible(self):
        return self.exists


class FakeBody:
    async def inner_text(self, **kwargs):
        return "发布成功"


class AutoPublishPage:
    def __init__(self):
        self.url = "https://www.goofish.com/publish"
        self.publish_button = FakeButton(self)

    def is_closed(self):
        return False

    def get_by_role(self, role, name):
        if "确认发布" in name.pattern:
            return FakeButton(self, exists=False)
        return self.publish_button

    async def wait_for_timeout(self, milliseconds):
        return None

    def locator(self, selector):
        assert selector == "body"
        return FakeBody()


def test_close_all_detaches_manual_review_session_without_closing_window(tmp_path):
    manager = XianyuPublishBrowserManager()
    playwright = FakePlaywright()
    browser = FakeBrowser()
    context = FakeContext()
    manager._sessions[("default", 1)] = PublishBrowserSession(
        playwright=playwright,
        browser=browser,
        context=context,
        page=FakePage(),
        process=FakeProcess(),
        profile_dir=tmp_path,
        job_id=10,
        manual_review=True,
    )

    asyncio.run(manager.close_all())

    assert playwright.stop_calls == 1
    assert browser.close_calls == 0
    assert context.close_calls == 0
    assert manager._sessions == {}


def test_auto_publish_clicks_once_and_verifies_success(tmp_path):
    manager = XianyuPublishBrowserManager()
    page = AutoPublishPage()
    manager._sessions[("default", 2)] = PublishBrowserSession(
        playwright=FakePlaywright(),
        browser=FakeBrowser(),
        context=FakeContext(),
        page=page,
        process=FakeProcess(),
        profile_dir=tmp_path,
        job_id=20,
        manual_review=False,
        job_pages={20: page},
    )

    published_url, item_id = asyncio.run(manager.auto_publish(2, 20))

    assert page.publish_button.clicks == 1
    assert published_url == "https://www.goofish.com/item?id=88001"
    assert item_id == "88001"
