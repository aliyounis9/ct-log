from ctlog.faults import NetworkConditions
from ctlog.live import cluster as cluster_module
from ctlog.live.cluster import Cluster


class RunningProcess:
    """Stands in for a node's process that hasn't exited."""

    def poll(self) -> None:
        return None


def slow_cluster(monkeypatch) -> tuple[Cluster, list[str]]:
    """A cluster with one node, a, that is running but never answers. The list
    notes every command sent to it."""
    asked = []

    def no_answer(port: int, request: dict, timeout: float = 1.0) -> None:
        asked.append(request["cmd"])
        return None

    monkeypatch.setattr(cluster_module, "ask", no_answer)
    cluster = Cluster({"a": 9001}, NetworkConditions())
    cluster._processes["a"] = RunningProcess()
    return cluster, asked


def test_a_slow_node_gets_a_second_try(monkeypatch):
    cluster, asked = slow_cluster(monkeypatch)
    assert cluster.ask_node("a", {"cmd": "log"}) is None
    assert asked == ["log", "log"]
    assert cluster.reason_for_no_answer("a") == "BUSY"


def test_a_submit_is_never_sent_twice(monkeypatch):
    # the node may have added the entry and only answered late
    cluster, asked = slow_cluster(monkeypatch)
    entry = {"domain": "google.com", "issuer": "DigiNotar"}
    assert cluster.ask_node("a", {"cmd": "submit", "entry": entry}) is None
    assert asked == ["submit"]
