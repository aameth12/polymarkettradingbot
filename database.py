"""SQLite persistence layer for trades, wallets, and positions."""
import os
import aiosqlite
from loguru import logger
from config import cfg


_CREATE_TABLES = """
CREATE TABLE IF NOT EXISTS wallets (
    address TEXT PRIMARY KEY,
    composite_score REAL,
    win_rate REAL,
    liquidity_score REAL,
    recent_performance REAL,
    total_trades INTEGER,
    profitable_trades INTEGER,
    portfolio_size REAL,
    first_seen TEXT,
    last_active TEXT,
    score_updated TEXT,
    active INTEGER DEFAULT 1
);

CREATE TABLE IF NOT EXISTS wallet_categories (
    address TEXT,
    category TEXT,
    win_rate REAL,
    trades INTEGER,
    volume REAL,
    PRIMARY KEY (address, category)
);

CREATE TABLE IF NOT EXISTS positions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    whale_address TEXT,
    market_id TEXT,
    market_name TEXT,
    category TEXT,
    entry_time TEXT,
    entry_price REAL,
    entry_size REAL,
    confidence REAL,
    status TEXT DEFAULT 'OPEN',
    exit_time TEXT,
    exit_price REAL,
    exit_reason TEXT,
    pnl REAL,
    pnl_pct REAL,
    result TEXT
);

CREATE TABLE IF NOT EXISTS whale_trades (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    whale_address TEXT,
    market_id TEXT,
    market_name TEXT,
    category TEXT,
    direction TEXT,
    price REAL,
    size REAL,
    detected_at TEXT,
    processed INTEGER DEFAULT 0
);

CREATE TABLE IF NOT EXISTS daily_stats (
    date TEXT PRIMARY KEY,
    trades_executed INTEGER DEFAULT 0,
    wins INTEGER DEFAULT 0,
    losses INTEGER DEFAULT 0,
    pnl REAL DEFAULT 0.0,
    starting_capital REAL
);
"""


async def init_db() -> None:
    os.makedirs(os.path.dirname(cfg.db_path), exist_ok=True)
    async with aiosqlite.connect(cfg.db_path) as db:
        await db.executescript(_CREATE_TABLES)
        await db.commit()
    logger.info("Database initialised at {}", cfg.db_path)


async def get_db():
    return await aiosqlite.connect(cfg.db_path)


async def upsert_wallet(wallet: dict) -> None:
    async with aiosqlite.connect(cfg.db_path) as db:
        await db.execute("""
            INSERT INTO wallets
                (address, composite_score, win_rate, liquidity_score, recent_performance,
                 total_trades, profitable_trades, portfolio_size, first_seen, last_active, score_updated, active)
            VALUES (:address, :composite_score, :win_rate, :liquidity_score, :recent_performance,
                    :total_trades, :profitable_trades, :portfolio_size, :first_seen, :last_active, :score_updated, :active)
            ON CONFLICT(address) DO UPDATE SET
                composite_score=excluded.composite_score,
                win_rate=excluded.win_rate,
                liquidity_score=excluded.liquidity_score,
                recent_performance=excluded.recent_performance,
                total_trades=excluded.total_trades,
                profitable_trades=excluded.profitable_trades,
                portfolio_size=excluded.portfolio_size,
                last_active=excluded.last_active,
                score_updated=excluded.score_updated,
                active=excluded.active
        """, wallet)
        await db.commit()


async def upsert_category(address: str, category: str, win_rate: float, trades: int, volume: float) -> None:
    async with aiosqlite.connect(cfg.db_path) as db:
        await db.execute("""
            INSERT INTO wallet_categories (address, category, win_rate, trades, volume)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(address, category) DO UPDATE SET
                win_rate=excluded.win_rate,
                trades=excluded.trades,
                volume=excluded.volume
        """, (address, category, win_rate, trades, volume))
        await db.commit()


async def get_active_wallets() -> list[dict]:
    async with aiosqlite.connect(cfg.db_path) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT * FROM wallets WHERE active=1 ORDER BY composite_score DESC"
        ) as cur:
            return [dict(r) for r in await cur.fetchall()]


async def get_wallet_categories(address: str) -> list[dict]:
    async with aiosqlite.connect(cfg.db_path) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT * FROM wallet_categories WHERE address=?", (address,)
        ) as cur:
            return [dict(r) for r in await cur.fetchall()]


async def insert_position(pos: dict) -> int:
    async with aiosqlite.connect(cfg.db_path) as db:
        cur = await db.execute("""
            INSERT INTO positions
                (whale_address, market_id, market_name, category, entry_time, entry_price,
                 entry_size, confidence, status)
            VALUES (:whale_address, :market_id, :market_name, :category, :entry_time, :entry_price,
                    :entry_size, :confidence, 'OPEN')
        """, pos)
        await db.commit()
        return cur.lastrowid


async def close_position(position_id: int, exit_time: str, exit_price: float,
                         exit_reason: str, pnl: float, pnl_pct: float, result: str) -> None:
    async with aiosqlite.connect(cfg.db_path) as db:
        await db.execute("""
            UPDATE positions SET
                status='CLOSED', exit_time=?, exit_price=?, exit_reason=?,
                pnl=?, pnl_pct=?, result=?
            WHERE id=?
        """, (exit_time, exit_price, exit_reason, pnl, pnl_pct, result, position_id))
        await db.commit()


async def get_open_positions() -> list[dict]:
    async with aiosqlite.connect(cfg.db_path) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute("SELECT * FROM positions WHERE status='OPEN'") as cur:
            return [dict(r) for r in await cur.fetchall()]


async def log_whale_trade(trade: dict) -> None:
    async with aiosqlite.connect(cfg.db_path) as db:
        await db.execute("""
            INSERT INTO whale_trades
                (whale_address, market_id, market_name, category, direction, price, size, detected_at)
            VALUES (:whale_address, :market_id, :market_name, :category, :direction, :price, :size, :detected_at)
        """, trade)
        await db.commit()


async def update_daily_stats(date: str, starting_capital: float, pnl_delta: float,
                              win: bool | None = None) -> None:
    async with aiosqlite.connect(cfg.db_path) as db:
        await db.execute("""
            INSERT INTO daily_stats (date, trades_executed, wins, losses, pnl, starting_capital)
            VALUES (?, 0, 0, 0, 0, ?)
            ON CONFLICT(date) DO NOTHING
        """, (date, starting_capital))
        if win is None:
            pass
        elif win:
            await db.execute(
                "UPDATE daily_stats SET trades_executed=trades_executed+1, wins=wins+1, pnl=pnl+? WHERE date=?",
                (pnl_delta, date))
        else:
            await db.execute(
                "UPDATE daily_stats SET trades_executed=trades_executed+1, losses=losses+1, pnl=pnl+? WHERE date=?",
                (pnl_delta, date))
        await db.commit()


async def get_daily_stats(date: str) -> dict | None:
    async with aiosqlite.connect(cfg.db_path) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute("SELECT * FROM daily_stats WHERE date=?", (date,)) as cur:
            row = await cur.fetchone()
            return dict(row) if row else None


async def get_daily_pnl(date: str) -> float:
    stats = await get_daily_stats(date)
    return stats["pnl"] if stats else 0.0
