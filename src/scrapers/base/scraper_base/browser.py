"""Browser session management with anti-bot mitigations.

Provides a Playwright-based browser session with:
- Session pool for rotating contexts
- Random user-agent rotation
- Configurable delays between requests
- Page scrolling for lazy-loaded content
- Image stabilization (wait for images to finish loading)

Enhanced with:
- ``BrowserManager`` — configurable browser launch (Playwright Chromium,
  local Chrome, persistent context, incognito, randomized fingerprints)
- ``AntiBotManager`` integration for stealth injection and human behaviour
- ``SessionManager`` integration for persistent cookie management
"""
import asyncio
import os
import random
import logging
from typing import Optional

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

try:
    from .antibot_manager import _BASE_STEALTH_JS as STEALTH_INIT_SCRIPT
except ImportError:
    STEALTH_INIT_SCRIPT = ""


# ---------------------------------------------------------------------------
# Fingerprint randomization pools
# ---------------------------------------------------------------------------

_VIEWPORT_POOL = [
    {"width": 1366, "height": 768},
    {"width": 1440, "height": 900},
    {"width": 1536, "height": 864},
    {"width": 1920, "height": 1080},
    {"width": 1280, "height": 800},
    {"width": 1600, "height": 900},
    {"width": 1280, "height": 720},
    {"width": 1360, "height": 768},
    {"width": 1680, "height": 1050},
]

_TIMEZONE_POOL = [
    "America/New_York",
    "America/Chicago",
    "America/Denver",
    "America/Los_Angeles",
    "Europe/London",
    "Europe/Paris",
    "Europe/Berlin",
    "Europe/Madrid",
    "Asia/Tokyo",
    "Asia/Shanghai",
]

_LOCALE_POOL = [
    "en-US",
    "en-GB",
    "es-ES",
    "fr-FR",
    "de-DE",
    "it-IT",
    "pt-BR",
    "ja-JP",
]

_COLOR_SCHEME_POOL = [
    "light",
    "dark",
    "no-preference",
]

_DEVICE_SCALE_POOL = [1.0, 1.25, 1.5, 2.0]

_LANGUAGE_HEADER_POOL = [
    "en-US,en;q=0.9",
    "en-US,en;q=0.9,es;q=0.8",
    "en-GB,en;q=0.9",
    "en-US,en;q=0.9,fr;q=0.8",
    "es-ES,es;q=0.9,en;q=0.8",
    "de-DE,de;q=0.9,en;q=0.8",
]


# ---------------------------------------------------------------------------
# BrowserManager — configurable browser launch
# ---------------------------------------------------------------------------

class BrowserManager:
    """Configures browser launch parameters and fingerprint randomization.

    ``BrowserManager`` is a companion to ``BrowserSession`` that controls
    *how* the browser is launched and *what* fingerprint each context gets.
    When ``BrowserSession`` is created without a ``BrowserManager``, it
    behaves identically to the original implementation.

    Parameters
    ----------
    launch_mode:
        ``"playwright"`` (default) uses bundled Playwright Chromium.
        ``"local_chrome"`` uses locally installed Chrome via ``channel="chrome"``.
    chrome_path:
        Custom path to the Chrome executable (overrides ``launch_mode``).
    persistent_context:
        When ``True``, uses ``launch_persistent_context`` for cross-run
        cookie/localStorage persistence.
    persistent_context_dir:
        Directory for persistent context user data.
    incognito:
        Launch with ``--incognito`` argument.
    randomize_viewport:
        Randomly select viewport size from pool on each context.
    randomize_timezone:
        Randomly select timezone on each context.
    randomize_locale:
        Randomly select locale on each context.
    randomize_user_agent:
        Randomly select user-agent on each context (existing behavior).
    randomize_device_scale:
        Randomly select device scale factor on each context.
    randomize_color_scheme:
        Randomly select color scheme preference on each context.
    randomize_language_headers:
        Randomly select Accept-Language headers on each context.
    extra_launch_args:
        Additional Chromium launch arguments.
    """

    def __init__(
        self,
        launch_mode: str = "playwright",
        chrome_path: str = "",
        persistent_context: bool = False,
        persistent_context_dir: str = ".browser-data",
        incognito: bool = False,
        randomize_viewport: bool = True,
        randomize_timezone: bool = False,
        randomize_locale: bool = False,
        randomize_user_agent: bool = True,
        randomize_device_scale: bool = False,
        randomize_color_scheme: bool = False,
        randomize_language_headers: bool = False,
        extra_launch_args: Optional[list[str]] = None,
    ):
        self.launch_mode = launch_mode.lower()
        self.chrome_path = chrome_path
        self.persistent_context = persistent_context
        self.persistent_context_dir = persistent_context_dir
        self.incognito = incognito
        self.randomize_viewport = randomize_viewport
        self.randomize_timezone = randomize_timezone
        self.randomize_locale = randomize_locale
        self.randomize_user_agent = randomize_user_agent
        self.randomize_device_scale = randomize_device_scale
        self.randomize_color_scheme = randomize_color_scheme
        self.randomize_language_headers = randomize_language_headers
        self.extra_launch_args = extra_launch_args or []

    def get_launch_kwargs(self, headless: bool) -> dict:
        """Build kwargs for ``playwright.chromium.launch()``.

        Returns a dict suitable for unpacking into ``chromium.launch(**kwargs)``.
        """
        args = [
            "--no-sandbox",
            "--disable-dev-shm-usage",
            "--disable-features=IsolateOrigins,site-per-process",
            "--disable-web-security",
        ]
        if self.incognito:
            args.append("--incognito")
        args.extend(self.extra_launch_args)

        kwargs: dict = {
            "headless": headless,
            "args": args,
            "ignore_default_args": ["--enable-automation"],
        }

        # Local Chrome via channel
        if self.chrome_path:
            kwargs["executable_path"] = self.chrome_path
        elif self.launch_mode == "local_chrome":
            kwargs["channel"] = "chrome"

        return kwargs

    def get_context_kwargs(
        self,
        *,
        base_locale: str = "en-US",
        base_timezone: str = "America/New_York",
    ) -> dict:
        """Build kwargs for ``browser.new_context()`` with fingerprint randomization.

        Parameters that are not randomized fall back to the provided base values,
        which are the same defaults as the original ``BrowserSession``.
        """
        kwargs: dict = {
            "java_script_enabled": True,
            "ignore_https_errors": True,
        }

        # User agent
        if self.randomize_user_agent:
            ua = random.choice(USER_AGENTS)
        else:
            ua = USER_AGENTS[0]
        kwargs["user_agent"] = ua

        # Viewport
        if self.randomize_viewport:
            base = random.choice(_VIEWPORT_POOL)
            kwargs["viewport"] = {
                "width": base["width"] + random.randint(-20, 20),
                "height": base["height"] + random.randint(-10, 10),
            }
        else:
            kwargs["viewport"] = {"width": 1280 + random.randint(0, 100), "height": 800 + random.randint(0, 50)}

        # Locale
        kwargs["locale"] = random.choice(_LOCALE_POOL) if self.randomize_locale else base_locale

        # Timezone
        kwargs["timezone_id"] = random.choice(_TIMEZONE_POOL) if self.randomize_timezone else base_timezone

        # Device scale factor
        if self.randomize_device_scale:
            kwargs["device_scale_factor"] = random.choice(_DEVICE_SCALE_POOL)

        # Color scheme
        if self.randomize_color_scheme:
            kwargs["color_scheme"] = random.choice(_COLOR_SCHEME_POOL)

        # Language and Sec-Fetch/Sec-Ch-Ua headers (extra_http_headers)
        headers = {}
        if self.randomize_language_headers:
            headers["Accept-Language"] = random.choice(_LANGUAGE_HEADER_POOL)
        else:
            headers["Accept-Language"] = "en-US,en;q=0.9"
            
        headers["Sec-Fetch-Dest"] = "document"
        headers["Sec-Fetch-Mode"] = "navigate"
        headers["Sec-Fetch-Site"] = "none"
        headers["Sec-Fetch-User"] = "?1"
        headers["Upgrade-Insecure-Requests"] = "1"
        
        # Add basic client hints (assumes Chrome/Chromium from UA pool)
        if "Chrome/128" in kwargs.get("user_agent", ""):
            headers["Sec-CH-UA"] = '"Chromium";v="128", "Not;A=Brand";v="24", "Google Chrome";v="128"'
        elif "Chrome/127" in kwargs.get("user_agent", ""):
            headers["Sec-CH-UA"] = '"Not/A)Brand";v="8", "Chromium";v="127", "Google Chrome";v="127"'
        
        headers["Sec-CH-UA-Mobile"] = "?0"
        if "Windows" in kwargs.get("user_agent", ""):
            headers["Sec-CH-UA-Platform"] = '"Windows"'
        elif "Mac" in kwargs.get("user_agent", ""):
            headers["Sec-CH-UA-Platform"] = '"macOS"'
        elif "Linux" in kwargs.get("user_agent", ""):
            headers["Sec-CH-UA-Platform"] = '"Linux"'
            
        kwargs["extra_http_headers"] = headers

        return kwargs


# ---------------------------------------------------------------------------
# BrowserSession — enhanced with optional BrowserManager integration
# ---------------------------------------------------------------------------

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
        storage_state_path: str = "",
        locale: str = "en-US",
        timezone_id: str = "America/New_York",
        # --- New optional parameter (backward-compatible) ---
        browser_manager: Optional[BrowserManager] = None,
        antibot_manager: Optional["_AntiBotManagerType"] = None,
        session_manager: Optional["_SessionManagerType"] = None,
    ):
        self._min_delay = min_delay
        self._max_delay = max_delay
        self._pool_size = session_pool_size
        self._max_usage = session_max_usage
        self._max_scroll_rounds = max_scroll_rounds
        self._stabilization_rounds = image_stabilization_rounds
        self._headless = headless
        self._storage_state_path = storage_state_path
        self._locale = locale
        self._timezone_id = timezone_id
        self._browser_manager = browser_manager
        self._antibot_manager = antibot_manager
        self._session_manager = session_manager
        self._browser: Optional[Browser] = None
        self._playwright: Optional[Playwright] = None
        self._contexts: list[BrowserContext] = []
        self._context_usage: list[int] = []
        self._current_context_idx = 0

    async def __aenter__(self) -> "BrowserSession":
        logger.info('Entering __aenter__')
        self._playwright = await async_playwright().start()
        logger.info('playwright started')

        if self._browser_manager:
            launch_kwargs = self._browser_manager.get_launch_kwargs(self._headless)
        else:
            # Legacy launch — identical to original implementation
            launch_kwargs = {
                "headless": self._headless,
                "args": [
                    "--no-sandbox",
                    "--disable-dev-shm-usage",
                    "--disable-features=IsolateOrigins,site-per-process",
                    "--disable-web-security",
                ],
                "ignore_default_args": ["--enable-automation"],
            }

        self._browser = await self._playwright.chromium.launch(**launch_kwargs)
        logger.info('browser launched')

        # Create initial session pool
        for _ in range(self._pool_size):
            ctx = await self._create_context()
            logger.info('context %s created', ctx)
            self._contexts.append(ctx)
            self._context_usage.append(0)
        return self

    async def __aexit__(self, *args) -> None:
        for idx, ctx in enumerate(self._contexts):
            try:
                # Save session state if session manager is active
                if self._session_manager:
                    portal_id = self._storage_state_path.replace(".sessions/", "").replace("_state.json", "")
                    if portal_id:
                        await self._session_manager.save(portal_id, ctx, slot=idx)
                elif self._storage_state_path:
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
        if self._browser_manager:
            context_kwargs = self._browser_manager.get_context_kwargs(
                base_locale=self._locale,
                base_timezone=self._timezone_id,
            )
        else:
            # Legacy context creation — identical to original
            context_kwargs = {
                "viewport": {"width": 1280 + random.randint(0, 100), "height": 800 + random.randint(0, 50)},
                "locale": self._locale,
                "timezone_id": self._timezone_id,
                "java_script_enabled": True,
                "ignore_https_errors": True,
            }

        # Storage state: try session manager first, then legacy path
        storage_path = None
        if self._session_manager:
            portal_id = self._storage_state_path.replace(".sessions/", "").replace("_state.json", "")
            storage_path = self._session_manager.get_storage_state(portal_id) if portal_id else None
        elif self._storage_state_path and os.path.exists(self._storage_state_path):
            storage_path = self._storage_state_path

        if storage_path:
            try:
                context_kwargs["storage_state"] = storage_path
            except Exception as e:
                logger.warning("Failed to load storage state from %s: %s", storage_path, e)

        ctx = await self._browser.new_context(**context_kwargs)

        # Stealth injection: use AntiBotManager if available, else legacy script
        if self._antibot_manager:
            stealth_script = self._antibot_manager.get_stealth_script()
            await ctx.add_init_script(stealth_script)
        else:
            await ctx.add_init_script(STEALTH_INIT_SCRIPT)

        return ctx

    async def _get_context(self) -> BrowserContext:
        """Get next context from pool, rotating if usage exceeded."""
        ctx = self._contexts[self._current_context_idx]
        self._context_usage[self._current_context_idx] += 1

        if self._context_usage[self._current_context_idx] >= self._max_usage:
            # Rotate: close old context, create new one
            try:
                if self._session_manager:
                    portal_id = self._storage_state_path.replace(".sessions/", "").replace("_state.json", "")
                    if portal_id:
                        await self._session_manager.save(portal_id, ctx, slot=self._current_context_idx)
                elif self._storage_state_path:
                    os.makedirs(os.path.dirname(os.path.abspath(self._storage_state_path)), exist_ok=True)
                    await ctx.storage_state(path=self._storage_state_path)
                await ctx.close()
            except Exception:
                pass
            new_ctx = await self._create_context()
            logger.info('context %s created', ctx)
            self._contexts[self._current_context_idx] = new_ctx
            self._context_usage[self._current_context_idx] = 1
            ctx = new_ctx

        self._current_context_idx = (self._current_context_idx + 1) % self._pool_size
        return ctx

    async def get_page(self, url: str, wait_until: str = "domcontentloaded") -> tuple[Page, Optional[any]]:
        """Navigate to URL with anti-bot delays and return the page and response.
        
        Returns a tuple of (Page, Response).
        """
        await asyncio.sleep(random.uniform(self._min_delay, self._max_delay))
        ctx = await self._get_context()
        page = await ctx.new_page()
        response = None
        
        # Diagnostic logging of request
        page.on("request", lambda request: logger.debug(
            f"Network Request: {request.method} {request.url} "
            f"(Headers: {request.headers})"
        ))
        page.on("response", lambda resp: logger.debug(
            f"Network Response: {resp.status} {resp.url} "
            f"(Headers: {resp.headers})"
        ))
        
        try:
            response = await page.goto(url, wait_until=wait_until, timeout=60_000)
            
            # Additional wait for dynamic content to start rendering
            await asyncio.sleep(random.uniform(0.5, 1.5))
            
            if response:
                logger.info(
                    "Navigation Response: %s %s. Redirect chain: %s",
                    response.status, url, 
                    [r.url for r in response.request.redirected_from] if response.request.redirected_from else "None"
                )
        except Exception as e:
            logger.warning("Navigation failed for %s: %s", url, e)
            raise
        return page, response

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

            # Scroll down progressively with human-like variability
            if self._antibot_manager:
                await self._antibot_manager.simulate_scroll(page, direction="down")
            else:
                # Legacy scroll behaviour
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


# Type stubs for optional dependencies (avoids circular imports)
try:
    from .antibot_manager import AntiBotManager as _AntiBotManagerType
except ImportError:
    _AntiBotManagerType = type(None)  # type: ignore[misc,assignment]

try:
    from .session_manager import SessionManager as _SessionManagerType
except ImportError:
    _SessionManagerType = type(None)  # type: ignore[misc,assignment]
