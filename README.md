# Polymarket Whale-Copying Trading Bot

An autonomous trading bot that identifies top-performing wallets on [Polymarket](https://polymarket.com), scores them with a custom composite algorithm, and copies their trades in real-time with dynamic position sizing and risk management.

---

## How It Works

1. **Wallet Discovery** — fetches the Polymarket leaderboard and scores every wallet using a composite formula (win rate, liquidity, recent performance, market-specific confidence).
2. **Whale Shortlist** — keeps a rolling top-20 list of eligible wallets, refreshed every hour.
3. **Trade Detection** — polls every 5–10 seconds for new positions opened by tracked whales.
4. **Signal Confidence** — calculates a 0–100% confidence score for each detected trade before acting.
5. **Position Sizing** — sizes your copy trade at 1–5% of capital, adjusted for liquidity, daily P&L, and whale tier.
6. **Execution** — places a market order on Polymarket within 2–5 seconds of detection.
7. **Exit Management** — monitors every open position and exits on whale exit, -3% stop-loss, trailing stop, or 50% whale reduction.
8. **Telegram Alerts** — sends entry, exit, risk warning, and daily summary notifications.
9. **Health Monitoring** — checks API connectivity, memory, and disk every 5 minutes.

---

## Prerequisites

| Requirement | Notes |
|---|---|
| Python 3.9+ | 3.11 recommended |
| Polygon RPC node | [Alchemy](https://www.alchemy.com) or [Infura](https://infura.io) free tier works |
| Polymarket account | Needs a funded proxy wallet on Polygon |
| Telegram bot | Create one via [@BotFather](https://t.me/BotFather) |

---

## Quick Start

### 1. Clone the repository

```bash
git clone https://github.com/aameth12/polymarkettradingbot.git
cd polymarkettradingbot
```

### 2. Run the setup script

```bash
chmod +x setup.sh
./setup.sh
```

This creates a Python virtual environment, installs all dependencies, and copies `.env.example` to `.env`.

### 3. Configure your API keys

Open `.env` and fill in every value:

```bash
nano .env
```

```env
# Polymarket
POLYMARKET_API_KEY=your_polymarket_api_key_here
POLYMARKET_PRIVATE_KEY=your_private_key_hex_here      # hex, no 0x prefix
POLYMARKET_PROXY_WALLET=your_proxy_wallet_address_here

# Polygon RPC
ETH_RPC_URL=https://polygon-mainnet.g.alchemy.com/v2/YOUR_KEY
POLYGONSCAN_API_KEY=your_polygonscan_api_key_here

# Telegram
TELEGRAM_BOT_TOKEN=123456789:ABCdef...
TELEGRAM_CHAT_ID=your_chat_id_here

# Capital & risk (adjust to your situation)
TRADING_CAPITAL=1000.0
MAX_OPEN_POSITION_PCT=0.20     # max 20% of capital in open positions
MAX_SINGLE_TRADE_PCT=0.05      # max 5% per trade
DAILY_LOSS_HALT_PCT=0.03       # halt trading after -3% daily loss
MIN_CONFIDENCE=0.55            # skip trades below 55% confidence
```

See [Getting Your API Keys](#getting-your-api-keys) below for step-by-step instructions on each key.

### 4. Start the bot

```bash
source venv/bin/activate
python main.py
```

You will see structured logs in the terminal and a startup Telegram message confirming the bot is live.

---

## Getting Your API Keys

### Polymarket API key + proxy wallet

1. Go to [polymarket.com](https://polymarket.com) and connect your MetaMask wallet (Polygon network).
2. Fund your wallet with USDC on Polygon (minimum ~$50 to make meaningful trades).
3. Polymarket uses a **proxy wallet** system. After your first trade the proxy address appears in your account settings — copy it as `POLYMARKET_PROXY_WALLET`.
4. The `POLYMARKET_PRIVATE_KEY` is the **private key of the proxy wallet** (not your MetaMask key). Export it from MetaMask: Account → Export Private Key. Remove the `0x` prefix before pasting.

> **Security**: never share your private key. Store `.env` outside version control (it is already in `.gitignore`).

### Polygon RPC (Alchemy)

1. Create a free account at [alchemy.com](https://www.alchemy.com).
2. Create a new app → select **Polygon Mainnet**.
3. Copy the HTTPS endpoint and paste it as `ETH_RPC_URL`.

### Polygonscan API key

1. Register at [polygonscan.com](https://polygonscan.com).
2. Go to **My Account → API Keys → Add**.
3. Paste the key as `POLYGONSCAN_API_KEY`.

### Telegram bot token + chat ID

1. Message [@BotFather](https://t.me/BotFather) on Telegram → `/newbot` → follow the prompts.
2. Copy the token (format: `123456789:ABCdef...`) as `TELEGRAM_BOT_TOKEN`.
3. To get your chat ID, message [@userinfobot](https://t.me/userinfobot) — it replies with your numeric ID. Use that as `TELEGRAM_CHAT_ID`.
4. Start your new bot (`/start`) so it can send you messages.

---

## Deployment Options

### Option A — Run locally (simplest)

```bash
source venv/bin/activate
python main.py
```

Keep the terminal open or use `tmux`/`screen`:

```bash
tmux new -s bot
source venv/bin/activate
python main.py
# detach: Ctrl+B then D
```

### Option B — systemd service (Linux, auto-restart)

1. Edit `polymarket-bot.service` — replace `YOUR_USER` and both `/path/to/...` placeholders:

```ini
User=alice
WorkingDirectory=/home/alice/polymarkettradingbot
ExecStart=/home/alice/polymarkettradingbot/venv/bin/python main.py
EnvironmentFile=/home/alice/polymarkettradingbot/.env
```

2. Install and enable:

```bash
sudo cp polymarket-bot.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now polymarket-bot
```

3. Check status and logs:

```bash
sudo systemctl status polymarket-bot
sudo journalctl -u polymarket-bot -f
```

### Option C — Docker (isolated, portable)

```bash
cp .env.example .env   # edit .env first
docker compose up -d
docker compose logs -f
```

Data and logs are persisted in `./data` and `./logs` on the host.

---

## Configuration Reference

All settings live in `.env`. The defaults below reflect the "Medium Risk" profile from the spec.

| Variable | Default | Description |
|---|---|---|
| `TRADING_CAPITAL` | `1000.0` | Total USD available to the bot |
| `MAX_OPEN_POSITION_PCT` | `0.20` | Max fraction of capital in open positions |
| `MAX_SINGLE_TRADE_PCT` | `0.05` | Max fraction of capital per single trade |
| `DAILY_LOSS_HALT_PCT` | `0.03` | Daily loss % that halts trading for the day |
| `MIN_CONFIDENCE` | `0.55` | Minimum signal confidence to copy a trade |
| `DB_PATH` | `data/trades.db` | SQLite database location |
| `LOG_LEVEL` | `INFO` | Logging verbosity (`DEBUG`, `INFO`, `WARNING`) |

### Composite score weights (inside `config.py`)

| Weight | Default | Controls |
|---|---|---|
| `w1_win_rate` | `0.30` | Historical win rate (last 100 trades) |
| `w2_liquidity` | `0.20` | Market depth and 24 h volume |
| `w3_recent_perf` | `0.35` | Performance of last 30 trades |
| `w4_market_confidence` | `0.15` | Whale's category specialisation |

After 100+ live trades, adjust these weights based on what's actually predictive in your data.

---

## Position Sizing Logic

```
Signal Confidence → Position Size % of Capital
< 40%             → SKIP
40–55%            → 1.0%
55–70%            → 2.5%
70–85%            → 4.0%
85–100%           → 5.0%
```

Multipliers applied on top:

| Condition | Multiplier |
|---|---|
| 3+ open trades already | × 0.50 |
| Daily loss > 3% | × 0.75 |
| Liquidity score < 0.5 | × 0.80 |
| Whale is ELITE tier (>85% win rate) | × 1.10 |
| Whale is a specialist in this category | × 1.20 |

Hard caps: 5% per trade, 20% total open.

---

## Exit Conditions

Positions are closed (in priority order) when:

1. **Whale exits** — the tracking wallet closes or reduces its position.
2. **Stop loss** — your position reaches -3% P&L.
3. **Trailing stop** — price falls below whale's entry price minus 2% while you are profitable.
4. **Whale halves position** — whale reduces by >50%; bot mirrors with a partial close.
5. **Market resolution** — Polymarket auto-settles the position.

---

## Telegram Alerts

The bot sends four types of messages:

**Trade entry**
```
🚀 WHALE COPY - ENTRY
━━━━━━━━━━━━━━━━━━
Whale: 0x1234…abcd
Market: Will BTC exceed $100k in 2025?
Category: CRYPTO
Your Position: $360.00 (Confidence: 72.0%)
Whale Tier: HIGH
Entry Price: 0.6200
Market Liquidity: GOOD
Max Risk: $10.80
━━━━━━━━━━━━━━━━━━
Time: 14:23 UTC
```

**Trade exit**
```
📊 WHALE COPY - EXIT
━━━━━━━━━━━━━━━━━━
Market: Will BTC exceed $100k in 2025?
Exit Reason: Whale Exit
Duration: 11m
Entry: $360.00 @ 0.6200
Exit:  $388.50 @ 0.6700
Profit/Loss: +$28.50 (+7.9%)
Status: ✅ WIN
━━━━━━━━━━━━━━━━━━
Cumulative Today: +2.8% (Win Rate: 67%)
```

**Daily summary** — sent at 23:55 UTC every night.

**Risk warning** — sent immediately when the daily -3% loss threshold is hit.

---

## File Structure

```
polymarkettradingbot/
├── main.py                  # Entry point & async orchestrator
├── config.py                # All settings from .env
├── database.py              # SQLite async persistence
├── polymarket_client.py     # Polymarket REST API client
├── wallet_scorer.py         # Composite score & specialisation engine
├── signal_engine.py         # Confidence calculation & position sizing
├── trade_detector.py        # Real-time whale position polling
├── trade_executor.py        # Order execution & position monitoring
├── telegram_notifier.py     # Telegram alert templates
├── health_monitor.py        # API / memory / disk health checks
├── analytics.py             # Daily summary builder
├── requirements.txt         # Python dependencies
├── setup.sh                 # One-command local setup
├── Dockerfile               # Container image
├── docker-compose.yml       # Docker Compose with volume mounts
├── polymarket-bot.service   # systemd unit file
├── .env.example             # API key template
└── .gitignore
```

---

## Enabling Live Order Execution

By default the bot runs in **observation mode** — it detects trades and sizes positions but the actual `place_market_order` call will log a warning and skip if `POLYMARKET_PRIVATE_KEY` is not set.

To enable real order placement:

1. Set `POLYMARKET_PRIVATE_KEY` in `.env`.
2. Install the official signing library:
   ```bash
   pip install py-clob-client
   ```
3. Replace the `_sign_payload` stub in `polymarket_client.py` with a proper EIP-712 signed order using `py-clob-client`. The Polymarket developer docs at [docs.polymarket.com](https://docs.polymarket.com) cover the exact signing flow.

---

## Safety Checklist Before Going Live

- [ ] API keys set and verified in `.env`
- [ ] Telegram bot can send you messages (`/start` the bot first)
- [ ] Database directory exists (`data/`) — created automatically on first run
- [ ] Tested with a small `TRADING_CAPITAL` value (e.g. `$50`) first
- [ ] Reviewed and accepted all risk parameters
- [ ] 24/7 uptime plan in place (tmux, systemd, or Docker)
- [ ] `POLYMARKET_PRIVATE_KEY` only added when ready for live trading
- [ ] Logs directory writable (`logs/`)

---

## Logs

Logs rotate daily and are kept for 30 days:

```
logs/bot_2025-05-17.log
logs/bot_2025-05-18.log
...
```

To tail live:
```bash
tail -f logs/bot_$(date +%Y-%m-%d).log
```

---

## Disclaimer

This bot is provided for educational purposes. Prediction market trading carries significant financial risk. Past performance of tracked wallets does not guarantee future results. Never trade with funds you cannot afford to lose.
