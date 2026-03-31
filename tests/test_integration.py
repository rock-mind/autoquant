# tests/test_integration.py
"""End-to-end test: strategy -> backtest -> score -> simulate snapshot."""
import pandas as pd
import numpy as np
from strategy import Strategy, DEFAULT_CONFIG
from backtest import run_backtest, compute_score, safety_check

def _make_multi_stock_data():
    """Generate synthetic data for multiple stocks."""
    data = {}
    np.random.seed(42)
    for code in ["000001", "000002", "000003", "600001", "600002"]:
        days = 200
        dates = pd.date_range("2023-01-01", periods=days, freq="B")
        returns = np.random.normal(0.001, 0.02, days)
        prices = 10.0 * np.cumprod(1 + returns)
        data[code] = pd.DataFrame({
            "date": dates.strftime("%Y-%m-%d"),
            "open": prices * 0.99,
            "high": prices * 1.01,
            "low": prices * 0.98,
            "close": prices,
            "volume": np.random.randint(100000, 1000000, days).astype(float),
        })
    return data

def test_full_pipeline():
    """Run complete pipeline: safety check -> backtest -> score."""
    import os
    strategy_path = os.path.join(os.path.dirname(__file__), "..", "strategy.py")
    is_safe, reason = safety_check(strategy_path)
    assert is_safe, f"Safety check failed: {reason}"

    strategy = Strategy(DEFAULT_CONFIG)
    data = _make_multi_stock_data()
    result = run_backtest(strategy, test_data=data)

    assert result.score >= 0.0
    assert result.score <= 1.0
    assert result.score_val >= 0.0
    assert result.score_val <= 1.0
    assert isinstance(result.trade_count, int)
    assert len(result.daily_values) > 0

def test_simulate_snapshot_from_backtest(tmp_path):
    """After backtest, create a simulation snapshot."""
    from simulate import create_simulation_snapshot
    import os

    strategy_path = os.path.join(os.path.dirname(__file__), "..", "strategy.py")
    sim_path = create_simulation_snapshot(
        strategy_path=strategy_path,
        sim_base_dir=str(tmp_path / "simulations"),
        commit_hash="test123abc",
    )
    assert (tmp_path / "simulations").exists()
    assert "test123" in sim_path
