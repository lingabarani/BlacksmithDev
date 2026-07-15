"""Browser session management with anti-bot mitigations.

Provides a Playwright-based browser session with:
- Session pool for rotating contexts
- Random user-agent rotation
- Configurable delays between requests
- Page scrolling for lazy-loaded content
- Image stabilization (wait for images to finish loading)
"""
import asyncio
import os
import random
import logging
from typing import Optional

from .proxy_manager import ProxyManager

from playwright.async_api import (
    async_playwright,
    Browser,
    BrowserContext,
    Page,
    Playwright,
)

logger = logging.getLogger(__name__)

USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36",
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/127.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Safari/605.1.15",
]

STEALTH_INIT_SCRIPT = """
(() => {
    // 1. Mask webdriver
    Object.defineProperty(navigator, 'webdriver', { get: () => undefined });

    // 2. Mock plugins and languages
    Object.defineProperty(navigator, 'plugins', {
        get: () => [
            { name: 'Chrome PDF Plugin', filename: 'internal-pdf-viewer', description: 'Portable Document Format' },
            { name: 'Chrome PDF Viewer', filename: 'mhjfbmdgcfjbbpaeojofohoefgiehjai', description: '' },
            { name: 'Native Client', filename: 'internal-nacl-plugin', description: '' }
        ],
    });
    Object.defineProperty(navigator, 'languages', { get: () => ['en-US', 'en', 'es'] });

    // 3. Realistic WebGL vendor/renderer
    const getParameter = WebGLRenderingContext.prototype.getParameter;
    WebGLRenderingContext.prototype.getParameter = function(parameter) {
        if (parameter === 37445) return 'Intel Inc.'; // UNMASKED_VENDOR_WEBGL
        if (parameter === 37446) return 'Intel Iris OpenGL Engine'; // UNMASKED_RENDERER_WEBGL
        return getParameter.apply(this, arguments);
    };

    // 4. Permissions check bypass
    const originalQuery = window.navigator.permissions && window.navigator.permissions.query;
    if (originalQuery) {
        window.navigator.permissions.query = (parameters) => (
            parameters.name === 'notifications' ?
                Promise.resolve({ state: Notification.permission }) :
                originalQuery(parameters)
        );
    }
})();
"""


class BrowserSession:
    """Manages Playwright browser sessions with anti-bot mitigations."""

    def __init__(
        self,
        min_delay: float = 1.0,
        max_delay: float = 3.0,
        session_pool_size: int = 4,
        session_max_usage: int = 20,
        max_scroll_rounds: int = 15,
        image_stabilization_rounds: int = 5,
        headless: bool = True,
        proxy_manager: Optional[ProxyManager] = None,
        storage_state_path: str = "",
        locale: str = "en-US",
        timezone_id: str = "America/New_York",
    ):
        self._min_delay = min_delay
        self._max_delay = max_delay
        self._pool_size = session_pool_size
        self._max_usage = session_max_usage
        self._max_scroll_rounds = max_scroll_rounds
        self._stabilization_rounds = image_stabilization_rounds
        self._headless = headless
        self._proxy_manager = proxy_manager
        self._storage_state_path = storage_state_path
        self._locale = locale
        self._timezone_id = timezone_id
        self._browser: Optional[Browser] = None
        self._playwright: Optional[Playwright] = None
        self._contexts: list[BrowserContext] = []
        self._context_usage: list[int] = []
        self._current_context_idx = 0

    async def __aenter__(self) -> "BrowserSession":
        self._playwright = await async_playwright().start()
        self._browser = await self._playwright.chromium.launch(
            headless=self._headless,
            args=[
                "--disable-blink-features=AutomationControlled",
                "--no-sandbox",
                "--disable-dev-shm-usage",
                "--disable-http2",
                "--disable-features=IsolateOrigins,site-per-process",
                "--disable-web-security",
            ],
        )
        # Create initial session pool
        for _ in range(self._pool_size):
            ctx = await self._create_context()
            self._contexts.append(ctx)
            self._context_usage.append(0)
        return self

    async def __aexit__(self, *args) -> None:
        for ctx in self._contexts:
            try:
                if self._storage_state_path:
                    os.makedirs(os.path.dirname(os.path.abspath(self._storage_state_path)), exist_ok=True)
                    await ctx.storage_state(path=self._storage_state_path)
                await ctx.close()
            except Exception:
                pass
        if self._browser:
            await self._browser.close()
        if self._playwright:
            await self._playwright.stop()

    async def _create_context(self) -> BrowserContext:
        """Create a new browser context with randomized fingerprint and anti-bot stealth."""
        context_kwargs = {
            "user_agent": random.choice(USER_AGENTS),
            "viewport": {"width": 1280 + random.randint(0, 100), "height": 800 + random.randint(0, 50)},
            "locale": self._locale,
            "timezone_id": self._timezone_id,
            "java_script_enabled": True,
            "ignore_https_errors": True,
        }
        if self._storage_state_path and os.path.exists(self._storage_state_path):
            try:
                context_kwargs["storage_state"] = self._storage_state_path
            except Exception as e:
                logger.warning("Failed to load storage state from %s: %s", self._storage_state_path, e)

        if self._proxy_manager and self._proxy_manager.has_proxies:
            proxy_dict = self._proxy_manager.get_playwright_proxy()
            if proxy_dict:
                context_kwargs["proxy"] = proxy_dict

        ctx = await self._browser.new_context(**context_kwargs)
        await ctx.add_init_script(STEALTH_INIT_SCRIPT)
        return ctx

    async def _get_context(self) -> BrowserContext:
        """Get next context from pool, rotating if usage exceeded."""
        ctx = self._contexts[self._current_context_idx]
        self._context_usage[self._current_context_idx] += 1

        if self._context_usage[self._current_context_idx] >= self._max_usage:
            # Rotate: close old context, create new one
            try:
                if self._storage_state_path:
                    os.makedirs(os.path.dirname(os.path.abspath(self._storage_state_path)), exist_ok=True)
                    await ctx.storage_state(path=self._storage_state_path)
                await ctx.close()
            except Exception:
                pass
            new_ctx = await self._create_context()
            self._contexts[self._current_context_idx] = new_ctx
            self._context_usage[self._current_context_idx] = 1
            ctx = new_ctx

        self._current_context_idx = (self._current_context_idx + 1) % self._pool_size
        return ctx

    async def get_page(self, url: str, wait_until: str = "domcontentloaded") -> Page:
        """Navigate to URL with anti-bot delays and return the page."""
        await asyncio.sleep(random.uniform(self._min_delay, self._max_delay))
        ctx = await self._get_context()
        page = await ctx.new_page()
        try:
            await page.goto(url, wait_until=wait_until, timeout=60_000)
            # Additional wait for dynamic content to start rendering
            await asyncio.sleep(random.uniform(0.5, 1.5))
        except Exception as e:
            logger.warning("Navigation failed for %s: %s", url, e)
            raise
        return page

    async def scroll_and_collect_images(
        self,
        page: Page,
        selectors: list[str],
        max_images: int = 300,
    ) -> list[dict]:
        """Scroll page and collect image elements matching selectors.

        Handles lazy-loaded images by:
        1. Scrolling incrementally to trigger lazy loading
        2. Waiting for network to settle after each scroll
        3. Extracting URLs from src, srcset, data-src, data-lazy-src
        4. Filtering out data URIs, placeholders, and tiny tracking pixels
        5. Stabilizing when no new images appear for N rounds

        Returns list of dicts with: image_url, alt_text, product_url, page_url.
        """
        collected: list[dict] = []
        seen_urls: set[str] = set()
        page_url = page.url
        prev_count_at_round: dict[int, int] = {}

        # Initial wait for page to settle and images to start loading
        await asyncio.sleep(random.uniform(1.0, 2.0))
        try:
            await page.wait_for_load_state("networkidle", timeout=10_000)
        except Exception:
            pass

        for round_num in range(self._max_scroll_rounds):
            prev_count_at_round[round_num] = len(collected)

            # Extract images using JavaScript for more reliable access to all attributes
            # This is critical for lazy-loaded images (ASOS, Revolve, etc.)
            new_images = await self._extract_images_js(page, selectors, seen_urls, page_url)

            for img_data in new_images:
                if len(collected) >= max_images:
                    return collected
                seen_urls.add(img_data["image_url"])
                collected.append(img_data)

            if len(collected) >= max_images:
                return collected

            # Scroll down progressively with human-like variability and mouse movement
            scroll_multiplier = random.uniform(0.65, 0.90)
            await page.evaluate(f"window.scrollBy(0, window.innerHeight * {scroll_multiplier})")
            try:
                # Simulate natural mouse movement across viewport
                mouse_x = random.randint(100, 1100)
                mouse_y = random.randint(100, 700)
                await page.mouse.move(mouse_x, mouse_y, steps=random.randint(3, 8))
            except Exception:
                pass

            # Wait for lazy-loaded content to render with realistic micro-pauses
            await asyncio.sleep(random.uniform(1.0, 2.2))

            # Try to wait for network idle (images loading)
            try:
                await page.wait_for_load_state("networkidle", timeout=5_000)
            except Exception:
                pass

            # Stabilization check: if no new images for N consecutive rounds, stop
            if round_num >= self._stabilization_rounds:
                rounds_to_check = min(self._stabilization_rounds, round_num)
                stable = True
                for i in range(rounds_to_check):
                    check_round = round_num - i
                    if check_round in prev_count_at_round:
                        if prev_count_at_round[check_round] < len(collected):
                            stable = False
                            break
                if stable and len(collected) > 0:
                    break

        return collected

    async def _extract_images_js(
        self,
        page: Page,
        selectors: list[str],
        seen_urls: set[str],
        page_url: str,
    ) -> list[dict]:
        """Extract image URLs using JavaScript evaluation for reliable lazy-load handling.

        This approach gets all possible image source attributes including:
        - src, srcset, data-src, data-lazy-src, data-original
        - Handles srcset parsing to get the best quality URL
        - Filters out data URIs, placeholders, tiny images
        """
        # Build a combined selector string
        selector_str = ", ".join(selectors)

        try:
            results = await page.evaluate(r"""(selectorStr) => {
                const images = [];
                const seen = new Set();

                // Try each selector to find image elements
                const selectors = selectorStr.split(', ');
                const allElements = new Set();

                for (const selector of selectors) {
                    try {
                        const elements = document.querySelectorAll(selector.trim());
                        elements.forEach(el => allElements.add(el));
                    } catch (e) {}
                }

                for (const el of allElements) {
                    // Get all possible image URL sources
                    const src = el.getAttribute('src') || '';
                    const srcset = el.getAttribute('srcset') || '';
                    const dataSrc = el.getAttribute('data-src') || '';
                    const dataLazySrc = el.getAttribute('data-lazy-src') || '';
                    const dataOriginal = el.getAttribute('data-original') || '';
                    const dataHiRes = el.getAttribute('data-hi-res') || '';
                    const alt = el.getAttribute('alt') || '';

                    // Priority order for URL extraction
                    let imageUrl = '';

                    // 1. Try srcset first (highest quality)
                    if (srcset && !srcset.startsWith('data:')) {
                        const parts = srcset.split(',').map(s => s.trim());
                        // Get the largest image from srcset
                        let bestUrl = '';
                        let bestWidth = 0;
                        for (const part of parts) {
                            const pieces = part.split(/\s+/);
                            const url = pieces[0];
                            const descriptor = pieces[1] || '';
                            const width = parseInt(descriptor) || 0;
                            if (url && !url.startsWith('data:') && width >= bestWidth) {
                                bestWidth = width;
                                bestUrl = url;
                            }
                        }
                        if (bestUrl) imageUrl = bestUrl;
                        else if (parts.length > 0) {
                            const lastUrl = parts[parts.length - 1].split(/\s+/)[0];
                            if (lastUrl && !lastUrl.startsWith('data:')) imageUrl = lastUrl;
                        }
                    }

                    // 2. Try data-src (lazy-loaded)
                    if (!imageUrl && dataSrc && !dataSrc.startsWith('data:')) {
                        imageUrl = dataSrc;
                    }

                    // 3. Try data-lazy-src
                    if (!imageUrl && dataLazySrc && !dataLazySrc.startsWith('data:')) {
                        imageUrl = dataLazySrc;
                    }

                    // 4. Try data-original
                    if (!imageUrl && dataOriginal && !dataOriginal.startsWith('data:')) {
                        imageUrl = dataOriginal;
                    }

                    // 5. Try data-hi-res
                    if (!imageUrl && dataHiRes && !dataHiRes.startsWith('data:')) {
                        imageUrl = dataHiRes;
                    }

                    // 6. Fall back to src (skip data URIs and tiny placeholders)
                    if (!imageUrl && src && !src.startsWith('data:')) {
                        imageUrl = src;
                    }

                    if (!imageUrl) continue;

                    // Make absolute URL
                    try {
                        imageUrl = new URL(imageUrl, document.baseURI).href;
                    } catch (e) {
                        continue;
                    }

                    // Skip duplicates
                    if (seen.has(imageUrl)) continue;

                    // Skip known placeholder/tracking patterns
                    const lower = imageUrl.toLowerCase();
                    if (lower.includes('pixel') || lower.includes('spacer') ||
                        lower.includes('blank') || lower.includes('placeholder') ||
                        lower.includes('1x1') || lower.includes('tracking') ||
                        lower.includes('.gif') || lower.includes('.svg') ||
                        lower.includes('data:image')) {
                        continue;
                    }

                    seen.add(imageUrl);

                    // Get parent product link
                    let productUrl = '';
                    try {
                        const anchor = el.closest('a');
                        if (anchor) productUrl = anchor.href;
                    } catch (e) {}

                    images.push({
                        image_url: imageUrl,
                        alt_text: alt,
                        product_url: productUrl,
                    });
                }

                return images;
            }""", selector_str)

            # Filter results against already-seen URLs
            new_images = []
            for img in results:
                url = img["image_url"]
                if url in seen_urls:
                    continue
                # Additional Python-side validation
                if not url or url.startswith("data:"):
                    continue
                # Make absolute if needed (backup)
                if url.startswith("//"):
                    url = "https:" + url
                elif url.startswith("/"):
                    from urllib.parse import urlparse
                    parsed = urlparse(page_url)
                    url = f"{parsed.scheme}://{parsed.netloc}{url}"
                img["image_url"] = url
                img["page_url"] = page_url
                new_images.append(img)

            return new_images

        except Exception as e:
            logger.warning("JS image extraction failed for %s: %s", page_url, e)
            return []

    async def get_page_content(self, page: Page) -> str:
        """Get full page HTML content."""
        return await page.content()

    async def close_page(self, page: Page) -> None:
        """Close a page to free resources."""
        try:
            await page.close()
        except Exception:
            pass
