"""python -m ctlog start --> starts every node in cluster_config.json and opens a prompt."""

import argparse
import asyncio
import cmd
import json
import shutil
import signal
import socket
import subprocess
import sys
import time

from ctlog.live.config import (
    CONTROL_PORT_OFFSET,
    DATA_DIR,
    HOST,
    LOG_DIR,
    NETWORK_PORT,
    ROOT,
    load_cluster,
)
from ctlog import merkle
from ctlog.live.network_process import run_network
from ctlog.live.node_process import run_node
from ctlog.log import encode_entry

COLUMN_WIDTH = 26
SHORT_ROOT = 8  # hex characters of a root shown on screen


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


def format_roots(roots: dict[str, str | None], sizes: dict[str, int | None]) -> str:
    """One line with each node's root; nodes with the same size must have the same root."""
    largest = max((size for size in sizes.values() if size is not None), default=0)
    parts = []
    for node, root in roots.items():
        if root is None:
            parts.append(f"{node} DOWN")
        elif sizes[node] < largest:
            parts.append(f"{node} {root[:SHORT_ROOT]} (behind)")
        else:
            parts.append(f"{node} {root[:SHORT_ROOT]}")
    return "roots: " + "   ".join(parts)


def format_status(node: str, status: dict | None) -> str:
    if status is None:
        return f"{node}: no answer"
    fifo = status["fifo"]
    tob = status["tob"]

    lines = [
        f"{node}: {status['state']}, {status['log_size']} entries, "
        f"root {status['root'][:SHORT_ROOT]}, clock {tob['clock']}"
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
        roots = {}
        sizes = {}
        for node, port in self._ports.items():
            reply = ask(port, {"cmd": "log"})
            if reply is None:
                logs[node], roots[node], sizes[node] = None, None, None
            else:
                logs[node] = reply["entries"]
                roots[node] = reply["root"]
                sizes[node] = len(reply["entries"])
        print(side_by_side(logs))
        print(format_roots(roots, sizes))

    def do_prove(self, arg: str) -> None:
        """prove NODE INDEX: check that entry INDEX is in NODE's log, using another node's root"""
        parts = arg.split()
        if len(parts) != 2 or parts[0] not in self._ports or not parts[1].isdigit():
            print("usage: prove NODE INDEX")
            return
        node, index = parts[0], int(parts[1])

        reply = ask(self._ports[node], {"cmd": "proof", "index": index})
        if reply is None:
            print(f"{node}: down")
            return
        if not reply["ok"]:
            print(f"{node}: {reply['error']}")
            return
        entry, size = reply["entry"], reply["size"]
        proof = [bytes.fromhex(h) for h in reply["proof"]]
        print(f"entry {index} on {node}: {entry['domain']} ({entry['issuer']})")
        print(f"proof from {node}: {len(proof)} hashes, log size {size}")

        checker = self._other_node_with_size(node, size)
        if checker is None:
            print(f"no other node has {size} entries right now, try again in a moment")
            return
        other, root = checker
        included = merkle.verify_inclusion(
            encode_entry(entry), index, size, proof, bytes.fromhex(root)
        )
        result = "included" if included else "NOT included"
        print(f"checked against {other}'s root {root[:SHORT_ROOT]}: {result}")

    def do_consistent(self, arg: str) -> None:
        """consistent NODE NODE: check that the shorter log is the start of the longer one"""
        parts = arg.split()
        if len(parts) != 2 or any(node not in self._ports for node in parts):
            print("usage: consistent NODE NODE")
            return

        statuses = {}
        for node in parts:
            reply = ask(self._ports[node], {"cmd": "status"})
            if reply is None:
                print(f"{node}: down")
                return
            statuses[node] = reply["status"]
        behind, ahead = sorted(parts, key=lambda node: statuses[node]["log_size"])
        old_size, old_root = statuses[behind]["log_size"], statuses[behind]["root"]
        if old_size == 0:
            print(f"{behind}'s log is empty, nothing to check")
            return

        reply = ask(self._ports[ahead], {"cmd": "consistency", "old_size": old_size})
        if reply is None:
            print(f"{ahead}: down")
            return
        if not reply["ok"]:
            print(f"{ahead}: {reply['error']}")
            return
        proof = [bytes.fromhex(h) for h in reply["proof"]]
        print(
            f"{behind} has {old_size} entries (root {old_root[:SHORT_ROOT]}), "
            f"{ahead} has {reply['size']} (root {reply['root'][:SHORT_ROOT]})"
        )
        print(f"proof from {ahead}: {len(proof)} hashes")

        consistent = merkle.verify_consistency(
            old_size,
            reply["size"],
            bytes.fromhex(old_root),
            bytes.fromhex(reply["root"]),
            proof,
        )
        if consistent:
            print(f"{behind}'s log is the start of {ahead}'s log: consistent")
        else:
            print(f"{behind}'s log is NOT the start of {ahead}'s log: conflict")

    def _other_node_with_size(self, node: str, size: int) -> tuple[str, str] | None:
        """Another node whose log has exactly size entries, and its root."""
        for other, port in self._ports.items():
            if other == node:
                continue
            reply = ask(port, {"cmd": "status"})
            if reply is not None and reply["status"]["log_size"] == size:
                return other, reply["status"]["root"]
        return None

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
