"""Centralized configuration loader for the Blacksmith scraping framework.

Reads all feature flags and settings from environment variables (with optional
.env file support via python-dotenv).  Every field has a safe default that
preserves the current production behaviour — all new features are OFF by
default.

Usage::

    from scraper_base.config import get_config
    cfg = get_config()
    if cfg.use_stealth:
        ...
"""
from __future__ import annotations

import logging
import os
from dataclasses import dataclass, field
from typing import Optional

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Attempt to load .env file (best-effort, never fatal)
# ---------------------------------------------------------------------------
_ENV_LOADED = False


def _load_dotenv() -> None:
    """Load .env file if python-dotenv is available."""
    global _ENV_LOADED
    if _ENV_LOADED:
        return
    _ENV_LOADED = True
    try:
        from dotenv import load_dotenv  # type: ignore[import-untyped]

        # Search order: BLACKSMITH_ENV_FILE → src/scrapers/.env → cwd/.env
        env_file = os.environ.get("BLACKSMITH_ENV_FILE", "")
        if env_file and os.path.isfile(env_file):
            load_dotenv(env_file, override=False)
            logger.debug("Loaded env from BLACKSMITH_ENV_FILE=%s", env_file)
            return

        # Walk up from cwd looking for .env
        candidates = [
            os.path.join(os.getcwd(), ".env"),
            os.path.join(os.getcwd(), "src", "scrapers", ".env"),
        ]
        for candidate in candidates:
            if os.path.isfile(candidate):
                load_dotenv(candidate, override=False)
                logger.debug("Loaded env from %s", candidate)
                return
    except ImportError:
        pass  # python-dotenv not installed — rely on real env vars


# ---------------------------------------------------------------------------
# Helper: parse env vars with type coercion
# ---------------------------------------------------------------------------

def _env_bool(key: str, default: bool = False) -> bool:
    """Read an env var as a boolean (true/1/yes → True)."""
    val = os.environ.get(key, "").strip().lower()
    if not val:
        return default
    return val in ("true", "1", "yes", "on")


def _env_int(key: str, default: int) -> int:
    """Read an env var as an integer."""
    val = os.environ.get(key, "").strip()
    if not val:
        return default
    try:
        return int(val)
    except ValueError:
        logger.warning("Invalid int for %s=%s, using default %d", key, val, default)
        return default


def _env_float(key: str, default: float) -> float:
    """Read an env var as a float."""
    val = os.environ.get(key, "").strip()
    if not val:
        return default
    try:
        return float(val)
    except ValueError:
        logger.warning("Invalid float for %s=%s, using default %s", key, val, default)
        return default


def _env_str(key: str, default: str = "") -> str:
    """Read an env var as a string."""
    return os.environ.get(key, default).strip()


# ---------------------------------------------------------------------------
# Configuration dataclass
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class BlacksmithConfig:
    """Immutable configuration snapshot read from environment variables.

    Every field defaults to the current production behaviour so that
    existing deployments require zero changes.
    """

    # --- Execution mode ---
    run_mode: str = "aws"                     # "local" | "aws"

    # --- Browser ---
    headless: bool = True
    launch_mode: str = "playwright"           # "playwright" | "local_chrome"
    chrome_path: str = ""                     # Custom Chrome executable path
    persistent_context: bool = False
    incognito: bool = False
    browser_reuse: bool = False

    # --- Stealth / Anti-bot ---
    use_stealth: bool = False                 # Enable enhanced stealth injection
    use_human_behavior: bool = False          # Enable mouse/scroll/typing simulation

    # --- Session persistence ---
    use_persistent_session: bool = False
    session_pool_size: int = 4
    session_expiry_minutes: int = 60
    session_storage_backend: str = "local"    # "local" | "s3"

    # --- Retry ---
    retry_on_captcha: bool = True
    retry_on_blocked: bool = True
    retry_max_delay_seconds: float = 60.0

    # --- Local mode ---
    local_output_dir: str = "./output"        # Where LocalWriter saves files

    # --- Logging ---
    log_level: str = "INFO"

    @property
    def is_local(self) -> bool:
        """True when running in local development mode."""
        return self.run_mode.lower() == "local"

    @property
    def is_aws(self) -> bool:
        """True when running in AWS (ECS/Fargate) mode."""
        return not self.is_local


# ---------------------------------------------------------------------------
# Singleton accessor
# ---------------------------------------------------------------------------

_cached_config: Optional[BlacksmithConfig] = None


def get_config(*, force_reload: bool = False) -> BlacksmithConfig:
    """Return the global ``BlacksmithConfig`` singleton.

    On first call (or when *force_reload* is ``True``), reads all environment
    variables and builds a fresh config snapshot.
    """
    global _cached_config
    if _cached_config is not None and not force_reload:
        return _cached_config

    _load_dotenv()

    _cached_config = BlacksmithConfig(
        # Execution mode
        run_mode=_env_str("RUN_MODE", "aws"),
        # Browser
        headless=_env_bool("HEADLESS", True),
        launch_mode=_env_str("LAUNCH_MODE", "playwright"),
        chrome_path=_env_str("CHROME_PATH", ""),
        persistent_context=_env_bool("PERSISTENT_CONTEXT", False),
        incognito=_env_bool("INCOGNITO", False),
        browser_reuse=_env_bool("BROWSER_REUSE", False),
        # Stealth
        use_stealth=_env_bool("USE_STEALTH", False),
        use_human_behavior=_env_bool("USE_HUMAN_BEHAVIOR", False),
        # Session
        use_persistent_session=_env_bool("USE_PERSISTENT_SESSION", False),
        session_pool_size=_env_int("SESSION_POOL_SIZE", 4),
        session_expiry_minutes=_env_int("SESSION_EXPIRY_MINUTES", 60),
        session_storage_backend=_env_str("SESSION_STORAGE_BACKEND", "local"),
        # Retry
        retry_on_captcha=_env_bool("RETRY_ON_CAPTCHA", True),
        retry_on_blocked=_env_bool("RETRY_ON_BLOCKED", True),
        retry_max_delay_seconds=_env_float("RETRY_MAX_DELAY_SECONDS", 60.0),
        # Local mode
        local_output_dir=_env_str("LOCAL_OUTPUT_DIR", "./output"),
        # Logging
        log_level=_env_str("LOG_LEVEL", "INFO"),
    )

    logger.info(
        "BlacksmithConfig loaded: run_mode=%s headless=%s "
        "use_stealth=%s use_human_behavior=%s use_persistent_session=%s",
        _cached_config.run_mode,
        _cached_config.headless,
        _cached_config.use_stealth,
        _cached_config.use_human_behavior,
        _cached_config.use_persistent_session,
    )
    return _cached_config


def reset_config() -> None:
    """Clear the cached config (useful for testing)."""
    global _cached_config
    _cached_config = None
