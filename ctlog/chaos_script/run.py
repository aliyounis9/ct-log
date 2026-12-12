"""Runs a chaos plan on nodes on the simulated network and records what happens."""

import dataclasses
import random
import string
from functools import partial
from pathlib import Path
from typing import Callable

from ctlog import merkle
from ctlog.chaos_script.plan import STABLE_MS, UNSTABLE_MS, make_plan
from ctlog.chaos_script.snapshot_checks import check_between_nodes, is_start_of, log_size
from ctlog.faults import NetworkConditions
from ctlog.network import Network
from ctlog.node import Node, NodeState
from ctlog.recording import CountingEndpoint, TrafficCounter, node_details
from ctlog.sim_scheduler import SimScheduler
from ctlog.storage import FileStorage

CHAOS_NODES = 5
CHAOS_MAX_CRASHED = 2
SNAPSHOT_EVERY_MS = 500
SEED_RANGE = 2**32

CHAOS_CONDITIONS = NetworkConditions(
    drop_probability=0.3, duplicate_probability=0.3, latency_ms=(1, 200)
)


class ChaosRun:
    def __init__(
        self,
        folder: Path,
        seed: int,
        num_nodes: int = CHAOS_NODES,
        max_crashed: int = CHAOS_MAX_CRASHED,
        conditions: NetworkConditions = CHAOS_CONDITIONS,
    ) -> None:
        self.seed = seed
        # node ids are a, b, c, ...
        self.ids = list(string.ascii_lowercase[:num_nodes])
        self.max_crashed = max_crashed
        self.conditions = conditions
        self.end_ms = UNSTABLE_MS + STABLE_MS
        # the only source of randomness: the plan, then the network's and nodes' seeds
        self._rng = random.Random(seed)
        self.plan = make_plan(self._rng, self.ids, max_crashed)
        self.scheduler = SimScheduler()
        self._folder = folder
        self.network = Network(
            self.scheduler, seed=self._rng.randrange(SEED_RANGE), conditions=conditions
        )
        self._traffic = TrafficCounter()  # messages between nodes, for the visualization
        self.nodes: dict[str, Node] = {}
        for node_id in self.ids:
            self._start_node(node_id)
        self.accepted: list[dict] = []
        self.snapshots: list[dict] = []
        # each node's size and root at the last snapshot
        self._last_seen = {node_id: (0, merkle.root([])) for node_id in self.ids}

    def run(self, on_progress: Callable[[int], None] | None = None) -> None:
        """Run the whole plan. on_progress(done_ms) is called after every
        snapshot, so the caller can show how far the run is."""
        # events go in first, so a snapshot at the same time sees them
        for event in self.plan:
            self.scheduler.call_later(event["time_ms"], partial(self._do, event))
        for t in range(0, self.end_ms + 1, SNAPSHOT_EVERY_MS):
            self.scheduler.call_later(t, self._take_snapshot)
        # running up to each snapshot in turn gives the same run as all at once
        for t in range(0, self.end_ms + 1, SNAPSHOT_EVERY_MS):
            self.scheduler.run_until(t)
            if on_progress is not None:
                on_progress(t)

    def recording(self) -> dict:
        return {
            "seed": self.seed,
            "nodes": self.ids,
            "max_crashed": self.max_crashed,
            "conditions": dataclasses.asdict(self.conditions),
            "unstable_ms": UNSTABLE_MS,
            "events": self.plan,
            "snapshots": self.snapshots,
            # every node's log at the end; append-only (checked at every snapshot)
            # means its log at any snapshot is the first `size` entries of this
            "logs": {node_id: node.entries() for node_id, node in self.nodes.items()},
        }

    def _start_node(self, node_id: str) -> None:
        """Start a node from its file. A restarted node replaces the crashed one."""
        storage = FileStorage(self._folder / f"{node_id}.jsonl")
        seed = self._rng.randrange(SEED_RANGE)
        node = Node(node_id, self.ids, self.scheduler, storage, seed=seed)
        deliver = partial(self._deliver, node)
        if node_id in self.nodes:
            endpoint = self.network.reconnect(node_id, deliver)
        else:
            endpoint = self.network.connect(node_id, deliver)
        node.set_endpoint(CountingEndpoint(endpoint, node_id, self._traffic))
        node.start_timers()
        self.nodes[node_id] = node

    def _deliver(self, node: Node, msg: dict) -> None:
        """Hands a message to the node, and counts it if the node is running
        (a crashed node ignores it, so for the visualization it's lost)."""
        if node.state is NodeState.RUNNING:
            self._traffic.count_delivered(msg["from"], node.node_id)
        node.on_message(msg)

    def _do(self, event: dict) -> None:
        kind = event["kind"]
        if kind == "submit":
            event["accepted"] = self._submit(event["node"], event["entry"])
        elif kind == "crash":
            self.nodes[event["node"]].crash()
        elif kind == "restart":
            # the crashed node's log hasn't changed since it crashed
            event["had"] = log_size(self.nodes[event["node"]])
            self._start_node(event["node"])
            event["reloaded"] = log_size(self.nodes[event["node"]])
        elif kind == "partition":
            self.network.partition(event["nodes"])
        elif kind == "heal":
            self.network.heal()
        elif kind == "stabilize":
            self._stabilize()

    def _submit(self, node_id: str, entry: dict) -> bool:
        try:
            self.nodes[node_id].submit(entry)
        except RuntimeError:  # the node has crashed
            return False
        self.accepted.append(entry)
        return True

    def _stabilize(self) -> None:
        """Heal the network and restart crashed nodes. The network stays as
        unreliable as it was."""
        self.network.heal()
        for node_id in self.ids:
            if self.nodes[node_id].state is NodeState.CRASHED:
                self._start_node(node_id)

    def _take_snapshot(self) -> None:
        problems = check_between_nodes(self.nodes)
        for node_id, node in self.nodes.items():
            old_size, old_root = self._last_seen[node_id]
            if not is_start_of(old_size, old_root, node):
                problems.append(f"{node_id} lost or changed entries")
            self._last_seen[node_id] = (log_size(node), node.root())

        nodes = {}
        for node_id, node in self.nodes.items():
            nodes[node_id] = {
                "state": node.state.name.lower(),
                "size": log_size(node),
                "root": node.root().hex(),
                **node_details(node.status()),
            }
        self.snapshots.append(
            {
                "time_ms": self.scheduler.time_ms(),
                "nodes": nodes,
                "partitions": self.network.get_partitions(),
                "problems": problems,
                "traffic": self._traffic.take(),
                "network": self.network.get_stats(),
            }
        )
