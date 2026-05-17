"""Telegram notification service with retry and fallback logging."""
import asyncio
from loguru import logger

try:
    from telegram import Bot
    from telegram.error import TelegramError
    _TELEGRAM_AVAILABLE = True
except ImportError:
    _TELEGRAM_AVAILABLE = False
    logger.warning("python-telegram-bot not installed; Telegram alerts disabled")

from config import cfg


class TelegramNotifier:
    def __init__(self) -> None:
        self._bot: "Bot | None" = None
        if _TELEGRAM_AVAILABLE and cfg.telegram_bot_token:
            self._bot = Bot(token=cfg.telegram_bot_token)

    async def _send(self, text: str, retries: int = 4) -> None:
        if not self._bot or not cfg.telegram_chat_id:
            logger.info("[TELEGRAM FALLBACK] {}", text)
            return
        delay = 30
        for attempt in range(retries):
            try:
                await self._bot.send_message(
                    chat_id=cfg.telegram_chat_id,
                    text=text,
                    parse_mode="HTML",
                )
                return
            except Exception as exc:
                if attempt == retries - 1:
                    logger.error("Telegram delivery failed after {} attempts: {}", retries, exc)
                    logger.info("[TELEGRAM FALLBACK] {}", text)
                    return
                logger.warning("Telegram delivery failed (attempt {}): {}", attempt + 1, exc)
                await asyncio.sleep(delay)

    async def trade_entry(
        self,
        whale_addr: str,
        market_name: str,
        category: str,
        position_size: float,
        confidence_pct: float,
        tier: str,
        entry_price: float,
        liquidity_label: str,
        max_loss: float,
        timestamp: str,
    ) -> None:
        short_addr = f"{whale_addr[:6]}…{whale_addr[-4:]}" if len(whale_addr) > 10 else whale_addr
        msg = (
            "🚀 <b>WHALE COPY - ENTRY</b>\n"
            "━━━━━━━━━━━━━━━━━━\n"
            f"Whale: <code>{short_addr}</code>\n"
            f"Market: {market_name}\n"
            f"Category: {category}\n"
            f"Your Position: <b>${position_size:.2f}</b> (Confidence: {confidence_pct:.1f}%)\n"
            f"Whale Tier: <b>{tier}</b>\n"
            f"Entry Price: {entry_price:.4f}\n"
            f"Market Liquidity: {liquidity_label}\n"
            f"Max Risk: ${max_loss:.2f}\n"
            "━━━━━━━━━━━━━━━━━━\n"
            f"Time: {timestamp} UTC"
        )
        await self._send(msg)

    async def trade_exit(
        self,
        market_name: str,
        exit_reason: str,
        duration: str,
        entry_amount: float,
        entry_price: float,
        exit_amount: float,
        exit_price: float,
        pnl: float,
        pnl_pct: float,
        cumulative_today: float,
        win_rate_today: float,
    ) -> None:
        result_emoji = "✅ WIN" if pnl >= 0 else "❌ LOSS"
        pnl_sign = "+" if pnl >= 0 else ""
        today_sign = "+" if cumulative_today >= 0 else ""
        msg = (
            "📊 <b>WHALE COPY - EXIT</b>\n"
            "━━━━━━━━━━━━━━━━━━\n"
            f"Market: {market_name}\n"
            f"Exit Reason: {exit_reason}\n"
            f"Duration: {duration}\n"
            f"Entry: ${entry_amount:.2f} @ {entry_price:.4f}\n"
            f"Exit:  ${exit_amount:.2f} @ {exit_price:.4f}\n"
            f"P&L: <b>{pnl_sign}${pnl:.2f} ({pnl_sign}{pnl_pct:.1f}%)</b>\n"
            f"Status: {result_emoji}\n"
            "━━━━━━━━━━━━━━━━━━\n"
            f"Cumulative Today: {today_sign}{cumulative_today:.1f}% (Win Rate: {win_rate_today:.0f}%)"
        )
        await self._send(msg)

    async def risk_warning(self, daily_loss_pct: float, open_count: int) -> None:
        msg = (
            "⚠️ <b>RISK WARNING</b>\n"
            "━━━━━━━━━━━━━━━━━━\n"
            f"Daily loss threshold reached: <b>-{daily_loss_pct*100:.1f}%</b>\n"
            "Action: ⛔ Trading <b>HALTED</b> for rest of day\n"
            f"Open Positions: {open_count}\n"
            "Action: Consider manual review\n"
            "━━━━━━━━━━━━━━━━━━\n"
            "Resume: Tomorrow 00:00 UTC"
        )
        await self._send(msg)

    async def daily_summary(
        self,
        trades: int,
        win_rate: float,
        pnl: float,
        pnl_pct: float,
        best_market: str,
        best_pct: float,
        worst_market: str,
        worst_pct: float,
        top_whale: str,
        whale_trades: int,
        whale_wins: int,
        current_capital: float,
        initial_capital: float,
    ) -> None:
        pnl_sign = "+" if pnl >= 0 else ""
        short_whale = f"{top_whale[:6]}…{top_whale[-4:]}" if len(top_whale) > 10 else top_whale
        msg = (
            "📈 <b>DAILY SUMMARY</b>\n"
            "━━━━━━━━━━━━━━━━━━\n"
            f"Trades Executed: {trades}\n"
            f"Win Rate: {win_rate:.0f}%\n"
            f"Profit/Loss: <b>{pnl_sign}${pnl:.2f} ({pnl_sign}{pnl_pct:.1f}% of capital)</b>\n"
            f"Best Trade: {best_market} +{best_pct:.1f}%\n"
            f"Worst Trade: {worst_market} {worst_pct:.1f}%\n"
            f"Top Whale: {short_whale} ({whale_trades} trades, {whale_wins} wins)\n"
            "━━━━━━━━━━━━━━━━━━\n"
            f"Capital: ${current_capital:.2f} (Started: ${initial_capital:.2f})"
        )
        await self._send(msg)

    async def system_alert(self, message: str) -> None:
        await self._send(f"🔧 <b>SYSTEM</b>: {message}")

    async def whale_trade_skipped(self, whale_addr: str, market: str, reason: str) -> None:
        short_addr = f"{whale_addr[:6]}…{whale_addr[-4:]}" if len(whale_addr) > 10 else whale_addr
        logger.info("[SKIP] {} | {} | {}", short_addr, market, reason)
