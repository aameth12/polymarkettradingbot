"""Async client for Polymarket CLOB and Gamma REST APIs."""
import asyncio
import time
from typing import Any
import aiohttp
from loguru import logger
from config import cfg

MARKETS_CACHE: dict[str, Any] = {}
MARKETS_CACHE_TS: float = 0
MARKETS_CACHE_TTL: int = 60


class PolymarketClient:
    def __init__(self) -> None:
        self._session: aiohttp.ClientSession | None = None

    async def _get_session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(
                headers={"Content-Type": "application/json"},
                timeout=aiohttp.ClientTimeout(total=10),
            )
        return self._session

    async def close(self) -> None:
        if self._session and not self._session.closed:
            await self._session.close()

    async def _get(self, base: str, path: str, params: dict | None = None,
                   retries: int = 4) -> Any:
        url = f"{base}{path}"
        session = await self._get_session()
        delay = 5
        for attempt in range(retries):
            try:
                async with session.get(url, params=params) as resp:
                    if resp.status == 429:
                        wait = delay * (2 ** attempt)
                        logger.warning("Rate limited on {}, waiting {}s", url, wait)
                        await asyncio.sleep(wait)
                        continue
                    resp.raise_for_status()
                    return await resp.json()
            except aiohttp.ClientError as exc:
                if attempt == retries - 1:
                    logger.error("GET {} failed after {} attempts: {}", url, retries, exc)
                    raise
                await asyncio.sleep(delay * (2 ** attempt))
        return None

    # ── CLOB endpoints ────────────────────────────────────────────────────────

    async def get_markets(self, limit: int = 100, offset: int = 0) -> list[dict]:
        data = await self._get(cfg.polymarket_gamma_base, "/markets", {
            "limit": limit,
            "offset": offset,
            "active": "true",
            "closed": "false",
        })
        return data if isinstance(data, list) else data.get("data", []) if data else []

    async def get_market(self, market_id: str) -> dict | None:
        try:
            data = await self._get(cfg.polymarket_gamma_base, f"/markets/{market_id}")
            return data
        except Exception:
            return None

    async def get_orderbook(self, token_id: str) -> dict | None:
        try:
            data = await self._get(cfg.polymarket_api_base, f"/book", {"token_id": token_id})
            return data
        except Exception:
            return None

    async def get_trades(self, market_id: str | None = None,
                         maker_address: str | None = None,
                         limit: int = 100) -> list[dict]:
        params: dict[str, Any] = {"limit": limit}
        if market_id:
            params["market"] = market_id
        if maker_address:
            params["maker_address"] = maker_address
        data = await self._get(cfg.polymarket_api_base, "/trades", params)
        if data is None:
            return []
        return data if isinstance(data, list) else data.get("data", [])

    async def get_positions(self, user: str) -> list[dict]:
        """Fetch open positions for a given wallet via Gamma API."""
        try:
            data = await self._get(cfg.polymarket_gamma_base, "/positions", {
                "user": user,
                "sizeThreshold": "0.01",
            })
            return data if isinstance(data, list) else data.get("data", []) if data else []
        except Exception as exc:
            logger.warning("get_positions({}) failed: {}", user, exc)
            return []

    async def get_user_activity(self, user: str, limit: int = 100) -> list[dict]:
        """Fetch recent trade activity for a wallet from Gamma API."""
        try:
            data = await self._get(cfg.polymarket_gamma_base, "/activity", {
                "user": user,
                "limit": limit,
            })
            return data if isinstance(data, list) else data.get("data", []) if data else []
        except Exception as exc:
            logger.warning("get_user_activity({}) failed: {}", user, exc)
            return []

    async def get_liquidity_score(self, market_id: str) -> float:
        """Compute a normalized liquidity score [0,1] from orderbook depth + 24h volume."""
        market = await self.get_market(market_id)
        if not market:
            return 0.0
        volume_24h = float(market.get("volume24hr", 0) or 0)
        tokens = market.get("tokens", [])
        total_depth = 0.0
        for token in tokens:
            ob = await self.get_orderbook(token.get("token_id", ""))
            if ob:
                asks = ob.get("asks", [])
                bids = ob.get("bids", [])
                total_depth += sum(float(a.get("size", 0)) for a in asks[:10])
                total_depth += sum(float(b.get("size", 0)) for b in bids[:10])
        depth_score = min(total_depth / 100_000, 1.0)
        volume_score = min(volume_24h / 50_000, 1.0)
        return depth_score * volume_score

    async def get_top_traders(self, limit: int = 50) -> list[dict]:
        """Fetch leaderboard / top traders from Gamma API."""
        try:
            data = await self._get(cfg.polymarket_gamma_base, "/leaderboard", {
                "limit": limit,
                "window": "all",
            })
            return data if isinstance(data, list) else data.get("data", []) if data else []
        except Exception as exc:
            logger.warning("get_top_traders failed: {}", exc)
            return []

    # ── Order execution ───────────────────────────────────────────────────────

    async def place_market_order(self, token_id: str, side: str, size: float,
                                  price: float, slippage: float = 0.005) -> dict | None:
        """
        Place a market order. Returns order receipt or None on failure.

        In production this must be signed with the private key using the
        py-clob-client library. We structure the call here for integration.
        """
        session = await self._get_session()
        if not cfg.polymarket_private_key:
            logger.warning("No private key configured — order placement disabled")
            return None

        max_price = price * (1 + slippage) if side.upper() == "BUY" else price * (1 - slippage)
        payload = {
            "token_id": token_id,
            "price": round(max_price, 4),
            "size": round(size, 2),
            "side": side.upper(),
            "order_type": "MARKET",
        }
        try:
            async with session.post(
                f"{cfg.polymarket_api_base}/order",
                json=payload,
                headers={"POLY_ADDRESS": cfg.polymarket_proxy_wallet,
                         "POLY_SIGNATURE": self._sign_payload(payload)},
            ) as resp:
                resp.raise_for_status()
                return await resp.json()
        except Exception as exc:
            logger.error("place_market_order failed: {}", exc)
            return None

    def _sign_payload(self, payload: dict) -> str:
        """Placeholder — replace with proper EIP-712 signing via py-clob-client."""
        return "0x" + "00" * 65
