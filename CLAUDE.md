# AutoQuant — Claude Code Instructions

## Quick Start

Follow the instructions in `program.md` to run the autonomous optimization loop.

## Key Rules

- **Only modify `strategy.py`** — all other files are locked
- Run `uv run backtest.py > run.log 2>&1` after every change
- Keep/drop decisions based on `score_val` (validation score) only
- Commit improvements, revert failures
- Track experiments in `results.tsv`

## Allowed Imports in strategy.py

- `pandas`, `numpy` (from dependencies)
- Python standard library (except os, subprocess, socket, requests, urllib, shutil)

## Data

Run `uv run cache_all.py` to pre-download stock data before starting the optimization loop.
Set `AUTOQUANT_STOCK_POOL` environment variable to control how many stocks to use (default: 500).
