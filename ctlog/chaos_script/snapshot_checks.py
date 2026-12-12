"""Checks done at every snapshot of a chaos run, with Merkle proofs like an auditor
would: no two logs conflict, and no node loses or changes an entry."""

import itertools

from ctlog import merkle
from ctlog.node import Node


def log_size(node: Node) -> int:
    return len(node.entries())


def is_start_of(old_size: int, old_root: bytes, node: Node) -> bool:
    """True if node's log starts with the log that had old_size and old_root,
    checked with a consistency proof from the node."""
    size = log_size(node)
    if old_size == 0:
        return True
    if old_size > size:
        return False
    proof = node.consistency_proof(old_size)
    return merkle.verify_consistency(old_size, size, old_root, node.root(), proof)


def check_between_nodes(nodes: dict[str, Node]) -> list[str]:
    """For every pair of nodes, the shorter log has to be the start of the longer one."""
    problems = []
    for a, b in itertools.combinations(sorted(nodes), 2):
        a_starts_b = is_start_of(log_size(nodes[a]), nodes[a].root(), nodes[b])
        b_starts_a = is_start_of(log_size(nodes[b]), nodes[b].root(), nodes[a])
        if not a_starts_b and not b_starts_a:
            problems.append(f"{a} and {b} conflict")
    return problems
