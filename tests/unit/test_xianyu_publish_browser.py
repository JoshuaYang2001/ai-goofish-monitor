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
