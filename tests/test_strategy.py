import pandas as pd
from strategy import Strategy, Signal, Position, Portfolio

def test_strategy_has_required_methods():
    s = Strategy(config={})
    assert hasattr(s, "select_stocks")
    assert hasattr(s, "generate_signals")
    assert hasattr(s, "position_size")

def test_strategy_select_stocks_returns_list():
    s = Strategy(config={"short_window": 5, "long_window": 20})
    pool = pd.DataFrame({"code": ["000001", "000002"], "name": ["A", "B"]})
    result = s.select_stocks("2024-01-15", pool)
    assert isinstance(result, list)

def test_signal_dataclass():
    sig = Signal(code="000001", action="buy", price=12.5, reason="MA cross")
    assert sig.action == "buy"

def test_position_dataclass():
    pos = Position(code="000001", shares=100, avg_cost=12.0,
                   current_value=1250.0, unrealized_pnl=50.0, buy_date="2024-01-10")
    assert pos.shares == 100

def test_portfolio_dataclass():
    p = Portfolio(cash=100000.0, holdings={}, total_value=100000.0)
    assert p.cash == 100000.0
