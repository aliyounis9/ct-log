"""python -m ctlog: the menu (tests, chaos script, live cluster, visualization).
python -m ctlog start: start a live cluster and open its prompt straight away.

run-node and run-network are what the cluster starts for each of its processes."""

import argparse
import asyncio

from ctlog.live.network_process import run_network
from ctlog.live.node_process import run_node
from ctlog.live.shell import start
from ctlog.menu import menu


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="python -m ctlog", description="With no command: opens the menu."
    )
    commands = parser.add_subparsers(dest="command")
    commands.add_parser("start", help="start a live cluster and open its prompt")
    run = commands.add_parser("run-node", help="(used by start) run one node")
    run.add_argument("node_id")
    commands.add_parser("run-network", help="(used by start) run the network")
    args = parser.parse_args()

    try:
        if args.command is None:
            menu()
        elif args.command == "start":
            start()
        elif args.command == "run-network":
            asyncio.run(run_network())
        else:
            asyncio.run(run_node(args.node_id))
    except KeyboardInterrupt:
        pass


main()
