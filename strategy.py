"""
AutoQuant Strategy Layer
This is the ONLY file the AI Agent may modify.
Implements stock selection, signal generation, and position sizing.
"""
from dataclasses import dataclass
import pandas as pd
import numpy as np


@dataclass
class Signal:
    code: str
    action: str
    price: float
    reason: str


@dataclass
class Position:
    code: str
    shares: int
    avg_cost: float
    current_value: float
    unrealized_pnl: float
    buy_date: str


@dataclass
class Portfolio:
    cash: float
    holdings: dict
    total_value: float


DEFAULT_CONFIG = {
    "short_window": 5,
    "long_window": 20,
    "max_positions": 10,
    "position_pct": 0.1,
    "stop_loss": -0.08,
    "min_avg_volume": 500_000,
}


class Strategy:
    """Simple moving average crossover strategy.
    Buy when short MA crosses above long MA.
    Sell when short MA crosses below long MA, or stop loss triggered.
    This is a baseline — run the AI Agent to optimize it.
    """
    def __init__(self, config: dict):
        self.config = {**DEFAULT_CONFIG, **config}

    def select_stocks(self, date: str, stock_pool: pd.DataFrame) -> list[str]:
        if "code" not in stock_pool.columns:
            return []
        df = stock_pool
        if "avg_volume" in df.columns:
            df = df[df["avg_volume"] >= self.config.get("min_avg_volume", 500_000)]
        return df["code"].tolist()

    def generate_signals(self, date: str, holdings: dict, data: dict) -> list[Signal]:
        signals = []
        short_w = self.config["short_window"]
        long_w = self.config["long_window"]
        for code, df in data.items():
            if len(df) < long_w + 1:
                continue
            close = df["close"].values
            ma_short = np.mean(close[-short_w:])
            ma_long = np.mean(close[-long_w:])
            ma_short_prev = np.mean(close[-short_w - 1:-1])
            ma_long_prev = np.mean(close[-long_w - 1:-1])
            current_price = close[-1]
            if code in holdings:
                pos = holdings[code]
                pnl_pct = (current_price - pos.avg_cost) / pos.avg_cost
                if pnl_pct <= self.config["stop_loss"]:
                    signals.append(Signal(code=code, action="sell", price=current_price,
                        reason=f"Stop loss triggered: {pnl_pct:.2%}"))
                    continue
            if ma_short_prev <= ma_long_prev and ma_short > ma_long:
                if code not in holdings:
                    signals.append(Signal(code=code, action="buy", price=current_price,
                        reason=f"Golden cross: MA{short_w}={ma_short:.2f} > MA{long_w}={ma_long:.2f}"))
            elif ma_short_prev >= ma_long_prev and ma_short < ma_long:
                if code in holdings:
                    signals.append(Signal(code=code, action="sell", price=current_price,
                        reason=f"Death cross: MA{short_w}={ma_short:.2f} < MA{long_w}={ma_long:.2f}"))
        return signals

    def position_size(self, signal: Signal, portfolio: Portfolio) -> float:
        if signal.action == "buy":
            num_holdings = len(portfolio.holdings)
            if num_holdings >= self.config["max_positions"]:
                return 0.0
            return self.config["position_pct"]
        elif signal.action == "sell":
            return 1.0
        return 0.0
