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
TEST_RATIO = 0.10             # Last 10% held out as test (never used for decisions)
WF_TRAIN_YEARS = 3            # Walk-forward: train window in years (~756 trading days)
WF_VAL_YEARS = 1              # Walk-forward: validation window in years (~252 trading days)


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
    sortino: float = 0.0
    max_drawdown: float = 0.0
    win_rate: float = 0.0
    profit_factor: float = 0.0
    trade_count: int = 0
    avg_holding_days: int = 0
    score: float = 0.0
    score_val: float = 0.0
    score_test: float = 0.0       # Held-out test score (never used for decisions)
    val_details: str = ""         # Walk-forward per-fold details
    trades: list = field(default_factory=list)
    daily_values: list = field(default_factory=list)


# --- Normalization ---
def normalize(metric: str, value: float) -> float:
    """Normalize metric to [0, 1], clipped."""
    ranges = {
        "sharpe":        (-0.5, 2.5),
        "sortino":       (-0.5, 3.5),     # Sortino has wider range than Sharpe
        "max_drawdown":  (0.30, 0.0),     # Inverted: lower drawdown = better
        "annual_return": (-0.10, 0.50),
        "win_rate":      (0.25, 0.65),
        "profit_factor": (0.6, 2.5),
    }
    low, high = ranges[metric]
    return max(0.0, min(1.0, (value - low) / (high - low)))


# --- Scoring ---
DEFAULT_WEIGHTS = {
    "sortino": 0.30,          # Sortino replaces Sharpe — better for A-shares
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


MIN_TRADES = 20  # Minimum trades for full score credit


def compute_score(result: BacktestResult, weights: dict | None = None) -> float:
    """Compute composite score from backtest result.
    Applies a discount if trade_count < MIN_TRADES to penalize
    strategies that rely on too few trades (statistically unreliable).
    """
    if weights is None:
        weights = load_weights()

    metrics = {
        "sharpe": result.sharpe,
        "sortino": getattr(result, "sortino", result.sharpe),
        "max_drawdown": result.max_drawdown,
        "annual_return": result.annual_return,
        "win_rate": result.win_rate,
        "profit_factor": result.profit_factor,
    }

    score = 0.0
    for metric_name, weight in weights.items():
        norm_val = normalize(metric_name, metrics.get(metric_name, 0.0))
        score += weight * norm_val

    # Discount for low trade count (linear ramp from 0 to MIN_TRADES)
    trade_count = result.trade_count
    if trade_count < MIN_TRADES:
        score *= trade_count / MIN_TRADES

    return round(score, 4)


# --- Metrics Calculation ---
def _calc_metrics(daily_values: list[float], trades: list[TradeRecord],
                  initial_cash: float) -> dict:
    """Calculate all backtest metrics from daily portfolio values and trades."""
    if not daily_values or len(daily_values) < 2:
        return {
            "total_return": 0.0, "annual_return": 0.0, "sharpe": 0.0,
            "sortino": 0.0,
            "max_drawdown": 0.0, "win_rate": 0.0, "profit_factor": 0.0,
            "trade_count": 0, "avg_holding_days": 0,
        }

    values = np.array(daily_values)
    total_return = (values[-1] - initial_cash) / initial_cash
    n_days = len(values)
    annual_return = (1 + total_return) ** (252 / max(n_days, 1)) - 1

    # Daily returns
    daily_returns = np.diff(values) / values[:-1]

    # Sharpe ratio
    sharpe = 0.0
    if len(daily_returns) > 1 and np.std(daily_returns) > 0:
        sharpe = np.mean(daily_returns) / np.std(daily_returns) * np.sqrt(252)

    # Sortino ratio (only penalizes downside volatility)
    sortino = 0.0
    if len(daily_returns) > 1:
        downside = daily_returns[daily_returns < 0]
        downside_std = np.std(downside) if len(downside) > 1 else 0.0
        if downside_std > 0:
            sortino = np.mean(daily_returns) / downside_std * np.sqrt(252)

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
        "sortino": round(sortino, 4),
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

    # --- Survivorship bias mitigation ---
    # Remove stocks that don't cover at least 80% of the backtest period.
    # Stocks that IPO'd mid-period or delisted early create survivorship bias.
    min_coverage = int(len(all_dates) * 0.80)
    filtered_data = {}
    for code, df in all_data.items():
        if len(df) >= min_coverage:
            filtered_data[code] = df
    if not filtered_data:
        filtered_data = all_data  # Fallback: don't filter if nothing survives
    else:
        logger.info(f"Survivorship filter: {len(all_data)} -> {len(filtered_data)} stocks")
    all_data = filtered_data

    # Split: hold out last TEST_RATIO as test set
    test_split = int(len(all_dates) * (1 - TEST_RATIO))
    pre_test_dates = all_dates[:test_split]
    test_dates = all_dates[test_split:]

    # Walk-forward folds on pre_test_dates
    wf_train_days = WF_TRAIN_YEARS * 252
    wf_val_days = WF_VAL_YEARS * 252

    # --- Pre-compute for performance ---
    # Convert each stock's date column to a sorted numpy array for fast searchsorted
    stock_date_arrays = {}
    for code, df in all_data.items():
        stock_date_arrays[code] = df["date"].values

    # Pre-compute stock pool (static across the run)
    pool_records = []
    for code, df in all_data.items():
        avg_vol = float(df["volume"].mean()) if len(df) > 0 else 0.0
        pool_records.append({"code": code, "avg_volume": avg_vol})
    static_stock_pool = pd.DataFrame(pool_records)

    def _run_period(dates: list[str]) -> tuple[list[float], list[TradeRecord]]:
        cash = initial_cash
        holdings = {}  # code -> Position
        daily_values = []
        trades = []
        stock_pool = static_stock_pool
        pending_signals = []  # Signals generated yesterday, to execute today

        for day_idx, date in enumerate(dates):
            # Build data slice using searchsorted (O(log n) per stock, no copy)
            data_slice = {}
            for code, date_arr in stock_date_arrays.items():
                idx = np.searchsorted(date_arr, date, side="right")
                if idx > 0:
                    data_slice[code] = all_data[code].iloc[:idx]

            # --- Execute pending signals at TODAY's open price ---
            # (Signals were generated yesterday at close; execute next day open)
            # Sort buy signals: prefer signals with lower price relative to BB
            # This makes execution order deterministic and prioritizes stronger signals
            buy_signals = sorted(
                [s for s in pending_signals if s.action == "buy"],
                key=lambda s: s.price,  # Lower price = more oversold = higher priority
            )
            sell_signals = [s for s in pending_signals if s.action == "sell"]
            ordered_signals = sell_signals + buy_signals  # Execute sells first (free up cash)

            for signal in ordered_signals:
                if signal.code not in data_slice or len(data_slice[signal.code]) < 2:
                    continue

                today_row = data_slice[signal.code].iloc[-1]
                exec_date = str(today_row["date"])[:10]

                # --- Suspension check ---
                # If the stock's latest data is not today, it's suspended
                if exec_date != date:
                    continue  # Stock is suspended, cannot trade

                open_price = float(today_row["open"])
                prev_close = float(data_slice[signal.code].iloc[-2]["close"])

                # --- Limit up/down check (directional) ---
                if prev_close > 0:
                    open_change = (open_price - prev_close) / prev_close
                    # Limit up: can't buy (no sellers), but CAN sell
                    if signal.action == "buy" and open_change >= 0.098:
                        continue
                    # Limit down: can't sell (no buyers), but CAN buy
                    if signal.action == "sell" and open_change <= -0.098:
                        continue

                # --- Volume-based slippage ---
                avg_vol = float(np.mean(data_slice[signal.code]["volume"].values[-20:]))
                if avg_vol > 0:
                    # Higher slippage for illiquid stocks
                    vol_slippage = max(SLIPPAGE, 0.003 * (1e6 / max(avg_vol, 1e6)))
                else:
                    vol_slippage = SLIPPAGE * 3

                if signal.action == "buy" and signal.code not in holdings:
                    portfolio = Portfolio(
                        cash=cash, holdings=holdings,
                        total_value=cash + sum(p.current_value for p in holdings.values()),
                    )
                    size = strategy.position_size(signal, portfolio)
                    if size <= 0:
                        continue
                    buy_amount = portfolio.total_value * size
                    buy_price = open_price * (1 + vol_slippage)
                    shares = int(buy_amount / buy_price / 100) * 100
                    if shares <= 0:
                        continue
                    cost = shares * buy_price * COMMISSION_RATE
                    total_cost = shares * buy_price + cost
                    if total_cost > cash:
                        continue

                    cash -= total_cost
                    holdings[signal.code] = Position(
                        code=signal.code, shares=shares, avg_cost=buy_price,
                        current_value=shares * open_price,
                        unrealized_pnl=(open_price - buy_price) * shares,
                        buy_date=date,
                    )
                    trades.append(TradeRecord(
                        date=date, code=signal.code, action="buy",
                        price=buy_price, shares=shares, cost=cost,
                        reason=signal.reason,
                    ))

                elif signal.action == "sell" and signal.code in holdings:
                    pos = holdings[signal.code]
                    sell_price = open_price * (1 - vol_slippage)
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

            pending_signals = []  # Clear after execution

            # --- Update current values at close ---
            for code in list(holdings.keys()):
                if code in data_slice and len(data_slice[code]) > 0:
                    close_price = float(data_slice[code].iloc[-1]["close"])
                    pos = holdings[code]
                    holdings[code] = Position(
                        code=pos.code, shares=pos.shares, avg_cost=pos.avg_cost,
                        current_value=close_price * pos.shares,
                        unrealized_pnl=(close_price - pos.avg_cost) * pos.shares,
                        buy_date=pos.buy_date,
                    )

            # --- Generate signals at close (for tomorrow's execution) ---
            portfolio = Portfolio(
                cash=cash, holdings=holdings,
                total_value=cash + sum(p.current_value for p in holdings.values()),
            )
            try:
                selected = strategy.select_stocks(date, stock_pool)
                selected_data = {c: data_slice[c] for c in selected if c in data_slice}
                signals = strategy.generate_signals(date, holdings, selected_data)
                pending_signals = signals  # Will be executed tomorrow
            except Exception as e:
                logger.warning(f"Strategy error on {date}: {e}")

            # Record daily portfolio value at close
            total_value = cash + sum(p.current_value for p in holdings.values())
            daily_values.append(total_value)

        return daily_values, trades

    # --- Walk-forward validation ---
    weights = load_weights()
    fold_scores = []
    fold_details = []
    full_train_values = []
    full_train_trades = []

    n_pre = len(pre_test_dates)
    fold_start = 0
    fold_num = 0

    while fold_start + wf_train_days + wf_val_days <= n_pre:
        t_start = fold_start
        t_end = fold_start + wf_train_days
        v_end = min(t_end + wf_val_days, n_pre)

        train_d = pre_test_dates[t_start:t_end]
        val_d = pre_test_dates[t_end:v_end]

        if len(val_d) < 60:  # Skip folds with too few val days
            break

        # Run train (for overall train metrics, use last fold)
        t_vals, t_trades = _run_period(train_d)
        # Run val
        v_vals, v_trades = _run_period(val_d)
        v_metrics = _calc_metrics(v_vals, v_trades, initial_cash)
        v_result = BacktestResult(**v_metrics)
        v_score = compute_score(v_result, weights)
        fold_scores.append(v_score)
        fold_details.append(
            f"Fold{fold_num}: train {train_d[0]}~{train_d[-1]}, "
            f"val {val_d[0]}~{val_d[-1]}, score={v_score:.4f}, "
            f"trades={v_metrics['trade_count']}"
        )

        # Keep last fold's train data for overall train score
        full_train_values = t_vals
        full_train_trades = t_trades

        fold_start += wf_val_days  # Slide by val window size
        fold_num += 1

    # Fallback: if no valid folds, use simple 80/20 split
    if not fold_scores:
        split_80 = int(n_pre * 0.8)
        train_d = pre_test_dates[:split_80]
        val_d = pre_test_dates[split_80:]
        full_train_values, full_train_trades = _run_period(train_d)
        v_vals, v_trades = _run_period(val_d)
        v_metrics = _calc_metrics(v_vals, v_trades, initial_cash)
        v_result = BacktestResult(**v_metrics)
        fold_scores.append(compute_score(v_result, weights))
        fold_details.append("Fallback: simple 80/20 split")

    # Train metrics (from last fold's train period)
    train_metrics = _calc_metrics(full_train_values, full_train_trades, initial_cash)

    # Build result
    result = BacktestResult(
        total_return=train_metrics["total_return"],
        annual_return=train_metrics["annual_return"],
        sharpe=train_metrics["sharpe"],
        sortino=train_metrics["sortino"],
        max_drawdown=train_metrics["max_drawdown"],
        win_rate=train_metrics["win_rate"],
        profit_factor=train_metrics["profit_factor"],
        trade_count=train_metrics["trade_count"],
        avg_holding_days=train_metrics["avg_holding_days"],
        trades=full_train_trades,
        daily_values=full_train_values,
    )

    # Train score
    result.score = compute_score(result, weights)

    # Walk-forward validation score = average across all folds
    result.score_val = round(sum(fold_scores) / len(fold_scores), 4)
    result.val_details = " | ".join(fold_details)

    # Held-out test score (reported but NEVER used for keep/drop)
    test_values, test_trades = _run_period(test_dates)
    test_metrics = _calc_metrics(test_values, test_trades, initial_cash)
    test_result = BacktestResult(**test_metrics)
    result.score_test = compute_score(test_result, weights)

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
    print(f"Sortino Ratio:   {result.sortino:.4f}")
    print(f"Max Drawdown:    {result.max_drawdown:.2%}")
    print(f"Win Rate:        {result.win_rate:.2%}")
    print(f"Profit Factor:   {result.profit_factor:.4f}")
    print(f"Trade Count:     {result.trade_count}")
    print(f"Score (train):   {result.score:.4f}")
    print(f"Score (val):     {result.score_val:.4f}  [walk-forward avg]")
    print(f"Score (test):    {result.score_test:.4f}  [held-out, DO NOT use for decisions]")
    if result.val_details:
        print(f"\n=== Walk-Forward Folds ===")
        for fold in result.val_details.split(" | "):
            print(f"  {fold}")
