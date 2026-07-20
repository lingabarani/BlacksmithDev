"""Image extraction logic migrated from TypeScript project."""
import asyncio
import re
from typing import Any, Dict, List, Optional
from urllib.parse import urljoin, urlparse, urlunparse

import playwright.async_api as pw
from .portal_config import PortalConfig


def is_expected_hostname(url: str, expected_hostnames: List[str]) -> bool:
    try:
        hostname = urlparse(url).hostname
        if not hostname:
            return False
        hostname = hostname.replace("www.", "")
        return any(hostname == expected.replace("www.", "") for expected in expected_hostnames)
    except Exception:
        return False


def is_product_url(url: str, expected_hostnames: List[str], path_patterns: List[str]) -> bool:
    try:
        parsed = urlparse(url)
        if not is_expected_hostname(url, expected_hostnames):
            return False
        return any(re.search(pattern, parsed.path) for pattern in path_patterns)
    except Exception:
        return False


def canonical_image_url(url: str) -> str:
    try:
        parsed = urlparse(url)
        # Using string matching to remove image resize query params as in TS
        query_parts = []
        if parsed.query:
            from urllib.parse import parse_qsl, urlencode
            params = parse_qsl(parsed.query, keep_blank_values=True)
            for k, v in params:
                if not re.match(r'^(imwidth|wid|width|hei|height|fit|crop|q|quality|format)$', k, re.IGNORECASE):
                    query_parts.append((k, v))
            new_query = urlencode(query_parts)
            return urlunparse(parsed._replace(query=new_query))
        return url
    except Exception:
        return url


def is_usable_image_url(url: str) -> bool:
    lower = url.strip().lower()
    if not lower:
        return False
    if lower.startswith('data:') or lower.startswith('blob:'):
        return False
    if len(lower) > 2048:
        return False
    bad_keywords = ['placeholder', 'spacer', 'pixel', 'transparent-background', '/transparent', '/null', 'onetrust', 'cookie', 'consent', 'trx-hub.com', '/i/x/i.png', 'logo']
    if any(keyword in lower for keyword in bad_keywords):
        return False
    try:
        pathname = urlparse(lower).path
        if pathname.endswith('.svg'):
            return False
    except Exception:
        if lower.endswith('.svg'):
            return False
    return lower.startswith('http://') or lower.startswith('https://')


async def slow_scroll(page: pw.Page, max_scrolls: int = 8, scroll_delay_ms: int = 500, stable_image_checks: int = 3, image_check_interval_ms: int = 700) -> None:
    max_scrolls = max(1, max_scrolls)
    scroll_delay_ms = max(100, scroll_delay_ms)
    for _ in range(max_scrolls):
        reached_end = await page.evaluate('''() => {
            window.scrollBy(0, Math.floor(window.innerHeight * 0.85));
            return window.scrollY + window.innerHeight >= document.body.scrollHeight - 8;
        }''')
        await asyncio.sleep(scroll_delay_ms / 1000.0)
        if reached_end:
            break
    await wait_for_image_count_to_stabilize(page, stable_image_checks, image_check_interval_ms)


async def wait_for_image_count_to_stabilize(page: pw.Page, stable_image_checks: int = 3, image_check_interval_ms: int = 700) -> int:
    stable_image_checks = max(1, stable_image_checks)
    image_check_interval_ms = max(100, image_check_interval_ms)
    max_checks = max(stable_image_checks + 1, 8)
    previous_count = -1
    stable_count = 0
    latest_count = 0

    for _ in range(max_checks):
        try:
            latest_count = await page.locator('img').count()
        except Exception:
            latest_count = 0
        if latest_count == previous_count:
            stable_count += 1
        else:
            stable_count = 0
        if stable_count >= stable_image_checks:
            return latest_count
        previous_count = latest_count
        await asyncio.sleep(image_check_interval_ms / 1000.0)
    return latest_count


async def extract_image_candidates(page: pw.Page, portal_key: str, fallback_selectors: List[str], target_source_type: Optional[str] = None) -> List[Dict[str, Any]]:
    page_url = page.url
    
    # We pass the JS extraction script to the page exactly as it was in TS
    js_extractor = """(input) => {
        const selectors = input.selectors;
        const isZara = input.portalKey === 'zara';
        const isHm = input.portalKey === 'hm';
        const isPlaceholderAsset = (url) => /\\b(placehold|placeholder|blank|loading|transparent|default|fallback|spacer|pixel|1x1|grey|gray)\\b/i.test(url);
        const valuesFromSrcset = (srcset) => {
            if (!srcset) return [];
            const values = srcset.split(',').map((entry) => {
                const parts = entry.trim().split(/\\s+/);
                const url = parts[0];
                const score = Number((parts[1] || '').replace(/[^\\d.]/g, '') || 0);
                return { url, score };
            }).filter(entry => Boolean(entry.url)).sort((left, right) => left.score - right.score).map(entry => entry.url);
            if (isZara || isHm) return values;
            return values.length > 0 ? [values[values.length - 1]] : [];
        };
        const zaraUrlsFromValue = (value) => {
            if (!value) return [];
            return (value.match(/https?:\\/\\/[^"'\\s,)]+/g) || []).filter(url => /static\\.zara\\.net|zara\\.net/i.test(url));
        };
        const hmUrlsFromValue = (value) => {
            if (!value) return [];
            return (value.match(/https?:\\/\\/[^"'\\s,)]+/g) || []).filter(url => /hm\\.com|hmgoepprod/i.test(url));
        };

        const cardSelector = '[data-testid*="product" i],[data-auto-id*="product" i],[class*="product" i],[class*="Product" i],[data-code],[data-productid],[data-product-id],[data-product-code],article,li';
        const badText = /page doesn'?t exist|we.?re sorry|unavailable|cookie|privacy|subscribe|newsletter|advertisement|editorial|celebrity|runway|banner/i;
        const candidates = [];
        const seenCandidates = new Set();
        const breadcrumbElements = document.querySelectorAll('[aria-label*="breadcrumb" i], [class*="breadcrumb" i], [data-testid*="breadcrumb" i]');
        const breadcrumbText = Array.from(breadcrumbElements).map(el => el.textContent?.trim() || '').filter(Boolean).join(' ');

        const push = (imageUrl, productUrl, altText, productText, hasProductContext, element, card) => {
            if (!imageUrl || isPlaceholderAsset(imageUrl)) return;
            const candidateKey = `${imageUrl.trim()}|${(productUrl || '').trim()}`;
            if (seenCandidates.has(candidateKey)) return;
            const text = [altText, productText].filter(Boolean).join(' ');
            if (badText.test(text)) return;
            seenCandidates.add(candidateKey);
            candidates.push({
                imageUrl,
                productUrl: productUrl || undefined,
                altText: altText || undefined,
                productText: productText || undefined,
                breadcrumbText,
                hasProductContext,
                domWidth: element?.width,
                domHeight: element?.height,
                naturalWidth: element?.naturalWidth,
                naturalHeight: element?.naturalHeight,
                elementClass: [
                    typeof element?.className === 'string' ? element.className : '',
                    typeof element?.parentElement?.className === 'string' ? element.parentElement.className : '',
                    typeof card?.className === 'string' ? card.className : ''
                ].filter(Boolean).join(' ')
            });
        };

        const preferredImages = Array.from(new Set(selectors.flatMap(sel => Array.from(document.querySelectorAll(sel))).filter(el => el instanceof HTMLImageElement)));
        const images = preferredImages.length > 0 ? preferredImages : Array.from(document.querySelectorAll('img'));

        for (const img of images) {
            const anchor = img.closest('a');
            const card = img.closest(cardSelector);
            const cardAnchor = card ? card.querySelector('a[href*="-p"], a[href*="/product/"]') : null;
            const productUrl = (anchor && anchor.href) ? anchor.href : (cardAnchor && cardAnchor.href ? cardAnchor.href : null);
            const productText = [
                anchor?.textContent, card?.textContent, img.alt,
                card?.getAttribute('data-productid'), card?.getAttribute('data-product-id'), card?.getAttribute('data-product-code'),
                img.getAttribute('data-productid'), img.getAttribute('data-product-id')
            ].map(v => v?.trim() || '').filter(Boolean).join(' ');
            const hasProductContext = Boolean(anchor || card);
            
            const attrs = ['src', 'data-src', 'data-original', 'data-image', 'data-lazy', 'data-lazy-src', 'data-lazyload', 'data-original-src', 'data-src-desktop', 'data-src-mobile', 'data-media', 'data-image-url', 'data-zoom-image', 'data-main-image', 'data-srcset'];
            push(img.currentSrc, productUrl, img.alt, productText, hasProductContext, img, card);
            push(img.src, productUrl, img.alt, productText, hasProductContext, img, card);
            for (const attr of attrs) {
                const value = img.getAttribute(attr);
                push(value, productUrl, img.alt, productText, hasProductContext, img, card);
                if (isZara) {
                    for (const url of zaraUrlsFromValue(value)) push(url, productUrl, img.alt, productText, hasProductContext, img, card);
                }
                if (isHm) {
                    for (const url of hmUrlsFromValue(value)) push(url, productUrl, img.alt, productText, hasProductContext, img, card);
                }
            }
            const srcsetVals = valuesFromSrcset(img.getAttribute('srcset') || img.getAttribute('data-srcset'));
            for (const url of srcsetVals) push(url, productUrl, img.alt, productText, hasProductContext, img, card);
            
            if (isZara && card) {
                const els = [img, card, img.parentElement].filter(Boolean);
                for (const el of els) {
                    for (const url of zaraUrlsFromValue(el.getAttribute('style'))) push(url, productUrl, img.alt, productText, hasProductContext, img, card);
                }
            }
            if (isHm && card) {
                const els = [img, card, img.parentElement, card.querySelector('[class*="image" i]'), card.querySelector('[style*="url" i]')].filter(Boolean);
                for (const el of els) {
                    for (const url of hmUrlsFromValue(el.getAttribute('style'))) push(url, productUrl, img.alt, productText, hasProductContext, img, card);
                }
            }
        }
        
        for (const source of Array.from(document.querySelectorAll('picture source'))) {
            const parentPicture = source.closest('picture');
            const parentImage = parentPicture ? parentPicture.querySelector('img') : null;
            const anchor = source.closest('a');
            const card = source.closest(cardSelector);
            const cardAnchor = card ? card.querySelector('a[href*="-p"], a[href*="/product/"]') : null;
            const productText = [
                anchor?.textContent, card?.textContent, parentImage?.alt,
                card?.getAttribute('data-productid'), card?.getAttribute('data-product-id'), card?.getAttribute('data-product-code')
            ].map(v => v?.trim() || '').filter(Boolean).join(' ');
            const hasProductContext = Boolean(anchor || card);
            const productUrl = (anchor && anchor.href) ? anchor.href : (cardAnchor && cardAnchor.href ? cardAnchor.href : null);

            for (const url of valuesFromSrcset(source.getAttribute('srcset') || source.getAttribute('data-srcset'))) {
                push(url, productUrl, parentImage?.alt, productText, hasProductContext, parentImage, card);
            }
            if (isZara) {
                for (const attr of ['media', 'data-media', 'data-srcset', 'srcset']) {
                    for (const url of zaraUrlsFromValue(source.getAttribute(attr))) push(url, productUrl, parentImage?.alt, productText, hasProductContext, parentImage, card);
                }
            }
            if (isHm) {
                for (const attr of ['media', 'data-media', 'data-srcset', 'srcset']) {
                    for (const url of hmUrlsFromValue(source.getAttribute(attr))) push(url, productUrl, parentImage?.alt, productText, hasProductContext, parentImage, card);
                }
            }
        }
        return candidates;
    }"""
    
    raw = await page.evaluate(js_extractor, {"selectors": fallback_selectors, "portalKey": portal_key})
    
    normalized = []
    for item in raw:
        if not item.get("imageUrl"):
            continue
        abs_img_url = urljoin(page_url, item["imageUrl"])
        can_img_url = canonical_image_url(abs_img_url)
        if not is_usable_image_url(can_img_url):
            continue
        if re.search(r'\b(placehold|placeholder|blank|loading|transparent|default|fallback|spacer|pixel|1x1|grey|gray)\b', can_img_url, re.IGNORECASE):
            continue
        
        prod_text = item.get("productText") or item.get("altText") or ""
        if is_bad_product_text(prod_text, portal_key, target_source_type):
            continue
        
        prod_url = urljoin(page_url, item["productUrl"]) if item.get("productUrl") else page_url
        if is_bad_product_url(prod_url, portal_key, target_source_type):
            continue
        
        norm_item = {**item}
        norm_item["imageUrl"] = can_img_url
        norm_item["productUrl"] = urljoin(page_url, item["productUrl"]) if item.get("productUrl") else None
        norm_item["pageUrl"] = page_url
        normalized.append(norm_item)
    
    if portal_key == "hbx" or portal_key == "hypebeast":
        scored = [score_hbx_candidate(item) for item in normalized]
        scored = [item for item in scored if item.get("candidateScore", 0) >= 70]
    else:
        scored = normalized
    
    return scored


def is_bad_product_text(text: str, portal_key: str, source_type: Optional[str]) -> bool:
    lower = text.lower()
    if re.search(r'page doesn\'?t exist|we.?re sorry|unavailable|cookie|privacy|subscribe|newsletter|advertisement|banner', lower):
        return True
    if portal_key == 'vogue' and source_type != 'runway_editorial' and re.search(r'\b(editorial|celebrity|runway|fashion show|red carpet)\b', lower):
        return True
    if portal_key == 'vogue' and source_type == 'runway_editorial' and re.search(r'\b(celebrity|red carpet|beauty|advertisement|author portrait|site promotion)\b', lower):
        return True
    return False


def is_bad_product_url(url: str, portal_key: str, source_type: Optional[str]) -> bool:
    if portal_key != 'vogue':
        return False
    if source_type == 'runway_editorial':
        return not bool(re.search(r'/fashion-shows/', url, re.IGNORECASE)) or bool(re.search(r'/article/|/slideshow/|celebrity|red-carpet|/beauty/', url, re.IGNORECASE))
    return bool(re.search(r'/fashion-shows/|/article/|/slideshow/|/culture/|/beauty/|celebrity|runway|red-carpet|fashion-show', url, re.IGNORECASE))


def score_hbx_candidate(candidate: Dict[str, Any]) -> Dict[str, Any]:
    text = " ".join(filter(None, [
        candidate.get("productUrl"), candidate.get("pageUrl"), candidate.get("imageUrl"),
        candidate.get("altText"), candidate.get("productText"), candidate.get("breadcrumbText")
    ])).lower()
    
    accessory = hbx_detected_accessory(text)
    garment = hbx_detected_garment(text)
    score = 0
    image_type = "unknown"
    detected_object = accessory or garment or "unknown"
    rejection_reason = ""

    if candidate.get("hasProductContext"):
        score += 60
    if garment:
        score = max(score, 100)
        image_type = "full_garment"
    if re.search(r'\b(front|product-?1|main image|primary image)\b', text):
        score = max(score, 90)
        if image_type == "unknown": image_type = "front"
    if re.search(r'\b(model|worn|wearing|lookbook|fit model|full body|waist up)\b', text):
        score = max(score, 90)
        if image_type == "unknown": image_type = "model"
    if re.search(r'\b(back|rear)\b', text):
        score = max(score, 70)
        if image_type == "unknown": image_type = "back"
    if re.search(r'\b(side|profile)\b', text):
        score = max(score, 60)
        if image_type == "unknown": image_type = "side"
    if accessory:
        score = max(score, 85)
        image_type = "accessory"
        detected_object = accessory
    if re.search(r'\b(swatch|color chip|colour chip|palette)\b', text):
        score -= 120
        image_type = "swatch"
        rejection_reason = "bad_hbx_detail_image"

    penalty = hbx_closeup_or_detail_penalty(text)
    if penalty["reason"]:
        score += penalty["score"]
        rejection_reason = "bad_hbx_detail_image"
        image_type = "closeup"

    bounded_score = max(-300, min(120, score))
    candidate["imageTypeHint"] = image_type
    candidate["sourceAssetType"] = "hbx_product_candidate"
    candidate["candidateScore"] = bounded_score
    candidate["classificationConfidence"] = max(0, min(1, bounded_score / 100))
    candidate["detectedObject"] = detected_object
    candidate["rejectionReason"] = rejection_reason or ("low_candidate_score" if bounded_score < 70 else "")
    return candidate


def hbx_detected_accessory(text: str) -> str:
    patterns = [
        ("Sneakers", r'\b(sneakers?|trainers?)\b'),
        ("Boots", r'\bboots?\b'),
        ("Sandals", r'\bsandals?\b'),
        ("Shoes", r'\b(shoes?|footwear)\b'),
        ("Necklace", r'\bnecklaces?\b'),
        ("Bracelet", r'\bbracelets?\b'),
        ("Ring", r'\brings?\b'),
        ("Chain", r'\bchains?\b'),
        ("Earrings", r'\bearrings?\b'),
        ("Bag", r'\b(bags?|handbags?|tote bags?)\b'),
        ("Wallet", r'\bwallets?\b'),
        ("Cap", r'\bcaps?\b'),
        ("Hat", r'\b(hats?|beanies?)\b'),
        ("Belt", r'\bbelts?\b'),
        ("Watch", r'\bwatch(es)?\b'),
        ("Gloves", r'\bgloves?\b'),
        ("Scarf", r'\bscar(f|ves)\b'),
        ("Sunglasses", r'\bsunglasses\b'),
        ("Jewelry", r'\b(jewelry|jewellery)\b'),
    ]
    for name, pattern in patterns:
        if re.search(pattern, text):
            return name
    return ""


def hbx_detected_garment(text: str) -> str:
    patterns = [
        ("T-shirts", r'\b(t-shirts?|tee shirts?|tees?)\b'),
        ("Shirts", r'\bshirts?\b'),
        ("Sweatshirt", r'\bsweatshirts?\b'),
        ("Hoodie", r'\bhoodies?\b'),
        ("Jackets", r'\bjackets?\b'),
        ("Blazer", r'\bblazers?\b'),
        ("Coat", r'\bcoats?\b'),
        ("Vest", r'\bvests?\b'),
        ("Tank Top", r'\b(tank tops?|tanks?)\b'),
        ("Polo", r'\bpolos?\b'),
        ("Jeans", r'\bjeans?\b'),
        ("Pants", r'\b(pants?|trousers?)\b'),
        ("Shorts", r'\bshorts?\b'),
        ("Joggers", r'\bjoggers?\b'),
        ("Leggings", r'\bleggings?\b'),
        ("Skirts", r'\bskirts?\b'),
        ("Dresses", r'\bdress(es)?\b'),
        ("Jumpsuit", r'\bjumpsuits?\b'),
        ("Sets", r'\bsets?\b'),
        ("Swimwear", r'\b(swimwear|swimsuits?|bikinis?)\b'),
    ]
    for name, pattern in patterns:
        if re.search(pattern, text):
            return name
    return ""


def hbx_closeup_or_detail_penalty(text: str) -> Dict[str, Any]:
    patterns = [
        ("face_crop", r'\b(face|portrait|headshot|head shot)\b', -200),
        ("ear_crop", r'\b(ear|earlobe)\b', -200),
        ("hand_crop", r'\bhand\b', -200),
        ("finger_crop", r'\bfingers?\b', -200),
        ("jewelry_zoom", r'\b(jewelry|jewellery|necklace|bracelet|ring|earrings?).{0,30}\b(zoom|closeup|close-up|detail)\b|\b(zoom|closeup|close-up|detail).{0,30}\b(jewelry|jewellery|necklace|bracelet|ring|earrings?)\b', -200),
        ("shoe_detail", r'\bshoe.{0,20}(detail|sole|lace|heel)|\b(detail|sole|lace|heel).{0,20}shoe\b', -150),
        ("fabric_texture", r'\b(fabric|texture|material)\b', -150),
        ("embroidery_detail", r'\b(embroidery|embroidered)\b', -150),
        ("pocket_detail", r'\bpocket\b', -150),
        ("logo_detail", r'\blogo\b', -150),
        ("sleeve_detail", r'\bsleeve\b', -150),
        ("hem_detail", r'\bhem\b', -150),
        ("tag_detail", r'\btag\b', -150),
        ("detail_shot", r'\b(detail|closeup|close-up|zoom|crop|cropped)\b', -150),
    ]
    for name, pattern, score in patterns:
        if re.search(pattern, text):
            return {"reason": name, "score": score}
    return {"reason": "", "score": 0}
