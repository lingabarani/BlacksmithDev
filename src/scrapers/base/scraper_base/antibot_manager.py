"""Anti-bot stealth injection and human-behaviour simulation.

``AntiBotManager`` provides two capabilities:

1. **Stealth script generation** — a comprehensive JavaScript init script
   injected into every Playwright browser context to mask automation
   fingerprints (webdriver, canvas, audio, WebGL, screen, permissions, etc.).

2. **Human-behaviour simulation** — async helpers that simulate realistic
   mouse movement, scrolling, typing, and clicking with natural timing
   variation.

All features are opt-in via ``BlacksmithConfig.use_stealth`` and
``BlacksmithConfig.use_human_behavior``.

Design notes
------------
* The stealth script extends (not replaces) the original
  ``STEALTH_INIT_SCRIPT`` that was embedded in ``browser.py``.
* Challenge-detection helpers complement ``blocked_page_classifier.py``
  by testing the live DOM for vendor-specific markers.
* Human-behaviour methods accept a Playwright ``Page`` object and are
  designed to be called from ``BrowserSession`` scroll/navigate methods.
"""
from __future__ import annotations

import asyncio
import logging
import math
import random
from typing import Optional

from playwright.async_api import Page

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Stealth JavaScript — comprehensive fingerprint masking
# ---------------------------------------------------------------------------

# Base stealth (preserved from original STEALTH_INIT_SCRIPT in browser.py)
_BASE_STEALTH_JS = r"""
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

# Enhanced stealth — canvas, audio, screen, hardware, chrome runtime
_ENHANCED_STEALTH_JS = r"""
(() => {
    // --- Canvas fingerprint noise ---
    const _origToDataURL = HTMLCanvasElement.prototype.toDataURL;
    HTMLCanvasElement.prototype.toDataURL = function(type) {
        const ctx = this.getContext('2d');
        if (ctx) {
            try {
                const imgData = ctx.getImageData(0, 0, Math.min(this.width, 16), Math.min(this.height, 16));
                for (let i = 0; i < imgData.data.length; i += 4) {
                    imgData.data[i] = imgData.data[i] ^ (Math.random() > 0.5 ? 1 : 0);
                }
                ctx.putImageData(imgData, 0, 0);
            } catch(e) {}
        }
        return _origToDataURL.apply(this, arguments);
    };

    const _origToBlob = HTMLCanvasElement.prototype.toBlob;
    if (_origToBlob) {
        HTMLCanvasElement.prototype.toBlob = function(callback, type, quality) {
            const ctx = this.getContext('2d');
            if (ctx) {
                try {
                    const imgData = ctx.getImageData(0, 0, Math.min(this.width, 16), Math.min(this.height, 16));
                    for (let i = 0; i < imgData.data.length; i += 4) {
                        imgData.data[i] = imgData.data[i] ^ (Math.random() > 0.5 ? 1 : 0);
                    }
                    ctx.putImageData(imgData, 0, 0);
                } catch(e) {}
            }
            return _origToBlob.apply(this, arguments);
        };
    }

    // --- AudioContext fingerprint protection ---
    try {
        const origGetChannelData = AudioBuffer.prototype.getChannelData;
        AudioBuffer.prototype.getChannelData = function(channel) {
            const data = origGetChannelData.apply(this, arguments);
            if (data.length > 0) {
                for (let i = 0; i < Math.min(data.length, 10); i++) {
                    data[i] = data[i] + (Math.random() * 0.0001 - 0.00005);
                }
            }
            return data;
        };
    } catch(e) {}

    // --- Screen dimension spoofing (consistent with viewport) ---
    const viewW = window.innerWidth || 1366;
    const viewH = window.innerHeight || 768;
    try {
        Object.defineProperty(screen, 'width',      { get: () => viewW + 100 });
        Object.defineProperty(screen, 'height',     { get: () => viewH + 180 });
        Object.defineProperty(screen, 'availWidth',  { get: () => viewW + 100 });
        Object.defineProperty(screen, 'availHeight', { get: () => viewH + 140 });
        Object.defineProperty(screen, 'colorDepth',  { get: () => 24 });
        Object.defineProperty(screen, 'pixelDepth',  { get: () => 24 });
    } catch(e) {}

    // --- Hardware concurrency / device memory ---
    try {
        Object.defineProperty(navigator, 'hardwareConcurrency', { get: () => 8 });
    } catch(e) {}
    try {
        Object.defineProperty(navigator, 'deviceMemory', { get: () => 8 });
    } catch(e) {}

    // --- chrome.runtime stub (makes headless look like real Chrome) ---
    if (!window.chrome) window.chrome = {};
    if (!window.chrome.runtime) {
        window.chrome.runtime = {
            connect: function() {},
            sendMessage: function() {},
            onMessage: { addListener: function() {} },
            id: undefined,
        };
    }

    // --- Notification permission default ---
    try {
        if (typeof Notification !== 'undefined' && Notification.permission === 'default') {
            Object.defineProperty(Notification, 'permission', { get: () => 'default' });
        }
    } catch(e) {}

    // --- WebGL2 renderer spoofing ---
    try {
        const getParam2 = WebGL2RenderingContext.prototype.getParameter;
        WebGL2RenderingContext.prototype.getParameter = function(parameter) {
            if (parameter === 37445) return 'Intel Inc.';
            if (parameter === 37446) return 'Intel Iris OpenGL Engine';
            return getParam2.apply(this, arguments);
        };
    } catch(e) {}
})();
"""


class AntiBotManager:
    """Stealth injection and human-behaviour simulation for Playwright pages.

    This class is stateless — all methods are class methods or static methods
    that operate on Playwright ``Page`` objects.

    Parameters
    ----------
    use_stealth:
        Enable enhanced fingerprint masking (canvas, audio, screen, etc.).
        When ``False``, only the base stealth script is returned.
    use_human_behavior:
        Enable human-like mouse/scroll/typing simulation methods.
    """

    def __init__(
        self,
        use_stealth: bool = False,
        use_human_behavior: bool = False,
    ):
        self._use_stealth = use_stealth
        self._use_human_behavior = use_human_behavior

    # ------------------------------------------------------------------
    # Stealth script generation
    # ------------------------------------------------------------------

    def get_stealth_script(self) -> str:
        """Return the JavaScript init script for browser context injection.

        When ``use_stealth`` is ``True``, returns the full enhanced stealth
        script.  Otherwise returns only the base script (identical to the
        original ``STEALTH_INIT_SCRIPT`` in ``browser.py``).
        """
        if self._use_stealth:
            return _BASE_STEALTH_JS + "\n" + _ENHANCED_STEALTH_JS
        return _BASE_STEALTH_JS

    # ------------------------------------------------------------------
    # Human behaviour simulation
    # ------------------------------------------------------------------

    async def simulate_mouse_movement(
        self,
        page: Page,
        target_x: Optional[int] = None,
        target_y: Optional[int] = None,
    ) -> None:
        """Move the mouse along a Bézier-like curve to a target point.

        If no target is given, moves to a random point in the viewport.
        """
        if not self._use_human_behavior:
            return

        try:
            viewport = page.viewport_size or {"width": 1280, "height": 800}
            vw, vh = viewport["width"], viewport["height"]

            if target_x is None:
                target_x = random.randint(100, vw - 100)
            if target_y is None:
                target_y = random.randint(100, vh - 100)

            # Start from a plausible current position
            start_x = random.randint(50, vw - 50)
            start_y = random.randint(50, vh - 50)

            # Generate intermediate Bézier-curve-like waypoints
            steps = random.randint(8, 20)
            for i in range(1, steps + 1):
                t = i / steps
                # Quadratic ease-out with slight wobble
                ease_t = 1 - (1 - t) ** 2
                wobble_x = random.uniform(-3, 3)
                wobble_y = random.uniform(-3, 3)
                x = start_x + (target_x - start_x) * ease_t + wobble_x
                y = start_y + (target_y - start_y) * ease_t + wobble_y
                await page.mouse.move(x, y)
                await asyncio.sleep(random.uniform(0.005, 0.025))
        except Exception:
            pass  # Non-critical — never break scraping

    async def simulate_scroll(self, page: Page, direction: str = "down") -> None:
        """Scroll the page with variable speed and micro-pauses.

        Parameters
        ----------
        direction:
            ``"down"`` or ``"up"``.
        """
        if not self._use_human_behavior:
            return

        try:
            scroll_count = random.randint(2, 5)
            for _ in range(scroll_count):
                distance = random.randint(100, 400)
                if direction == "up":
                    distance = -distance
                await page.evaluate(f"window.scrollBy(0, {distance})")
                await asyncio.sleep(random.uniform(0.3, 1.2))

                # Occasional micro-pause (simulates reading)
                if random.random() < 0.3:
                    await asyncio.sleep(random.uniform(0.5, 2.0))
        except Exception:
            pass

    async def simulate_typing(
        self, page: Page, selector: str, text: str
    ) -> None:
        """Type text character-by-character with natural per-key delays.

        Parameters
        ----------
        selector:
            CSS selector of the input element.
        text:
            The string to type.
        """
        if not self._use_human_behavior:
            await page.fill(selector, text)
            return

        try:
            await page.click(selector)
            await asyncio.sleep(random.uniform(0.1, 0.3))
            for char in text:
                await page.keyboard.press(char)
                await asyncio.sleep(random.uniform(0.04, 0.18))
                # Occasional longer pause (simulates thinking)
                if random.random() < 0.05:
                    await asyncio.sleep(random.uniform(0.3, 0.8))
        except Exception:
            # Fallback to instant fill
            try:
                await page.fill(selector, text)
            except Exception:
                pass

    async def simulate_click(self, page: Page, selector: str) -> None:
        """Click an element with human-like hover → pause → click timing."""
        if not self._use_human_behavior:
            try:
                await page.click(selector)
            except Exception:
                pass
            return

        try:
            element = await page.query_selector(selector)
            if not element:
                return
            box = await element.bounding_box()
            if not box:
                await page.click(selector)
                return

            # Move to element center with slight offset
            target_x = box["x"] + box["width"] / 2 + random.uniform(-3, 3)
            target_y = box["y"] + box["height"] / 2 + random.uniform(-3, 3)

            await self.simulate_mouse_movement(page, int(target_x), int(target_y))
            await asyncio.sleep(random.uniform(0.05, 0.2))  # Hover pause
            await page.mouse.click(target_x, target_y)
            await asyncio.sleep(random.uniform(0.1, 0.4))  # Post-click pause
        except Exception:
            try:
                await page.click(selector)
            except Exception:
                pass

    async def random_interaction_delay(self) -> None:
        """Insert a natural pause between page interactions."""
        if not self._use_human_behavior:
            return
        await asyncio.sleep(random.uniform(0.5, 2.5))

    # ------------------------------------------------------------------
    # Challenge / bot detection (live DOM checks)
    # ------------------------------------------------------------------

    @staticmethod
    async def detect_cloudflare(page: Page) -> bool:
        """Check if the page contains Cloudflare challenge/turnstile markers."""
        try:
            indicators = await page.evaluate(r"""() => {
                const html = document.documentElement.innerHTML.substring(0, 5000).toLowerCase();
                const hasChallenge = (
                    html.includes('cf-challenge') ||
                    html.includes('cf_chl_opt') ||
                    html.includes('cf-turnstile') ||
                    html.includes('challenges.cloudflare.com') ||
                    html.includes('cdn-cgi/challenge-platform') ||
                    html.includes('just a moment')
                );
                const hasCfScript = !!document.querySelector(
                    'script[src*="challenges.cloudflare.com"], script[src*="cdn-cgi/challenge-platform"]'
                );
                return hasChallenge || hasCfScript;
            }""")
            return bool(indicators)
        except Exception:
            return False

    @staticmethod
    async def detect_akamai(page: Page) -> bool:
        """Check if the page contains Akamai Bot Manager markers."""
        try:
            indicators = await page.evaluate(r"""() => {
                const html = document.documentElement.innerHTML.substring(0, 5000).toLowerCase();
                return (
                    html.includes('akamai') ||
                    html.includes('edgesuite') ||
                    html.includes('akam/') ||
                    html.includes('_abck') ||
                    html.includes('bm_sz') ||
                    !!document.querySelector('script[src*="akamai"], script[src*="edgesuite"]')
                );
            }""")
            return bool(indicators)
        except Exception:
            return False

    @staticmethod
    async def detect_perimeterx(page: Page) -> bool:
        """Check if the page contains PerimeterX / HUMAN markers."""
        try:
            indicators = await page.evaluate(r"""() => {
                const html = document.documentElement.innerHTML.substring(0, 5000).toLowerCase();
                return (
                    html.includes('perimeterx') ||
                    html.includes('/_px/') ||
                    html.includes('px-captcha') ||
                    html.includes('human-challenge') ||
                    html.includes('px-block') ||
                    !!document.querySelector('#px-captcha, [data-px-captcha]') ||
                    !!document.querySelector('script[src*="/px/"]')
                );
            }""")
            return bool(indicators)
        except Exception:
            return False

    @staticmethod
    async def detect_captcha(page: Page) -> bool:
        """Enhanced CAPTCHA detection (reCAPTCHA, hCaptcha, Turnstile)."""
        try:
            indicators = await page.evaluate(r"""() => {
                const iframes = document.querySelectorAll('iframe');
                for (const iframe of iframes) {
                    const src = (iframe.src || '').toLowerCase();
                    if (src.includes('recaptcha') || src.includes('hcaptcha') ||
                        src.includes('challenges.cloudflare.com')) {
                        return true;
                    }
                }
                const selectors = [
                    '.g-recaptcha', '#g-recaptcha', '[data-sitekey]',
                    '.h-captcha', '#hcaptcha',
                    '.cf-turnstile', '[data-turnstile-sitekey]',
                ];
                for (const sel of selectors) {
                    if (document.querySelector(sel)) return true;
                }
                return false;
            }""")
            return bool(indicators)
        except Exception:
            return False

    @staticmethod
    async def detect_verification_page(page: Page) -> bool:
        """Check for generic 'verify you are human' interstitial pages."""
        try:
            indicators = await page.evaluate(r"""() => {
                const text = document.body ? document.body.innerText.substring(0, 3000).toLowerCase() : '';
                const patterns = [
                    'verify you are human',
                    'prove you\'re not a robot',
                    'please complete the security check',
                    'checking your browser',
                    'one more step',
                    'attention required',
                    'please verify',
                    'are you a robot',
                    'bot or human',
                    'browser verification',
                ];
                return patterns.some(p => text.includes(p));
            }""")
            return bool(indicators)
        except Exception:
            return False

    async def detect_any_challenge(self, page: Page) -> Optional[str]:
        """Run all challenge detectors and return the first match, or None.

        Returns one of: ``"cloudflare"``, ``"akamai"``, ``"perimeterx"``,
        ``"captcha"``, ``"verification"``, or ``None``.
        """
        if await self.detect_cloudflare(page):
            return "cloudflare"
        if await self.detect_akamai(page):
            return "akamai"
        if await self.detect_perimeterx(page):
            return "perimeterx"
        if await self.detect_captcha(page):
            return "captcha"
        if await self.detect_verification_page(page):
            return "verification"
        return None
