"""Records a live cluster session in the same format as the chaos runs, so
viz/replay.html can play it back.

A background thread takes a snapshot every 0.5 s by asking every node and the
network process over UDP, and checks it with Merkle proofs like the chaos runs
do. The prompt reports every command it runs as an event."""

import itertools
import threading
import time
from pathlib import Path

from ctlog import merkle
from ctlog.live.cluster import Cluster
from ctlog.live.config import NETWORK_PORT
from ctlog.live.control import ask
from ctlog.recording import node_details, save_recording

SNAPSHOT_EVERY_S = 0.5
TIMEOUT_S = 0.2  # a node that doesn't answer this fast counts as not answering
EMPTY_ROOT = merkle.root([]).hex()


class Recorder:
    def __init__(self, cluster: Cluster) -> None:
        self._cluster = cluster
        self._ports = cluster.ports
        self._start = time.monotonic()
        self._events: list[dict] = []
        self._snapshots: list[dict] = []
        # what each node answered last, and when (seen_ms); while it doesn't answer,
        # the snapshots show these, so the page can say how old they are
        self._last_seen = {
            node: {"size": 0, "root": EMPTY_ROOT, "seen_ms": None} for node in self._ports
        }
        self._logs: dict[str, list[dict]] = {node: [] for node in self._ports}
        # each node's size and root at the last snapshot it answered, for the append-only check
        self._last_checked: dict[str, dict] = {}
        self._conditions: dict | None = None
        self._stopped = threading.Event()
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def event(self, kind: str, **fields) -> None:
        """Called by the prompt for every command it runs, e.g. event("crash", node="b")."""
        self._events.append({"time_ms": self._now_ms(), "kind": kind, **fields})

    def last_size(self, node: str) -> int:
        """How many entries the node had the last time it answered."""
        return self._last_seen[node]["size"]

    def stop(self) -> Path:
        """Takes one last snapshot, saves the recording and returns where."""
        self._stopped.set()
        self._thread.join()
        self._take_snapshot()
        recording = {
            "source": "live",
            "nodes": list(self._ports),
            "conditions": self._conditions,
            "events": self._events,
            "snapshots": self._snapshots,
            "logs": self._logs,
        }
        recording["results"] = self._results()
        return save_recording(recording)

    def _now_ms(self) -> int:
        return int((time.monotonic() - self._start) * 1000)

    def _loop(self) -> None:
        self._take_snapshot()
        while not self._stopped.wait(SNAPSHOT_EVERY_S):  # True once stop() is called
            self._take_snapshot()

    # Snapshots

    def _take_snapshot(self) -> None:
        time_ms = self._now_ms()
        nodes = {}
        answered = []
        for node in self._ports:
            state, details = self._read_node(node)
            nodes[node] = {"state": state, **self._last_seen[node], **details}
            if details:
                answered.append(node)

        problems = self._check_between_nodes(answered)
        for node in answered:
            old = self._last_checked.get(node)
            if old and self._is_start_of(old["size"], old["root"], node) is False:
                problems.append(f"{node} lost or changed entries")
            self._last_checked[node] = dict(self._last_seen[node])

        network = ask(NETWORK_PORT, {"cmd": "traffic"}, TIMEOUT_S)
        if network is not None and self._conditions is None:
            self._conditions = network["conditions"]
        self._snapshots.append(
            {
                "time_ms": time_ms,
                "nodes": nodes,
                "partitions": network["partitions"] if network else [list(self._ports)],
                "problems": problems,
                "traffic": network["traffic"] if network else {},
                "network": network["stats"] if network else None,
            }
        )

    def _read_node(self, node: str) -> tuple[str, dict]:
        """Its state, and (if it answered) the details for the snapshot. Also
        remembers its size, root and log."""
        if not self._cluster.is_running(node):
            return "crashed", {}
        port = self._ports[node]
        log = ask(port, {"cmd": "log"}, TIMEOUT_S)
        status = ask(port, {"cmd": "status"}, TIMEOUT_S) if log else None
        if log is None or status is None:
            return "unreachable", {}
        # size and root from the same reply as the entries, so they always match
        self._logs[node] = log["entries"]
        self._last_seen[node] = {
            "size": len(log["entries"]),
            "root": log["root"],
            "seen_ms": self._now_ms(),
        }
        return "running", node_details(status["status"])

    # Checks: the same as in the chaos script, but over UDP

    def _is_start_of(self, old_size: int, old_root: str, node: str) -> bool | None:
        """True if node's log starts with the log that had old_size and old_root,
        checked with a consistency proof from the node. None if it doesn't answer.
        node must have answered in this snapshot."""
        if old_size == 0:
            return True
        # ask for a proof only when the sizes differ, to load a struggling cluster less
        now = self._last_seen[node]
        if old_size == now["size"]:
            return old_root == now["root"]  # same size: the same log only if same root
        if old_size > now["size"]:
            return False  # its log got shorter
        reply = ask(
            self._ports[node], {"cmd": "consistency", "old_size": old_size}, TIMEOUT_S
        )
        if reply is None:
            return None
        if not reply["ok"]:
            return False  # its log is shorter than old_size now
        proof = [bytes.fromhex(h) for h in reply["proof"]]
        return merkle.verify_consistency(
            old_size,
            reply["size"],
            bytes.fromhex(old_root),
            bytes.fromhex(reply["root"]),
            proof,
        )

    def _check_between_nodes(self, answered: list[str]) -> list[str]:
        """For every pair, the shorter log has to be the start of the longer one.
        The proof comes from the longer one, so that one has to be answering;
        a node that's down is compared using what it had when it went down."""
        problems = []
        for a, b in itertools.combinations(sorted(self._ports), 2):
            behind, ahead = sorted([a, b], key=self.last_size)
            if ahead not in answered:
                continue
            old = self._last_seen[behind]
            if self._is_start_of(old["size"], old["root"], ahead) is False:
                problems.append(f"{a} and {b} conflict")
        return problems

    # Results when the recording stops

    def _results(self) -> list[dict]:
        return [
            self._no_problems_at_any_snapshot(),
            self._nodes_identical_at_the_end(),
            self._accepted_entries_in_the_log(),
        ]

    def _no_problems_at_any_snapshot(self) -> dict:
        bad = [s for s in self._snapshots if s["problems"]]
        total = len(self._snapshots)
        if not bad:
            return {"holds": True, "found": f"no conflicts and nothing lost at any of the {total} snapshots"}
        first = bad[0]
        return {
            "holds": False,
            "found": f"problems at {len(bad)} of {total} snapshots, first at "
            f"{first['time_ms']} ms: {', '.join(first['problems'])}",
        }

    def _nodes_identical_at_the_end(self) -> dict:
        last = self._snapshots[-1]["nodes"]
        problems = []
        for state, label in [("crashed", "down"), ("unreachable", "not answering")]:
            nodes = [node for node, info in last.items() if info["state"] == state]
            if nodes:
                problems.append(f"{label}: {', '.join(nodes)}")
        if problems:
            return {"holds": False, "found": "when the recording stopped, " + " · ".join(problems)}
        roots = {info["root"] for info in last.values()}
        if len(roots) != 1:
            return {"holds": False, "found": "the nodes had different logs when the recording stopped (still catching up?)"}
        size = next(iter(last.values()))["size"]
        return {
            "holds": True,
            "found": f"all {len(last)} nodes running with the same {size} entries (root {roots.pop()[:8]})",
        }

    def _accepted_entries_in_the_log(self) -> dict:
        accepted = [e["entry"] for e in self._events if e["kind"] == "submit" and e["accepted"]]
        log = max(self._logs.values(), key=len)
        missing = [entry for entry in accepted if entry not in log]
        if missing:
            return {"holds": False, "found": f"{len(missing)} of {len(accepted)} accepted entries are not in the longest log yet"}
        return {"holds": True, "found": f"all {len(accepted)} accepted entries are in the log"}
