import json
import string
from pathlib import Path

from ctlog.faults import NetworkConditions

HOST = "127.0.0.1"
CONTROL_PORT_OFFSET = 1000
NETWORK_PORT = 9000  # the network process; every message between nodes goes through it
FIRST_NODE_PORT = 9001  # node a gets 9001, b gets 9002, ...
ROOT = Path(__file__).resolve().parents[2]
LOG_DIR = ROOT / "logs"
DATA_DIR = ROOT / "data"
# written by `start` with the settings chosen at the prompt, read by every process
CLUSTER_FILE = DATA_DIR / "cluster.json"

# what you get by pressing Enter at every question: a harsh network
LIVE_NODES = 5
LIVE_CONDITIONS = NetworkConditions(
    drop_probability=0.9, duplicate_probability=0.8, latency_ms=(10, 500)
)


def node_ports(count: int) -> dict[str, int]:
    """Node names a, b, c, ... and their ports."""
    names = string.ascii_lowercase[:count]
    return {name: FIRST_NODE_PORT + i for i, name in enumerate(names)}


def save_cluster(ports: dict[str, int], conditions: NetworkConditions) -> None:
    CLUSTER_FILE.parent.mkdir(exist_ok=True)
    cluster = {
        "nodes": ports,
        "network": {
            "drop_probability": conditions.drop_probability,
            "duplicate_probability": conditions.duplicate_probability,
            "latency_ms": list(conditions.latency_ms),
        },
    }
    CLUSTER_FILE.write_text(json.dumps(cluster, indent=1))


def load_cluster() -> tuple[dict[str, int], NetworkConditions]:
    if not CLUSTER_FILE.exists():
        raise SystemExit("no cluster settings found: start the cluster with python -m ctlog")
    cluster = json.loads(CLUSTER_FILE.read_text())
    network = cluster["network"]
    conditions = NetworkConditions(
        drop_probability=network["drop_probability"],
        duplicate_probability=network["duplicate_probability"],
        latency_ms=tuple(network["latency_ms"]),
    )
    return cluster["nodes"], conditions
