# AutoQuant Architecture

## Overview

AutoQuant follows a four-layer architecture with an AI Agent loop tying the layers together into an autonomous optimization system.

```
+-----------+    +-----------+    +-----------+    +-----------+
|   Data    | -> | Strategy  | -> | Backtest  | -> | Simulate  |
| (prepare) |    | (strategy)|    | (backtest)|    | (simulate)|
+-----------+    +-----------+    +-----------+    +-----------+
      ^                |                |                |
      |                v                v                |
      +--------- AI Agent Loop (program.md) <-----------+
```

The Agent reads a single strategy file, runs backtests against historical data, evaluates scores, and decides whether to keep or discard each change. This "one file, one metric" design keeps the system simple and auditable.

---

## Data Layer (`prepare.py`)

**Status: LOCKED** -- the Agent must not modify this file.

### DataProvider ABC

All data sources implement the `DataProvider` abstract base class with three methods:

| Method | Purpose |
|--------|---------|
| `fetch_daily(code, start, end)` | Historical OHLCV bars |
| `fetch_financials(code, period)` | Financial statement data |
| `fetch_stock_list()` | Full A-share stock listing |

Every provider normalizes its output to a common schema: `date, open, high, low, close, volume` with dates formatted as `YYYY-MM-DD`.

### Providers

| Provider | Module | Cost | Notes |
|----------|--------|------|-------|
| **AKShare** | `akshare` | Free | Default primary source. Handles both Chinese and English column names. |
| **BaoStock** | `baostock` | Free | Secondary source. Requires login/logout per session. Codes prefixed `sh.`/`sz.` internally. |
| **Tushare** | `tushare` | Free tier + token | Optional. Requires `TUSHARE_TOKEN` environment variable. Codes use `.SH`/`.SZ` suffix. |

### Fallback Chain

Providers are initialized in order: AKShare, BaoStock, Tushare (if token present). For financial data and stock lists, the system tries each provider in order until one succeeds. For daily prices, all available providers are queried for cross-validation.

### Cross-Validation

When multiple providers return data for the same stock, the system compares closing prices on overlapping dates. If any day shows a deviation greater than **0.5%** between two sources, a warning is logged:

```
Data anomaly for 000001: 3 days with >0.5% deviation between akshare and baostock
```

The first provider's data is used as the canonical result.

### Parquet Caching

All fetched data is cached locally as Parquet files under three directories:

| Directory | Contents | Cache key format |
|-----------|----------|-----------------|
| `data/daily/` | Daily OHLCV prices | `{code}_{start}_{end}.parquet` |
| `data/financial/` | Financial statements | `{code}_{period}.parquet` |
| `data/meta/` | Stock lists | `stock_list.parquet` |

Subsequent calls for the same key return the cached Parquet file without hitting the network.

---

## Strategy Layer (`strategy.py`)

**Status: MUTABLE** -- this is the ONLY file the Agent modifies.

### Data Structures

```python
@dataclass
class Signal:
    code: str           # Stock code (e.g., "000001")
    action: str         # "buy" | "sell" | "hold"
    price: float        # Target execution price
    reason: str         # Human-readable decision reasoning

@dataclass
class Position:
    code: str               # Stock code
    shares: int             # Number of shares held
    avg_cost: float         # Average cost price
    current_value: float    # Current market value
    unrealized_pnl: float   # Unrealized profit/loss
    buy_date: str           # Buy date (for T+1 enforcement)

@dataclass
class Portfolio:
    cash: float
    holdings: dict          # dict[str, Position]
    total_value: float
```

### Strategy Class Interface

The `Strategy` class must implement three methods:

| Method | Input | Output | Purpose |
|--------|-------|--------|---------|
| `select_stocks(date, stock_pool)` | Date string, DataFrame of stocks | `list[str]` of codes | Filter the universe to tradeable candidates |
| `generate_signals(date, holdings, data)` | Date, current positions, price history dict | `list[Signal]` | Produce buy/sell/hold signals |
| `position_size(signal, portfolio)` | A single Signal, current Portfolio | `float` (0.0 to 1.0) | Fraction of portfolio to allocate |

The baseline strategy is a simple moving-average crossover with stop-loss. The Agent iterates on this to improve the composite score.

### Configuration

Strategy parameters are stored in `DEFAULT_CONFIG` and can be overridden at construction:

```python
DEFAULT_CONFIG = {
    "short_window": 5,
    "long_window": 20,
    "max_positions": 10,
    "position_pct": 0.1,
    "stop_loss": -0.08,
}
```

---

## Backtest Engine (`backtest.py`)

**Status: LOCKED** -- the Agent must not modify this file.

### AST Safety Check

Before executing any backtest, the engine parses `strategy.py` into an AST and walks every node to enforce two rules:

1. **Forbidden imports** -- the following modules may not be imported: `os`, `subprocess`, `socket`, `requests`, `urllib`, `shutil`, `__import__`
2. **Forbidden calls** -- direct calls to dangerous functions (e.g., `exec`, `eval`, `open`, `compile`) are rejected

If the AST check fails, the backtest aborts immediately with a descriptive error. This prevents the Agent from accidentally introducing code that accesses the filesystem, network, or executes arbitrary strings.

### Scoring

Each backtest produces five raw metrics:

| Metric | Description |
|--------|-------------|
| Sharpe ratio | Risk-adjusted return (annualized) |
| Max drawdown | Largest peak-to-trough decline |
| Annual return | Compound annualized growth rate |
| Win rate | Fraction of profitable trades |
| Profit factor | Gross profit / gross loss |

These are normalized to a [0, 1] range using fixed bounds (see [scoring.md](scoring.md) for details), then combined into a composite score using configurable weights.

### Train / Validation Split

The historical data is split **85% train / 15% validation** chronologically. Two scores are computed:

- `score` -- composite score on the training period
- `score_val` -- composite score on the validation period

**`score_val` is the sole decision criterion.** This guards against overfitting to the training data.

### A-Share Trading Rules

The backtest engine enforces real-world A-share market rules:

| Rule | Value |
|------|-------|
| Settlement | T+1 (shares bought today cannot be sold until next trading day) |
| Lot size | 100 shares (orders rounded down to nearest lot) |
| Commission | 0.025% (2.5 per 10,000) both directions |
| Stamp tax | 0.1% (1 per 1,000) sell-side only |
| Slippage | 0.1% per trade |
| Limit up/down | +/-9.8% (trades blocked at limit) |

---

## Agent Loop (`program.md`)

The Agent operates in a continuous optimization loop:

```
1. Read program.md, backtest.py, strategy.py
2. Create git branch autoquant/YYYYMMDD
3. Initialize results.tsv
4. Run baseline backtest, record initial scores
5. Loop:
   a. Analyze results.tsv history and run.log
   b. Propose improvement hypothesis
   c. Modify strategy.py
   d. Run: uv run backtest.py > run.log 2>&1
   e. Extract score and score_val from run.log
   f. Evaluate:
      - score_val improved  -> git commit + record "keep"
      - score_val decreased -> git checkout -- strategy.py + record "drop"
      - crash               -> git checkout -- strategy.py + record "crash"
   g. Append result to results.tsv
   h. Go to step a
```

### Git-Based Experiment Tracking

Every improvement is captured as a git commit, creating a full history of what worked. Failures are reverted with `git checkout -- strategy.py`, so the working tree always reflects the best-known strategy.

### results.tsv

All experiments are logged in a TSV file with columns:

```
commit    score    score_val    status    description    timestamp
```

This provides a searchable record the Agent can analyze to guide future experiments.

### Paper Trading Trigger

When `score_val > 0.7` and the last 3 consecutive iterations all had status `keep`, the system automatically creates a strategy snapshot for paper trading.

---

## Paper Trading (`simulate.py`)

**Status: LOCKED** -- the Agent must not modify this file.

The paper trading module provides two capabilities:

1. **Snapshot creation** -- copies the current `strategy.py` and its configuration into `simulations/` with a timestamp, freezing a strategy version for live evaluation.
2. **Daily settlement runner** -- replays the strategy against real-time (or delayed) market data day by day, tracking a virtual portfolio with the same A-share rules as the backtest engine.

---

## Safety Sandbox

The safety sandbox prevents the Agent from introducing dangerous code into `strategy.py`. It operates at the AST (Abstract Syntax Tree) level, running before every backtest.

### Forbidden Imports

The following modules are blocked from being imported in `strategy.py`:

- `os`
- `subprocess`
- `socket`
- `requests`
- `urllib`
- `shutil`
- `__import__`

### Forbidden Calls

Direct calls to the following builtins are blocked:

- `exec()`
- `eval()`
- `open()`
- `compile()`

### How It Works

1. The backtest engine reads `strategy.py` as a string
2. It parses the source into an AST using Python's `ast` module
3. An AST walker visits every `Import`, `ImportFrom`, and `Call` node
4. Any match against the forbidden lists causes an immediate abort with a clear error message
5. Only if the AST check passes does the engine proceed to execute the strategy

This design ensures that even if the Agent is creative in its modifications, it cannot escape the sandbox.
