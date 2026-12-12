"""The ctlog> prompt for a running cluster. start() asks how many nodes and how bad
the network should be, starts them, and opens the prompt."""

import cmd
import inspect
from pathlib import Path

from ctlog import merkle
from ctlog.live.cluster import Cluster
from ctlog.live.config import LIVE_CONDITIONS, LIVE_NODES, node_ports
from ctlog.live.display import (
    SHORT_ROOT,
    cheat_sheet,
    format_network,
    format_roots,
    format_status,
    side_by_side,
)
from ctlog.live.recorder import Recorder
from ctlog.log import encode_entry
from ctlog.prompts import ask_conditions, ask_int, ask_yes_no
from ctlog.recording import MAX_NODES


class Shell(cmd.Cmd):
    """The prompt. Type help to see the commands."""

    prompt = "ctlog> "
    doc_header = "commands (help COMMAND explains one, e.g. help submit):"

    def __init__(self, cluster: Cluster, record: bool) -> None:
        super().__init__()
        self._cluster = cluster
        self._nodes = cluster.ports
        self._recorder: Recorder | None = None
        if record:
            self._recorder = Recorder(cluster)
            print("recording: a snapshot every 0.5 s, saved when you quit")

    def save_recording(self) -> Path | None:
        """Stops recording and saves it to recordings/, if it's recording."""
        if self._recorder is None:
            return None
        path = self._recorder.stop()
        self._recorder = None
        print(f"saved {path}")
        return path

    def _record(self, kind: str, **fields) -> None:
        """Tells the recorder what just happened, if it's recording."""
        if self._recorder is not None:
            self._recorder.event(kind, **fields)

    def _no_answer(self, node: str) -> None:
        if self._cluster.reason_for_no_answer(node) == "DOWN":
            print(f"{node}: no answer, it is DOWN (its process isn't running; restart {node} starts it again)")
        else:
            print(f"{node}: no answer, it is BUSY (running, but too slow to answer; try again)")

    def _are_nodes(self, names: list[str]) -> bool:
        """True if every name is a node. Otherwise says which one isn't."""
        for name in names:
            if name not in self._nodes:
                print(f"{name} is not a node; the nodes are {' '.join(self._nodes)}")
                return False
        return True

    # Entries and logs

    def do_submit(self, arg: str) -> None:
        """submit NODE DOMAIN ISSUER [NODE DOMAIN ISSUER ...]
        Sends an entry (a certificate for DOMAIN, issued by ISSUER) to NODE, which
        broadcasts it to the others.
        e.g. submit a google.com DigiNotar
        Several at once: submit a google.com DigiNotar b minerva.edu LetsEncrypt
        "a: ok" means a accepted it. It goes into the logs once every node has
        heard of it, which can take a few seconds on a bad network (see inspect)."""
        parts = arg.split()
        submissions = []
        for i in range(0, len(parts), 3):
            submissions.append(parts[i : i + 3])

        # check everything first so we never send half of them
        if not submissions or any(len(submission) != 3 for submission in submissions):
            print("usage: submit NODE DOMAIN ISSUER [NODE DOMAIN ISSUER ...], e.g. submit a google.com DigiNotar")
            return
        if not self._are_nodes([submission[0] for submission in submissions]):
            return

        for node, domain, issuer in submissions:
            entry = {"domain": domain, "issuer": issuer}
            reply = self._cluster.ask_node(node, {"cmd": "submit", "entry": entry})
            if reply is None:
                self._no_answer(node)
            elif reply["ok"]:
                print(f"{node}: ok")
            else:
                print(f"{node}: {reply['error']}")
            accepted = reply is not None and reply["ok"]
            self._record("submit", node=node, entry=entry, accepted=accepted)

    def do_inspect(self, arg: str) -> None:
        """inspect
        Shows every node's log side by side, marks the first row where they differ,
        and prints each node's Merkle root (first 8 hex characters).
        Nodes with the same number of entries must have the same root.
        "behind" means a node has fewer entries so far, which is normal while
        entries are still spreading. A node that doesn't answer shows DOWN (its
        process is not running) or BUSY (running, but too slow to answer)."""
        logs = {}
        roots = {}
        sizes = {}
        reasons = {}
        for node in self._nodes:
            reply = self._cluster.ask_node(node, {"cmd": "log"})
            if reply is None:
                logs[node], roots[node], sizes[node] = None, None, None
                reasons[node] = self._cluster.reason_for_no_answer(node)
            else:
                logs[node] = reply["entries"]
                roots[node] = reply["root"]
                sizes[node] = len(reply["entries"])
        print(side_by_side(logs, reasons))
        print(format_roots(roots, sizes, reasons))

    def do_status(self, arg: str) -> None:
        """status [NODE]
        Shows what a node holds right now. Without NODE: every node. e.g. status a
        First line: running, number of entries, Merkle root, Lamport clock.
        fifo (layer 1):
          have      for each origin, the last message number with no gap before it
          parked    messages that arrived early, held until the gap (missing) is filled
          duplicates ignored, resent (to peers that were missing them), statuses received
        tob (layer 2):
          latest    the latest Lamport timestamp seen from each other node
          pending   entries not in the log yet, as (timestamp, origin) domain, and the
                    nodes it is waiting for (an entry goes into the log once every
                    other node has shown a timestamp at least as big)"""
        if arg == "":
            nodes = list(self._nodes)
        elif len(arg.split()) != 1:
            print("usage: status [NODE], e.g. status a")
            return
        elif not self._are_nodes([arg]):
            return
        else:
            nodes = [arg]
        for node in nodes:
            reply = self._cluster.ask_node(node, {"cmd": "status"})
            if reply is None:
                print(format_status(node, None, self._cluster.reason_for_no_answer(node)))
            else:
                print(format_status(node, reply["status"]))

    # Merkle proofs

    def do_prove(self, arg: str) -> None:
        """prove NODE INDEX
        Asks NODE for entry INDEX (counting from 0) and an inclusion proof, then
        checks the proof against another node's root, like a client would.
        "included" means the entry really is in that log.
        e.g. prove a 0"""
        parts = arg.split()
        if len(parts) != 2 or not parts[1].isdigit():
            print("usage: prove NODE INDEX, e.g. prove a 0")
            return
        if not self._are_nodes(parts[:1]):
            return
        node, index = parts[0], int(parts[1])

        reply = self._cluster.ask_node(node, {"cmd": "proof", "index": index})
        if reply is None:
            self._no_answer(node)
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

    def _other_node_with_size(self, node: str, size: int) -> tuple[str, str] | None:
        """Another node whose log has exactly size entries, and its root."""
        for other in self._nodes:
            if other == node:
                continue
            reply = self._cluster.ask_node(other, {"cmd": "status"})
            if reply is not None and reply["status"]["log_size"] == size:
                return other, reply["status"]["root"]
        return None

    def do_consistent(self, arg: str) -> None:
        """consistent NODE NODE
        Checks with a consistency proof that the shorter of the two logs is the
        start of the longer one (nothing was changed or removed). The proof comes
        from the node with the longer log.
        e.g. consistent a b"""
        parts = arg.split()
        if len(parts) != 2:
            print("usage: consistent NODE NODE, e.g. consistent a b")
            return
        if not self._are_nodes(parts):
            return

        statuses = {}
        for node in parts:
            reply = self._cluster.ask_node(node, {"cmd": "status"})
            if reply is None:
                self._no_answer(node)
                return
            statuses[node] = reply["status"]
        behind, ahead = sorted(parts, key=lambda node: statuses[node]["log_size"])
        old_size, old_root = statuses[behind]["log_size"], statuses[behind]["root"]
        if old_size == 0:
            print(f"{behind}'s log is empty, nothing to check")
            return

        reply = self._cluster.ask_node(ahead, {"cmd": "consistency", "old_size": old_size})
        if reply is None:
            self._no_answer(ahead)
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

    # The network

    def do_partition(self, arg: str) -> None:
        """partition NODE [NODE ...]
        Splits the listed nodes off from the rest; messages between the groups are
        lost. e.g. with nodes a-e, partition a b gives {a b} and {c d e}.
        Another partition splits again: partition c then gives {a b} {c} {d e}.
        While the network is split, new entries wait (no group hears from every
        node); heal lets them through."""
        nodes = arg.split()
        if not nodes:
            print("usage: partition NODE [NODE ...], e.g. partition a b")
            return
        if not self._are_nodes(nodes):
            return
        if self._ask_network({"cmd": "partition", "nodes": nodes}):
            self._record("partition", nodes=nodes)

    def do_heal(self, arg: str) -> None:
        """heal
        Removes every partition, so all nodes can reach each other again."""
        if self._ask_network({"cmd": "heal"}):
            self._record("heal")

    def do_conditions(self, arg: str) -> None:
        """conditions DROP DUPLICATE MIN_MS MAX_MS
        Changes the network for every message from now on:
          DROP       chance a message is lost, 0 to 1
          DUPLICATE  chance a message arrives twice, 0 to 1
          MIN_MS     shortest delay of a message, in ms
          MAX_MS     longest delay of a message, in ms
        e.g. conditions 0.2 0.1 10 200"""
        usage = "usage: conditions DROP DUPLICATE MIN_MS MAX_MS, e.g. conditions 0.2 0.1 10 200 (help conditions explains each)"
        parts = arg.split()
        if len(parts) != 4:
            print(usage)
            return
        try:
            drop, duplicate = float(parts[0]), float(parts[1])
            low, high = int(parts[2]), int(parts[3])
        except ValueError:
            print(usage)
            return
        if not (0 <= drop <= 1 and 0 <= duplicate <= 1):
            print("DROP and DUPLICATE are chances, so they must be from 0 to 1")
            return
        if not 0 <= low <= high:
            print("MIN_MS and MAX_MS must be whole numbers with 0 <= MIN_MS <= MAX_MS")
            return
        conditions = {
            "drop_probability": drop,
            "duplicate_probability": duplicate,
            "latency_ms": [low, high],
        }
        if self._ask_network({"cmd": "conditions", **conditions}):
            self._record("conditions", conditions=conditions)

    def do_network(self, arg: str) -> None:
        """network
        Shows the partitions, the conditions, and how many messages were sent,
        delivered, dropped and duplicated so far."""
        self._ask_network({"cmd": "stats"})

    def _ask_network(self, request: dict) -> bool:
        """Sends a command to the network process and prints the answer.
        True if it worked."""
        reply = self._cluster.ask_network(request)
        if reply is None:
            print("the network process didn't answer, see logs/network.log")
            return False
        if not reply["ok"]:
            print(reply["error"])
            return False
        print(format_network(reply))
        return True

    # Crashing and restarting nodes

    def do_crash(self, arg: str) -> None:
        """crash NODE
        Kills NODE's process. The others can't tell it from a slow node, so new
        entries wait until it is back. e.g. crash b"""
        if len(arg.split()) != 1:
            print("usage: crash NODE, e.g. crash b")
            return
        if not self._are_nodes([arg]):
            return
        if not self._cluster.is_running(arg):
            print(f"{arg} has already crashed (restart {arg} starts it again)")
            return
        self._cluster.crash(arg)
        print(f"{arg} crashed")
        self._record("crash", node=arg)

    def do_restart(self, arg: str) -> None:
        """restart NODE
        Starts a crashed node again. It reloads its log from disk, then the others
        resend what it missed. e.g. restart b"""
        if len(arg.split()) != 1:
            print("usage: restart NODE, e.g. restart b")
            return
        if not self._are_nodes([arg]):
            return
        if self._cluster.is_running(arg):
            print(f"{arg} is still running; only a crashed node can be restarted")
            return
        had = self._recorder.last_size(arg) if self._recorder is not None else 0
        reply = self._cluster.restart(arg)
        if reply is None:
            # its process was started anyway, so the recording still needs the restart
            print(f"{arg} isn't answering yet, see logs/{arg}.log")
            self._record("restart", node=arg, had=had, reloaded=None)
            return
        print(f"{arg} restarted")
        self._record("restart", node=arg, had=had, reloaded=len(reply["entries"]))

    # The prompt itself

    def do_quit(self, arg: str) -> bool:
        """quit
        Stops every node and the network (and saves the recording, if recording)."""
        return True

    do_EOF = do_quit  # Ctrl-D

    def do_help(self, arg: str) -> None:
        """help [COMMAND]
        Lists the commands, or explains one. e.g. help submit"""
        method = getattr(self, f"do_{arg}", None)
        if arg and method is not None and method.__doc__:
            # cleandoc removes the docstring's indentation (Python 3.13+ does this
            # by itself, older versions don't)
            print(inspect.cleandoc(method.__doc__))
        else:
            super().do_help(arg)

    def default(self, line: str) -> None:
        """Called for a command that doesn't exist."""
        print(f"unknown command: {line.split()[0]} (help lists the commands)")

    def emptyline(self) -> None:
        pass  # otherwise cmd repeats the last command

    def get_names(self) -> list[str]:
        return [name for name in super().get_names() if name != "do_EOF"]


def start() -> Path | None:
    """Asks for the settings, starts the cluster and runs the prompt until quit.
    Returns the recording's path if the session was recorded."""
    print(
        "Starts one process per node, plus a network process that every message goes\n"
        "through. Press Enter to take the default in [brackets]. The default network is\n"
        "harsh on purpose (90% of messages dropped), so new entries can take a few\n"
        "seconds to reach every node."
    )
    count = ask_int("number of nodes", LIVE_NODES, 2, MAX_NODES)
    conditions = ask_conditions(LIVE_CONDITIONS)
    record = ask_yes_no("record this session for the visualization?", False)

    cluster = Cluster(node_ports(count), conditions)
    cluster.start()
    shell = Shell(cluster, record)
    print(cheat_sheet(cluster.ports, conditions))
    try:
        shell.cmdloop()
    except KeyboardInterrupt:
        print()
    finally:
        # quit, Ctrl-D and Ctrl-C all end up here; save before the nodes stop,
        # so the last snapshot still sees them running
        path = shell.save_recording()
        cluster.stop()
    return path
