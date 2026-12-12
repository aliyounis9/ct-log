"""Run chaos with settings given as flags, check it, and save it for the visualization.

python -m ctlog.chaos_script --seed 0 --nodes 10 --max-crashed 4 --drop 0.3 --duplicate 0.3 --latency 1 200
"""

import argparse
import sys

from ctlog.chaos_script.report import run_and_report
from ctlog.chaos_script.run import CHAOS_CONDITIONS, CHAOS_MAX_CRASHED, CHAOS_NODES
from ctlog.faults import NetworkConditions
from ctlog.recording import MAX_NODES


def parse_args() -> argparse.Namespace:
    default = CHAOS_CONDITIONS
    parser = argparse.ArgumentParser(
        prog="python -m ctlog.chaos_script",
        description="Runs one simulated chaos run (random crashes, restarts and partitions "
        "on a lossy network), checks it, and saves it to recordings/ for the visualization. "
        "Exits with 1 if a check fails.",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument("--seed", type=int, default=0, help="the same seed gives the same run")
    parser.add_argument("--nodes", type=int, default=CHAOS_NODES, help=f"2 to {MAX_NODES}")
    parser.add_argument(
        "--max-crashed", type=int, default=CHAOS_MAX_CRASHED,
        help="most nodes crashed at the same time, 1 to nodes - 1",
    )
    parser.add_argument(
        "--drop", type=float, default=default.drop_probability,
        help="chance a message is lost, 0 to 1",
    )
    parser.add_argument(
        "--duplicate", type=float, default=default.duplicate_probability,
        help="chance a message arrives twice, 0 to 1",
    )
    parser.add_argument(
        "--latency", type=int, nargs=2, metavar=("MIN", "MAX"), default=default.latency_ms,
        help="delay of each message in ms, picked between MIN and MAX",
    )
    args = parser.parse_args()
    # 1 node can't be partitioned, and with every node down nothing can be crashed next;
    # above MAX_NODES the visualization gets crowded and a run takes minutes
    if not 2 <= args.nodes <= MAX_NODES:
        parser.error(f"--nodes must be between 2 and {MAX_NODES}")
    # with 0 nothing ever crashes, and the run wouldn't test crashes and restarts
    if not 1 <= args.max_crashed < args.nodes:
        parser.error("--max-crashed must be between 1 and nodes - 1")
    if not (0 <= args.drop <= 1 and 0 <= args.duplicate <= 1):
        parser.error("--drop and --duplicate must be between 0 and 1")
    if not 0 <= args.latency[0] <= args.latency[1]:
        parser.error("--latency needs MIN then MAX, with 0 <= MIN <= MAX")
    return args


def main() -> None:
    args = parse_args()
    conditions = NetworkConditions(args.drop, tuple(args.latency), args.duplicate)
    all_hold, _ = run_and_report(args.seed, args.nodes, args.max_crashed, conditions)
    if not all_hold:
        sys.exit(1)


main()
