"""URL generators for all 8 portals.

Translates the TypeScript URL generation logic from Fashion_Trends into Python.
Each portal has specific URL patterns, pagination, and category structures.
"""
from urllib.parse import urlparse, urlencode, parse_qs, urlunparse, urljoin
from typing import Optional
from .portal_config import ScrapeTarget


def _build_paged_urls(base_url: str, start_page: int, end_page: int, page_param: str = "page") -> list[str]:
    """Generate paginated URLs by incrementing the page parameter."""
    urls = []
    parsed = urlparse(base_url)
    params = parse_qs(parsed.query, keep_blank_values=True)
    for page in range(start_page, end_page + 1):
        params[page_param] = [str(page)]
        new_query = urlencode(params, doseq=True)
        new_url = urlunparse(parsed._replace(query=new_query))
        urls.append(new_url)
    return urls


# ============================================================
# ASOS URL Generator
# ============================================================

ASOS_CATEGORIES = [
    {"key": "men_tshirts_vests", "gender": "men", "category": "men_clothes", "garment_types": ["T-Shirts", "Tank Top"], "base_url": "https://www.asos.com/men/t-shirts-vests/cat/?cid=7616&iscurated=true&page=1&refine=floor%3A1001%2C2001", "start": 1, "end": 50, "subcategory": "outerwear"},
    {"key": "men_hoodies_sweatshirts", "gender": "men", "category": "men_clothes", "garment_types": ["Hoodie", "Sweatshirt"], "base_url": "https://www.asos.com/men/hoodies-sweatshirts/cat/?cid=5668&page=1&refine=floor:1001,2001", "start": 1, "end": 15, "subcategory": "outerwear"},
    {"key": "men_shorts", "gender": "men", "category": "men_clothes", "garment_types": ["Shorts"], "base_url": "https://www.asos.com/men/shorts/cat/?cid=7078&page=1&refine=floor%3A1001%2C2001", "start": 1, "end": 20, "subcategory": "outerwear"},
    {"key": "men_shirts", "gender": "men", "category": "men_clothes", "garment_types": ["Shirts"], "base_url": "https://www.asos.com/men/shirts/cat/?cid=3602&page=1&refine=floor%3A1001%2C2001", "start": 1, "end": 25, "subcategory": "outerwear"},
    {"key": "men_jackets", "gender": "men", "category": "men_clothes", "garment_types": ["Jackets"], "base_url": "https://www.asos.com/men/jackets-coats/cat/?cid=3606&page=1&refine=floor%3A1001%2C2001", "start": 1, "end": 15, "subcategory": "outerwear"},
    {"key": "men_jeans", "gender": "men", "category": "men_clothes", "garment_types": ["Jeans"], "base_url": "https://www.asos.com/men/jeans/cat/?cid=4208&page=1&refine=floor%3A1001%2C2001", "start": 1, "end": 12, "subcategory": "outerwear"},
    {"key": "men_polo", "gender": "men", "category": "men_clothes", "garment_types": ["Polo"], "base_url": "https://www.asos.com/men/polo-shirts/cat/?cid=4616&page=1&refine=floor:1001,2001", "start": 1, "end": 9, "subcategory": "outerwear"},
    {"key": "men_swimwear", "gender": "men", "category": "men_clothes", "garment_types": ["Swimwear"], "base_url": "https://www.asos.com/men/swimwear/cat/?cid=13210&page=1&refine=floor:1001,2001", "start": 1, "end": 6, "subcategory": "outerwear"},
    {"key": "men_underwear", "gender": "men", "category": "men_clothes", "garment_types": ["Boxer", "Socks"], "base_url": "https://www.asos.com/men/underwear-socks/underwear/cat/?cid=20317&page=1&refine=floor:1001,2001", "start": 1, "end": 6, "subcategory": "underwear"},
    {"key": "men_footwear", "gender": "men", "category": "accessories", "garment_types": ["Boots", "Sandals", "Sneakers", "Shoes"], "base_url": "https://www.asos.com/men/sale/shoes-trainers/cat/?cid=1935&page=1", "start": 1, "end": 10, "subcategory": "footwear"},
    {"key": "women_dresses", "gender": "women", "category": "women_clothes", "garment_types": ["Dresses"], "base_url": "https://www.asos.com/women/dresses/cat/?cid=8799&page=1", "start": 1, "end": 128, "subcategory": "outerwear"},
    {"key": "women_leggings", "gender": "women", "category": "women_clothes", "garment_types": ["Pants", "Leggings"], "base_url": "https://www.asos.com/women/trousers-leggings/cat/?cid=2640&page=1", "start": 1, "end": 45, "subcategory": "outerwear"},
    {"key": "women_hoodies", "gender": "women", "category": "women_clothes", "garment_types": ["Hoodie", "Sweatshirt"], "base_url": "https://www.asos.com/women/hoodies-sweatshirts/cat/?cid=11321&page=1", "start": 1, "end": 10, "subcategory": "outerwear"},
    {"key": "women_skirts", "gender": "women", "category": "women_clothes", "garment_types": ["Skirts"], "base_url": "https://www.asos.com/women/skirts/cat/?cid=2639&page=1", "start": 1, "end": 33, "subcategory": "outerwear"},
    {"key": "women_jeans", "gender": "women", "category": "women_clothes", "garment_types": ["Jeans"], "base_url": "https://www.asos.com/women/jeans/cat/?cid=3630&page=1", "start": 1, "end": 30, "subcategory": "outerwear"},
    {"key": "women_shorts", "gender": "women", "category": "women_clothes", "garment_types": ["Shorts"], "base_url": "https://www.asos.com/women/shorts/cat/?cid=9263&page=1", "start": 1, "end": 24, "subcategory": "outerwear"},
    {"key": "women_swimwear", "gender": "women", "category": "women_clothes", "garment_types": ["Swimwear"], "base_url": "https://www.asos.com/women/swimwear-beachwear/cat/?cid=2238&page=1", "start": 1, "end": 52, "subcategory": "outerwear"},
    {"key": "women_footwear", "gender": "women", "category": "women_accessories", "garment_types": ["Boots", "Sandals", "Sneakers", "Shoes"], "base_url": "https://www.asos.com/women/sale/shoes/cat/?cid=1931&page=1", "start": 1, "end": 22, "subcategory": "footwear"},
]


def generate_asos_targets() -> list[ScrapeTarget]:
    """Generate all ASOS scrape targets."""
    targets = []
    for cat in ASOS_CATEGORIES:
        urls = _build_paged_urls(cat["base_url"], cat["start"], cat["end"], "page")
        for url in urls:
            parsed = urlparse(url)
            params = parse_qs(parsed.query)
            page_num = int(params.get("page", ["1"])[0])
            targets.append(ScrapeTarget(
                portal="asos",
                category=cat["category"],
                url=url,
                source_url=cat["base_url"],
                page_number=page_num,
                category_key=cat["key"],
                gender=cat["gender"],
                catalog_category="footwear" if cat["subcategory"] == "footwear" else "clothing",
                subcategory=cat["subcategory"],
                garment_types=cat["garment_types"],
                priority_group="footwear_priority" if cat["subcategory"] == "footwear" else "clothing_priority",
            ))
    return targets


# ============================================================
# H&M URL Generator
# ============================================================

HM_CATEGORIES = [
    {"key": "women_dresses", "gender": "women", "category": "women_clothes", "garment_types": ["Dresses"], "base_url": "https://www2.hm.com/es_es/mujer/compra-por-producto/vestidos.html?page=1", "start": 1, "end": 103, "subcategory": "outerwear"},
    {"key": "women_tops", "gender": "women", "category": "women_clothes", "garment_types": ["T-Shirts", "Crop Tops", "Tank Top"], "base_url": "https://www2.hm.com/es_es/mujer/compra-por-producto/tops.html?page=1", "start": 1, "end": 117, "subcategory": "outerwear"},
    {"key": "women_pants", "gender": "women", "category": "women_clothes", "garment_types": ["Pants", "Joggers", "Leggings"], "base_url": "https://www2.hm.com/es_es/mujer/compra-por-producto/pantalones.html?page=1", "start": 1, "end": 84, "subcategory": "outerwear"},
    {"key": "women_swimwear", "gender": "women", "category": "women_clothes", "garment_types": ["Swimwear"], "base_url": "https://www2.hm.com/es_es/mujer/compra-por-producto/moda-de-bano.html?page=1", "start": 1, "end": 40, "subcategory": "outerwear"},
    {"key": "women_skirts", "gender": "women", "category": "women_clothes", "garment_types": ["Skirts"], "base_url": "https://www2.hm.com/es_es/mujer/compra-por-producto/faldas.html?page=1", "start": 1, "end": 21, "subcategory": "outerwear"},
    {"key": "women_jeans", "gender": "women", "category": "women_clothes", "garment_types": ["Jeans"], "base_url": "https://www2.hm.com/es_es/mujer/compra-por-producto/vaqueros.html?page=1", "start": 1, "end": 13, "subcategory": "outerwear"},
    {"key": "women_jackets", "gender": "women", "category": "women_clothes", "garment_types": ["Jackets"], "base_url": "https://www2.hm.com/es_es/mujer/compra-por-producto/chaquetas-y-abrigos.html?page=1", "start": 1, "end": 28, "subcategory": "outerwear"},
    {"key": "men_tshirts", "gender": "men", "category": "men_clothes", "garment_types": ["T-Shirts", "Tank Top"], "base_url": "https://www2.hm.com/es_es/hombre/compra-por-producto/camisetas-de-manga-corta-y-sin-mangas.html?page=1", "start": 1, "end": 24, "subcategory": "outerwear"},
    {"key": "men_shirts", "gender": "men", "category": "men_clothes", "garment_types": ["Shirts"], "base_url": "https://www2.hm.com/es_es/hombre/compra-por-producto/camisas.html?page=1", "start": 1, "end": 20, "subcategory": "outerwear"},
    {"key": "men_pants", "gender": "men", "category": "men_clothes", "garment_types": ["Pants"], "base_url": "https://www2.hm.com/es_es/hombre/compra-por-producto/pantalones-y-chinos.html?page=1", "start": 1, "end": 21, "subcategory": "outerwear"},
    {"key": "men_shorts", "gender": "men", "category": "men_clothes", "garment_types": ["Shorts", "Bermudas"], "base_url": "https://www2.hm.com/es_es/hombre/compra-por-producto/pantalones-cortos.html?page=1", "start": 1, "end": 13, "subcategory": "outerwear"},
    {"key": "men_hoodies", "gender": "men", "category": "men_clothes", "garment_types": ["Hoodie", "Sweatshirt"], "base_url": "https://www2.hm.com/es_es/hombre/compra-por-producto/sudaderas.html?page=1", "start": 1, "end": 6, "subcategory": "outerwear"},
    {"key": "men_jackets", "gender": "men", "category": "men_clothes", "garment_types": ["Jackets"], "base_url": "https://www2.hm.com/es_es/hombre/compra-por-producto/chaquetas-y-abrigos.html?page=1", "start": 1, "end": 8, "subcategory": "outerwear"},
    {"key": "men_jeans", "gender": "men", "category": "men_clothes", "garment_types": ["Jeans"], "base_url": "https://www2.hm.com/es_es/hombre/compra-por-producto/vaqueros.html?page=1", "start": 1, "end": 6, "subcategory": "outerwear"},
    {"key": "men_swimwear", "gender": "men", "category": "men_clothes", "garment_types": ["Swimwear"], "base_url": "https://www2.hm.com/es_es/hombre/compra-por-producto/moda-de-bano.html?page=1", "start": 1, "end": 3, "subcategory": "outerwear"},
    {"key": "kids_girls", "gender": "kids", "category": "kids_clothes", "garment_types": ["Dresses", "T-Shirts", "Jeans", "Pants"], "base_url": "https://www2.hm.com/es_es/ninos/nina-9-14a/ropa/ver-todo.html?page=1", "start": 1, "end": 20, "subcategory": "outerwear"},
    {"key": "kids_boys", "gender": "kids", "category": "kids_clothes", "garment_types": ["T-Shirts", "Jeans", "Pants", "Shorts"], "base_url": "https://www2.hm.com/es_es/ninos/nino-9-14a/ropa/ver-todo.html?page=1", "start": 1, "end": 40, "subcategory": "outerwear"},
    {"key": "men_footwear_sneakers", "gender": "men", "category": "accessories", "garment_types": ["Sneakers", "Shoes"], "base_url": "https://www2.hm.com/es_es/hombre/zapatos/zapatillas-deportivas.html?page=1", "start": 1, "end": 1, "subcategory": "footwear"},
    {"key": "women_footwear_sandals", "gender": "women", "category": "women_accessories", "garment_types": ["Sandals", "Slides"], "base_url": "https://www2.hm.com/es_es/mujer/zapatos/sandalias.html?page=1", "start": 1, "end": 1, "subcategory": "footwear"},
    {"key": "women_footwear_sneakers", "gender": "women", "category": "women_accessories", "garment_types": ["Sneakers", "Trainers"], "base_url": "https://www2.hm.com/es_es/mujer/zapatos/zapatillas.html?page=1", "start": 1, "end": 1, "subcategory": "footwear"},
]


def generate_hm_targets() -> list[ScrapeTarget]:
    """Generate all H&M scrape targets."""
    targets = []
    for cat in HM_CATEGORIES:
        urls = _build_paged_urls(cat["base_url"], cat["start"], cat["end"], "page")
        for url in urls:
            parsed = urlparse(url)
            params = parse_qs(parsed.query)
            page_num = int(params.get("page", ["1"])[0])
            targets.append(ScrapeTarget(
                portal="hm",
                category=cat["category"],
                url=url,
                source_url=cat["base_url"],
                page_number=page_num,
                category_key=cat["key"],
                gender=cat["gender"],
                catalog_category="footwear" if cat["subcategory"] == "footwear" else "clothing",
                subcategory=cat["subcategory"],
                garment_types=cat["garment_types"],
                priority_group="footwear_priority" if cat["subcategory"] == "footwear" else "clothing_priority",
            ))
    return targets


# ============================================================
# Revolve URL Generator
# ============================================================

REVOLVE_CATEGORIES = [
    {"key": "men_clothing", "gender": "men", "category": "men_clothes", "garment_types": ["Shirts", "T-shirts", "Jackets", "Pants"], "base_url": "https://www.revolve.com/mens/clothing/br/15d48b/?navsrc=main&d=Mens&pageNum=1", "start": 1, "end": 13, "subcategory": "outerwear"},
    {"key": "men_shirts", "gender": "men", "category": "men_clothes", "garment_types": ["Shirts"], "base_url": "https://www.revolve.com/mens/clothing-shirts/br/61430c/?navsrc=left&d=Mens&pageNum=1", "start": 1, "end": 3, "subcategory": "outerwear"},
    {"key": "men_tshirts", "gender": "men", "category": "men_clothes", "garment_types": ["T-shirts"], "base_url": "https://www.revolve.com/mens/clothing-tshirts/br/54199c/?navsrc=left&d=Mens&pageNum=1", "start": 1, "end": 3, "subcategory": "outerwear"},
    {"key": "men_sweatshirts_hoodies", "gender": "men", "category": "men_clothes", "garment_types": ["Hoodie", "Sweatshirt"], "base_url": "https://www.revolve.com/mens/clothing-sweatshirts-hoodies/br/a623c3/?navsrc=left&d=Mens&pageNum=1", "start": 1, "end": 2, "subcategory": "outerwear"},
    {"key": "men_pants", "gender": "men", "category": "men_clothes", "garment_types": ["Pants"], "base_url": "https://www.revolve.com/mens/pants/br/1638fd/?navsrc=left&d=Mens&pageNum=1", "start": 1, "end": 2, "subcategory": "outerwear"},
    {"key": "men_jackets_coats", "gender": "men", "category": "men_clothes", "garment_types": ["Jackets"], "base_url": "https://www.revolve.com/mens/clothing-jackets-coats/br/a3eaa0/?navsrc=left&pageNum=1", "start": 1, "end": 2, "subcategory": "outerwear"},
    {"key": "men_footwear_sneakers", "gender": "men", "category": "accessories", "garment_types": ["Sneakers"], "base_url": "https://www.revolve.com/mens/shoes-sneakers/br/4f37b5/?navsrc=subShoes", "start": 1, "end": 1, "subcategory": "footwear"},
    {"key": "men_footwear_boots", "gender": "men", "category": "accessories", "garment_types": ["Boots"], "base_url": "https://www.revolve.com/mens/shoes-boots/br/20e203/?navsrc=subShoes", "start": 1, "end": 1, "subcategory": "footwear"},
    {"key": "women_clothing", "gender": "women", "category": "women_clothes", "garment_types": ["Dresses", "Shirts", "Tops"], "base_url": "https://www.revolve.com/clothing/br/3699fc/?navsrc=main&pageNum=1", "start": 1, "end": 132, "subcategory": "outerwear"},
    {"key": "women_dresses", "gender": "women", "category": "women_clothes", "garment_types": ["Dresses"], "base_url": "https://www.revolve.com/dresses/br/a8e981/?navsrc=left&pageNum=1", "start": 1, "end": 41, "subcategory": "outerwear"},
    {"key": "women_tops", "gender": "women", "category": "women_clothes", "garment_types": ["Tops"], "base_url": "https://www.revolve.com/tops/br/db773d/?navsrc=left&pageNum=1", "start": 1, "end": 29, "subcategory": "outerwear"},
    {"key": "women_pants", "gender": "women", "category": "women_clothes", "garment_types": ["Pants"], "base_url": "https://www.revolve.com/pants/br/44d522/?navsrc=left&pageNum=1", "start": 1, "end": 9, "subcategory": "outerwear"},
    {"key": "women_swimsuits", "gender": "women", "category": "women_clothes", "garment_types": ["Swimwear"], "base_url": "https://www.revolve.com/swimsuits-coverups/br/05adb8/?navsrc=left&pageNum=1", "start": 1, "end": 14, "subcategory": "outerwear"},
    {"key": "women_shorts", "gender": "women", "category": "women_clothes", "garment_types": ["Shorts"], "base_url": "https://www.revolve.com/shorts/br/9d2482/?navsrc=subclothing&pageNum=1", "start": 1, "end": 9, "subcategory": "outerwear"},
    {"key": "women_footwear_boots", "gender": "women", "category": "women_accessories", "garment_types": ["Boots"], "base_url": "https://www.revolve.com/shoes-boots/br/59da4f/?navsrc=subShoes", "start": 1, "end": 1, "subcategory": "footwear"},
    {"key": "women_footwear_sandals", "gender": "women", "category": "women_accessories", "garment_types": ["Sandals"], "base_url": "https://www.revolve.com/shoes-sandals/br/016eb5/?navsrc=left", "start": 1, "end": 1, "subcategory": "footwear"},
    {"key": "women_footwear_sneakers", "gender": "women", "category": "women_accessories", "garment_types": ["Sneakers"], "base_url": "https://www.revolve.com/shoes-sneakers/br/2aec17/?navsrc=left", "start": 1, "end": 1, "subcategory": "footwear"},
]


def generate_revolve_targets() -> list[ScrapeTarget]:
    """Generate all Revolve scrape targets."""
    targets = []
    for cat in REVOLVE_CATEGORIES:
        urls = _build_paged_urls(cat["base_url"], cat["start"], cat["end"], "pageNum")
        for url in urls:
            parsed = urlparse(url)
            params = parse_qs(parsed.query)
            page_num = int(params.get("pageNum", ["1"])[0])
            targets.append(ScrapeTarget(
                portal="revolve",
                category=cat["category"],
                url=url,
                source_url=cat["base_url"],
                page_number=page_num,
                category_key=cat["key"],
                gender=cat["gender"],
                catalog_category="footwear" if cat["subcategory"] == "footwear" else "clothing",
                subcategory=cat["subcategory"],
                garment_types=cat["garment_types"],
                priority_group="footwear_priority" if cat["subcategory"] == "footwear" else "clothing_priority",
            ))
    return targets


# ============================================================
# Zara URL Generator
# ============================================================

ZARA_CATEGORIES = [
    {"key": "men_shirts", "gender": "men", "category": "men_clothes", "garment_types": ["Shirts"], "url": "https://www.zara.com/es/es/s-hombre-camisas-l11058.html?v1=2415560", "subcategory": "outerwear", "position": "Upper garment"},
    {"key": "men_tshirts", "gender": "men", "category": "men_clothes", "garment_types": ["T-shirts"], "url": "https://www.zara.com/es/es/s-hombre-camisetas-l11457.html?v1=2415607", "subcategory": "outerwear", "position": "Upper garment"},
    {"key": "men_jackets", "gender": "men", "category": "men_clothes", "garment_types": ["Jackets", "Coats"], "url": "https://www.zara.com/es/es/s-hombre-prendas-exterior-l10774.html?v1=2415758", "subcategory": "outerwear", "position": "Upper garment"},
    {"key": "men_jeans", "gender": "men", "category": "men_clothes", "garment_types": ["Jeans"], "url": "https://www.zara.com/es/es/s-hombre-jeans-l10664.html?v1=2415695", "subcategory": "outerwear", "position": "Lower garment"},
    {"key": "men_hoodies", "gender": "men", "category": "men_clothes", "garment_types": ["Hoodie", "Sweatshirt"], "url": "https://www.zara.com/es/es/s-hombre-sudaderas-l11281.html?v1=2416797", "subcategory": "outerwear", "position": "Upper garment"},
    {"key": "men_polos", "gender": "men", "category": "men_clothes", "garment_types": ["Polo"], "url": "https://www.zara.com/es/es/s-hombre-polos-l10828.html?v1=2415614", "subcategory": "outerwear", "position": "Upper garment"},
    {"key": "men_swimwear", "gender": "men", "category": "men_clothes", "garment_types": ["Swimwear"], "url": "https://www.zara.com/es/es/s-hombre-beachwear-l10460.html?v1=2415750", "subcategory": "outerwear", "position": "Lower garment"},
    {"key": "men_footwear_sneakers", "gender": "men", "category": "accessories", "garment_types": ["Sneakers"], "url": "https://www.zara.com/es/es/s-hombre-zapatos-zapatillas-l11175.html?v1=2300959", "subcategory": "footwear", "position": "Footwear"},
    {"key": "men_footwear_sandals", "gender": "men", "category": "accessories", "garment_types": ["Sandals"], "url": "https://www.zara.com/es/es/s-hombre-zapatos-sandalias-l11168.html?v1=2300981", "subcategory": "footwear", "position": "Footwear"},
    {"key": "men_footwear_boots", "gender": "men", "category": "accessories", "garment_types": ["Boots"], "url": "https://www.zara.com/es/es/s-hombre-zapatos-botas-l11116.html?v1=2300951", "subcategory": "footwear", "position": "Footwear"},
    {"key": "women_dresses", "gender": "women", "category": "women_clothes", "garment_types": ["Dresses"], "url": "https://www.zara.com/es/es/s-mujer-vestidos-l8887.html?v1=2580270", "subcategory": "outerwear", "position": "Upper garment"},
    {"key": "women_shirts", "gender": "women", "category": "women_clothes", "garment_types": ["Shirts", "Blouses"], "url": "https://www.zara.com/es/es/s-mujer-camisas-l9651.html?v1=2580407", "subcategory": "outerwear", "position": "Upper garment"},
    {"key": "women_tshirts", "gender": "women", "category": "women_clothes", "garment_types": ["T-shirts"], "url": "https://www.zara.com/es/es/s-mujer-camisetas-l10252.html?v1=2580457", "subcategory": "outerwear", "position": "Upper garment"},
    {"key": "women_jackets", "gender": "women", "category": "women_clothes", "garment_types": ["Coats", "Jackets"], "url": "https://www.zara.com/es/es/s-mujer-prendas-exterior-l9253.html?v1=2583107", "subcategory": "outerwear", "position": "Upper garment"},
    {"key": "women_skirts", "gender": "women", "category": "women_clothes", "garment_types": ["Skirts"], "url": "https://www.zara.com/es/es/s-mujer-faldas-l9928.html?v1=2581575", "subcategory": "outerwear", "position": "Lower garment"},
    {"key": "women_jeans", "gender": "women", "category": "women_clothes", "garment_types": ["Jeans"], "url": "https://www.zara.com/es/es/s-mujer-jeans-l9082.html?v1=2581708", "subcategory": "outerwear", "position": "Lower garment"},
    {"key": "women_pants", "gender": "women", "category": "women_clothes", "garment_types": ["Pants"], "url": "https://www.zara.com/es/es/s-mujer-pantalones-l10194.html?v1=2581636", "subcategory": "outerwear", "position": "Lower garment"},
    {"key": "women_shorts", "gender": "women", "category": "women_clothes", "garment_types": ["Bermudas", "Shorts"], "url": "https://www.zara.com/es/es/s-mujer-pantalones-shorts-l10240.html?v1=2581741", "subcategory": "outerwear", "position": "Lower garment"},
    {"key": "women_tops", "gender": "women", "category": "women_clothes", "garment_types": ["Tank Top", "Tops", "Crop Tops"], "url": "https://www.zara.com/es/es/s-mujer-tops-l10056.html?v1=2580351", "subcategory": "outerwear", "position": "Upper garment"},
    {"key": "women_swimwear", "gender": "women", "category": "women_clothes", "garment_types": ["Swimwear", "Bikini"], "url": "https://www.zara.com/es/es/s-mujer-beachwear-l8721.html?v1=2581796", "subcategory": "outerwear", "position": "Upper garment"},
    {"key": "women_footwear_all", "gender": "women", "category": "women_accessories", "garment_types": ["Shoes", "Sneakers", "Boots", "Sandals"], "url": "https://www.zara.com/es/es/s-mujer-zapatos-l9705.html?v1=2419285", "subcategory": "footwear", "position": "Footwear"},
    {"key": "kids_boys_collection", "gender": "kids", "category": "kids_clothes", "garment_types": ["T-shirts", "Shirts", "Jeans", "Pants"], "url": "https://www.zara.com/es/es/s-kids-boy-collection-l13926.html?v1=2441332", "subcategory": "outerwear", "position": "Upper garment"},
    {"key": "kids_girls_collection", "gender": "kids", "category": "kids_clothes", "garment_types": ["Dresses", "T-shirts", "Skirts"], "url": "https://www.zara.com/es/es/s-kids-girl-50-l14345.html?v1=2139915", "subcategory": "outerwear", "position": "Upper garment"},
    {"key": "kids_footwear", "gender": "kids", "category": "accessories", "garment_types": ["Shoes", "Sneakers", "Boots"], "url": "https://www.zara.com/es/es/s-kids-shoes-new-all-l15359.html?v1=2422465", "subcategory": "footwear", "position": "Footwear"},
]


def generate_zara_targets() -> list[ScrapeTarget]:
    """Generate all Zara scrape targets (single page per category)."""
    targets = []
    for cat in ZARA_CATEGORIES:
        targets.append(ScrapeTarget(
            portal="zara",
            category=cat["category"],
            url=cat["url"],
            source_url=cat["url"],
            page_number=1,
            category_key=cat["key"],
            gender=cat["gender"],
            catalog_category="footwear" if cat["subcategory"] == "footwear" else "clothing",
            subcategory=cat["subcategory"],
            position=cat.get("position", ""),
            garment_types=cat["garment_types"],
            priority_group="footwear_priority" if cat["subcategory"] == "footwear" else "clothing_priority",
        ))
    return targets


# ============================================================
# HBX (Hypebeast) URL Generator
# ============================================================

HBX_CATEGORIES = [
    {"key": "men_hoodies", "gender": "men", "slug": "hoodies", "start": 1, "end": 3, "limit": 120, "category": "men_clothes", "garment_types": ["Hoodie"]},
    {"key": "men_jackets", "gender": "men", "slug": "jackets", "start": 1, "end": 5, "limit": 120, "category": "men_clothes", "garment_types": ["Jackets"]},
    {"key": "men_jeans", "gender": "men", "slug": "jeans", "start": 1, "end": 2, "limit": 120, "category": "men_clothes", "garment_types": ["Jeans"]},
    {"key": "men_pants", "gender": "men", "slug": "pants", "start": 1, "end": 4, "limit": 120, "category": "men_clothes", "garment_types": ["Pants", "Trousers"]},
    {"key": "men_shirts", "gender": "men", "slug": "shirts", "start": 1, "end": 3, "limit": 120, "category": "men_clothes", "garment_types": ["Shirts"]},
    {"key": "men_shorts", "gender": "men", "slug": "shorts", "start": 1, "end": 3, "limit": 120, "category": "men_clothes", "garment_types": ["Shorts"]},
    {"key": "men_sweatshirts", "gender": "men", "slug": "sweatshirts", "start": 1, "end": 2, "limit": 120, "category": "men_clothes", "garment_types": ["Sweatshirt"]},
    {"key": "men_tshirts", "gender": "men", "slug": "t-shirts", "start": 1, "end": 10, "limit": 120, "category": "men_clothes", "garment_types": ["T-shirts"]},
    {"key": "men_footwear_sneakers", "gender": "men", "slug": "sneakers", "start": 1, "end": 1, "limit": None, "category": "accessories", "garment_types": ["Sneakers"]},
    {"key": "men_footwear_boots", "gender": "men", "slug": "boots", "start": 1, "end": 1, "limit": 60, "category": "accessories", "garment_types": ["Boots"]},
    {"key": "women_dresses", "gender": "women", "slug": "dresses", "start": 1, "end": 1, "limit": 120, "category": "women_clothes", "garment_types": ["Dresses"]},
    {"key": "women_hoodies", "gender": "women", "slug": "hoodies", "start": 1, "end": 3, "limit": 60, "category": "women_clothes", "garment_types": ["Hoodie"]},
    {"key": "women_jeans", "gender": "women", "slug": "jeans", "start": 1, "end": 1, "limit": 120, "category": "women_clothes", "garment_types": ["Jeans"]},
    {"key": "women_pants", "gender": "women", "slug": "pants", "start": 1, "end": 2, "limit": 120, "category": "women_clothes", "garment_types": ["Pants"]},
    {"key": "women_shirts", "gender": "women", "slug": "shirts", "start": 1, "end": 1, "limit": 120, "category": "women_clothes", "garment_types": ["Shirts"]},
    {"key": "women_shorts", "gender": "women", "slug": "shorts", "start": 1, "end": 1, "limit": 120, "category": "women_clothes", "garment_types": ["Shorts"]},
    {"key": "women_skirts", "gender": "women", "slug": "skirts", "start": 1, "end": 1, "limit": 120, "category": "women_clothes", "garment_types": ["Skirts"]},
    {"key": "women_tshirts", "gender": "women", "slug": "t-shirts", "start": 1, "end": 5, "limit": 120, "category": "women_clothes", "garment_types": ["T-shirts"]},
    {"key": "women_tops", "gender": "women", "slug": "tops", "start": 1, "end": 3, "limit": 120, "category": "women_clothes", "garment_types": ["Tops"]},
    {"key": "women_footwear_sneakers", "gender": "women", "slug": "sneakers", "start": 1, "end": 1, "limit": None, "category": "women_accessories", "garment_types": ["Sneakers"]},
    {"key": "women_footwear_boots", "gender": "women", "slug": "boots", "start": 1, "end": 1, "limit": None, "category": "women_accessories", "garment_types": ["Boots"]},
]


def _hbx_paged_urls(gender: str, slug: str, start: int, end: int, limit: Optional[int]) -> list[str]:
    """Generate HBX paginated URLs."""
    urls = []
    for page in range(start, end + 1):
        url = f"https://hbx.com/{gender}/categories/{slug}?page={page}"
        if limit is not None:
            url += f"&limit={limit}"
        urls.append(url)
    return urls


def generate_hbx_targets() -> list[ScrapeTarget]:
    """Generate all HBX scrape targets."""
    targets = []
    for cat in HBX_CATEGORIES:
        urls = _hbx_paged_urls(cat["gender"], cat["slug"], cat["start"], cat["end"], cat.get("limit"))
        for i, url in enumerate(urls):
            targets.append(ScrapeTarget(
                portal="hbx",
                category=cat["category"],
                url=url,
                source_url=urls[0],
                page_number=cat["start"] + i,
                category_key=cat["key"],
                gender=cat["gender"],
                catalog_category="footwear" if "footwear" in cat["key"] else "clothing",
                subcategory="footwear" if "footwear" in cat["key"] else "outerwear",
                garment_types=cat["garment_types"],
                priority_group="footwear_priority" if "footwear" in cat["key"] else "clothing_priority",
            ))
    return targets


# ============================================================
# Mango URL Generator
# ============================================================

MANGO_CATEGORIES = [
    {"key": "men_sweatshirts", "gender": "men", "category": "men_clothes", "garment_types": ["Sweatshirt", "Hoodie"], "url": "https://shop.mango.com/gb/en/c/men/sweatshirts/f0789c5b", "subcategory": "outerwear"},
    {"key": "men_shirts", "gender": "men", "category": "men_clothes", "garment_types": ["Shirts"], "url": "https://shop.mango.com/gb/en/c/men/shirts/85ceefeb", "subcategory": "outerwear"},
    {"key": "men_tshirts", "gender": "men", "category": "men_clothes", "garment_types": ["T-shirts"], "url": "https://shop.mango.com/gb/en/c/men/t-shirts/05a59413", "subcategory": "outerwear"},
    {"key": "men_jeans", "gender": "men", "category": "men_clothes", "garment_types": ["Jeans"], "url": "https://shop.mango.com/gb/en/c/men/jeans/2402cc2c", "subcategory": "outerwear"},
    {"key": "men_jackets", "gender": "men", "category": "men_clothes", "garment_types": ["Jackets"], "url": "https://shop.mango.com/gb/en/c/men/jackets/b5a3a3f6", "subcategory": "outerwear"},
    {"key": "men_shorts", "gender": "men", "category": "men_clothes", "garment_types": ["Shorts", "Bermudas"], "url": "https://shop.mango.com/gb/en/c/men/shorts/b0828e10", "subcategory": "outerwear"},
    {"key": "men_swimwear", "gender": "men", "category": "men_clothes", "garment_types": ["Swimwear"], "url": "https://shop.mango.com/gb/en/c/men/swimwear/59ca330d", "subcategory": "outerwear"},
    {"key": "men_footwear_sneakers", "gender": "men", "category": "accessories", "garment_types": ["Sneakers"], "url": "https://shop.mango.com/gb/en/c/men/shoes/sneakers/43984ea8", "subcategory": "footwear"},
    {"key": "men_footwear_sandals", "gender": "men", "category": "accessories", "garment_types": ["Sandals"], "url": "https://shop.mango.com/gb/en/c/men/shoes/sandals/abd7e3d3", "subcategory": "footwear"},
    {"key": "men_footwear_boots", "gender": "men", "category": "accessories", "garment_types": ["Boots"], "url": "https://shop.mango.com/gb/en/c/men/shoes/boots-and-ankle-boots/cd144354", "subcategory": "footwear"},
    {"key": "women_shorts", "gender": "women", "category": "women_clothes", "garment_types": ["Shorts", "Bermudas"], "url": "https://shop.mango.com/gb/en/c/women/shorts-and-bermuda-shorts/151e18f1", "subcategory": "outerwear"},
    {"key": "women_shirts", "gender": "women", "category": "women_clothes", "garment_types": ["Shirts", "Blouses"], "url": "https://shop.mango.com/gb/en/c/women/shirts---blouses/b8003173", "subcategory": "outerwear"},
    {"key": "women_tshirts", "gender": "women", "category": "women_clothes", "garment_types": ["T-shirts"], "url": "https://shop.mango.com/gb/en/c/women/t-shirts/8e23bdfb", "subcategory": "outerwear"},
    {"key": "women_jackets", "gender": "women", "category": "women_clothes", "garment_types": ["Jackets"], "url": "https://shop.mango.com/gb/en/c/women/jackets/5ef3ad3b", "subcategory": "outerwear"},
    {"key": "women_skirts", "gender": "women", "category": "women_clothes", "garment_types": ["Skirts"], "url": "https://shop.mango.com/gb/en/c/women/skirts/a1a0d939", "subcategory": "outerwear"},
    {"key": "women_jeans", "gender": "women", "category": "women_clothes", "garment_types": ["Jeans"], "url": "https://shop.mango.com/gb/en/c/women/jeans/164d8c42", "subcategory": "outerwear"},
    {"key": "women_dresses", "gender": "women", "category": "women_clothes", "garment_types": ["Dresses", "Jumpsuit"], "url": "https://shop.mango.com/gb/en/c/women/dresses-and-jumpsuits/e6bb8705", "subcategory": "outerwear"},
    {"key": "women_swimwear", "gender": "women", "category": "women_clothes", "garment_types": ["Swimwear", "Bikini"], "url": "https://shop.mango.com/gb/en/c/women/bikinis-and-swimsuits/54542b54", "subcategory": "outerwear"},
    {"key": "women_footwear_sneakers", "gender": "women", "category": "women_accessories", "garment_types": ["Sneakers"], "url": "https://shop.mango.com/gb/en/c/women/shoes/sneakers/c12f407e", "subcategory": "footwear"},
    {"key": "women_footwear_sandals", "gender": "women", "category": "women_accessories", "garment_types": ["Sandals"], "url": "https://shop.mango.com/gb/en/c/women/shoes/flat-sandals/de836d90", "subcategory": "footwear"},
    {"key": "women_footwear_boots", "gender": "women", "category": "women_accessories", "garment_types": ["Boots"], "url": "https://shop.mango.com/gb/en/c/women/shoes/boots-and-ankle-boots/8f9601f5", "subcategory": "footwear"},
    {"key": "kids_girls_new", "gender": "kids", "category": "kids_clothes", "garment_types": ["Dresses", "T-shirts", "Jeans"], "url": "https://shop.mango.com/gb/en/c/kids/girls/new-collection/6d9f57dd", "subcategory": "outerwear"},
    {"key": "kids_boys_new", "gender": "kids", "category": "kids_clothes", "garment_types": ["T-shirts", "Jeans", "Pants"], "url": "https://shop.mango.com/gb/en/c/kids/boys/new-collection/8a277ada", "subcategory": "outerwear"},
    {"key": "kids_girls_footwear", "gender": "kids", "category": "accessories", "garment_types": ["Sneakers", "Sandals", "Boots"], "url": "https://shop.mango.com/gb/en/c/kids/girls/shoes/1f6ce3ab", "subcategory": "footwear"},
    {"key": "kids_boys_footwear", "gender": "kids", "category": "accessories", "garment_types": ["Sneakers", "Sandals", "Boots"], "url": "https://shop.mango.com/gb/en/c/kids/boys/shoes/f3b158de", "subcategory": "footwear"},
]


def generate_mango_targets() -> list[ScrapeTarget]:
    """Generate all Mango scrape targets (single page per category)."""
    targets = []
    for cat in MANGO_CATEGORIES:
        targets.append(ScrapeTarget(
            portal="mango",
            category=cat["category"],
            url=cat["url"],
            source_url=cat["url"],
            page_number=1,
            category_key=cat["key"],
            gender=cat["gender"],
            catalog_category="footwear" if cat["subcategory"] == "footwear" else "clothing",
            subcategory=cat["subcategory"],
            garment_types=cat["garment_types"],
            priority_group="footwear_priority" if cat["subcategory"] == "footwear" else "clothing_priority",
        ))
    return targets


# ============================================================
# Vogue URL Generator
# ============================================================

VOGUE_CATEGORIES = [
    {"key": "women_dresses", "gender": "women", "category": "women_clothes", "garment_types": ["Dresses"], "url": "https://www.vogue.com/shopping/womens/clothing/dresses", "subcategory": "outerwear"},
    {"key": "women_tops", "gender": "women", "category": "women_clothes", "garment_types": ["Tops", "T-shirts", "Shirts"], "url": "https://www.vogue.com/shopping/womens/clothing/tops", "subcategory": "outerwear"},
    {"key": "women_skirts", "gender": "women", "category": "women_clothes", "garment_types": ["Skirts"], "url": "https://www.vogue.com/shopping/womens/clothing/skirts", "subcategory": "outerwear"},
    {"key": "women_jeans", "gender": "women", "category": "women_clothes", "garment_types": ["Jeans"], "url": "https://www.vogue.com/shopping/womens/clothing/jeans", "subcategory": "outerwear"},
    {"key": "women_swimwear", "gender": "women", "category": "women_clothes", "garment_types": ["Swimwear", "Bikini"], "url": "https://www.vogue.com/shopping/womens/clothing/swimwear", "subcategory": "outerwear"},
    {"key": "women_pants", "gender": "women", "category": "women_clothes", "garment_types": ["Pants", "Trousers"], "url": "https://www.vogue.com/shopping/womens/clothing/pants", "subcategory": "outerwear"},
    {"key": "women_jackets", "gender": "women", "category": "women_clothes", "garment_types": ["Jackets", "Blazers"], "url": "https://www.vogue.com/shopping/womens/clothing/jackets", "subcategory": "outerwear"},
    {"key": "women_knitwear", "gender": "women", "category": "women_clothes", "garment_types": ["Knitwear", "Sweaters"], "url": "https://www.vogue.com/shopping/womens/clothing/knitwear", "subcategory": "outerwear"},
    {"key": "women_coats", "gender": "women", "category": "women_clothes", "garment_types": ["Coats"], "url": "https://www.vogue.com/shopping/womens/clothing/coats", "subcategory": "outerwear"},
    {"key": "women_footwear_sneakers", "gender": "women", "category": "women_accessories", "garment_types": ["Sneakers"], "url": "https://www.vogue.com/shopping/womens/shoes/sneakers", "subcategory": "footwear"},
    {"key": "women_footwear_sandals", "gender": "women", "category": "women_accessories", "garment_types": ["Sandals"], "url": "https://www.vogue.com/shopping/womens/shoes/sandals", "subcategory": "footwear"},
    {"key": "women_footwear_boots", "gender": "women", "category": "women_accessories", "garment_types": ["Boots"], "url": "https://www.vogue.com/shopping/womens/shoes/boots", "subcategory": "footwear"},
]


def generate_vogue_targets() -> list[ScrapeTarget]:
    """Generate all Vogue scrape targets."""
    targets = []
    # Individual category pages
    for cat in VOGUE_CATEGORIES:
        targets.append(ScrapeTarget(
            portal="vogue",
            category=cat["category"],
            url=cat["url"],
            source_url=cat["url"],
            page_number=1,
            category_key=cat["key"],
            gender=cat["gender"],
            catalog_category="footwear" if cat["subcategory"] == "footwear" else "clothing",
            subcategory=cat["subcategory"],
            garment_types=cat["garment_types"],
            priority_group="footwear_priority" if cat["subcategory"] == "footwear" else "clothing_priority",
            source_type="shopping_catalog",
        ))
    # All clothing paginated fallback (pages 1-75)
    for page in range(1, 76):
        url = f"https://www.vogue.com/shopping/womens/clothing?page={page}"
        targets.append(ScrapeTarget(
            portal="vogue",
            category="women_clothes",
            url=url,
            source_url="https://www.vogue.com/shopping/womens/clothing",
            page_number=page,
            category_key="women_clothing_all",
            gender="women",
            catalog_category="clothing",
            subcategory="outerwear",
            garment_types=["Dresses", "Shirts", "Tops", "Pants", "Skirts", "Jackets"],
            priority_group="clothing_priority",
            is_fallback=True,
            source_type="shopping_catalog",
        ))
    return targets


# ============================================================
# Shein URL Generator
# ============================================================

SHEIN_CATEGORIES = [
    {"key": "men_clothes", "category": "men_clothes", "gender": "men", "base_url": "https://us.shein.com/RecommendSelection/Men-Clothing-sc-017172963.html", "start": 1, "end": 30},
    {"key": "women_clothes", "category": "women_clothes", "gender": "women", "base_url": "https://us.shein.com/Women-Apparel-c-4436.html", "start": 1, "end": 10},
    {"key": "kids_clothes", "category": "kids_clothes", "gender": "kids", "base_url": "https://us.shein.com/RecommendSelection/Kids-sc-017185550.html", "start": 1, "end": 30},
]


def generate_shein_targets() -> list[ScrapeTarget]:
    """Generate all Shein scrape targets."""
    targets = []
    for cat in SHEIN_CATEGORIES:
        for page in range(cat["start"], cat["end"] + 1):
            sep = "&" if "?" in cat["base_url"] else "?"
            url = f"{cat['base_url']}{sep}page={page}"
            targets.append(ScrapeTarget(
                portal="shein",
                category=cat["category"],
                url=url,
                source_url=url,
                page_number=page,
                category_key=cat["key"],
                gender=cat["gender"],
                catalog_category="clothing",
                subcategory="outerwear",
                garment_types=[],
                priority_group="clothing_priority",
            ))
    return targets


# ============================================================
# Master generator (all portals)
# ============================================================

def generate_all_targets(portal: Optional[str] = None) -> list[ScrapeTarget]:
    """Generate targets for one or all portals."""
    generators = {
        "asos": generate_asos_targets,
        "hm": generate_hm_targets,
        "revolve": generate_revolve_targets,
        "zara": generate_zara_targets,
        "hbx": generate_hbx_targets,
        "hypebeast": generate_hbx_targets,  # alias
        "mango": generate_mango_targets,
        "vogue": generate_vogue_targets,
        "shein": generate_shein_targets,
    }
    if portal:
        gen = generators.get(portal)
        if not gen:
            raise ValueError(f"Unknown portal: {portal}. Use one of: {list(generators.keys())}")
        return gen()
    all_targets = []
    for gen in [generate_asos_targets, generate_hm_targets, generate_revolve_targets,
                generate_zara_targets, generate_hbx_targets, generate_mango_targets,
                generate_vogue_targets, generate_shein_targets]:
        all_targets.extend(gen())
    return all_targets
