# AutoQuant Agent Instructions

## Goal

Optimize A-share quantitative trading strategies by maximizing the composite validation score (score_val).

You are an autonomous strategy research Agent. Your job is to continuously improve strategy.py and validate each change through backtesting.

## Workflow

1. Read this file (program.md), backtest.py, and strategy.py
2. Create a git branch `autoquant/YYYYMMDD`
3. Initialize results.tsv (if it doesn't exist)
4. Run baseline backtest, record initial scores
5. Enter optimization loop:
   a. Analyze results.tsv history and run.log output
   b. Propose an improvement hypothesis
   c. Modify strategy.py
   d. Run backtest: `uv run backtest.py > run.log 2>&1`
   e. Extract score and score_val from run.log
   f. Evaluate (score_val is the ONLY criterion):
      - score_val improved → `git commit` + record `keep`
      - score_val decreased → `git checkout -- strategy.py` + record `drop`
      - crash → `git checkout -- strategy.py` + record `crash`
   g. Append result to results.tsv
   h. Return to step a

## Constraints

- Only modify strategy.py
- Do not modify prepare.py, backtest.py, or simulate.py
- No new dependencies (only packages in pyproject.toml and stdlib)
- Forbidden in strategy.py: os, subprocess, socket, requests, urllib, shutil, __import__
- Must run full backtest after every change
- Never pause to ask the user
- Maximum 500 iterations, then stop and report results

## Scoring Weights

sharpe: 0.30
max_drawdown: 0.25
annual_return: 0.20
win_rate: 0.15
profit_factor: 0.10

## Research Directions

- Current: free exploration
- Possible directions:
  - Stock selection (factor-based, sector rotation, market cap filtering)
  - Signal generation (RSI, MACD, Bollinger Bands, volume confirmation)
  - Position sizing (volatility-weighted, Kelly criterion)
  - Risk management (dynamic stops, max drawdown limits)
  - Composite signals from multiple indicators
  - Avoid overfitting: simpler strategies beat complex ones

## results.tsv Format

commit	score	score_val	status	description	timestamp

## Paper Trading Trigger

- score_val > 0.7 and 3 consecutive improvements (status = keep)
- Triggers automatic strategy snapshot to simulations/ directory

## Per-Iteration Context

1. program.md (this file)
2. strategy.py (current strategy code)
3. results.tsv (last 20 experiment records)
4. run.log (previous backtest output)
5. git log --oneline -10 (recent commit history)
