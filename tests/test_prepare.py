# tests/test_prepare.py
import pandas as pd
from prepare import get_daily_prices, get_stock_list, get_financials

def test_get_daily_prices_returns_dataframe():
    """Test that get_daily_prices returns a DataFrame with expected columns."""
    df = get_daily_prices(code="000001", start="2024-01-01", end="2024-01-31")
    assert isinstance(df, pd.DataFrame)
    assert len(df) > 0
    required_cols = {"date", "open", "high", "low", "close", "volume"}
    assert required_cols.issubset(set(df.columns))
    assert df["close"].dtype in ("float64", "float32")


def test_get_stock_list_returns_dataframe():
    df = get_stock_list(filters={"exclude_st": True})
    assert isinstance(df, pd.DataFrame)
    assert len(df) > 0
    assert "code" in df.columns


def test_get_stock_list_excludes_st():
    df = get_stock_list(filters={"exclude_st": True})
    if "name" in df.columns:
        assert not df["name"].str.contains("ST").any()


def test_get_financials_returns_dataframe():
    df = get_financials(code="000001")
    assert isinstance(df, pd.DataFrame)
