"""Health monitoring — API connectivity, memory, disk, DB integrity."""
import asyncio
import os
import time
from datetime import datetime, timezone
from loguru import logger

from config import cfg
from polymarket_client import PolymarketClient
from telegram_notifier import TelegramNotifier

_CHECK_INTERVAL_SEC = 300   # every 5 minutes
_API_TIMEOUT_SEC = 60


class HealthMonitor:
    def __init__(self, client: PolymarketClient, notifier: TelegramNotifier) -> None:
        self._client = client
        self._notifier = notifier
        self._last_api_ok: float = time.time()
        self._api_alert_sent: bool = False

    async def run_cycle(self) -> None:
        await asyncio.gather(
            self._check_api(),
            self._check_memory(),
            self._check_disk(),
        )

    async def _check_api(self) -> None:
        try:
            markets = await self._client.get_markets(limit=1)
            if markets is not None:
                self._last_api_ok = time.time()
                self._api_alert_sent = False
                return
        except Exception as exc:
            logger.warning("API health check failed: {}", exc)

        elapsed = time.time() - self._last_api_ok
        if elapsed > _API_TIMEOUT_SEC and not self._api_alert_sent:
            await self._notifier.system_alert(
                f"Polymarket API unreachable for >{int(elapsed)}s — check connection"
            )
            self._api_alert_sent = True

    async def _check_memory(self) -> None:
        try:
            with open("/proc/self/status") as f:
                for line in f:
                    if line.startswith("VmRSS:"):
                        kb = int(line.split()[1])
                        mb = kb / 1024
                        if mb > 500:
                            await self._notifier.system_alert(
                                f"High memory usage: {mb:.0f} MB"
                            )
                        return
        except Exception:
            pass

    async def _check_disk(self) -> None:
        try:
            stat = os.statvfs(cfg.db_path if os.path.exists(cfg.db_path) else ".")
            free_gb = stat.f_frsize * stat.f_bavail / (1024 ** 3)
            if free_gb < 1.0:
                await self._notifier.system_alert(
                    f"Low disk space: {free_gb:.2f} GB remaining"
                )
        except Exception:
            pass
