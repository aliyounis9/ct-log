import pytest
from ctlog.faults import NetworkConditions, Partitions


@pytest.mark.parametrize(
    "conditions",
    [
        {"drop_probability": -0.1},
        {"duplicate_probability": 1.5},
        {"latency_ms": (-1, 10)},
        {"latency_ms": (50, 10)},
    ],
)
def test_invalid_conditions_raise(conditions):
    with pytest.raises(ValueError):
        NetworkConditions(**conditions)


NODES = ["a", "b", "c", "d", "e"]


def make_partitions():
    partitions = Partitions()
    for node in NODES:
        partitions.add(node)
    return partitions


def test_nodes_start_in_one_partition():
    assert Partitions().groups() == []
    assert make_partitions().groups() == [NODES]


def test_split_off_moves_nodes_into_a_new_partition():
    partitions = make_partitions()
    partitions.split_off(["d", "e"])
    assert partitions.groups() == [["a", "b", "c"], ["d", "e"]]

    partitions.split_off(["c"])
    assert partitions.groups() == [["a", "b"], ["d", "e"], ["c"]]

    partitions.split_off(["b", "d"])  # empty partitions disappear
    assert partitions.groups() == [["a"], ["e"], ["c"], ["b", "d"]]


def test_a_node_named_twice_is_split_off_once():
    partitions = make_partitions()
    partitions.split_off(["a", "a"])
    partitions.heal()
    assert partitions.groups() == [NODES]


def test_nodes_only_reach_their_own_partition():
    partitions = make_partitions()
    partitions.split_off(["c"])
    assert partitions.can_reach("a", "b")
    assert not partitions.can_reach("a", "c")
    assert not partitions.can_reach("c", "b")


def test_heal_puts_everyone_back_together():
    partitions = make_partitions()
    partitions.split_off(["d", "e"])
    partitions.split_off(["b"])
    partitions.heal()
    assert partitions.groups() == [NODES]
    assert partitions.can_reach("a", "d")


def test_bad_changes_raise():
    partitions = make_partitions()
    with pytest.raises(ValueError):
        partitions.add("a")  # already in a partition
    with pytest.raises(ValueError):
        partitions.split_off(["z"])  # unknown node
