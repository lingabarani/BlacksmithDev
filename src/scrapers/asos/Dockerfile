FROM mcr.microsoft.com/playwright/python:v1.44.0-jammy

WORKDIR /app

# Copy and install shared base package first (build context is src/scrapers/)
COPY base/ ./base/
RUN pip install --upgrade pip setuptools wheel
RUN pip install -e ./base --no-cache-dir

# Install portal-specific deps
COPY asos/requirements.txt .
RUN pip install -r requirements.txt --no-cache-dir

# Install Playwright browsers
RUN playwright install chromium --with-deps

COPY asos/scraper.py .

# Force rebuild: v2 - domcontentloaded fix
CMD ["python", "scraper.py"]
