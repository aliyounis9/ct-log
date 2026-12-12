"""Checks on a finished chaos run, each giving (holds, what was found)."""

from ctlog import merkle
from ctlog.chaos_script.run import ChaosRun
from ctlog.chaos_script.snapshot_checks import log_size
from ctlog.log import encode_entry
from ctlog.node import Node, NodeState


def check_run(chaos: ChaosRun) -> list[tuple[bool, str]]:
    """Every claim about a finished run."""
    return [
        faults_happened(chaos),
        no_problems_at_any_snapshot(chaos),
        restarts_kept_their_entries(chaos),
        nodes_end_identical(chaos),
        every_accepted_entry_once_in_order(chaos),
        every_accepted_entry_has_inclusion_proof(chaos),
    ]


def faults_happened(chaos: ChaosRun) -> tuple[bool, str]:
    """The run really had faults, otherwise passing would mean nothing. Rejected
    submits are only counted: whether one lands on a crashed node is luck."""
    kinds = [event["kind"] for event in chaos.plan]
    rejected = [event for event in chaos.plan if event.get("accepted") is False]
    holds = all(kind in kinds for kind in ["crash", "restart", "partition", "heal"])
    return holds, (
        f"faults happened: {kinds.count('crash')} crashes, {kinds.count('restart')} restarts, "
        f"{kinds.count('partition')} partitions, {len(rejected)} submits rejected (sent to a crashed node)"
    )


def no_problems_at_any_snapshot(chaos: ChaosRun) -> tuple[bool, str]:
    bad = [snapshot for snapshot in chaos.snapshots if snapshot["problems"]]
    if not bad:
        return True, f"no conflicts and nothing lost at any of the {len(chaos.snapshots)} snapshots"
    first = bad[0]
    return False, (
        f"problems at {len(bad)} of {len(chaos.snapshots)} snapshots, "
        f"first at {first['time_ms']} ms: {', '.join(first['problems'])}"
    )


def restarts_kept_their_entries(chaos: ChaosRun) -> tuple[bool, str]:
    """Every restarted node came back from its file with at least the entries it
    had when it crashed."""
    restarts = [event for event in chaos.plan if event["kind"] == "restart"]
    kept = [event for event in restarts if event["reloaded"] >= event["had"]]
    had_some = [event for event in restarts if event["had"] > 0]
    return len(kept) == len(restarts), (
        f"{len(kept)} of {len(restarts)} restarted nodes came back with every entry "
        f"they had when they crashed ({len(had_some)} had some, the others had none yet)"
    )


def nodes_end_identical(chaos: ChaosRun) -> tuple[bool, str]:
    down = [n for n, node in chaos.nodes.items() if node.state is not NodeState.RUNNING]
    if down:
        return False, f"still down at the end: {', '.join(down)}"
    sizes = {n: log_size(node) for n, node in chaos.nodes.items()}
    roots = {node.root() for node in chaos.nodes.values()}
    if len(roots) != 1:
        return False, f"the nodes ended with different logs, sizes: {sizes}"
    root = roots.pop().hex()[:8]
    return True, (
        f"all {len(chaos.nodes)} nodes are running with the same "
        f"{sizes[chaos.ids[0]]} entries (root {root})"
    )


def every_accepted_entry_once_in_order(chaos: ChaosRun) -> tuple[bool, str]:
    log = chaos.nodes[chaos.ids[0]].entries()
    # domains are unique, so equal sorted lists means each accepted entry is there once
    if sorted(e["domain"] for e in log) != sorted(e["domain"] for e in chaos.accepted):
        return False, (
            f"the log has {len(log)} entries but {len(chaos.accepted)} were accepted, "
            "or they are different ones"
        )
    for node_id in chaos.ids:
        in_log = [e for e in log if e["issuer"] == node_id]
        sent = [e for e in chaos.accepted if e["issuer"] == node_id]
        if in_log != sent:
            return False, f"entries sent to {node_id} are in a different order in the log"
    return True, (
        f"all {len(chaos.accepted)} accepted entries are in the log exactly once, "
        "in the order each node got them"
    )


def every_accepted_entry_has_inclusion_proof(chaos: ChaosRun) -> tuple[bool, str]:
    """Checked like a client would: it has only its entry and a root it got earlier, 
    and asks another node for the proof. The nodes take turns giving roots and proofs."""
    missing = []
    for k, entry in enumerate(chaos.accepted):
        root_from = chaos.nodes[chaos.ids[k % len(chaos.ids)]]
        proof_from = chaos.nodes[chaos.ids[(k + 1) % len(chaos.ids)]]
        if not is_proven_included(entry, log_size(root_from), root_from.root(), proof_from):
            missing.append(entry["domain"])
    if missing:
        return False, (
            f"{len(missing)} of {len(chaos.accepted)} accepted entries have no valid "
            f"inclusion proof, first: {missing[0]}"
        )
    return True, (
        f"all {len(chaos.accepted)} accepted entries have an inclusion proof that "
        "checks out against another node's root"
    )


def is_proven_included(entry: dict, size: int, root: bytes, node: Node) -> bool:
    """True if node can prove that entry is in the tree with this size and root."""
    entries = node.entries()
    if entry not in entries:
        return False
    index = entries.index(entry)
    proof = node.inclusion_proof(index)
    return merkle.verify_inclusion(encode_entry(entry), index, size, proof, root)
