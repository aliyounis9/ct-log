import pytest
from unittest.mock import Mock
from ctlog.interfaces import Endpoint
from ctlog.node import Node, NodeState
from ctlog.sim.scheduler import SimScheduler
from ctlog.storage import FileStorage

CERT = {"domain": "minerva.edu", "issuer": "Let's Encrypt"}


def make_node(tmp_path):
    """Node "a" with peers "b" and "c", connected to a fake endpoint instead of a network."""
    scheduler = SimScheduler()
    node = Node("a", ["a", "b", "c"], scheduler, FileStorage(tmp_path / "a.jsonl"))
    endpoint = Mock(spec=Endpoint)
    node.set_endpoint(endpoint)
    return scheduler, node, endpoint


def sent(endpoint):
    return [call.args for call in endpoint.send.call_args_list]


def test_invalid_entry_is_not_sent(tmp_path):
    scheduler, node, endpoint = make_node(tmp_path)
    with pytest.raises(TypeError):
        node.submit("minerva.edu")

    endpoint.send.assert_not_called()
    assert node.entries() == []


def test_submit_sends_to_every_peer(tmp_path):
    scheduler, node, endpoint = make_node(tmp_path)
    node.submit(CERT)

    assert [to for to, _ in sent(endpoint)] == ["b", "c"]
    for _, msg in sent(endpoint):
        assert msg["body"]["entry"] == CERT


def test_each_tick_sends_status_and_heartbeat(tmp_path):
    scheduler, node, endpoint = make_node(tmp_path)
    node.start_timers()
    scheduler.run_until(1000)

    statuses = [to for to, msg in sent(endpoint) if msg["type"] == "status"]
    heartbeats = [
        to
        for to, msg in sent(endpoint)
        if msg["type"] == "broadcast" and msg["body"]["category"] == "heartbeat"
    ]
    for peer in ["b", "c"]:
        # each tick waits at most 100 ms so 1000/100 = 10
        assert statuses.count(peer) >= 10
        assert heartbeats.count(peer) == statuses.count(peer)


def test_submit_before_connecting_raises(tmp_path):
    node = Node("a", ["a", "b", "c"], SimScheduler(), FileStorage(tmp_path / "a.jsonl"))
    with pytest.raises(RuntimeError):
        node.submit(CERT)


def test_crashed_node_rejects_submit(tmp_path):
    scheduler, node, endpoint = make_node(tmp_path)
    assert node.state is NodeState.RUNNING

    node.crash()
    assert node.state is NodeState.CRASHED
    with pytest.raises(RuntimeError):
        node.submit(CERT)
    endpoint.send.assert_not_called()


def test_crashed_node_ignores_messages(tmp_path):
    scheduler, node, endpoint = make_node(tmp_path)
    status_from_b = {"type": "status", "sender": "b", "have": {"a": 0, "b": 0, "c": 0}}
    node.submit(CERT)
    assert [to for to, _ in sent(endpoint)] == ["b", "c"]
    endpoint.reset_mock()

    # b says it has nothing from a --> a resends CERT to b
    node.on_message(status_from_b)
    assert [to for to, _ in sent(endpoint)] == ["b"]
    endpoint.reset_mock()

    node.crash()
    node.on_message(status_from_b)
    endpoint.send.assert_not_called()


def test_crashed_node_stops_ticking(tmp_path):
    scheduler, node, endpoint = make_node(tmp_path)
    node.start_timers()
    scheduler.run_until(500)
    node.crash()
    endpoint.reset_mock()

    scheduler.run_until(10_000)
    endpoint.send.assert_not_called()


def test_new_node_on_the_same_file_gets_its_log_back(tmp_path):
    # a node with no peers delivers right away, so this stays a one-node test
    path = tmp_path / "a.jsonl"
    before_crash = Node("a", ["a"], SimScheduler(), FileStorage(path))
    before_crash.submit(CERT)

    after_restart = Node("a", ["a"], SimScheduler(), FileStorage(path))
    assert after_restart.entries() == [CERT]

    after_restart.submit({"domain": "google.com", "issuer": "DigiNotar"})
    saved_seqs = [msg["seq"] for msg in FileStorage(path).load()]
    assert saved_seqs == [1, 2]  # the restarted node didn't reuse seq 1


def test_status_includes_the_root(tmp_path):
    # one node with no peers delivers right away
    node = Node("a", ["a"], SimScheduler(), FileStorage(tmp_path / "a.jsonl"))
    empty_root = node.status()["root"]
    node.submit(CERT)
    assert node.status()["root"] == node.root().hex()
    assert node.status()["root"] != empty_root
