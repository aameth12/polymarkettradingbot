"""Central configuration loaded from environment variables."""
import os
from dataclasses import dataclass, field
from dotenv import load_dotenv

load_dotenv()


@dataclass
class Config:
    # Polymarket
    polymarket_api_key: str = field(default_factory=lambda: os.getenv("POLYMARKET_API_KEY", ""))
    polymarket_private_key: str = field(default_factory=lambda: os.getenv("POLYMARKET_PRIVATE_KEY", ""))
    polymarket_proxy_wallet: str = field(default_factory=lambda: os.getenv("POLYMARKET_PROXY_WALLET", ""))

    # RPC / blockchain
    eth_rpc_url: str = field(default_factory=lambda: os.getenv("ETH_RPC_URL", ""))
    polygonscan_api_key: str = field(default_factory=lambda: os.getenv("POLYGONSCAN_API_KEY", ""))

    # Telegram
    telegram_bot_token: str = field(default_factory=lambda: os.getenv("TELEGRAM_BOT_TOKEN", ""))
    telegram_chat_id: str = field(default_factory=lambda: os.getenv("TELEGRAM_CHAT_ID", ""))

    # Capital & risk
    trading_capital: float = field(default_factory=lambda: float(os.getenv("TRADING_CAPITAL", "1000.0")))
    max_open_position_pct: float = field(default_factory=lambda: float(os.getenv("MAX_OPEN_POSITION_PCT", "0.20")))
    max_single_trade_pct: float = field(default_factory=lambda: float(os.getenv("MAX_SINGLE_TRADE_PCT", "0.05")))
    daily_loss_halt_pct: float = field(default_factory=lambda: float(os.getenv("DAILY_LOSS_HALT_PCT", "0.03")))
    min_confidence: float = field(default_factory=lambda: float(os.getenv("MIN_CONFIDENCE", "0.55")))

    # Composite score weights
    w1_win_rate: float = 0.30
    w2_liquidity: float = 0.20
    w3_recent_perf: float = 0.35
    w4_market_confidence: float = 0.15

    # Wallet filtering thresholds
    min_composite_score: float = 0.65
    min_win_rate: float = 0.45
    min_liquidity_score: float = 0.30
    min_portfolio_size: float = 1000.0
    min_account_age_days: int = 7
    inactive_days_threshold: int = 7
    dormant_days_threshold: int = 30

    # Execution
    max_slippage: float = 0.005
    execution_timeout_sec: int = 5
    poll_interval_sec: int = 5
    score_refresh_interval_sec: int = 3600

    # DB / logging
    db_path: str = field(default_factory=lambda: os.getenv("DB_PATH", "data/trades.db"))
    log_level: str = field(default_factory=lambda: os.getenv("LOG_LEVEL", "INFO"))

    # Polymarket endpoints
    polymarket_api_base: str = "https://clob.polymarket.com"
    polymarket_gamma_base: str = "https://gamma-api.polymarket.com"

    # Specialization minimums
    min_category_win_rate: float = 0.55
    min_category_trades: int = 10
    min_category_volume: float = 1000.0


cfg = Config()
