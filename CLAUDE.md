# AutoQuant — Claude Code Instructions

## Quick Start

Follow the instructions in `program.md` to run the autonomous optimization loop.

## Key Rules

- **Only modify `strategy.py`** — all other files are locked
- Run `uv run backtest.py > run.log 2>&1` after every change
- Keep/drop decisions based on `score_val` (walk-forward validation score) only
- `score_test` is the held-out test set score — **never** use it for keep/drop decisions
- Commit improvements, revert failures
- Track experiments in `results.tsv`

## V2 Engine Changes

- **Walk-forward validation**: 3-year train + 1-year validation, multi-fold average for `score_val`
- **Held-out test set**: last 10% of data reported as `score_test`, never used for decisions
- **T+1 execution**: signals generated at close, executed next day at open price
- **Sortino ratio replaces Sharpe** as primary metric (30% weight) — better for A-share asymmetric returns
- **Directional limit up/down**: can't buy at limit up, can't sell at limit down
- **Volume-based dynamic slippage**: illiquid stocks incur higher slippage
- **Suspension detection**: skips trades on suspended stocks
- **Survivorship bias filter**: stocks must cover 80% of backtest period
- **Trade count minimum discount**: fewer than 20 trades penalizes score
- **Signal ordering**: sells execute first (free up cash), buys ordered by price ascending
- **Performance**: searchsorted + iloc views for fast data slicing

## Allowed Imports in strategy.py

- `pandas`, `numpy` (from dependencies)
- Python standard library (except os, subprocess, socket, requests, urllib, shutil)

## Data

Run `uv run cache_all.py` to pre-download stock data before starting the optimization loop.
Set `AUTOQUANT_STOCK_POOL` environment variable to control how many stocks to use (default: 500).
