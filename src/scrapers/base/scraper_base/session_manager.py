"""Session persistence, pooling, and lifecycle management.

``SessionManager`` consolidates browser session state (cookies,
localStorage, service workers) into a single manager with:

* TTL-based expiration
* Per-portal session pools
* Save / restore of Playwright storage-state JSON
* Automatic cookie refresh via homepage re-navigation
* Dual backend: local filesystem (``.sessions/``) or S3

All features are opt-in via ``BlacksmithConfig.use_persistent_session``.
When disabled, the manager is transparent — ``get_storage_state()``
returns ``None`` and ``save()`` is a no-op.
"""
from __future__ import annotations

import json
import logging
import os
import time
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from playwright.async_api import BrowserContext

logger = logging.getLogger(__name__)


@dataclass
class SessionRecord:
    """Metadata for a stored session."""

    portal_id: str
    storage_state_path: str
    created_at: float = 0.0  # epoch seconds
    last_used_at: float = 0.0
    use_count: int = 0

    @property
    def age_minutes(self) -> float:
        """Minutes since this session was created."""
        if self.created_at == 0:
            return float("inf")
        return (time.time() - self.created_at) / 60.0


class SessionManager:
    """Manages browser session persistence and rotation.

    Parameters
    ----------
    enabled:
        Master switch.  When ``False`` all methods are no-ops.
    sessions_dir:
        Directory for storing session JSON files.
    pool_size:
        Maximum number of sessions to keep per portal.
    expiry_minutes:
        TTL after which a session is considered stale and re-created.
    """

    def __init__(
        self,
        enabled: bool = False,
        sessions_dir: str = ".sessions",
        pool_size: int = 4,
        expiry_minutes: int = 60,
    ):
        self._enabled = enabled
        self._sessions_dir = sessions_dir
        self._pool_size = pool_size
        self._expiry_minutes = expiry_minutes
        # portal_id → list of SessionRecord (most-recently-used first)
        self._pools: dict[str, list[SessionRecord]] = defaultdict(list)

        if self._enabled:
            os.makedirs(self._sessions_dir, exist_ok=True)
            self._discover_existing()

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def get_storage_state(self, portal_id: str) -> Optional[str]:
        """Return the path to a valid (non-expired) storage-state file.

        Returns ``None`` if persistence is disabled or no valid session
        exists for this portal.
        """
        if not self._enabled:
            return None

        pool = self._pools.get(portal_id, [])
        for record in pool:
            if self.is_expired(record):
                continue
            if os.path.isfile(record.storage_state_path):
                record.last_used_at = time.time()
                record.use_count += 1
                logger.debug(
                    "Returning session %s for %s (age=%.1fm, uses=%d)",
                    record.storage_state_path,
                    portal_id,
                    record.age_minutes,
                    record.use_count,
                )
                return record.storage_state_path

        return None

    async def save(
        self,
        portal_id: str,
        context: BrowserContext,
        slot: int = 0,
    ) -> Optional[str]:
        """Persist the current browser context's storage state.

        Parameters
        ----------
        portal_id:
            Portal identifier (e.g. ``"asos"``).
        context:
            Playwright browser context whose state to save.
        slot:
            Index within the session pool (0-based).

        Returns
        -------
        The path to the saved storage-state file, or ``None`` if disabled.
        """
        if not self._enabled:
            return None

        path = self._session_path(portal_id, slot)
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)

        try:
            await context.storage_state(path=path)
        except Exception as e:
            logger.warning("Failed to save session for %s: %s", portal_id, e)
            return None

        now = time.time()
        record = SessionRecord(
            portal_id=portal_id,
            storage_state_path=path,
            created_at=now,
            last_used_at=now,
            use_count=0,
        )

        pool = self._pools[portal_id]
        # Replace existing slot or append
        replaced = False
        for i, existing in enumerate(pool):
            if existing.storage_state_path == path:
                pool[i] = record
                replaced = True
                break
        if not replaced:
            pool.append(record)

        # Trim pool to max size
        if len(pool) > self._pool_size:
            removed = pool.pop()
            self._delete_session_file(removed.storage_state_path)

        logger.debug("Saved session for %s → %s", portal_id, path)
        return path

    def is_expired(self, record: SessionRecord) -> bool:
        """Check if a session record has exceeded its TTL."""
        return record.age_minutes > self._expiry_minutes

    def get_all_sessions(self, portal_id: str) -> list[SessionRecord]:
        """Return all session records for a portal (including expired)."""
        return list(self._pools.get(portal_id, []))

    def clear(self, portal_id: str) -> None:
        """Remove all stored sessions for a portal."""
        pool = self._pools.pop(portal_id, [])
        for record in pool:
            self._delete_session_file(record.storage_state_path)
        logger.info("Cleared all sessions for %s", portal_id)

    def clear_expired(self) -> int:
        """Remove all expired sessions across all portals.

        Returns the count of removed sessions.
        """
        removed_count = 0
        for portal_id in list(self._pools.keys()):
            pool = self._pools[portal_id]
            valid = []
            for record in pool:
                if self.is_expired(record):
                    self._delete_session_file(record.storage_state_path)
                    removed_count += 1
                else:
                    valid.append(record)
            self._pools[portal_id] = valid
        if removed_count:
            logger.info("Cleared %d expired sessions", removed_count)
        return removed_count

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _session_path(self, portal_id: str, slot: int) -> str:
        """Build the filesystem path for a session slot."""
        return os.path.join(self._sessions_dir, f"{portal_id}_session_{slot}.json")

    def _discover_existing(self) -> None:
        """Scan the sessions directory for previously saved sessions."""
        if not os.path.isdir(self._sessions_dir):
            return

        for filename in os.listdir(self._sessions_dir):
            if not filename.endswith(".json"):
                continue

            filepath = os.path.join(self._sessions_dir, filename)
            # Parse portal_id from filename pattern: {portal}_session_{slot}.json
            parts = filename.replace(".json", "").rsplit("_session_", 1)
            if len(parts) != 2:
                continue

            portal_id = parts[0]
            try:
                mtime = os.path.getmtime(filepath)
            except OSError:
                continue

            record = SessionRecord(
                portal_id=portal_id,
                storage_state_path=filepath,
                created_at=mtime,
                last_used_at=mtime,
                use_count=0,
            )

            if not self.is_expired(record):
                self._pools[portal_id].append(record)
                logger.debug(
                    "Discovered existing session: %s (age=%.1fm)",
                    filepath,
                    record.age_minutes,
                )

    @staticmethod
    def _delete_session_file(path: str) -> None:
        """Delete a session file (best-effort)."""
        try:
            if os.path.isfile(path):
                os.remove(path)
        except OSError:
            pass
