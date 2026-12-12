"""Run chaos, check it, and save it as JSON for the visualization.

python -m ctlog.sim.chaos --seed 0 --nodes 10 --max-crashed 4 --drop 0.3 --duplicate 0.3 --latency 1 200
"""

import argparse
import json
import sys
import tempfile
from datetime import datetime
from pathlib import Path

from tqdm import tqdm

from ctlog.faults import NetworkConditions
from ctlog.sim.chaos.final_checks import check_run
from ctlog.sim.chaos.run import DEFAULT_CONDITIONS, MAX_CRASHED, NUM_NODES, ChaosRun

RECORDINGS_DIR = Path("recordings")


def parse_args() -> argparse.Namespace:
    default = DEFAULT_CONDITIONS
    parser = argparse.ArgumentParser(description="Run chaos, check it and save it as JSON.")
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--nodes", type=int, default=NUM_NODES)
    parser.add_argument("--max-crashed", type=int, default=MAX_CRASHED)
    parser.add_argument("--drop", type=float, default=default.drop_probability)
    parser.add_argument("--duplicate", type=float, default=default.duplicate_probability)
    parser.add_argument(
        "--latency", type=int, nargs=2, metavar=("MIN", "MAX"), default=default.latency_ms
    )
    return parser.parse_args()


def file_name() -> str:
    """The date and time the run was saved, e.g. 2026-12-11_20-43-05.json.
    The settings are inside the file."""
    return datetime.now().strftime("%Y-%m-%d_%H-%M-%S") + ".json"


def main() -> None:
    args = parse_args()
    conditions = NetworkConditions(args.drop, tuple(args.latency), args.duplicate)
    low, high = conditions.latency_ms
    print(
        f"seed {args.seed}, {args.nodes} nodes, at most {args.max_crashed} crashed, "
        f"drop {args.drop}, duplicate {args.duplicate}, latency {low}-{high} ms"
    )

    with tempfile.TemporaryDirectory() as folder:
        chaos = ChaosRun(Path(folder), args.seed, args.nodes, args.max_crashed, conditions)
        # the bar counts seconds of simulated time
        with tqdm(total=chaos.end_ms // 1000, unit="s", desc="simulating") as bar:

            def on_progress(done_ms: int) -> None:
                bar.update(done_ms / 1000 - bar.n)  # bar.n is where the bar is now

            chaos.run(on_progress)
        results = check_run(chaos)

    for holds, found in results:
        print(f"  {'ok' if holds else 'FAIL':<5} {found}")

    RECORDINGS_DIR.mkdir(exist_ok=True)
    path = RECORDINGS_DIR / file_name()
    path.write_text(json.dumps(chaos.recording(), indent=1))
    print(f"saved {path}")

    if not all(holds for holds, _ in results):
        sys.exit(1)


main()
