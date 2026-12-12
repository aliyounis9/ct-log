from ctlog.faults import NetworkConditions
from ctlog.live.display import (
    cheat_sheet,
    format_network,
    format_roots,
    format_status,
    side_by_side,
)

X = {"domain": "x.com", "issuer": "CA"}
Y = {"domain": "y.com", "issuer": "CA"}
Z = {"domain": "z.com", "issuer": "CA"}


def test_identical_logs():
    table = side_by_side({"a": [X, Y], "b": [X, Y]})
    assert table.splitlines()[-1] == "identical, 2 entries"


def test_node_behind_is_named():
    table = side_by_side({"a": [X, Y], "b": [X]})
    assert table.splitlines()[-1] == "no differences, behind: b"


def test_first_difference_is_marked():
    table = side_by_side({"a": [X, Y], "b": [X, Z]})
    lines = table.splitlines()
    assert lines[2].endswith("<-- first difference")  # row 1, after the header and row 0
    assert lines[-1] == "logs differ from row 1"


def test_nodes_that_dont_answer_show_why():
    table = side_by_side({"a": [X], "b": None, "c": None}, {"b": "DOWN", "c": "BUSY"})
    assert "DOWN" in table.splitlines()[1] and "BUSY" in table.splitlines()[1]
    assert table.splitlines()[-1] == "identical, 1 entries, down: b, busy: c"


def test_roots_mark_behind_and_no_answer():
    roots = {"a": "aa" * 32, "b": "bb" * 32, "c": None}
    sizes = {"a": 2, "b": 1, "c": None}
    line = format_roots(roots, sizes, {"c": "BUSY"})
    assert line == "roots: a aaaaaaaa   b bbbbbbbb (behind)   c BUSY"


def test_network_text():
    reply = {
        "partitions": [["a", "b"], ["c"]],
        "conditions": {"drop_probability": 0.9, "duplicate_probability": 0.8, "latency_ms": [10, 500]},
        "stats": {"sent": 10, "delivered": 2, "dropped": 9, "duplicated": 1},
    }
    assert format_network(reply).splitlines() == [
        "partitions: [a b] [c]",
        "conditions: drop 0.9, duplicate 0.8, latency 10-500 ms",
        "messages: sent 10, delivered 2, dropped 9, duplicated 1",
    ]


def test_cheat_sheet_uses_the_real_node_names_and_lines_up():
    sheet = cheat_sheet({"a": 9001, "b": 9002, "c": 9003}, NetworkConditions())
    examples = [line for line in sheet.splitlines() if line.startswith("  ")]
    assert examples[0].startswith("  submit a google.com DigiNotar")
    for line in examples:
        assert line[34:36] == "  " and line[36] != " "


def test_cheat_sheet_partition_example_names_both_groups():
    sheet = cheat_sheet({"a": 9001, "b": 9002, "c": 9003, "d": 9004}, NetworkConditions())
    assert "  partition a b " in sheet
    assert "{a b} and {c d}" in sheet

    sheet = cheat_sheet({"a": 9001, "b": 9002}, NetworkConditions())
    assert "  partition a " in sheet
    assert "{a} and {b}" in sheet


def test_status_names_both_layers_and_what_an_entry_waits_for():
    status = {
        "state": "running",
        "log_size": 0,
        "root": "ab" * 32,
        "fifo": {
            "have": {"a": 3, "b": 0},
            "parked": {"a": [], "b": [2, 3]},
            "duplicates_ignored": 1,
            "resent": 2,
            "statuses_received": 3,
        },
        "tob": {
            "clock": 9,
            "latest": {"b": 4},
            "heartbeats_received": 5,
            "pending": [{"timestamp": 7, "origin": "a", "entry": X, "waiting_for": ["b"]}],
        },
    }
    lines = format_status("a", status).splitlines()
    assert lines[0] == "a: running, 0 entries, root abababab, lamport clock 9"
    assert "  fifo (layer 1)" in lines and "  tob (layer 2)" in lines
    assert "    parked from b: [2, 3], missing 1" in lines
    assert lines[-1] == "      (7, a) x.com --> waiting for b"
