import random
from dataclasses import dataclass


@dataclass(frozen=True)
class NetworkConditions:
    """Fault settings for the network.

    drop_probability: chance a message is lost.
    latency_ms: (min, max) delay in ms, picked at random for each message.
    duplicate_probability: chance a message that wasn't dropped is
        delivered a second time, 1 to 100 ms after the first copy.
    """

    drop_probability: float = 0.0
    latency_ms: tuple[int, int] = (30, 80)
    duplicate_probability: float = 0.0

    def __post_init__(self) -> None:
        for name in ("drop_probability", "duplicate_probability"):
            value = getattr(self, name)
            if not 0 <= value <= 1:
                raise ValueError(f"{name} must be between 0 and 1; got {value}")

        low, high = self.latency_ms
        if low < 0 or low > high:
            raise ValueError(
                f"latency_ms must be (min, max) with 0 <= min <= max; got {self.latency_ms}"
            )


def fault_delays(conditions: NetworkConditions, rng: random.Random) -> list[int]:
    """Decide what happens to one message: [] if it's dropped, one delay in ms
    normally, or two delays if it's duplicated (the copy arrives 1-100 ms later)."""
    delays = [rng.randint(*conditions.latency_ms)]
    if rng.random() < conditions.drop_probability:
        return []
    if rng.random() < conditions.duplicate_probability:
        delays.append(delays[0] + rng.randint(1, 100))
    return delays


class Partitions:
    """How the nodes are split up. Nodes can only reach nodes in the same partition.
    Every node starts in the main partition, and heal() brings them all back to it."""

    def __init__(self) -> None:
        # self._groups[0] is the main partition by default
        self._groups: list[list[str]] = [[]]

    def add(self, node: str) -> None:
        """A new node joins the main partition."""
        if self._find(node) is not None:
            raise ValueError(f"Node {node} is already in a partition.")
        self._groups[0].append(node)

    def split_off(self, nodes: list[str]) -> None:
        """The listed nodes leave their partitions and form a new one together."""
        nodes = sorted(set(nodes))  # "partition a a" means just a
        for node in nodes:
            if self._find(node) is None:
                raise ValueError(f"Node {node} doesn't exist.")
        for group in self._groups:
            for node in nodes:
                if node in group:
                    group.remove(node)
        self._groups.append(nodes)

    def heal(self) -> None:
        everyone = []
        for group in self._groups:
            everyone.extend(group)
        self._groups = [sorted(everyone)]

    def can_reach(self, frm: str, to: str) -> bool:
        return self._find(frm) == self._find(to)

    def groups(self) -> list[list[str]]:
        # partitions everyone left are kept internally, but not shown
        return [list(group) for group in self._groups if group]

    def _find(self, node: str) -> int | None:
        for i, group in enumerate(self._groups):
            if node in group:
                return i
        return None
