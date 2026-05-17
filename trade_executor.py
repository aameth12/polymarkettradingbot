"""Trade execution and open position monitoring."""
import asyncio
from datetime import datetime, timezone, timedelta
from loguru import logger

from config import cfg
from polymarket_client import PolymarketClient
from signal_engine import TradeSignal
from database import (
    insert_position, close_position, get_open_positions,
    update_daily_stats, get_daily_pnl,
)
from telegram_notifier import TelegramNotifier

_liquidity_labels = {
    (0.0, 0.3): "ILLIQUID",
    (0.3, 0.6): "MODERATE",
    (0.6, 0.85): "GOOD",
    (0.85, 2.0): "EXCELLENT",
}


def _liquidity_label(score: float) -> str:
    for (lo, hi), label in _liquidity_labels.items():
        if lo <= score < hi:
            return label
    return "EXCELLENT"


class TradeExecutor:
    def __init__(self, client: PolymarketClient, notifier: TelegramNotifier) -> None:
        self._client = client
        self._notifier = notifier

    async def execute(self, signal: TradeSignal, token_id: str, market_liquidity: float) -> int | None:
        """Execute a copy trade. Returns position DB id or None on failure."""
        logger.info(
            "[EXECUTION] {} | {} | ${:.2f} | {:.1f}% confidence",
            signal.whale_address[:10], signal.market_name,
            signal.position_size, signal.confidence_pct,
        )

        receipt = await self._client.place_market_order(
            token_id=token_id,
            side=signal.direction,
            size=signal.position_size,
            price=signal.whale_price,
            slippage=cfg.max_slippage,
        )

        entry_price = signal.whale_price
        if receipt:
            entry_price = float(receipt.get("price", signal.whale_price))
            logger.info("[EXECUTION] Order placed: {}", receipt.get("id", "unknown"))
        else:
            logger.warning("[EXECUTION] Order placement returned None — simulated entry at whale price")

        now = datetime.now(timezone.utc)
        pos_id = await insert_position({
            "whale_address": signal.whale_address,
            "market_id": signal.market_id,
            "market_name": signal.market_name,
            "category": signal.category,
            "entry_time": now.isoformat(),
            "entry_price": entry_price,
            "entry_size": signal.position_size,
            "confidence": signal.confidence,
        })

        max_loss = signal.position_size * 0.03
        await self._notifier.trade_entry(
            whale_addr=signal.whale_address,
            market_name=signal.market_name,
            category=signal.category,
            position_size=signal.position_size,
            confidence_pct=signal.confidence_pct,
            tier=signal.tier,
            entry_price=entry_price,
            liquidity_label=_liquidity_label(market_liquidity),
            max_loss=max_loss,
            timestamp=now.strftime("%H:%M"),
        )

        return pos_id

    async def close(
        self,
        position: dict,
        exit_price: float,
        exit_reason: str,
        daily_stats: dict,
    ) -> None:
        pos_id = position["id"]
        entry_price = position["entry_price"]
        entry_size = position["entry_size"]
        entry_time = datetime.fromisoformat(position["entry_time"])
        now = datetime.now(timezone.utc)

        pnl = entry_size * (exit_price - entry_price) / entry_price
        pnl_pct = (exit_price - entry_price) / entry_price * 100
        result = "WIN" if pnl >= 0 else "LOSS"
        duration_min = int((now - entry_time).total_seconds() / 60)
        duration_str = f"{duration_min}m" if duration_min < 60 else f"{duration_min // 60}h {duration_min % 60}m"

        await close_position(
            position_id=pos_id,
            exit_time=now.isoformat(),
            exit_price=exit_price,
            exit_reason=exit_reason,
            pnl=pnl,
            pnl_pct=pnl_pct,
            result=result,
        )

        date_str = now.date().isoformat()
        await update_daily_stats(date_str, cfg.trading_capital, pnl, win=(pnl >= 0))

        stats = daily_stats
        cumulative_pct = stats.get("pnl", 0) / cfg.trading_capital * 100
        trades_today = stats.get("trades_executed", 0) + 1
        wins_today = stats.get("wins", 0) + (1 if pnl >= 0 else 0)
        wr_today = wins_today / trades_today * 100 if trades_today else 0

        await self._notifier.trade_exit(
            market_name=position["market_name"],
            exit_reason=exit_reason,
            duration=duration_str,
            entry_amount=entry_size,
            entry_price=entry_price,
            exit_amount=entry_size + pnl,
            exit_price=exit_price,
            pnl=pnl,
            pnl_pct=pnl_pct,
            cumulative_today=cumulative_pct,
            win_rate_today=wr_today,
        )

        logger.info(
            "[EXIT] {} | {} | {} | P&L: {:+.2f} ({:+.1f}%)",
            position["whale_address"][:10], position["market_name"],
            exit_reason, pnl, pnl_pct,
        )


class PositionMonitor:
    """
    Monitors all open positions and applies exit logic:
    1. Whale exit (primary)
    2. Stop loss at -3%
    3. Trailing stop if whale hasn't exited
    4. Whale reduces position by 50%
    """

    def __init__(
        self,
        client: PolymarketClient,
        executor: TradeExecutor,
        whale_positions_cache: dict,
    ) -> None:
        self._client = client
        self._executor = executor
        self._whale_cache = whale_positions_cache

    async def run_cycle(self, daily_stats: dict) -> None:
        open_positions = await get_open_positions()
        if not open_positions:
            return

        for pos in open_positions:
            await self._check_position(pos, daily_stats)

    async def _check_position(self, pos: dict, daily_stats: dict) -> None:
        whale = pos["whale_address"]
        market_id = pos["market_id"]
        entry_price = pos["entry_price"]

        market = await self._client.get_market(market_id)
        if not market:
            return

        tokens = market.get("tokens", [])
        if not tokens:
            return
        current_price = float(tokens[0].get("price", entry_price) or entry_price)

        pnl_pct = (current_price - entry_price) / entry_price if entry_price else 0

        # Stop loss at -3%
        if pnl_pct <= -0.03:
            logger.warning("[STOP LOSS] {} | {} | {:.1f}%", whale[:10], pos["market_name"], pnl_pct * 100)
            await self._executor.close(pos, current_price, "Stop Loss", daily_stats)
            return

        # Check if whale has exited
        whale_positions = self._whale_cache.get(whale, [])
        whale_still_in = any(
            p.get("market_id") == market_id or p.get("conditionId") == market_id
            for p in whale_positions
        )

        if not whale_still_in:
            safety_price = current_price * 1.02 if pnl_pct > 0 else current_price
            await self._executor.close(pos, safety_price, "Whale Exit", daily_stats)
            return

        # Trailing stop if profitable (whale entry - 2%)
        if pnl_pct > 0:
            trailing_stop = entry_price * 0.98
            if current_price < trailing_stop:
                await self._executor.close(pos, current_price, "Trailing Stop", daily_stats)

        # Check if whale reduced position by 50%+
        whale_acts = await self._client.get_user_activity(whale, limit=10)
        for act in whale_acts:
            act_market = act.get("market", {})
            act_mid = act_market.get("conditionId", "") if isinstance(act_market, dict) else ""
            if act_mid == market_id:
                orig_size = float(act.get("original_size", 0) or 0)
                cur_size = float(act.get("size", orig_size) or orig_size)
                if orig_size and cur_size < orig_size * 0.5:
                    entry_size = pos["entry_size"]
                    half_size = entry_size / 2
                    logger.info("[PARTIAL EXIT] {} reduced position 50%+, mirroring", whale[:10])
                    partial_pos = dict(pos)
                    partial_pos["entry_size"] = half_size
                    await self._executor.close(partial_pos, current_price, "Whale Partial Exit", daily_stats)
                    break
