"""Signal confidence calculation and position sizing."""
from dataclasses import dataclass
from config import cfg
from wallet_scorer import WalletScore


@dataclass
class TradeSignal:
    whale_address: str
    market_id: str
    market_name: str
    category: str
    direction: str        # BUY | SELL
    whale_price: float
    whale_size: float
    whale_portfolio_size: float
    confidence: float     # 0-1
    confidence_pct: float # 0-100
    position_size: float  # USD
    tier: str
    should_trade: bool
    skip_reason: str = ""


def compute_signal_confidence(
    whale: WalletScore,
    category: str,
    market_liquidity: float,
    whale_size: float,
) -> float:
    """
    SIGNAL_CONFIDENCE formula from spec (returns 0-1).
    """
    cat_data = whale.categories.get(category, {})
    cat_win_rate = cat_data.get("win_rate", whale.win_rate)

    # Position size vs portfolio (capped at 1.0)
    pos_vs_portfolio = min(whale_size / max(whale.portfolio_size, 1), 1.0) if whale.portfolio_size else 0.5

    confidence = (
        whale.composite_score * 0.35
        + cat_win_rate * 0.25
        + whale.recent_performance * 0.20
        + market_liquidity * 0.15
        + pos_vs_portfolio * 0.05
    )
    return min(max(confidence, 0.0), 1.0)


def compute_position_size(
    confidence: float,
    capital: float,
    open_positions: int,
    daily_loss_pct: float,
    liquidity_score: float,
    whale_tier: str,
    specialization_strength: float,
) -> float:
    """Apply dynamic position sizing with all risk adjustment factors."""
    pct = _confidence_to_pct(confidence)
    if pct == 0:
        return 0.0

    base = capital * pct

    multiplier = 1.0
    if open_positions >= 3:
        multiplier *= 0.5
    if daily_loss_pct > 0.03:
        multiplier *= 0.75
    if liquidity_score < 0.5:
        multiplier *= 0.8
    if whale_tier == "ELITE":
        multiplier *= 1.1
    if specialization_strength > 2.0:
        multiplier *= 1.2

    final = base * multiplier
    hard_cap = capital * cfg.max_single_trade_pct
    return min(final, hard_cap)


def _confidence_to_pct(confidence: float) -> float:
    if confidence < 0.40:
        return 0.0
    if confidence < 0.55:
        return 0.01
    if confidence < 0.70:
        return 0.025
    if confidence < 0.85:
        return 0.04
    return 0.05


def build_trade_signal(
    whale: WalletScore,
    market_id: str,
    market_name: str,
    category: str,
    direction: str,
    whale_price: float,
    whale_size: float,
    market_liquidity: float,
    open_positions: int,
    daily_loss_pct: float,
    current_capital: float,
    open_positions_value: float,
) -> TradeSignal:
    confidence = compute_signal_confidence(whale, category, market_liquidity, whale_size)
    confidence_pct = confidence * 100

    skip_reason = ""
    should_trade = True

    if market_liquidity < cfg.min_liquidity_score:
        skip_reason = f"Illiquid market ({market_liquidity:.2f})"
        should_trade = False

    if confidence < cfg.min_confidence and should_trade:
        skip_reason = f"Confidence too low ({confidence_pct:.1f}%)"
        should_trade = False

    if not whale.is_specialist(category) and should_trade:
        skip_reason = f"Whale not specialist in {category}"
        should_trade = False

    if daily_loss_pct > cfg.daily_loss_halt_pct and should_trade:
        skip_reason = f"Daily loss halt triggered ({daily_loss_pct*100:.1f}%)"
        should_trade = False

    max_open_value = current_capital * cfg.max_open_position_pct
    if open_positions_value >= max_open_value and should_trade:
        skip_reason = f"Max open positions reached ({open_positions_value:.0f}/{max_open_value:.0f})"
        should_trade = False

    spec_strength = whale.specialization_strength(category)
    position_size = 0.0
    if should_trade:
        position_size = compute_position_size(
            confidence=confidence,
            capital=current_capital,
            open_positions=open_positions,
            daily_loss_pct=daily_loss_pct,
            liquidity_score=market_liquidity,
            whale_tier=whale.tier,
            specialization_strength=spec_strength,
        )
        if position_size < 1.0:
            skip_reason = "Computed position size too small (<$1)"
            should_trade = False

    return TradeSignal(
        whale_address=whale.address,
        market_id=market_id,
        market_name=market_name,
        category=category,
        direction=direction,
        whale_price=whale_price,
        whale_size=whale_size,
        whale_portfolio_size=whale.portfolio_size,
        confidence=confidence,
        confidence_pct=confidence_pct,
        position_size=position_size,
        tier=whale.tier,
        should_trade=should_trade,
        skip_reason=skip_reason,
    )
