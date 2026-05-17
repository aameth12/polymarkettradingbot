"""Real-time whale trade detector — polls Polymarket for new positions."""
import asyncio
from datetime import datetime, timezone
from loguru import logger

from config import cfg
from polymarket_client import PolymarketClient
from wallet_scorer import WalletScore, classify_market
from signal_engine import build_trade_signal, TradeSignal
from database import (
    log_whale_trade, get_open_positions, get_daily_pnl,
)
from trade_executor import TradeExecutor
from telegram_notifier import TelegramNotifier


class TradeDetector:
    def __init__(
        self,
        client: PolymarketClient,
        executor: TradeExecutor,
        notifier: TelegramNotifier,
        whale_scores: list[WalletScore],
    ) -> None:
        self._client = client
        self._executor = executor
        self._notifier = notifier
        self._whales: dict[str, WalletScore] = {w.address: w for w in whale_scores}

        # Track seen trades to avoid duplicates: market_id → set of whale addresses
        self._seen: dict[str, set[str]] = {}
        # Cache whale positions for monitor
        self.whale_positions_cache: dict[str, list] = {}

    def update_whales(self, whale_scores: list[WalletScore]) -> None:
        self._whales = {w.address: w for w in whale_scores}

    async def poll(self) -> None:
        """Single poll cycle — check every tracked whale for new positions."""
        open_positions = await get_open_positions()
        open_market_whale = {
            (p["market_id"], p["whale_address"]) for p in open_positions
        }
        open_count = len(open_positions)
        open_value = sum(p["entry_size"] for p in open_positions)

        today = datetime.now(timezone.utc).date().isoformat()
        daily_loss_pct = abs(min(await get_daily_pnl(today), 0.0)) / cfg.trading_capital

        tasks = [
            self._check_whale(
                whale, open_market_whale, open_count, open_value, daily_loss_pct
            )
            for whale in self._whales.values()
        ]
        await asyncio.gather(*tasks, return_exceptions=True)

    async def _check_whale(
        self,
        whale: WalletScore,
        open_market_whale: set,
        open_count: int,
        open_value: float,
        daily_loss_pct: float,
    ) -> None:
        try:
            positions = await self._client.get_positions(whale.address)
            self.whale_positions_cache[whale.address] = positions

            for pos in positions:
                market_id = pos.get("conditionId") or pos.get("market_id", "")
                if not market_id:
                    continue

                if (market_id, whale.address) in open_market_whale:
                    continue

                if market_id in self._seen.get(whale.address, set()):
                    continue

                market = await self._client.get_market(market_id)
                if not market:
                    continue

                market_name = market.get("question", market_id)
                category = classify_market(market_name)

                tokens = market.get("tokens", [])
                entry_price = float(tokens[0].get("price", 0.5) or 0.5) if tokens else 0.5
                whale_size = float(pos.get("size", 0) or 0)
                direction = "BUY" if float(pos.get("outcomeIndex", 0)) == 0 else "SELL"

                market_liquidity = await self._client.get_liquidity_score(market_id)

                # Max 3 concurrent trades from same whale
                whale_open = sum(
                    1 for (mid, wa) in open_market_whale if wa == whale.address
                )
                if whale_open >= 3:
                    logger.debug("[SKIP] {} — max 3 trades per whale", whale.address[:10])
                    self._mark_seen(whale.address, market_id)
                    continue

                signal = build_trade_signal(
                    whale=whale,
                    market_id=market_id,
                    market_name=market_name,
                    category=category,
                    direction=direction,
                    whale_price=entry_price,
                    whale_size=whale_size,
                    market_liquidity=market_liquidity,
                    open_positions=open_count,
                    daily_loss_pct=daily_loss_pct,
                    current_capital=cfg.trading_capital,
                    open_positions_value=open_value,
                )

                await log_whale_trade({
                    "whale_address": whale.address,
                    "market_id": market_id,
                    "market_name": market_name,
                    "category": category,
                    "direction": direction,
                    "price": entry_price,
                    "size": whale_size,
                    "detected_at": datetime.now(timezone.utc).isoformat(),
                })

                if not signal.should_trade:
                    await self._notifier.whale_trade_skipped(
                        whale.address, market_name, signal.skip_reason
                    )
                    self._mark_seen(whale.address, market_id)
                    continue

                logger.info(
                    "[DETECTION] {} entered {} ({}) — {:.1f}% confidence",
                    whale.address[:10], market_name, category, signal.confidence_pct,
                )

                token_id = tokens[0].get("token_id", "") if tokens else ""
                await self._executor.execute(signal, token_id, market_liquidity)
                self._mark_seen(whale.address, market_id)

        except Exception as exc:
            logger.warning("[DETECTOR] Error checking {}: {}", whale.address[:10], exc)

    def _mark_seen(self, address: str, market_id: str) -> None:
        self._seen.setdefault(address, set()).add(market_id)
