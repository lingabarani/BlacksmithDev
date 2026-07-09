import asyncio
import random
from typing import Optional
from playwright.async_api import async_playwright, Browser, Page

USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
]


class BrowserSession:
    """Manages a single Playwright browser session with anti-bot mitigations."""

    def __init__(self, min_delay: float = 1.0, max_delay: float = 3.0):
        self._min_delay = min_delay
        self._max_delay = max_delay
        self._browser: Optional[Browser] = None
        self._playwright = None

    async def __aenter__(self) -> "BrowserSession":
        self._playwright = await async_playwright().start()
        self._browser = await self._playwright.chromium.launch(headless=True)
        return self

    async def __aexit__(self, *args) -> None:
        if self._browser:
            await self._browser.close()
        if self._playwright:
            await self._playwright.stop()

    async def get_page(self, url: str) -> Page:
        """Navigate to URL with a random user agent and polite delay."""
        context = await self._browser.new_context(
            user_agent=random.choice(USER_AGENTS),
            viewport={"width": 1280, "height": 800},
        )
        page = await context.new_page()
        await asyncio.sleep(random.uniform(self._min_delay, self._max_delay))
        await page.goto(url, wait_until="domcontentloaded", timeout=30_000)
        return page
