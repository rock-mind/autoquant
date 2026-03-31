# AutoQuant Scoring Mechanism

## Overview

AutoQuant evaluates each strategy iteration using a composite score derived from five individual trading metrics. Each metric is normalized to a [0, 1] range and combined with configurable weights. The validation score (`score_val`) is the sole criterion for keep/drop decisions.

---

## Individual Metrics

### Sharpe Ratio

- **What it measures**: Risk-adjusted return. Calculated as the annualized ratio of excess return to return volatility.
- **Why it matters**: A high return is meaningless if it comes with wild swings. The Sharpe ratio penalizes strategies that achieve returns through excessive risk-taking. It is the single most important metric in quantitative finance.
- **Ideal**: > 2.0 indicates an excellent risk-adjusted strategy.

### Max Drawdown

- **What it measures**: The largest peak-to-trough decline in portfolio value during the backtest period, expressed as a percentage.
- **Why it matters**: Drawdowns represent real psychological and financial pain. A strategy that drops 50% requires a 100% gain just to recover. Capital preservation is essential for long-term compounding.
- **Ideal**: < 10% for conservative strategies; < 20% for moderate risk tolerance.

### Annual Return

- **What it measures**: Compound annualized growth rate (CAGR) of the portfolio over the backtest period.
- **Why it matters**: The ultimate goal of any trading strategy is to grow capital. Annual return provides a standardized measure of growth that is comparable across different time periods.
- **Ideal**: > 15% consistently outperforms passive index investing in A-shares.

### Win Rate

- **What it measures**: The fraction of closed trades that resulted in a profit.
- **Why it matters**: While a strategy can be profitable with a low win rate (if winners are much larger than losers), a higher win rate generally indicates more consistent signal quality and is psychologically easier to follow.
- **Ideal**: > 50% for trend-following strategies; > 60% for mean-reversion strategies.

### Profit Factor

- **What it measures**: The ratio of gross profits to gross losses across all closed trades.
- **Why it matters**: Profit factor captures the balance between winning and losing trades in a single number. A profit factor of 2.0 means the strategy earns twice as much on winners as it loses on losers. Below 1.0 means the strategy is net losing.
- **Ideal**: > 1.5 for a robust strategy; > 2.0 is excellent.

---

## Normalization Ranges

Each raw metric is normalized to [0, 1] using linear interpolation between a lower bound and an upper bound. Values outside the range are clamped to 0.0 or 1.0.

```
normalized = clamp((raw - lower) / (upper - lower), 0.0, 1.0)
```

For max drawdown, the scale is **inverted** because a smaller drawdown is better.

| Metric | Lower Bound | Upper Bound | Direction |
|--------|-------------|-------------|-----------|
| Sharpe ratio | -1.0 | 3.0 | Higher is better |
| Max drawdown | 0.5 (50%) | 0.0 (0%) | **Inverted** -- lower is better |
| Annual return | -0.2 (-20%) | 1.0 (100%) | Higher is better |
| Win rate | 0.2 (20%) | 0.8 (80%) | Higher is better |
| Profit factor | 0.5 | 3.0 | Higher is better |

### Examples

| Metric | Raw Value | Normalized |
|--------|-----------|------------|
| Sharpe ratio | 1.0 | (1.0 - (-1.0)) / (3.0 - (-1.0)) = 0.50 |
| Max drawdown | 0.15 | (0.5 - 0.15) / (0.5 - 0.0) = 0.70 |
| Annual return | 0.30 | (0.30 - (-0.2)) / (1.0 - (-0.2)) = 0.42 |
| Win rate | 0.55 | (0.55 - 0.2) / (0.8 - 0.2) = 0.58 |
| Profit factor | 1.8 | (1.8 - 0.5) / (3.0 - 0.5) = 0.52 |

---

## Weights

The composite score is a weighted sum of the five normalized metrics:

| Metric | Weight | Rationale |
|--------|--------|-----------|
| Sharpe ratio | **30%** | Risk-adjusted return is the primary measure of strategy quality |
| Max drawdown | **25%** | Capital preservation is critical for real-world deployment |
| Annual return | **20%** | Absolute returns matter but must be risk-adjusted |
| Win rate | **15%** | Consistency of signal quality |
| Profit factor | **10%** | Supplementary measure of win/loss balance |
| **Total** | **100%** | |

### Composite Score Formula

```
composite = 0.30 * norm_sharpe
          + 0.25 * norm_max_drawdown
          + 0.20 * norm_annual_return
          + 0.15 * norm_win_rate
          + 0.10 * norm_profit_factor
```

Using the example values from above:

```
composite = 0.30 * 0.50 + 0.25 * 0.70 + 0.20 * 0.42 + 0.15 * 0.58 + 0.10 * 0.52
          = 0.150 + 0.175 + 0.084 + 0.087 + 0.052
          = 0.548
```

---

## Train / Validation Split

The backtest period is split chronologically:

| Segment | Proportion | Purpose |
|---------|------------|---------|
| **Train** | 85% | Strategy is evaluated on this period to compute `score` |
| **Validation** | 15% | Strategy is evaluated on this held-out period to compute `score_val` |

The split is strictly temporal -- the most recent 15% of trading days form the validation set. There is no shuffling or random sampling, because financial time series have temporal dependencies that must be respected.

### Why Validation Matters

Without a held-out validation period, the Agent could overfit to historical quirks in the training data -- producing a strategy that looks brilliant in-sample but fails on new data. By using `score_val` as the sole decision criterion, the system naturally selects for strategies that generalize.

---

## Keep / Drop Logic

After each backtest, the Agent compares the new `score_val` to the previous best:

```
if new_score_val > best_score_val:
    git commit -m "description of change"
    record status = "keep"
    best_score_val = new_score_val
else:
    git checkout -- strategy.py
    record status = "drop"
```

If the backtest crashes (e.g., AST safety check failure, runtime error):

```
    git checkout -- strategy.py
    record status = "crash"
```

This binary keep/drop mechanism ensures the strategy file always reflects the best-known configuration. The full experiment history is preserved in `results.tsv` for the Agent to analyze and learn from.

### Paper Trading Trigger

When the following conditions are both met, the system automatically snapshots the strategy for paper trading:

1. `score_val > 0.7`
2. The last 3 consecutive iterations all had status `keep`

This ensures only consistently improving, high-quality strategies enter the paper trading stage.
