# Local Development Mode

The Blacksmith project supports a seamless Local Development Mode for the Python scrapers, enabling you to test, debug, and run scraping jobs on your local machine without needing AWS credentials, S3 buckets, or containerized environments.

## Setup

1. **Install Dependencies**
   Ensure you have installed the base package and the specific portal requirements:
   ```bash
   pip install -e src/scrapers/base
   pip install -r src/scrapers/asos/requirements.txt
   ```

2. **Configure Environment**
   Copy the example environment template to create your local config:
   ```bash
   cp src/scrapers/.env.example src/scrapers/.env
   ```

3. **Activate Local Mode**
   Edit `src/scrapers/.env` and set:
   ```env
   RUN_MODE=local
   ```
   *Note: This tells the `PortalRunner` to use `LocalWriter` instead of `S3Writer`.*

## Running Scrapers Locally

You can execute any portal scraper directly as a standard Python script. 

```bash
# Example: Run the ASOS scraper
python src/scrapers/asos/scraper.py
```

### Outputs

When `RUN_MODE=local` is active, all outputs are written to the local filesystem instead of S3. By default, this is the `./output/` directory (configurable via `LOCAL_OUTPUT_DIR`).

* **Images and Metadata**: Saved to `./output/raw-images/{week_id}/{portal}/{category}/`
* **Scrape Manifests**: Saved to `./output/manifests/{week_id}/{portal}/`

## Docker in Local Mode

If you prefer to run the scrapers locally via Docker (matching the AWS runtime environment closely), you can mount a local directory to capture the output:

```bash
docker build -f src/scrapers/asos/Dockerfile -t blacksmith-asos ./src/scrapers/
docker run -e RUN_MODE=local -v $(pwd)/output:/app/output blacksmith-asos
```

## Local Mode Features

In Local Mode, you can optionally enable advanced debugging features via your `.env` file:
* `HEADLESS=false` (allows you to watch the browser actions, useful for debugging)
* `USE_STEALTH=true` / `USE_HUMAN_BEHAVIOR=true` (test anti-bot features)
* `USE_PERSISTENT_SESSION=true` (maintains cookies between runs in `.sessions/`)
