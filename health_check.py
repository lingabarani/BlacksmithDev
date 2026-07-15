"""Systematic Portal Health Check & Verification Script.

Tests navigation, anti-bot stealth, and selector extraction across all 8 portals.
"""
import asyncio
import os
import sys
import logging

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "src", "scrapers", "base"))

from scraper_base import BrowserSession, classify_blocked_page, is_blocked
from scraper_base import (
    generate_asos_targets,
    generate_hm_targets,
    generate_revolve_targets,
    generate_zara_targets,
    generate_hbx_targets,
    generate_mango_targets,
    generate_vogue_targets,
    generate_shein_targets,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s: %(message)s")
logger = logging.getLogger("HealthCheck")

PORTALS_TO_TEST = [
    ("ASOS", generate_asos_targets, [
        '[data-testid*="product"] img', '[data-auto-id*="product"] img', '[data-testid*="media"] img',
        'a[href*="/prd/"] img', 'article img', 'picture source[srcset*="asos-media.com"]',
        'img[src*="images.asos-media.com"]'
    ], "en-US", "America/New_York"),
    ("H&M", generate_hm_targets, [
        ".product-item img", "li.product-item img", '[class*="ProductCard"] img',
        '[data-testid*="product-image"] img', 'article[class*="product"] img', "[data-articlecode] img",
        'picture source[srcset*="hm.com"]', '[class*="product"] img'
    ], "es-ES", "Europe/Madrid"),
    ("Mango", generate_mango_targets, [
        'a[href*="/p/"] img', '[data-testid*="productCard"] img', '[data-testid*="product"] img',
        '[class*="ProductCard"] img', 'picture source[srcset*="mango.com"]', 'img[src*="st.mango.com"]',
        '[class*="product"] img'
    ], "es-ES", "Europe/Madrid"),
    ("Revolve", generate_revolve_targets, [
        'a[href*="/dp/"] img', '[class*="product-item"] img', '[class*="ProductItem"] img',
        '[class*="product"] img', 'img[src*="is.revolveclothing.com"]', 'img[src*="revolve.com"]'
    ], "en-US", "America/Los_Angeles"),
    ("Zara", generate_zara_targets, [
        '[class*="product-grid-product"] img', '[data-qa-action*="product"] img',
        'li[class*="product"] img', '[class*="product-item"] img', 'a[href*="-p"] img',
        'img[src*="static.zara.net"]', 'picture source[srcset*="static.zara.net"]'
    ], "es-ES", "Europe/Madrid"),
    ("HBX", generate_hbx_targets, [
        'a[href*="/men/brands/"] img', 'a[href*="/women/brands/"] img', ".product-grid img",
        '[class*="ProductGrid"] img', '[class*="product-card"] img', '[class*="product"] img'
    ], "en-US", "America/New_York"),
    ("Vogue", generate_vogue_targets, [
        '[data-testid*="product" i] img', '[class*="product" i] img', '[class*="Product" i] img',
        "[data-commerce-product] img", '[data-testid*="shopping" i] img'
    ], "en-US", "America/New_York"),
    ("Shein", generate_shein_targets, [
        ".product-card img", '[class*="product"] img', 'img[src*="img.ltwebstatic.com"]',
        "[class*='goods'] img", "img"
    ], "en-US", "America/New_York"),
]


async def test_portal(label: str, target_gen, selectors: list[str], locale: str, tz: str) -> dict:
    targets = target_gen()
    if not targets:
        return {"portal": label, "status": "FAIL", "reason": "No targets generated", "images_found": 0}

    test_target = targets[0]
    test_url = test_target.source_url or test_target.url

    logger.info("Testing [%s] -> %s", label, test_url)
    async with BrowserSession(
        min_delay=0.5, max_delay=1.0, session_pool_size=1, session_max_usage=5,
        headless=True, locale=locale, timezone_id=tz,
    ) as session:
        try:
            page = await session.get_page(test_url)
            html = await session.get_page_content(page)
            block_status = classify_blocked_page(body_snippet=html[:500], final_url=test_url)
            if is_blocked(block_status):
                await session.close_page(page)
                clean_html = " ".join(html[:150].split())
                return {
                    "portal": label,
                    "status": "BLOCKED/WAF",
                    "reason": f"Classifier: {block_status} | {clean_html}",
                    "url": test_url,
                    "images_found": 0,
                }

            # Run JS image extraction with scrolling for SPA rendering & lazy loading
            images = await session.scroll_and_collect_images(page, selectors, max_images=20)
            await session.close_page(page)
            status = "OK" if len(images) > 0 else "NO_IMAGES_FOUND"
            return {
                "portal": label,
                "status": status,
                "url": test_url,
                "images_found": len(images),
                "sample_image": images[0]["image_url"] if images else "N/A",
            }
        except Exception as e:
            return {
                "portal": label,
                "status": "ERROR",
                "reason": str(e)[:120],
                "url": test_url,
                "images_found": 0,
            }


async def run_all_checks():
    print("\n=======================================================")
    print("      SYSTEMATIC PORTAL HEALTH CHECK REPORT            ")
    print("=======================================================\n")
    results = []
    for label, target_gen, selectors, locale, tz in PORTALS_TO_TEST:
        res = await test_portal(label, target_gen, selectors, locale, tz)
        results.append(res)
        reason_str = res.get('reason', '')[:45]
        print(f"[{res['portal']:^8}] Status: {res['status']:^15} | Images: {res['images_found']:<4} | Reason: {reason_str:<45} | {res.get('url', '')[:50]}")

    print("\n=======================================================")
    print("                   SUMMARY STATS                       ")
    print("=======================================================")
    ok_count = sum(1 for r in results if r["status"] == "OK")
    blocked_count = sum(1 for r in results if "BLOCKED" in r["status"] or "WAF" in r["status"])
    error_count = sum(1 for r in results if r["status"] not in ("OK", "BLOCKED/WAF"))
    print(f"Successful (OK):       {ok_count}/8")
    print(f"Blocked / WAF:         {blocked_count}/8")
    print(f"Errors / Zero Images:  {error_count}/8")
    print("=======================================================\n")


if __name__ == "__main__":
    asyncio.run(run_all_checks())
