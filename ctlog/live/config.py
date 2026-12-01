import json
from pathlib import Path

from ctlog.faults import NetworkConditions

HOST = "127.0.0.1"
CONTROL_PORT_OFFSET = 1000  # control port = protocol port + 1000
NETWORK_PORT = 9000  # the network process; every message between nodes goes through it
ROOT = Path(__file__).resolve().parents[2]
CLUSTER_FILE = ROOT / "cluster_config.json"
LOG_DIR = ROOT / "logs"
DATA_DIR = ROOT / "data"


def load_cluster() -> tuple[dict[str, int], NetworkConditions]:
    config = json.loads(CLUSTER_FILE.read_text())
    network = config["network"]
    conditions = NetworkConditions(
        drop_probability=network["drop_probability"],
        duplicate_probability=network["duplicate_probability"],
        latency_ms=tuple(network["latency_ms"]),
    )
    return config["nodes"], conditions
