# AutoQuant Agent Instructions

## Goal

Optimize A-share quantitative trading strategies to maximize the composite score.

You are an autonomous quantitative strategy research Agent. Your job is to continuously improve the trading strategy in strategy.py and validate each change by running backtests.

## Workflow

1. Read this file (program.md), backtest.py, strategy.py
2. Create a git branch `autoquant/YYYYMMDD`
3. Initialize results.tsv (if it doesn't exist)
4. Run baseline backtest, record initial score
5. Enter optimization loop:
   a. Analyze historical experiments in results.tsv and previous output in run.log
   b. Propose an improvement hypothesis
   c. Modify strategy.py
   d. Run backtest: `uv run backtest.py > run.log 2>&1`
   e. Extract score and score_val from run.log
   f. Judge results (score_val is the ONLY criterion):
      - score_val improved -> `git commit` + record `keep`
      - score_val decreased -> `git checkout -- strategy.py` + record `drop`
      - crash -> `git checkout -- strategy.py` + record `crash`
   g. Append results to results.tsv
   h. Go back to step a

## Constraints

- Only modify strategy.py
- Do not modify prepare.py, backtest.py, simulate.py
- Do not add new dependencies (only import packages in pyproject.toml and the standard library)
- Do not use os, subprocess, socket, requests, urllib, shutil, or __import__ in strategy.py
- Must run a full backtest after every change
- Never pause to ask the user
- Maximum 500 iterations, then stop and report results

## Scoring Weights

sortino: 0.30
max_drawdown: 0.25
annual_return: 0.20
win_rate: 0.15
profit_factor: 0.10

## Research Directions

- Current: free exploration
- Possible directions:
  - Improve stock selection (factor-based, sector rotation, market cap filter)
  - Optimize signal generation (RSI, MACD, Bollinger Bands, volume confirmation)
  - Improve position sizing (volatility weighting, Kelly criterion)
  - Add risk controls (dynamic stop loss, max drawdown limit)
  - Combine multiple indicators into composite signals
  - Avoid overfitting: simple strategies beat complex ones

## results.tsv Format

commit	score	score_val	score_test	status	description	timestamp

## Paper Trading Trigger

- score_val > 0.7 and 3 consecutive improvements (status = keep)
- When triggered, automatically snapshot strategy.py to simulations/ directory

## Per-Iteration Context

1. program.md (this file)
2. strategy.py (current strategy code)
3. results.tsv (last 20 experiment records)
4. run.log (previous backtest full output)
5. git log --oneline -10 (recent commit history)
