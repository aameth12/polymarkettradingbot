"""
Polymarket Whale-Copying Trading Bot
Entry point — orchestrates all phases of the trading loop.
"""
import asyncio
import signal
import sys
from datetime import datetime, timezone, time as dtime
from loguru import logger

from config import cfg
from database import init_db, get_open_positions, get_daily_pnl, update_daily_stats
from polymarket_client import PolymarketClient
from wallet_scorer import refresh_whale_list
from trade_detector import TradeDetector
from trade_executor import TradeExecutor, PositionMonitor
from telegram_notifier import TelegramNotifier
from health_monitor import HealthMonitor
from analytics import send_daily_summary

_SHUTDOWN = asyncio.Event()


def _handle_signal(*_) -> None:
    logger.info("Shutdown signal received — stopping gracefully")
    _SHUTDOWN.set()


def _configure_logging() -> None:
    logger.remove()
    logger.add(
        sys.stderr,
        level=cfg.log_level,
        format="[{time:YYYY-MM-DD HH:mm:ss}] [{level}] {message}",
    )
    logger.add(
        "logs/bot_{time:YYYY-MM-DD}.log",
        level="DEBUG",
        rotation="00:00",
        retention="30 days",
        format="[{time:YYYY-MM-DD HH:mm:ss}] [{level}] {message}",
    )


async def _score_refresh_loop(
    client: PolymarketClient,
    detector: TradeDetector,
) -> None:
    """Refresh whale scores every hour."""
    while not _SHUTDOWN.is_set():
        await asyncio.sleep(cfg.score_refresh_interval_sec)
        if _SHUTDOWN.is_set():
            break
        try:
            logger.info("Hourly whale score refresh starting")
            whales = await refresh_whale_list(client, top_n=20)
            detector.update_whales(whales)
            logger.info("Whale list updated: {} active whales", len(whales))
        except Exception as exc:
            logger.error("Whale refresh error: {}", exc)


async def _trading_loop(
    detector: TradeDetector,
    monitor: PositionMonitor,
    notifier: TelegramNotifier,
) -> None:
    """Poll for new whale trades and monitor open positions every 5-10 seconds."""
    halt_alerted = False
    while not _SHUTDOWN.is_set():
        today = datetime.now(timezone.utc).date().isoformat()
        starting_capital = cfg.trading_capital
        await update_daily_stats(today, starting_capital, 0.0, win=None)

        daily_pnl = await get_daily_pnl(today)
        daily_loss_pct = abs(min(daily_pnl, 0.0)) / cfg.trading_capital

        if daily_loss_pct >= cfg.daily_loss_halt_pct:
            if not halt_alerted:
                open_positions = await get_open_positions()
                await notifier.risk_warning(daily_loss_pct, len(open_positions))
                halt_alerted = True
            await asyncio.sleep(60)
            continue

        halt_alerted = False

        from database import get_daily_stats
        stats = await get_daily_stats(today) or {}

        try:
            await detector.poll()
        except Exception as exc:
            logger.error("Detector poll error: {}", exc)

        try:
            await monitor.run_cycle(stats)
        except Exception as exc:
            logger.error("Monitor cycle error: {}", exc)

        await asyncio.sleep(cfg.poll_interval_sec)


async def _health_loop(health: HealthMonitor) -> None:
    while not _SHUTDOWN.is_set():
        await asyncio.sleep(300)
        if _SHUTDOWN.is_set():
            break
        try:
            await health.run_cycle()
        except Exception as exc:
            logger.error("Health monitor error: {}", exc)


async def _daily_summary_loop(notifier: TelegramNotifier) -> None:
    """Send daily summary at 23:55 UTC each day."""
    while not _SHUTDOWN.is_set():
        now = datetime.now(timezone.utc)
        target = now.replace(hour=23, minute=55, second=0, microsecond=0)
        if now >= target:
            target = target.replace(day=target.day + 1)
        wait_sec = (target - now).total_seconds()
        try:
            await asyncio.wait_for(_SHUTDOWN.wait(), timeout=wait_sec)
        except asyncio.TimeoutError:
            pass
        if _SHUTDOWN.is_set():
            break
        try:
            await send_daily_summary(notifier)
        except Exception as exc:
            logger.error("Daily summary error: {}", exc)


async def main() -> None:
    import os
    os.makedirs("logs", exist_ok=True)
    os.makedirs("data", exist_ok=True)

    _configure_logging()

    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, _handle_signal)

    logger.info("=" * 60)
    logger.info("Polymarket Whale-Copying Trading Bot starting")
    logger.info("Capital: ${:.2f}", cfg.trading_capital)
    logger.info("Min confidence: {:.0f}%", cfg.min_confidence * 100)
    logger.info("Max open: {:.0f}% | Max per trade: {:.0f}%",
                cfg.max_open_position_pct * 100, cfg.max_single_trade_pct * 100)
    logger.info("=" * 60)

    await init_db()

    client = PolymarketClient()
    notifier = TelegramNotifier()
    await notifier.system_alert("Bot started — initialising whale list")

    try:
        whales = await refresh_whale_list(client, top_n=20)
        logger.info("Initial whale list: {} wallets", len(whales))
    except Exception as exc:
        logger.warning("Initial whale refresh failed: {} — starting with empty list", exc)
        whales = []

    executor = TradeExecutor(client, notifier)
    detector = TradeDetector(client, executor, notifier, whales)
    monitor = PositionMonitor(client, executor, detector.whale_positions_cache)
    health = HealthMonitor(client, notifier)

    await notifier.system_alert(
        f"Whale list ready: {len(whales)} active wallets. Trading loop starting."
    )

    tasks = [
        asyncio.create_task(_trading_loop(detector, monitor, notifier), name="trading"),
        asyncio.create_task(_score_refresh_loop(client, detector), name="scorer"),
        asyncio.create_task(_health_loop(health), name="health"),
        asyncio.create_task(_daily_summary_loop(notifier), name="daily_summary"),
    ]

    await _SHUTDOWN.wait()

    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)

    await client.close()
    await notifier.system_alert("Bot stopped gracefully")
    logger.info("Shutdown complete")


if __name__ == "__main__":
    asyncio.run(main())
