import random
import pytest
from ctlog import merkle
from ctlog.chaos_script.final_checks import check_run, faults_happened, is_proven_included
from ctlog.chaos_script.plan import make_plan
from ctlog.chaos_script.run import ChaosRun
from ctlog.chaos_script.snapshot_checks import check_between_nodes, is_start_of
from ctlog.node import Node
from ctlog.sim_scheduler import SimScheduler
from ctlog.storage import FileStorage


# one run, shared by the tests that take `chaos`
@pytest.fixture(scope="module")
def chaos(seed, tmp_path_factory):
    run = ChaosRun(tmp_path_factory.mktemp("chaos"), seed)
    run.run()
    return run


def lone_node(folder, node_id, domains):
    node = Node(
        node_id, [node_id], SimScheduler(), FileStorage(folder / f"{node_id}.jsonl")
    )
    for domain in domains:
        node.submit({"domain": domain, "issuer": "DigiNotar"})
    return node


def test_every_claim_holds(chaos):
    failed = [found for holds, found in check_run(chaos) if not holds]
    assert failed == []


class PlanOnly:
    """A finished run, as far as faults_happened looks at it."""

    def __init__(self, plan: list[dict]) -> None:
        self.plan = plan


def test_faults_happened_without_a_rejected_submit():
    # whether a submit lands on a crashed node is luck, so it isn't required
    plan = [{"kind": kind} for kind in ["crash", "restart", "partition", "heal"]]
    plan.append({"kind": "submit", "accepted": True})
    holds, _ = faults_happened(PlanOnly(plan))
    assert holds


def test_same_seed_gives_the_same_run(chaos, tmp_path):
    again = ChaosRun(tmp_path, chaos.seed)
    again.run()
    assert again.recording() == chaos.recording()


@pytest.mark.parametrize("max_crashed", [2, 4])
def test_never_more_than_max_crashed_down(seed, max_crashed):
    ids = list("abcdefghij")
    down = set()
    for event in make_plan(random.Random(seed), ids, max_crashed):
        if event["kind"] == "crash":
            down.add(event["node"])
        elif event["kind"] == "restart":
            down.remove(event["node"])
        assert len(down) <= max_crashed


def test_nodes_behind_are_not_a_conflict(tmp_path):
    nodes = {
        "a": lone_node(tmp_path, "a", ["x.com", "y.com", "z.com"]),
        "b": lone_node(tmp_path, "b", ["x.com"]),
        "c": lone_node(tmp_path, "c", []),
    }
    assert check_between_nodes(nodes) == []


def test_different_logs_conflict(tmp_path):
    nodes = {
        "a": lone_node(tmp_path, "a", ["x.com", "other.com"]),
        "b": lone_node(tmp_path, "b", ["x.com", "y.com", "z.com"]),
        "c": lone_node(tmp_path, "c", ["other.com"]),
    }
    assert check_between_nodes(nodes) == [
        "a and b conflict",
        "a and c conflict",
        "b and c conflict",
    ]


def test_log_that_grew_starts_with_the_old_one(tmp_path):
    node = lone_node(tmp_path, "a", ["x.com"])
    old_root = node.root()
    node.submit({"domain": "y.com", "issuer": "DigiNotar"})
    assert is_start_of(1, old_root, node)


def test_log_that_shrank_does_not(tmp_path):
    node = lone_node(tmp_path, "a", ["x.com"])
    assert not is_start_of(2, merkle.root([]), node)


def test_log_with_a_changed_entry_does_not(tmp_path):
    old = lone_node(tmp_path / "old", "a", ["x.com"])
    new = lone_node(tmp_path / "new", "a", ["changed.com", "y.com"])
    assert not is_start_of(1, old.root(), new)


def test_entry_is_proven_with_a_root_from_another_node(tmp_path):
    root_from = lone_node(tmp_path, "a", ["x.com", "y.com", "z.com"])
    proof_from = lone_node(tmp_path, "b", ["x.com", "y.com", "z.com"])
    entry = {"domain": "y.com", "issuer": "DigiNotar"}
    assert is_proven_included(entry, 3, root_from.root(), proof_from)


def test_missing_entry_is_not_proven(tmp_path):
    root_from = lone_node(tmp_path, "a", ["x.com", "y.com"])
    proof_from = lone_node(tmp_path, "b", ["x.com", "y.com"])
    entry = {"domain": "missing.com", "issuer": "DigiNotar"}
    assert not is_proven_included(entry, 2, root_from.root(), proof_from)


def test_proof_from_a_node_with_a_different_log_is_rejected(tmp_path):
    # y.com is at index 1 in both, but the trees are different
    root_from = lone_node(tmp_path, "a", ["x.com", "y.com"])
    proof_from = lone_node(tmp_path, "b", ["other.com", "y.com"])
    entry = {"domain": "y.com", "issuer": "DigiNotar"}
    assert not is_proven_included(entry, 2, root_from.root(), proof_from)
