import json
from pathlib import Path
from simulate import create_simulation_snapshot

def test_create_simulation_snapshot(tmp_path):
    strategy_file = tmp_path / "strategy.py"
    strategy_file.write_text("class Strategy: pass")

    sim_dir = tmp_path / "simulations"
    result_path = create_simulation_snapshot(
        strategy_path=str(strategy_file),
        sim_base_dir=str(sim_dir),
        commit_hash="abc1234",
    )
    assert Path(result_path).exists()
    assert (Path(result_path) / "strategy.py").exists()
    assert (Path(result_path) / "summary.json").exists()

    summary = json.loads((Path(result_path) / "summary.json").read_text())
    assert summary["commit"] == "abc1234"
    assert summary["status"] == "pending"
