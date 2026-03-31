"""
AutoQuant Backtest Engine
Runs strategy against historical data, computes composite score.
This file is LOCKED — the AI Agent must not modify it.
"""
import ast
import os
import sys
import logging
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd
import numpy as np

logger = logging.getLogger(__name__)

# --- Constants ---
COMMISSION_RATE = 0.00025     # 万2.5 commission
STAMP_TAX_RATE = 0.001        # 千1 stamp tax (sell only)
SLIPPAGE = 0.001              # 0.1% slippage
INITIAL_CASH = 1_000_000.0
TRAIN_RATIO = 0.85            # 85% train, 15% validation


# --- Safety Check ---
FORBIDDEN_IMPORTS = {"os", "subprocess", "socket", "requests", "urllib", "shutil", "pathlib"}
FORBIDDEN_CALLS = {"exec", "eval", "__import__", "compile"}


def safety_check(strategy_path: str) -> tuple[bool, str]:
    """Check strategy.py for forbidden imports or dangerous calls.
    Returns (is_safe, reason).
    """
    try:
        source = open(strategy_path).read()
        tree = ast.parse(source)
    except SyntaxError as e:
        return False, f"Syntax error: {e}"

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root_module = alias.name.split(".")[0]
                if root_module in FORBIDDEN_IMPORTS:
                    return False, f"Forbidden import: {alias.name}"
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                root_module = node.module.split(".")[0]
                if root_module in FORBIDDEN_IMPORTS:
                    return False, f"Forbidden import: {node.module}"
        elif isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Name) and func.id in FORBIDDEN_CALLS:
                return False, f"Forbidden call: {func.id}"

    return True, "OK"


# --- Data Structures ---
@dataclass
class TradeRecord:
    date: str
    code: str
    action: str       # "buy" | "sell"
    price: float
    shares: int
    cost: float       # Transaction cost
    reason: str


@dataclass
class BacktestResult:
    total_return: float = 0.0
    annual_return: float = 0.0
    sharpe: float = 0.0
    max_drawdown: float = 0.0
    win_rate: float = 0.0
    profit_factor: float = 0.0
    trade_count: int = 0
    avg_holding_days: int = 0
    score: float = 0.0
    score_val: float = 0.0
    trades: list = field(default_factory=list)
    daily_values: list = field(default_factory=list)


# --- Normalization ---
def normalize(metric: str, value: float) -> float:
    """Normalize metric to [0, 1], clipped."""
    ranges = {
        "sharpe":        (-1.0, 3.0),
        "max_drawdown":  (0.5, 0.0),      # Inverted: lower drawdown = better
        "annual_return": (-0.2, 1.0),
        "win_rate":      (0.2, 0.8),
        "profit_factor": (0.5, 3.0),
    }
    low, high = ranges[metric]
    return max(0.0, min(1.0, (value - low) / (high - low)))


# --- Scoring ---
DEFAULT_WEIGHTS = {
    "sharpe": 0.30,
    "max_drawdown": 0.25,
    "annual_return": 0.20,
    "win_rate": 0.15,
    "profit_factor": 0.10,
}


def load_weights() -> dict:
    """Load scoring weights from program.md, fallback to defaults."""
    program_path = Path(__file__).parent / "program.md"
    if not program_path.exists():
        return DEFAULT_WEIGHTS

    weights = dict(DEFAULT_WEIGHTS)
    try:
        content = program_path.read_text()
        in_weights_section = False
        for line in content.split("\n"):
            if "Scoring Weights" in line:
                in_weights_section = True
                continue
            if in_weights_section:
                if line.startswith("#"):
                    break
                if ":" in line:
                    key, val = line.split(":", 1)
                    key = key.strip()
                    if key in weights:
                        weights[key] = float(val.strip())
    except Exception:
        pass
    return weights


def compute_score(result: BacktestResult, weights: dict | None = None) -> float:
    """Compute composite score from backtest result."""
    if weights is None:
        weights = load_weights()

    metrics = {
        "sharpe": result.sharpe,
        "max_drawdown": result.max_drawdown,
        "annual_return": result.annual_return,
        "win_rate": result.win_rate,
        "profit_factor": result.profit_factor,
    }

    score = 0.0
    for metric_name, weight in weights.items():
        norm_val = normalize(metric_name, metrics.get(metric_name, 0.0))
        score += weight * norm_val

    return round(score, 4)


# --- Metrics Calculation ---
def _calc_metrics(daily_values: list[float], trades: list[TradeRecord],
                  initial_cash: float) -> dict:
    """Calculate all backtest metrics from daily portfolio values and trades."""
    if not daily_values or len(daily_values) < 2:
        return {
            "total_return": 0.0, "annual_return": 0.0, "sharpe": 0.0,
            "max_drawdown": 0.0, "win_rate": 0.0, "profit_factor": 0.0,
            "trade_count": 0, "avg_holding_days": 0,
        }

    values = np.array(daily_values)
    total_return = (values[-1] - initial_cash) / initial_cash
    n_days = len(values)
    annual_return = (1 + total_return) ** (252 / max(n_days, 1)) - 1

    # Daily returns for Sharpe
    daily_returns = np.diff(values) / values[:-1]
    sharpe = 0.0
    if len(daily_returns) > 1 and np.std(daily_returns) > 0:
        sharpe = np.mean(daily_returns) / np.std(daily_returns) * np.sqrt(252)

    # Max drawdown
    peak = np.maximum.accumulate(values)
    drawdown = (peak - values) / peak
    max_drawdown = float(np.max(drawdown)) if len(drawdown) > 0 else 0.0

    # Win rate and profit factor from completed round-trip trades
    profits = []
    losses = []
    # Group trades into round trips by code
    buy_map = {}  # code -> list of (date, price, shares)
    for t in trades:
        if t.action == "buy":
            buy_map.setdefault(t.code, []).append((t.date, t.price, t.shares))
        elif t.action == "sell" and t.code in buy_map and buy_map[t.code]:
            buy_info = buy_map[t.code].pop(0)
            pnl = (t.price - buy_info[1]) * t.shares - t.cost
            if pnl > 0:
                profits.append(pnl)
            else:
                losses.append(abs(pnl))

    total_trades = len(profits) + len(losses)
    win_rate = len(profits) / max(total_trades, 1)
    profit_factor = sum(profits) / max(sum(losses), 1e-10)

    return {
        "total_return": round(total_return, 4),
        "annual_return": round(annual_return, 4),
        "sharpe": round(sharpe, 4),
        "max_drawdown": round(max_drawdown, 4),
        "win_rate": round(win_rate, 4),
        "profit_factor": round(profit_factor, 4),
        "trade_count": total_trades,
        "avg_holding_days": 0,  # Simplified
    }


# --- Backtest Engine ---
def run_backtest(strategy, start: str = "", end: str = "",
                 initial_cash: float = INITIAL_CASH,
                 test_data: dict | None = None) -> BacktestResult:
    """Run backtest on strategy.

    Args:
        strategy: Strategy instance
        start, end: Date range (ignored if test_data provided)
        initial_cash: Starting capital
        test_data: Optional dict of {code: DataFrame} for testing
    """
    from strategy import Portfolio, Position

    # Load data
    if test_data is not None:
        all_data = test_data
    else:
        from prepare import get_daily_prices, get_stock_list
        stocks = get_stock_list(filters={"exclude_st": True})
        stock_pool_size = int(os.environ.get("AUTOQUANT_STOCK_POOL", "500"))
        codes = stocks["code"].head(stock_pool_size).tolist() if "code" in stocks.columns else []
        all_data = {}
        for code in codes:
            try:
                df = get_daily_prices(code, start, end)
                if len(df) > 30:
                    all_data[code] = df
            except Exception:
                continue

    if not all_data:
        return BacktestResult()

    # Get all trading dates from data
    all_dates = set()
    for df in all_data.values():
        all_dates.update(df["date"].tolist())
    all_dates = sorted(all_dates)

    if len(all_dates) < 2:
        return BacktestResult()

    # Split into train and validation
    split_idx = int(len(all_dates) * TRAIN_RATIO)
    train_dates = all_dates[:split_idx]
    val_dates = all_dates[split_idx:]

    def _run_period(dates: list[str]) -> tuple[list[float], list[TradeRecord]]:
        cash = initial_cash
        holdings = {}  # code -> Position
        daily_values = []
        trades = []
        stock_pool = pd.DataFrame({"code": list(all_data.keys())})

        for date in dates:
            # Build data slice up to current date for each code
            data_slice = {}
            for code, df in all_data.items():
                mask = df["date"] <= date
                if mask.any():
                    data_slice[code] = df[mask].copy()

            # Update current values
            for code in list(holdings.keys()):
                if code in data_slice and len(data_slice[code]) > 0:
                    current_price = float(data_slice[code].iloc[-1]["close"])
                    pos = holdings[code]
                    holdings[code] = Position(
                        code=pos.code, shares=pos.shares, avg_cost=pos.avg_cost,
                        current_value=current_price * pos.shares,
                        unrealized_pnl=(current_price - pos.avg_cost) * pos.shares,
                        buy_date=pos.buy_date,
                    )

            portfolio = Portfolio(
                cash=cash,
                holdings=holdings,
                total_value=cash + sum(p.current_value for p in holdings.values()),
            )

            # Generate signals
            try:
                selected = strategy.select_stocks(date, stock_pool)
                selected_data = {c: data_slice[c] for c in selected if c in data_slice}
                signals = strategy.generate_signals(date, holdings, selected_data)
            except Exception as e:
                logger.warning(f"Strategy error on {date}: {e}")
                daily_values.append(portfolio.total_value)
                continue

            # Execute signals
            for signal in signals:
                if signal.code not in data_slice or len(data_slice[signal.code]) == 0:
                    continue

                row = data_slice[signal.code].iloc[-1]
                current_price = float(row["close"])

                # Check limit up/down (simplified: skip if price change > 9.8%)
                if len(data_slice[signal.code]) >= 2:
                    prev_close = float(data_slice[signal.code].iloc[-2]["close"])
                    change_pct = abs(current_price - prev_close) / prev_close
                    if change_pct >= 0.098:
                        continue

                if signal.action == "buy" and signal.code not in holdings:
                    size = strategy.position_size(signal, portfolio)
                    if size <= 0:
                        continue
                    buy_amount = portfolio.total_value * size
                    buy_price = current_price * (1 + SLIPPAGE)
                    shares = int(buy_amount / buy_price / 100) * 100  # Round to lots of 100
                    if shares <= 0:
                        continue
                    cost = shares * buy_price * COMMISSION_RATE
                    total_cost = shares * buy_price + cost
                    if total_cost > cash:
                        continue

                    cash -= total_cost
                    holdings[signal.code] = Position(
                        code=signal.code, shares=shares, avg_cost=buy_price,
                        current_value=shares * current_price,
                        unrealized_pnl=(current_price - buy_price) * shares,
                        buy_date=date,
                    )
                    trades.append(TradeRecord(
                        date=date, code=signal.code, action="buy",
                        price=buy_price, shares=shares, cost=cost,
                        reason=signal.reason,
                    ))

                elif signal.action == "sell" and signal.code in holdings:
                    pos = holdings[signal.code]
                    # T+1 check
                    if pos.buy_date == date:
                        continue
                    sell_price = current_price * (1 - SLIPPAGE)
                    revenue = pos.shares * sell_price
                    commission = revenue * COMMISSION_RATE
                    stamp_tax = revenue * STAMP_TAX_RATE
                    cost = commission + stamp_tax
                    cash += revenue - cost
                    trades.append(TradeRecord(
                        date=date, code=signal.code, action="sell",
                        price=sell_price, shares=pos.shares, cost=cost,
                        reason=signal.reason,
                    ))
                    del holdings[signal.code]

            # Record daily portfolio value
            total_value = cash + sum(p.current_value for p in holdings.values())
            daily_values.append(total_value)

        return daily_values, trades

    # Run train period
    train_values, train_trades = _run_period(train_dates)
    train_metrics = _calc_metrics(train_values, train_trades, initial_cash)

    # Run validation period
    val_values, val_trades = _run_period(val_dates)
    val_metrics = _calc_metrics(val_values, val_trades, initial_cash)

    # Build result from train metrics
    result = BacktestResult(
        total_return=train_metrics["total_return"],
        annual_return=train_metrics["annual_return"],
        sharpe=train_metrics["sharpe"],
        max_drawdown=train_metrics["max_drawdown"],
        win_rate=train_metrics["win_rate"],
        profit_factor=train_metrics["profit_factor"],
        trade_count=train_metrics["trade_count"],
        avg_holding_days=train_metrics["avg_holding_days"],
        trades=train_trades,
        daily_values=train_values,
    )

    # Compute scores
    weights = load_weights()
    result.score = compute_score(result, weights)

    # Compute validation score
    val_result = BacktestResult(**val_metrics)
    result.score_val = compute_score(val_result, weights)

    return result


# --- Main: Entry point for Agent loop ---
if __name__ == "__main__":
    strategy_path = Path(__file__).parent / "strategy.py"

    # Safety check
    is_safe, reason = safety_check(str(strategy_path))
    if not is_safe:
        print(f"SAFETY CHECK FAILED: {reason}")
        sys.exit(1)

    # Import and run
    from strategy import Strategy, DEFAULT_CONFIG
    strategy = Strategy(DEFAULT_CONFIG)

    print("Running backtest...")
    result = run_backtest(strategy, start="2018-01-01", end="2026-03-30")

    print(f"\n=== Backtest Results ===")
    print(f"Total Return:    {result.total_return:.2%}")
    print(f"Annual Return:   {result.annual_return:.2%}")
    print(f"Sharpe Ratio:    {result.sharpe:.4f}")
    print(f"Max Drawdown:    {result.max_drawdown:.2%}")
    print(f"Win Rate:        {result.win_rate:.2%}")
    print(f"Profit Factor:   {result.profit_factor:.4f}")
    print(f"Trade Count:     {result.trade_count}")
    print(f"Score (train):   {result.score:.4f}")
    print(f"Score (val):     {result.score_val:.4f}")
