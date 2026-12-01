"""python -m ctlog start --> starts every node in cluster_config.json and opens a prompt."""

import argparse
import asyncio
import cmd
import json
import random
import shutil
import signal
import socket
import subprocess
import sys
import time
from functools import partial
from pathlib import Path

from ctlog.faults import NetworkConditions
from ctlog.live.asyncio_scheduler import AsyncioScheduler
from ctlog.live.network_process import (
    forward_to,
    handle_network_command,
    pass_to_network,
)
from ctlog.live.udp_endpoint import Address, UdpEndpoint, UdpReceiver
from ctlog.network import Network
from ctlog.node import Node
from ctlog.storage import FileStorage

HOST = "127.0.0.1"
CONTROL_PORT_OFFSET = 1000  # control port = protocol port + 1000
NETWORK_PORT = 9000  # the network process; every message between nodes goes through it
ROOT = Path(__file__).resolve().parents[2]
CLUSTER_FILE = ROOT / "cluster_config.json"
LOG_DIR = ROOT / "logs"
DATA_DIR = ROOT / "data"
COLUMN_WIDTH = 26


def load_cluster() -> tuple[dict[str, int], NetworkConditions]:
    config = json.loads(CLUSTER_FILE.read_text())
    network = config["network"]
    conditions = NetworkConditions(
        drop_probability=network["drop_probability"],
        duplicate_probability=network["duplicate_probability"],
        latency_ms=tuple(network["latency_ms"]),
    )
    return config["nodes"], conditions


def handle_node_command(node: Node, request: dict, sender: Address) -> dict:
    """Commands from the prompt: submit an entry, or send back the log or status."""
    if request["cmd"] == "submit":
        try:
            node.submit(request["entry"])
        except (TypeError, ValueError) as error:
            return {"ok": False, "error": str(error)}
        return {"ok": True}
    if request["cmd"] == "log":
        return {"ok": True, "entries": node.entries()}
    if request["cmd"] == "status":
        return {"ok": True, "status": node.status()}
    return {"ok": False, "error": "unknown command"}


async def run_network() -> None:
    ports, conditions = load_cluster()
    loop = asyncio.get_running_loop()
    network = Network(
        AsyncioScheduler(loop), seed=random.randrange(2**32), conditions=conditions
    )

    # messages from the nodes
    endpoints_by_address = {}
    transport, _ = await loop.create_datagram_endpoint(
        lambda: UdpReceiver(partial(pass_to_network, endpoints_by_address)),
        local_addr=(HOST, NETWORK_PORT),
    )
    for node_id, port in ports.items():
        address = (HOST, port)
        endpoints_by_address[address] = network.connect(
            node_id, forward_to(transport, address)
        )

    # commands from the prompt
    await loop.create_datagram_endpoint(
        lambda: UdpReceiver(partial(handle_network_command, network)),
        local_addr=(HOST, NETWORK_PORT + CONTROL_PORT_OFFSET),
    )

    print(f"network: running on port {NETWORK_PORT}", flush=True)
    await asyncio.Event().wait()


async def run_node(node_id: str) -> None:
    ports, _ = load_cluster()

    def print_entry(entry: dict) -> None:
        print(f"{node_id}: delivered {entry}", flush=True)

    loop = asyncio.get_running_loop()
    scheduler = AsyncioScheduler(loop)
    node = Node(
        node_id,
        list(ports),
        scheduler,
        FileStorage(DATA_DIR / f"{node_id}.jsonl"),
        seed=random.randrange(2**32),
        on_new_entry=print_entry,
    )

    # messages between nodes, which all go through the network process
    transport, _ = await loop.create_datagram_endpoint(
        lambda: UdpReceiver(lambda msg, sender: node.on_message(msg)),
        local_addr=(HOST, ports[node_id]),
    )
    endpoint = UdpEndpoint((HOST, NETWORK_PORT), transport)
    node.set_endpoint(endpoint)
    node.start_timers()

    # commands from the prompt
    await loop.create_datagram_endpoint(
        lambda: UdpReceiver(partial(handle_node_command, node)),
        local_addr=(HOST, ports[node_id] + CONTROL_PORT_OFFSET),
    )

    print(f"{node_id}: running on port {ports[node_id]}", flush=True)
    await asyncio.Event().wait()  # keeps the node running until it's stopped


def ask(port: int, request: dict) -> dict | None:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.settimeout(1.0)
        sock.sendto(json.dumps(request).encode(), (HOST, port + CONTROL_PORT_OFFSET))
        try:
            return json.loads(sock.recv(65535).decode())
        except socket.timeout:
            return None  # the node didn't answer


def side_by_side(logs: dict[str, list[dict] | None]) -> str:
    rows = 0
    for entries in logs.values():
        if entries is not None:
            rows = max(rows, len(entries))

    first_difference = None
    for i in range(rows):
        cells = []
        for entries in logs.values():
            if entries is not None and i < len(entries):
                cells.append(entries[i])
        if any(cell != cells[0] for cell in cells):
            first_difference = i
            break

    header = "  #  "
    for node in logs:
        header += node.ljust(COLUMN_WIDTH)
    lines = [header]

    for i in range(max(rows, 1)):
        line = f"{i:3}  "
        for entries in logs.values():
            text = ""
            if entries is None and i == 0:
                text = "DOWN"
            elif entries is not None and i < len(entries):
                text = f"{entries[i]['domain']} ({entries[i]['issuer']})"
            line += text[: COLUMN_WIDTH - 2].ljust(COLUMN_WIDTH)
        if i == first_difference:
            line += " <-- first difference"
        lines.append(line)

    behind = []
    for node, entries in logs.items():
        if entries is not None and len(entries) < rows:
            behind.append(node)

    if first_difference is not None:
        summary = f"logs differ from row {first_difference}"
    elif behind:
        summary = f"no differences, behind: {', '.join(behind)}"
    else:
        summary = f"identical, {rows} entries"
    down = [node for node, entries in logs.items() if entries is None]
    if down:
        summary += f", down: {', '.join(down)}"
    lines.append(summary)
    return "\n".join(lines)


def format_status(node: str, status: dict | None) -> str:
    if status is None:
        return f"{node}: no answer"
    fifo = status["fifo"]
    tob = status["tob"]

    lines = [
        f"{node}: {status['state']}, {status['log_size']} entries, clock {tob['clock']}"
    ]
    lines.append("  fifo")
    lines.append(f"    have: {fifo['have']}")
    for origin, seqs in fifo["parked"].items():
        if not seqs:
            continue
        shown = str(seqs[:5])
        if len(seqs) > 5:
            shown += f" +{len(seqs) - 5} more"
        lines.append(
            f"    parked from {origin}: {shown}, missing {fifo['have'][origin] + 1}"
        )
    lines.append(
        f"    duplicates ignored: {fifo['duplicates_ignored']}, resent: {fifo['resent']}"
    )
    lines.append(f"    statuses received: {fifo['statuses_received']}")

    lines.append("  tob")
    lines.append(f"    latest: {tob['latest']}")
    lines.append(f"    heartbeats received: {tob['heartbeats_received']}")
    lines.append(f"    pending: {len(tob['pending'])}")
    for item in tob["pending"][:5]:
        waiting = ", ".join(item["waiting_for"])
        lines.append(
            f"      ({item['timestamp']}, {item['origin']}) "
            f"{item['entry']['domain']} --> waiting for {waiting}"
        )
    return "\n".join(lines)


def launch(name: str, command: list[str], log_mode: str) -> subprocess.Popen:
    # log_mode "w" starts a fresh log file, "a" adds to it after a restart
    log_file = open(LOG_DIR / f"{name}.log", log_mode)
    if log_mode == "a":
        log_file.write("--- restarted ---\n")
        log_file.flush()
    process = subprocess.Popen(
        [sys.executable, "-m", "ctlog", *command],
        stdout=log_file,
        stderr=subprocess.STDOUT,
        cwd=ROOT,
    )
    print(f"{name}: pid {process.pid}, logs/{name}.log")
    return process


def format_network(reply: dict) -> str:
    partitions = " ".join("[" + " ".join(group) + "]" for group in reply["partitions"])
    conditions = reply["conditions"]
    low, high = conditions["latency_ms"]
    stats = reply["stats"]
    return "\n".join(
        [
            f"partitions: {partitions}",
            f"conditions: drop {conditions['drop_probability']}, "
            f"duplicate {conditions['duplicate_probability']}, latency {low}-{high} ms",
            f"messages: sent {stats['sent']}, delivered {stats['delivered']}, "
            f"dropped {stats['dropped']}, duplicated {stats['duplicated']}",
        ]
    )


class Shell(cmd.Cmd):
    """The prompt. Type help to see the commands."""

    prompt = "ctlog> "

    def __init__(
        self, processes: dict[str, subprocess.Popen], ports: dict[str, int]
    ) -> None:
        super().__init__()
        self._processes = processes
        self._ports = ports

    def do_submit(self, arg: str) -> None:
        """submit NODE DOMAIN ISSUER [NODE DOMAIN ISSUER ...]"""
        parts = arg.split()
        submissions = []
        for i in range(0, len(parts), 3):
            submissions.append(parts[i : i + 3])

        # check everything first so we never send half of them
        for submission in submissions:
            if len(submission) != 3 or submission[0] not in self._ports:
                print("usage: submit NODE DOMAIN ISSUER [NODE DOMAIN ISSUER ...]")
                return
        if not submissions:
            print("usage: submit NODE DOMAIN ISSUER [NODE DOMAIN ISSUER ...]")
            return

        for node, domain, issuer in submissions:
            entry = {"domain": domain, "issuer": issuer}
            reply = ask(self._ports[node], {"cmd": "submit", "entry": entry})
            if reply is None:
                print(f"{node}: down")
            elif reply["ok"]:
                print(f"{node}: ok")
            else:
                print(f"{node}: {reply['error']}")

    def do_inspect(self, arg: str) -> None:
        """inspect"""
        logs = {}
        for node, port in self._ports.items():
            reply = ask(port, {"cmd": "log"})
            if reply is None:
                logs[node] = None
            else:
                logs[node] = reply["entries"]
        print(side_by_side(logs))

    def do_status(self, arg: str) -> None:
        """status [NODE]"""
        if arg == "":
            nodes = list(self._ports)
        elif arg in self._ports:
            nodes = [arg]
        else:
            print("usage: status [NODE]")
            return
        for node in nodes:
            reply = ask(self._ports[node], {"cmd": "status"})
            if reply is None:
                print(format_status(node, None))
            else:
                print(format_status(node, reply["status"]))

    def do_partition(self, arg: str) -> None:
        """partition NODE [NODE ...]"""
        nodes = arg.split()
        if not nodes or any(node not in self._ports for node in nodes):
            print("usage: partition NODE [NODE ...]")
            return
        self._ask_network({"cmd": "partition", "nodes": nodes})

    def do_heal(self, arg: str) -> None:
        """heal"""
        self._ask_network({"cmd": "heal"})

    def do_conditions(self, arg: str) -> None:
        """conditions DROP DUPLICATE MIN_MS MAX_MS"""
        parts = arg.split()
        try:
            drop, duplicate = float(parts[0]), float(parts[1])
            low, high = int(parts[2]), int(parts[3])
        except (IndexError, ValueError):
            print("usage: conditions DROP DUPLICATE MIN_MS MAX_MS")
            return
        self._ask_network(
            {
                "cmd": "conditions",
                "drop_probability": drop,
                "duplicate_probability": duplicate,
                "latency_ms": [low, high],
            }
        )

    def do_network(self, arg: str) -> None:
        """network"""
        self._ask_network({"cmd": "stats"})

    def _ask_network(self, request: dict) -> None:
        reply = ask(NETWORK_PORT, request)
        if reply is None:
            print("network is down")
        elif reply["ok"]:
            print(format_network(reply))
        else:
            print(reply["error"])

    def do_crash(self, arg: str) -> None:
        """crash NODE"""
        if self._is_running(arg, "crash"):
            self._processes[arg].kill()
            self._processes[arg].wait()
            print(f"{arg} crashed")

    def do_pause(self, arg: str) -> None:
        """pause NODE"""
        if self._is_running(arg, "pause"):
            self._processes[arg].send_signal(signal.SIGSTOP)
            print(f"{arg} paused")

    def do_resume(self, arg: str) -> None:
        """resume NODE"""
        if self._is_running(arg, "resume"):
            self._processes[arg].send_signal(signal.SIGCONT)
            print(f"{arg} resumed")

    def do_restart(self, arg: str) -> None:
        """restart NODE"""
        if arg not in self._processes:
            print("usage: restart NODE")
            return
        if self._processes[arg].poll() is None:
            print(f"{arg} is still running")
            return
        # the new process replays data/<node>.jsonl, then catches up on what it missed
        self._processes[arg] = launch(arg, ["run-node", arg], "a")

        # wait until it answers, so the next command doesn't find it "down"
        for _ in range(5):
            if self._processes[arg].poll() is not None:
                print(f"{arg} failed to restart, see logs/{arg}.log")
                return
            if ask(self._ports[arg], {"cmd": "log"}) is not None:
                print(f"{arg} restarted")
                return
        print(f"{arg} isn't answering yet")

    def _is_running(self, node: str, command: str) -> bool:
        if node not in self._processes:
            print(f"usage: {command} NODE")
            return False
        if self._processes[node].poll() is not None:
            print(f"{node} is not running")
            return False
        return True

    def do_quit(self, arg: str) -> bool:
        """quit"""
        return True

    do_EOF = do_quit  # Ctrl-D

    def emptyline(self) -> None:
        pass  # otherwise cmd repeats the last command

    def get_names(self) -> list[str]:
        return [name for name in super().get_names() if name != "do_EOF"]


def start() -> None:
    ports, _ = load_cluster()
    shutil.rmtree(DATA_DIR, ignore_errors=True)  # every start is a fresh cluster
    LOG_DIR.mkdir(exist_ok=True)

    # the network process first, so the nodes have somewhere to send to
    network_process = launch("network", ["run-network"], "w")
    for _ in range(5):
        if ask(NETWORK_PORT, {"cmd": "stats"}) is not None:
            break

    processes = {}
    for node in ports:
        processes[node] = launch(node, ["run-node", node], "w")

    time.sleep(0.5)
    if network_process.poll() is not None:
        print("network failed to start, see logs/network.log")
    for node, process in processes.items():
        if process.poll() is not None:
            print(f"{node} failed to start, see logs/{node}.log")

    try:
        Shell(processes, ports).cmdloop()
    except KeyboardInterrupt:
        print()
    finally:
        for process in processes.values():
            process.send_signal(signal.SIGCONT)  # a paused process ignores terminate()
            process.terminate()
        network_process.terminate()
        print("stopped all nodes and the network")


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m ctlog")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("start")
    run = commands.add_parser("run-node")
    run.add_argument("node_id")
    commands.add_parser("run-network")
    args = parser.parse_args()

    if args.command == "start":
        start()
    elif args.command == "run-network":
        try:
            asyncio.run(run_network())
        except KeyboardInterrupt:
            pass
    else:
        try:
            asyncio.run(run_node(args.node_id))
        except KeyboardInterrupt:
            pass
