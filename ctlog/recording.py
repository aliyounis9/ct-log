"""The format of a recording, shared by the chaos runs (ctlog.chaos_script) and
recorded live sessions (ctlog.live.recorder). viz/replay.html plays them."""

import json
from collections import Counter
from datetime import datetime
from pathlib import Path

from ctlog.interfaces import Endpoint

RECORDINGS_DIR = Path(__file__).resolve().parents[1] / "recordings"  # in the repo root
MAX_NODES = 13  
MAX_PENDING_SHOWN = 5  # pending entries saved per node and snapshot, to keep files small


class TrafficCounter:
    """Counts messages between each pair of nodes, for the visualization."""

    def __init__(self) -> None:
        self._sent: Counter = Counter()
        self._delivered: Counter = Counter()

    def count_sent(self, frm: str, to: str) -> None:
        self._sent[f"{frm}>{to}"] += 1

    def count_delivered(self, frm: str, to: str) -> None:
        self._delivered[f"{frm}>{to}"] += 1

    def take(self) -> dict[str, list[int]]:
        """{"a>b": [sent, delivered]} for every pair that sent something since the
        last take, then start counting again. Messages still on the way when it's
        called are counted in the next one."""
        traffic = {}
        for pair in sorted(self._sent.keys() | self._delivered.keys()):
            traffic[pair] = [self._sent[pair], self._delivered[pair]]
        self._sent.clear()
        self._delivered.clear()
        return traffic


class CountingEndpoint:
    """Hands every message to the real endpoint, and counts it. The node doesn't
    notice any difference."""

    def __init__(self, endpoint: Endpoint, node_id: str, traffic: TrafficCounter) -> None:
        self._endpoint = endpoint
        self._node_id = node_id
        self._traffic = traffic

    def send(self, to: str, msg: dict) -> None:
        self._traffic.count_sent(self._node_id, to)
        self._endpoint.send(to, msg)


def node_details(status: dict) -> dict:
    """What a snapshot keeps about one node, from node.status() (or the status
    command): the same numbers the prompt's status command shows."""
    fifo = status["fifo"]
    tob = status["tob"]
    pending = []
    for item in tob["pending"][:MAX_PENDING_SHOWN]:
        pending.append(
            {
                "domain": item["entry"]["domain"],
                "origin": item["origin"],
                "waiting_for": item["waiting_for"],
            }
        )
    return {
        "clock": tob["clock"],
        "resent": fifo["resent"],
        "duplicates_ignored": fifo["duplicates_ignored"],
        "heartbeats_received": tob["heartbeats_received"],
        "pending_count": len(tob["pending"]),
        "pending": pending,
    }


def save_recording(recording: dict) -> Path:
    """Saves to recordings/<date>_<time>.json and returns the path."""
    RECORDINGS_DIR.mkdir(exist_ok=True)
    path = RECORDINGS_DIR / (datetime.now().strftime("%Y-%m-%d_%H-%M-%S") + ".json")
    path.write_text(json.dumps(recording, indent=1))
    return path
