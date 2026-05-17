"""Analytics: daily summary builder and performance metrics."""
import aiosqlite
from datetime import datetime, timezone, date
from loguru import logger

from config import cfg
from database import get_daily_stats
from telegram_notifier import TelegramNotifier


async def send_daily_summary(notifier: TelegramNotifier) -> None:
    today = datetime.now(timezone.utc).date().isoformat()
    stats = await get_daily_stats(today)
    if not stats:
        logger.info("No trades today, skipping daily summary")
        return

    trades = stats["trades_executed"]
    wins = stats["wins"]
    losses = stats["losses"]
    pnl = stats["pnl"]
    pnl_pct = pnl / cfg.trading_capital * 100 if cfg.trading_capital else 0
    win_rate = wins / trades * 100 if trades else 0

    async with aiosqlite.connect(cfg.db_path) as db:
        db.row_factory = aiosqlite.Row

        async with db.execute("""
            SELECT market_name, pnl_pct FROM positions
            WHERE DATE(exit_time)=? AND status='CLOSED'
            ORDER BY pnl_pct DESC LIMIT 1
        """, (today,)) as cur:
            best = await cur.fetchone()
        best_market = best["market_name"] if best else "N/A"
        best_pct = best["pnl_pct"] if best else 0.0

        async with db.execute("""
            SELECT market_name, pnl_pct FROM positions
            WHERE DATE(exit_time)=? AND status='CLOSED'
            ORDER BY pnl_pct ASC LIMIT 1
        """, (today,)) as cur:
            worst = await cur.fetchone()
        worst_market = worst["market_name"] if worst else "N/A"
        worst_pct = worst["pnl_pct"] if worst else 0.0

        async with db.execute("""
            SELECT whale_address, COUNT(*) as cnt, SUM(CASE WHEN result='WIN' THEN 1 ELSE 0 END) as w
            FROM positions
            WHERE DATE(exit_time)=? AND status='CLOSED'
            GROUP BY whale_address
            ORDER BY cnt DESC LIMIT 1
        """, (today,)) as cur:
            top_whale_row = await cur.fetchone()
        top_whale = top_whale_row["whale_address"] if top_whale_row else "N/A"
        whale_trades = top_whale_row["cnt"] if top_whale_row else 0
        whale_wins = top_whale_row["w"] if top_whale_row else 0

    current_capital = cfg.trading_capital + pnl

    await notifier.daily_summary(
        trades=trades,
        win_rate=win_rate,
        pnl=pnl,
        pnl_pct=pnl_pct,
        best_market=best_market,
        best_pct=best_pct,
        worst_market=worst_market,
        worst_pct=worst_pct,
        top_whale=top_whale,
        whale_trades=whale_trades,
        whale_wins=whale_wins,
        current_capital=current_capital,
        initial_capital=cfg.trading_capital,
    )
