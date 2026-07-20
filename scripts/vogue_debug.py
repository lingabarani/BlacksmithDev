import sys
from bs4 import BeautifulSoup
with open("vogue_debug.html", "r", encoding="utf-8") as f:
    soup = BeautifulSoup(f.read(), "html.parser")

print("Testing current Vogue fallback selectors:")
print("1:", len(soup.select('img[class*="responsive-image" i]')))
print("2:", len(soup.select('img[src*="assets.vogue.com"]')))
print("3:", len(soup.select('[class*="SummaryItem" i] img')))
print("4:", len(soup.select('[class*="Product" i] img')))

imgs = soup.find_all("img")
print(f"Found {len(imgs)} total images")
for img in imgs[:5]:
    print(f"- class: {img.get('class')}")
    print(f"  src: {str(img.get('src'))[:80]}...")
