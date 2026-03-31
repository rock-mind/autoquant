# simulate.py
"""
AutoQuant Paper Trading (Simulation)
Validates strategy against real-time market data.
This file is LOCKED — the AI Agent must not modify it.
"""
import json
import shutil
import logging
from datetime import datetime
from pathlib import Path

import pandas as pd

logger = logging.getLogger(__name__)

SIM_DIR = Path(__file__).parent / "simulations"


def create_simulation_snapshot(strategy_path: str, sim_base_dir: str = "",
                                commit_hash: str = "unknown") -> str:
    """Create a simulation snapshot directory with strategy copy.

    Returns path to the created snapshot directory.
    """
    base_dir = Path(sim_base_dir) if sim_base_dir else SIM_DIR
    base_dir.mkdir(parents=True, exist_ok=True)

    date_str = datetime.now().strftime("%Y%m%d")
    sim_name = f"sim_{date_str}_{commit_hash[:7]}"
    sim_path = base_dir / sim_name
    sim_path.mkdir(parents=True, exist_ok=True)

    # Copy strategy
    shutil.copy2(strategy_path, sim_path / "strategy.py")

    # Initialize summary
    summary = {
        "commit": commit_hash,
        "created": datetime.now().isoformat(),
        "status": "pending",
        "days_run": 0,
        "total_return": 0.0,
        "sharpe": 0.0,
        "max_drawdown": 0.0,
    }
    (sim_path / "summary.json").write_text(json.dumps(summary, indent=2))

    # Initialize empty log
    (sim_path / "simulation_log.tsv").write_text(
        "date\taction\tcode\tprice\tshares\tpnl\ttotal_value\n"
    )

    return str(sim_path)


class SimulationRunner:
    """Runs daily paper trading for a simulation snapshot."""

    def __init__(self, sim_path: str):
        self.sim_path = Path(sim_path)
        self.log_path = self.sim_path / "simulation_log.tsv"
        self.summary_path = self.sim_path / "summary.json"

    def run_day(self, date: str) -> dict:
        """Run one day of simulation.

        1. Fetch today's real market data
        2. Run strategy to generate signals
        3. Settle with real prices
        4. Update log and summary
        """
        from prepare import get_daily_prices, get_stock_list

        # Load summary
        summary = json.loads(self.summary_path.read_text())

        # Load strategy from snapshot
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            "sim_strategy", str(self.sim_path / "strategy.py")
        )
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        strategy = mod.Strategy(getattr(mod, "DEFAULT_CONFIG", {}))

        # Fetch real data
        stocks = get_stock_list(filters={"exclude_st": True})
        codes = stocks["code"].head(20).tolist() if "code" in stocks.columns else []

        data = {}
        for code in codes:
            try:
                df = get_daily_prices(code, "2024-01-01", date)
                if len(df) > 0:
                    data[code] = df
            except Exception:
                continue

        if not data:
            logger.warning(f"No data available for {date}")
            return summary

        # Generate signals (simplified: no portfolio tracking in v1)
        from strategy import Portfolio
        portfolio = Portfolio(cash=1_000_000.0, holdings={}, total_value=1_000_000.0)

        try:
            stock_pool = pd.DataFrame({"code": list(data.keys())})
            signals = strategy.generate_signals(date, {}, data)
        except Exception as e:
            logger.error(f"Strategy error: {e}")
            return summary

        # Log signals
        with open(self.log_path, "a") as f:
            for sig in signals:
                f.write(f"{date}\t{sig.action}\t{sig.code}\t{sig.price:.2f}\t0\t0\t0\n")

        # Update summary
        summary["days_run"] += 1
        summary["status"] = "running"
        self.summary_path.write_text(json.dumps(summary, indent=2))

        return summary


if __name__ == "__main__":
    """Run simulation for all active snapshots."""
    from datetime import date as date_type

    today = date_type.today().isoformat()
    print(f"=== AutoTrade Simulation — {today} ===")

    if not SIM_DIR.exists():
        print("No simulations directory found.")
        exit(0)

    for sim_dir in sorted(SIM_DIR.iterdir()):
        if not sim_dir.is_dir():
            continue
        summary_path = sim_dir / "summary.json"
        if not summary_path.exists():
            continue

        summary = json.loads(summary_path.read_text())
        if summary.get("status") in ("completed", "failed"):
            continue

        print(f"\nRunning simulation: {sim_dir.name}")
        runner = SimulationRunner(str(sim_dir))
        try:
            result = runner.run_day(today)
            print(f"  Days run: {result['days_run']}")
        except Exception as e:
            print(f"  ERROR: {e}")

    print("\nSimulation complete.")
