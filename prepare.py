# prepare.py
"""
AutoQuant Data Layer
Multi-source data download, cross-validation, and local caching.
This file is LOCKED — the AI Agent must not modify it.
"""
import logging
import os
from pathlib import Path
from abc import ABC, abstractmethod

import pandas as pd
import numpy as np

logger = logging.getLogger(__name__)

DATA_DIR = Path(__file__).parent / "data"
DAILY_DIR = DATA_DIR / "daily"
FINANCIAL_DIR = DATA_DIR / "financial"
META_DIR = DATA_DIR / "meta"

for d in [DAILY_DIR, FINANCIAL_DIR, META_DIR]:
    d.mkdir(parents=True, exist_ok=True)


class DataProvider(ABC):
    name: str

    @abstractmethod
    def fetch_daily(self, code: str, start: str, end: str) -> pd.DataFrame:
        ...

    @abstractmethod
    def fetch_financials(self, code: str, period: str) -> pd.DataFrame:
        ...

    @abstractmethod
    def fetch_stock_list(self) -> pd.DataFrame:
        ...


class AKShareProvider(DataProvider):
    name = "akshare"

    def fetch_daily(self, code: str, start: str, end: str) -> pd.DataFrame:
        import akshare as ak
        df = ak.stock_zh_a_hist(symbol=code, period="daily",
                                start_date=start.replace("-", ""),
                                end_date=end.replace("-", ""),
                                adjust="qfq")
        # Try Chinese column names first, fall back to English
        cn_mapping = {
            "日期": "date", "开盘": "open", "最高": "high",
            "最低": "low", "收盘": "close", "成交量": "volume"
        }
        en_mapping = {
            "Date": "date", "Open": "open", "High": "high",
            "Low": "low", "Close": "close", "Volume": "volume"
        }
        if "日期" in df.columns:
            df = df.rename(columns=cn_mapping)
        elif "Date" in df.columns:
            df = df.rename(columns=en_mapping)
        # Also handle lowercase already-correct columns
        col_lower = {c: c.lower() for c in df.columns}
        df = df.rename(columns=col_lower)

        if "date" in df.columns:
            df["date"] = pd.to_datetime(df["date"]).dt.strftime("%Y-%m-%d")
        return df[["date", "open", "high", "low", "close", "volume"]].reset_index(drop=True)

    def fetch_financials(self, code: str, period: str) -> pd.DataFrame:
        import akshare as ak
        df = ak.stock_financial_abstract_ths(symbol=code)
        return df

    def fetch_stock_list(self) -> pd.DataFrame:
        import akshare as ak
        df = ak.stock_info_a_code_name()
        df = df.rename(columns={"code": "code", "name": "name"})
        return df


class BaoStockProvider(DataProvider):
    name = "baostock"

    def fetch_daily(self, code: str, start: str, end: str) -> pd.DataFrame:
        import baostock as bs
        bs.login()
        try:
            prefix = "sz" if code.startswith(("0", "3")) else "sh"
            rs = bs.query_history_k_data_plus(
                f"{prefix}.{code}",
                "date,open,high,low,close,volume",
                start_date=start, end_date=end,
                frequency="d", adjustflag="2"
            )
            rows = []
            while rs.error_code == "0" and rs.next():
                rows.append(rs.get_row_data())
            df = pd.DataFrame(rows, columns=["date", "open", "high", "low", "close", "volume"])
            for col in ["open", "high", "low", "close"]:
                df[col] = df[col].astype(float)
            df["volume"] = df["volume"].astype(float)
            return df.reset_index(drop=True)
        finally:
            bs.logout()

    def fetch_financials(self, code: str, period: str) -> pd.DataFrame:
        import baostock as bs
        bs.login()
        try:
            prefix = "sz" if code.startswith(("0", "3")) else "sh"
            rs = bs.query_profit_data(code=f"{prefix}.{code}")
            rows = []
            while rs.error_code == "0" and rs.next():
                rows.append(rs.get_row_data())
            return pd.DataFrame(rows, columns=rs.fields)
        finally:
            bs.logout()

    def fetch_stock_list(self) -> pd.DataFrame:
        import baostock as bs
        bs.login()
        try:
            rs = bs.query_stock_basic()
            rows = []
            while rs.error_code == "0" and rs.next():
                rows.append(rs.get_row_data())
            df = pd.DataFrame(rows, columns=rs.fields)
            # BaoStock returns codes like "sh.000001" — strip prefix
            if "code" in df.columns:
                df["code"] = df["code"].str.split(".").str[1]
            # Rename code_name to name for consistency
            if "code_name" in df.columns:
                df = df.rename(columns={"code_name": "name"})
            # Filter to stocks only (type=1 is stocks in baostock)
            if "type" in df.columns:
                df = df[df["type"] == "1"]
            return df.reset_index(drop=True)
        finally:
            bs.logout()


class TushareProvider(DataProvider):
    name = "tushare"

    def __init__(self, token: str = ""):
        import tushare as ts
        self._pro = ts.pro_api(token) if token else None

    def fetch_daily(self, code: str, start: str, end: str) -> pd.DataFrame:
        if not self._pro:
            raise RuntimeError("Tushare token not configured")
        ts_code = f"{code}.SZ" if code.startswith(("0", "3")) else f"{code}.SH"
        df = self._pro.daily(ts_code=ts_code,
                             start_date=start.replace("-", ""),
                             end_date=end.replace("-", ""))
        df = df.rename(columns={
            "trade_date": "date", "vol": "volume"
        })
        df["date"] = pd.to_datetime(df["date"]).dt.strftime("%Y-%m-%d")
        df = df.sort_values("date").reset_index(drop=True)
        return df[["date", "open", "high", "low", "close", "volume"]]

    def fetch_financials(self, code: str, period: str) -> pd.DataFrame:
        if not self._pro:
            raise RuntimeError("Tushare token not configured")
        ts_code = f"{code}.SZ" if code.startswith(("0", "3")) else f"{code}.SH"
        return self._pro.fina_indicator(ts_code=ts_code)

    def fetch_stock_list(self) -> pd.DataFrame:
        if not self._pro:
            raise RuntimeError("Tushare token not configured")
        return self._pro.stock_basic(exchange="", list_status="L")


def _init_providers() -> list[DataProvider]:
    """Initialize data providers in priority order.
    BaoStock first (most stable for A-shares, consistent qfq adjustment).
    AKShare second (broader coverage, but rate-limited).
    Tushare last (requires token).
    The FIRST successful provider's data is used as the source of truth
    to avoid mixing different adjustment factors.
    """
    providers = []
    providers.append(BaoStockProvider())
    providers.append(AKShareProvider())
    try:
        token = os.environ.get("TUSHARE_TOKEN", "")
        if token:
            providers.append(TushareProvider(token))
    except Exception:
        pass
    return providers

PROVIDERS = _init_providers()


def _cache_path(category: str, key: str) -> Path:
    dirs = {"daily": DAILY_DIR, "financial": FINANCIAL_DIR, "meta": META_DIR}
    return dirs[category] / f"{key}.parquet"


def _read_cache(category: str, key: str) -> pd.DataFrame | None:
    path = _cache_path(category, key)
    if path.exists():
        return pd.read_parquet(path)
    return None


def _write_cache(category: str, key: str, df: pd.DataFrame) -> None:
    path = _cache_path(category, key)
    df.to_parquet(path, index=False)


def _cross_validate_daily(code: str, start: str, end: str) -> pd.DataFrame:
    results = {}
    for provider in PROVIDERS:
        try:
            df = provider.fetch_daily(code, start, end)
            if df is not None and len(df) > 0:
                results[provider.name] = df
        except Exception as e:
            logger.warning(f"Provider {provider.name} failed for {code}: {e}")

    if not results:
        raise ValueError(f"All data sources failed for {code}")

    if len(results) == 1:
        return list(results.values())[0]

    base_name = list(results.keys())[0]
    base_df = results[base_name].set_index("date")

    for name, df in list(results.items())[1:]:
        other_df = df.set_index("date")
        common_dates = base_df.index.intersection(other_df.index)
        if len(common_dates) == 0:
            continue
        base_close = base_df.loc[common_dates, "close"]
        other_close = other_df.loc[common_dates, "close"]
        deviation = ((base_close - other_close) / base_close).abs()
        anomalies = deviation[deviation > 0.005]
        if len(anomalies) > 0:
            logger.warning(
                f"Data anomaly for {code}: {len(anomalies)} days with >0.5% deviation "
                f"between {base_name} and {name}"
            )

    return results[base_name].reset_index(drop=True) if "date" not in results[base_name].columns else results[base_name]


def get_daily_prices(code: str, start: str, end: str) -> pd.DataFrame:
    cache_key = f"{code}_{start}_{end}"
    cached = _read_cache("daily", cache_key)
    if cached is not None:
        return cached
    df = _cross_validate_daily(code, start, end)
    _write_cache("daily", cache_key, df)
    return df


def get_financials(code: str, period: str = "") -> pd.DataFrame:
    cache_key = f"{code}_{period}" if period else code
    cached = _read_cache("financial", cache_key)
    if cached is not None:
        return cached
    for provider in PROVIDERS:
        try:
            df = provider.fetch_financials(code, period)
            if df is not None and len(df) > 0:
                _write_cache("financial", cache_key, df)
                return df
        except Exception as e:
            logger.warning(f"Provider {provider.name} financials failed for {code}: {e}")
    return pd.DataFrame()


def get_stock_list(filters: dict | None = None) -> pd.DataFrame:
    cached = _read_cache("meta", "stock_list")
    if cached is not None:
        df = cached
    else:
        for provider in PROVIDERS:
            try:
                df = provider.fetch_stock_list()
                if df is not None and len(df) > 0:
                    _write_cache("meta", "stock_list", df)
                    break
            except Exception as e:
                logger.warning(f"Provider {provider.name} stock list failed: {e}")
        else:
            return pd.DataFrame()

    if filters:
        if filters.get("exclude_st") and "name" in df.columns:
            df = df[~df["name"].str.contains("ST", na=False)]
    return df.reset_index(drop=True)


if __name__ == "__main__":
    print("=== AutoQuant Data Preparation ===")
    print("Fetching stock list...")
    stocks = get_stock_list(filters={"exclude_st": True})
    print(f"Found {len(stocks)} stocks")

    print("Fetching daily prices for sample stocks...")
    sample_codes = stocks["code"].head(10).tolist() if "code" in stocks.columns else []
    for code in sample_codes:
        try:
            df = get_daily_prices(code, "2018-01-01", "2026-03-30")
            print(f"  {code}: {len(df)} days")
        except Exception as e:
            print(f"  {code}: FAILED - {e}")

    print("Data preparation complete.")
