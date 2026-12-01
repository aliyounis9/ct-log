import json
import random
from typing import Callable

from ctlog.faults import NetworkConditions, Partitions, fault_delays
from ctlog.interfaces import Scheduler


class NetworkEndpoint:
    """A node's connection to the network, through which
    it can only send messages to others."""

    def __init__(self, network: "Network", node_id: str) -> None:
        self._network = network
        self._node_id = node_id

    def send(self, to: str, msg: dict) -> None:
        self._network._send(self._node_id, to, msg)


class Network:
    """A network that delivers messages between nodes through the scheduler.
    Used by the simulation (with SimScheduler) and by the live network process
    (with AsyncioScheduler).

    Messages can be dropped, delayed, duplicated, or reordered. They
    also have to be JSON-serializable.

    The "from" field is set to the sender on every send, replacing any existing value.
    """

    def __init__(
        self,
        scheduler: Scheduler,
        seed: int = 0,
        conditions: NetworkConditions = NetworkConditions(),
    ) -> None:
        self._scheduler = scheduler
        self._random_generator = random.Random(seed)
        self._conditions = conditions
        self._stats: dict[str, int] = {
            "sent": 0,
            "delivered": 0,
            "dropped": 0,
            "duplicated": 0,
        }
        self._handlers: dict[str, Callable[[dict], None]] = {}
        self._partitions = Partitions()

    def set_conditions(self, conditions: NetworkConditions) -> None:
        """Replace the fault conditions for messages from now on."""
        self._conditions = conditions

    def get_conditions(self) -> NetworkConditions:
        return self._conditions

    def partition(self, nodes: list[str]) -> None:
        """Split the listed nodes off into a new partition."""
        self._partitions.split_off(nodes)

    def heal(self) -> None:
        """Put every node back in one partition."""
        self._partitions.heal()

    def get_partitions(self) -> list[list[str]]:
        return self._partitions.groups()

    def get_stats(self) -> dict[str, int]:
        return self._stats.copy()

    def _make_endpoint(self, node_id: str) -> NetworkEndpoint:
        return NetworkEndpoint(self, node_id)

    def connect(self, node_id: str, deliver: Callable[[dict], None]) -> NetworkEndpoint:
        """Add a node: deliver(msg) is called for every message sent to it.
        Returns the endpoint the node sends with."""
        if node_id in self._handlers:
            raise ValueError(f"Node {node_id} already exists on the network.")
        self._partitions.add(node_id)
        return self._attach(node_id, deliver)

    def reconnect(self, node_id: str, deliver: Callable[[dict], None]) -> NetworkEndpoint:
        """Messages for an existing node now go to deliver (a restarted node)."""
        if node_id not in self._handlers:
            raise ValueError(f"Node {node_id} was never connected.")
        return self._attach(node_id, deliver)

    def _attach(self, node_id: str, deliver: Callable[[dict], None]) -> NetworkEndpoint:
        self._handlers[node_id] = deliver
        return self._make_endpoint(node_id)

    def _send(self, frm: str, to: str, msg: dict) -> None:
        """Add the sender to the message, serialize the message,
        decide drops and duplicates, and schedule delivery.
        """
        if to not in self._handlers:
            raise ValueError(f"Node {to} doesn't exist on the network.")

        msg_with_sender = {**msg, "from": frm}

        msg_to_send = json.dumps(msg_with_sender)

        self._stats["sent"] += 1
        if not self._partitions.can_reach(frm, to):
            self._stats["dropped"] += 1
            return

        latencies = fault_delays(self._conditions, self._random_generator)
        if not latencies:
            self._stats["dropped"] += 1
        elif len(latencies) == 2:
            self._stats["duplicated"] += 1

        for time_from_now in latencies:
            self._scheduler.call_later(
                time_from_now, lambda: self._deliver(to, msg_to_send)
            )

    def _deliver(self, to: str, msg: str) -> None:
        """Decode the message and pass it to the
        receiver's handler."""
        self._stats["delivered"] += 1
        msg_to_deliver = json.loads(msg)
        handler = self._handlers[to]
        handler(msg_to_deliver)
