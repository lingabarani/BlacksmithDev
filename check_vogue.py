import urllib.request
import re

def fetch(url):
    req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64)'})
    try:
        with urllib.request.urlopen(req) as response:
            html = response.read().decode('utf-8')
            print(f'Fetched {url}: {len(html)} bytes')
            return html
    except Exception as e:
        print(f'Error fetching {url}: {e}')
        return ''

html1 = fetch('https://www.vogue.com/shopping/womens/clothing/dresses')
html2 = fetch('https://www.vogue.com/shopping/womens/clothing/dresses?page=2')
html72 = fetch('https://www.vogue.com/shopping/womens/clothing?page=72')

def count_imgs(html):
    return len(re.findall(r'<img[^>]+>', html))

print(f'Dresses Page 1 imgs: {count_imgs(html1)}')
print(f'Dresses Page 2 imgs: {count_imgs(html2)}')
print(f'Clothing Page 72 imgs: {count_imgs(html72)}')

if html1 == html2:
    print('Page 1 and Page 2 are identical!')
else:
    print('Page 1 and Page 2 differ.')
if html1 == html72:
    print('Page 1 and Page 72 are identical!')

def extract_titles(html):
    matches = re.findall(r'<h2[^>]*>(.*?)</h2>', html)
    return matches[:3]

print('Titles Page 1:', extract_titles(html1))
print('Titles Page 2:', extract_titles(html2))
print('Titles Page 72:', extract_titles(html72))
