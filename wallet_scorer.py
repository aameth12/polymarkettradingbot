"""Wallet scoring engine — composite score + specialization profiles."""
import asyncio
from datetime import datetime, timezone, timedelta
from dataclasses import dataclass, field
from loguru import logger

from config import cfg
from polymarket_client import PolymarketClient
from database import upsert_wallet, upsert_category, get_active_wallets, get_wallet_categories

MARKET_CATEGORIES = ["POLITICS", "CRYPTO", "SPORTS", "FINANCE", "MISCELLANEOUS"]

_CATEGORY_KEYWORDS: dict[str, list[str]] = {
    "POLITICS": ["election", "president", "senate", "congress", "vote", "party", "biden",
                 "trump", "democrat", "republican", "legislation", "bill", "governor"],
    "CRYPTO": ["bitcoin", "btc", "ethereum", "eth", "crypto", "token", "defi", "nft",
               "blockchain", "altcoin", "usdc", "solana", "bnb", "coinbase"],
    "SPORTS": ["nba", "nfl", "mlb", "nhl", "soccer", "football", "basketball", "tennis",
               "golf", "superbowl", "championship", "world cup", "olympic", "game"],
    "FINANCE": ["stock", "fed", "interest rate", "gdp", "cpi", "inflation", "earnings",
                "s&p", "nasdaq", "dow", "recession", "oil", "gold", "commodity"],
}


def classify_market(market_name: str) -> str:
    name_lower = market_name.lower()
    for cat, keywords in _CATEGORY_KEYWORDS.items():
        if any(kw in name_lower for kw in keywords):
            return cat
    return "MISCELLANEOUS"


@dataclass
class WalletScore:
    address: str
    composite_score: float = 0.0
    win_rate: float = 0.0
    liquidity_score: float = 0.0
    recent_performance: float = 0.0
    market_confidence: float = 0.0
    total_trades: int = 0
    profitable_trades: int = 0
    portfolio_size: float = 0.0
    last_active: datetime | None = None
    categories: dict[str, dict] = field(default_factory=dict)
    tier: str = "IGNORE"

    def is_eligible(self) -> bool:
        if self.composite_score < cfg.min_composite_score:
            return False
        if self.win_rate < cfg.min_win_rate:
            return False
        if self.liquidity_score < cfg.min_liquidity_score:
            return False
        if self.portfolio_size < cfg.min_portfolio_size:
            return False
        if self.last_active is None:
            return False
        cutoff = datetime.now(timezone.utc) - timedelta(days=cfg.inactive_days_threshold)
        if self.last_active < cutoff:
            return False
        return True

    def win_rate_tier(self) -> str:
        if self.win_rate < 0.45:
            return "IGNORE"
        if self.win_rate < 0.55:
            return "LOW"
        if self.win_rate < 0.70:
            return "MEDIUM"
        if self.win_rate < 0.85:
            return "HIGH"
        return "ELITE"

    def win_rate_multiplier(self) -> float:
        tier = self.win_rate_tier()
        return {"IGNORE": 0.0, "LOW": 0.3, "MEDIUM": 0.7, "HIGH": 1.0, "ELITE": 1.2}[tier]

    def specialization_strength(self, category: str) -> float:
        cat_data = self.categories.get(category)
        if not cat_data or self.win_rate == 0:
            return 0.0
        total_volume = sum(c.get("volume", 0) for c in self.categories.values()) or 1
        cat_vol = cat_data.get("volume", 0)
        cat_wr = cat_data.get("win_rate", 0)
        return (cat_wr / self.win_rate) * (cat_vol / total_volume)

    def is_specialist(self, category: str) -> bool:
        cat_data = self.categories.get(category)
        if not cat_data:
            return False
        return (
            cat_data.get("win_rate", 0) > cfg.min_category_win_rate
            and cat_data.get("trades", 0) >= cfg.min_category_trades
            and cat_data.get("volume", 0) >= cfg.min_category_volume
        )


def _liquidity_multiplier(score: float) -> float:
    if score < 0.30:
        return 0.0
    if score < 0.60:
        return 0.8
    if score < 0.85:
        return 1.0
    return 1.1


def _market_confidence_multiplier(strength: float) -> float:
    if strength < 1.0:
        return 0.7
    if strength < 1.5:
        return 1.0
    if strength < 2.0:
        return 1.1
    return 1.2


async def compute_wallet_score(
    address: str,
    client: PolymarketClient,
) -> WalletScore:
    score = WalletScore(address=address)

    activity = await client.get_user_activity(address, limit=100)
    positions = await client.get_positions(address)

    if not activity:
        logger.debug("No activity for wallet {}", address)
        return score

    score.total_trades = len(activity)
    score.profitable_trades = sum(
        1 for t in activity if float(t.get("profit", 0) or 0) > 0
    )
    score.win_rate = (score.profitable_trades / score.total_trades
                      if score.total_trades else 0.0)

    score.portfolio_size = sum(
        float(p.get("value", 0) or 0) for p in positions
    )

    timestamps = [t.get("timestamp") or t.get("createdAt") for t in activity if t.get("timestamp") or t.get("createdAt")]
    if timestamps:
        latest_ts = max(timestamps)
        try:
            score.last_active = datetime.fromisoformat(latest_ts.replace("Z", "+00:00"))
        except Exception:
            score.last_active = datetime.now(timezone.utc)

    recent = activity[:30]
    recent_wins = sum(1 for t in recent if float(t.get("profit", 0) or 0) > 0)
    recent_wr = recent_wins / len(recent) if recent else 0.0
    profits = [float(t.get("profit", 0) or 0) for t in recent]
    costs = [abs(float(t.get("amount", 1) or 1)) for t in recent]
    avg_roi = (sum(p / c for p, c in zip(profits, costs) if c > 0) / len(profits)
               if profits else 0.0)
    score.recent_performance = (recent_wr * 0.6) + (min(avg_roi / 0.20, 1.0) * 0.4)

    losing_streak = 0
    max_streak = 0
    for t in activity:
        if float(t.get("profit", 0) or 0) <= 0:
            losing_streak += 1
            max_streak = max(max_streak, losing_streak)
        else:
            losing_streak = 0
    if max_streak >= 5:
        score.recent_performance *= 0.8

    cat_stats: dict[str, dict] = {}
    for t in activity:
        mkt_name = t.get("market", {}).get("question", "") if isinstance(t.get("market"), dict) else ""
        cat = classify_market(mkt_name)
        if cat not in cat_stats:
            cat_stats[cat] = {"wins": 0, "total": 0, "volume": 0.0}
        cat_stats[cat]["total"] += 1
        cat_stats[cat]["volume"] += abs(float(t.get("amount", 0) or 0))
        if float(t.get("profit", 0) or 0) > 0:
            cat_stats[cat]["wins"] += 1

    score.categories = {
        cat: {
            "win_rate": (v["wins"] / v["total"] if v["total"] else 0.0),
            "trades": v["total"],
            "volume": v["volume"],
        }
        for cat, v in cat_stats.items()
    }

    best_cat_strength = max(
        (score.specialization_strength(c) for c in score.categories), default=0.0
    )
    score.market_confidence = _market_confidence_multiplier(best_cat_strength)

    avg_liq = 0.3
    for pos in positions[:3]:
        mkt_id = pos.get("market_id") or pos.get("conditionId", "")
        if mkt_id:
            liq = await client.get_liquidity_score(mkt_id)
            avg_liq = max(avg_liq, liq)
    score.liquidity_score = avg_liq

    score.composite_score = (
        cfg.w1_win_rate * score.win_rate
        + cfg.w2_liquidity * score.liquidity_score
        + cfg.w3_recent_perf * score.recent_performance
        + cfg.w4_market_confidence * (score.market_confidence / 1.2)
    )

    score.tier = score.win_rate_tier()

    await upsert_wallet({
        "address": address,
        "composite_score": score.composite_score,
        "win_rate": score.win_rate,
        "liquidity_score": score.liquidity_score,
        "recent_performance": score.recent_performance,
        "total_trades": score.total_trades,
        "profitable_trades": score.profitable_trades,
        "portfolio_size": score.portfolio_size,
        "first_seen": datetime.now(timezone.utc).isoformat(),
        "last_active": score.last_active.isoformat() if score.last_active else "",
        "score_updated": datetime.now(timezone.utc).isoformat(),
        "active": 1 if score.is_eligible() else 0,
    })

    for cat, cdata in score.categories.items():
        await upsert_category(address, cat, cdata["win_rate"], cdata["trades"], cdata["volume"])

    return score


async def refresh_whale_list(
    client: PolymarketClient,
    top_n: int = 20,
) -> list[WalletScore]:
    logger.info("Refreshing whale list (top {})", top_n)
    top_traders = await client.get_top_traders(limit=top_n * 3)
    addresses = [t.get("proxy_wallet") or t.get("address", "") for t in top_traders if t.get("proxy_wallet") or t.get("address")]

    scores: list[WalletScore] = []
    tasks = [compute_wallet_score(addr, client) for addr in addresses if addr]
    results = await asyncio.gather(*tasks, return_exceptions=True)

    for res in results:
        if isinstance(res, Exception):
            logger.warning("Score computation error: {}", res)
            continue
        if res.is_eligible():
            scores.append(res)

    scores.sort(key=lambda s: s.composite_score, reverse=True)
    top = scores[:top_n]
    logger.info("Whale list refreshed: {} eligible wallets", len(top))
    return top
