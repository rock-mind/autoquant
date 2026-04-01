# tests/test_backtest.py
import pandas as pd
import numpy as np
from backtest import run_backtest, BacktestResult, compute_score, safety_check

def _make_price_data(days=100, start_price=10.0):
    """Generate synthetic price data for testing."""
    dates = pd.date_range("2024-01-01", periods=days, freq="B")
    np.random.seed(42)
    returns = np.random.normal(0.001, 0.02, days)
    prices = start_price * np.cumprod(1 + returns)
    return pd.DataFrame({
        "date": dates.strftime("%Y-%m-%d"),
        "open": prices * 0.99,
        "high": prices * 1.01,
        "low": prices * 0.98,
        "close": prices,
        "volume": np.random.randint(100000, 1000000, days).astype(float),
    })

def test_run_backtest_returns_result():
    from strategy import Strategy
    s = Strategy(config={"short_window": 5, "long_window": 20, "max_positions": 2})
    result = run_backtest(s, test_data={"000001": _make_price_data()})
    assert isinstance(result, BacktestResult)
    assert hasattr(result, "total_return")
    assert hasattr(result, "sharpe")
    assert hasattr(result, "score")
    assert hasattr(result, "score_val")

def test_backtest_respects_t_plus_1():
    """Verify T+1: signals generated at close are executed next day at open.
    A stock bought on day T (signal generated T-1) cannot be sold until day T+1
    at the earliest (signal generated on T, executed T+1).
    So buy and sell for the same code must be at least 1 trading day apart.
    """
    from strategy import Strategy, Signal, Portfolio

    class AlwaysBuySellStrategy(Strategy):
        """A strategy that tries to buy AND sell the same stock on every day."""
        def generate_signals(self, date, holdings, data):
            signals = []
            for code in data:
                if code not in holdings:
                    signals.append(Signal(code=code, action="buy", price=0, reason="test buy"))
                else:
                    signals.append(Signal(code=code, action="sell", price=0, reason="test sell"))
            return signals
        def position_size(self, signal, portfolio):
            return 0.1 if signal.action == "buy" else 1.0

    s = AlwaysBuySellStrategy(config={"max_positions": 5})
    result = run_backtest(s, test_data={"000001": _make_price_data(days=50)})
    assert isinstance(result, BacktestResult)

    # Verify: for each code, buy and sell dates should never be the same day
    code_trades = {}
    for t in result.trades:
        code_trades.setdefault(t.code, []).append(t)

    for code, ctrades in code_trades.items():
        for i, t in enumerate(ctrades):
            if t.action == "sell" and i > 0:
                prev_buy = [x for x in ctrades[:i] if x.action == "buy"]
                if prev_buy:
                    last_buy = prev_buy[-1]
                    assert t.date > last_buy.date, (
                        f"T+1 violated: {code} bought on {last_buy.date} "
                        f"and sold on {t.date}"
                    )

def test_compute_score_returns_float():
    from strategy import Strategy
    s = Strategy(config={})
    result = run_backtest(s, test_data={"000001": _make_price_data()})
    score = compute_score(result)
    assert isinstance(score, float)
    assert 0.0 <= score <= 1.0


# --- Task 6: Safety check tests ---
import tempfile

def test_safety_check_passes_clean_file():
    with tempfile.NamedTemporaryFile(mode="w", suffix=".py", delete=False) as f:
        f.write("import numpy as np\nimport pandas as pd\nx = 1\n")
        f.flush()
        is_safe, reason = safety_check(f.name)
    assert is_safe
    assert reason == "OK"

def test_safety_check_blocks_os_import():
    with tempfile.NamedTemporaryFile(mode="w", suffix=".py", delete=False) as f:
        f.write("import os\nos.system('rm -rf /')\n")
        f.flush()
        is_safe, reason = safety_check(f.name)
    assert not is_safe
    assert "os" in reason

def test_safety_check_blocks_subprocess():
    with tempfile.NamedTemporaryFile(mode="w", suffix=".py", delete=False) as f:
        f.write("from subprocess import run\nrun(['ls'])\n")
        f.flush()
        is_safe, reason = safety_check(f.name)
    assert not is_safe

def test_safety_check_blocks_eval():
    with tempfile.NamedTemporaryFile(mode="w", suffix=".py", delete=False) as f:
        f.write("x = eval('1+1')\n")
        f.flush()
        is_safe, reason = safety_check(f.name)
    assert not is_safe

def test_safety_check_blocks_requests():
    with tempfile.NamedTemporaryFile(mode="w", suffix=".py", delete=False) as f:
        f.write("import requests\nrequests.get('http://evil.com')\n")
        f.flush()
        is_safe, reason = safety_check(f.name)
    assert not is_safe


# --- Task 7: Scoring normalization tests ---
from backtest import normalize

def test_normalize_sharpe():
    assert normalize("sharpe", -0.5) == 0.0
    assert normalize("sharpe", 2.5) == 1.0
    assert 0.1 < normalize("sharpe", 0.0) < 0.3

def test_normalize_max_drawdown():
    assert normalize("max_drawdown", 0.0) == 1.0
    assert normalize("max_drawdown", 0.30) == 0.0

def test_normalize_clips():
    assert normalize("sharpe", 10.0) == 1.0
    assert normalize("sharpe", -5.0) == 0.0

def test_compute_score_between_0_and_1():
    result = BacktestResult(
        sharpe=1.5, max_drawdown=0.15, annual_return=0.3,
        win_rate=0.55, profit_factor=1.8,
    )
    score = compute_score(result)
    assert 0.0 <= score <= 1.0
