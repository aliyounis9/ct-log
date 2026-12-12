"""Text shown at the ctlog> prompt. Plain functions from data to text, so the
prompt only has to ask and print."""

from ctlog.faults import NetworkConditions

COLUMN_WIDTH = 28
SHORT_ROOT = 8  # hex characters of a root shown on screen


def side_by_side(
    logs: dict[str, list[dict] | None], reasons: dict[str, str] | None = None
) -> str:
    """The logs next to each other. A node that didn't answer has None as its log,
    and reasons[node] says why it didn't (DOWN or BUSY)."""
    reasons = reasons or {}
    rows = 0
    for entries in logs.values():
        if entries is not None:
            rows = max(rows, len(entries))

    first_difference = None
    for i in range(rows):
        cells = []
        for entries in logs.values():
            if entries is not None and i < len(entries):
                cells.append(entries[i])
        if any(cell != cells[0] for cell in cells):
            first_difference = i
            break

    header = "  #  "
    for node in logs:
        header += node.ljust(COLUMN_WIDTH)
    lines = [header]

    for i in range(max(rows, 1)):
        line = f"{i:3}  "
        for node, entries in logs.items():
            text = ""
            if entries is None and i == 0:
                text = reasons.get(node, "DOWN")
            elif entries is not None and i < len(entries):
                text = f"{entries[i]['domain']} ({entries[i]['issuer']})"
            line += text[: COLUMN_WIDTH - 2].ljust(COLUMN_WIDTH)
        if i == first_difference:
            line += " <-- first difference"
        lines.append(line)

    behind = []
    for node, entries in logs.items():
        if entries is not None and len(entries) < rows:
            behind.append(node)

    if first_difference is not None:
        summary = f"logs differ from row {first_difference}"
    elif behind:
        summary = f"no differences, behind: {', '.join(behind)}"
    else:
        summary = f"identical, {rows} entries"
    no_answer = [node for node, entries in logs.items() if entries is None]
    for label in ("DOWN", "BUSY"):
        nodes = [node for node in no_answer if reasons.get(node, "DOWN") == label]
        if nodes:
            summary += f", {label.lower()}: {', '.join(nodes)}"
    lines.append(summary)
    return "\n".join(lines)


def format_roots(
    roots: dict[str, str | None],
    sizes: dict[str, int | None],
    reasons: dict[str, str] | None = None,
) -> str:
    """One line with each node's root; nodes with the same size must have the same root."""
    reasons = reasons or {}
    largest = max((size for size in sizes.values() if size is not None), default=0)
    parts = []
    for node, root in roots.items():
        if root is None:
            parts.append(f"{node} {reasons.get(node, 'DOWN')}")
        elif sizes[node] < largest:
            parts.append(f"{node} {root[:SHORT_ROOT]} (behind)")
        else:
            parts.append(f"{node} {root[:SHORT_ROOT]}")
    return "roots: " + "   ".join(parts)


def format_status(node: str, status: dict | None, reason: str = "DOWN") -> str:
    if status is None:
        return f"{node}: {reason}"
    fifo = status["fifo"]
    tob = status["tob"]

    lines = [
        f"{node}: {status['state']}, {status['log_size']} entries, "
        f"root {status['root'][:SHORT_ROOT]}, lamport clock {tob['clock']}"
    ]
    lines.append("  fifo (layer 1)")
    lines.append(f"    have: {fifo['have']}")
    for origin, seqs in fifo["parked"].items():
        if not seqs:
            continue
        shown = str(seqs[:5])
        if len(seqs) > 5:
            shown += f" +{len(seqs) - 5} more"
        lines.append(
            f"    parked from {origin}: {shown}, missing {fifo['have'][origin] + 1}"
        )
    lines.append(
        f"    duplicates ignored: {fifo['duplicates_ignored']}, resent: {fifo['resent']}"
    )
    lines.append(f"    statuses received: {fifo['statuses_received']}")

    lines.append("  tob (layer 2)")
    lines.append(f"    latest: {tob['latest']}")
    lines.append(f"    heartbeats received: {tob['heartbeats_received']}")
    lines.append(f"    pending (not in the log yet): {len(tob['pending'])}")
    for item in tob["pending"][:5]:
        waiting = ", ".join(item["waiting_for"])
        lines.append(
            f"      ({item['timestamp']}, {item['origin']}) "
            f"{item['entry']['domain']} --> waiting for {waiting}"
        )
    return "\n".join(lines)


def format_network(reply: dict) -> str:
    partitions = " ".join("[" + " ".join(group) + "]" for group in reply["partitions"])
    conditions = reply["conditions"]
    low, high = conditions["latency_ms"]
    stats = reply["stats"]
    return "\n".join(
        [
            f"partitions: {partitions}",
            f"conditions: drop {conditions['drop_probability']}, "
            f"duplicate {conditions['duplicate_probability']}, latency {low}-{high} ms",
            f"messages: sent {stats['sent']}, delivered {stats['delivered']}, "
            f"dropped {stats['dropped']}, duplicated {stats['duplicated']}",
        ]
    )


def cheat_sheet(ports: dict[str, int], conditions: NetworkConditions) -> str:
    """Every command with an example using the real node names, shown once the
    cluster is running."""
    nodes = list(ports)
    a, b = nodes[0], nodes[1]
    # with 2 nodes, partition a leaves b on its own; with more, a and b leave the rest
    cut_off = nodes[:2] if len(nodes) > 2 else nodes[:1]
    rest = [node for node in nodes if node not in cut_off]
    low, high = conditions.latency_ms

    sections = [
        ("entries", [
            (f"submit {a} google.com DigiNotar",
             f"sends the entry (google.com, issued by DigiNotar) to node {a}"),
            ("inspect", "every node's log side by side, and each node's Merkle root"),
            (f"status {a}", f"what node {a} holds right now, and which nodes it is waiting for"),
            ("status", "the same for every node"),
        ]),
        ("proofs", [
            (f"prove {a} 0", f"checks that entry 0 is in {a}'s log, using another node's root"),
            (f"consistent {a} {b}", f"checks that the shorter of {a}'s and {b}'s logs is the start of the longer"),
        ]),
        ("network", [
            (f"partition {' '.join(cut_off)}",
             f"splits the network in two: {{{' '.join(cut_off)}}} and {{{' '.join(rest)}}}; "
             "messages between the two are lost"),
            ("heal", "removes every partition, so all nodes can reach each other again"),
            ("conditions 0.2 0.1 10 200",
             "drop 20% of messages, duplicate 10%, delay each by 10 to 200 ms"),
            ("network", "the partitions, the conditions, and how many messages were sent, lost, duplicated"),
        ]),
        ("nodes", [
            (f"crash {b}", f"kills {b}'s process; new entries wait until {b} is back"),
            (f"restart {b}", f"starts {b} again: it reloads its log from disk and catches up"),
        ]),
    ]

    lines = [
        "",
        f"cluster running: nodes {' '.join(nodes)}",
        f"network now: drop {conditions.drop_probability}, duplicate "
        f"{conditions.duplicate_probability}, latency {low}-{high} ms",
        "an entry shows up in the logs once every node has heard of it; on a bad",
        "network that takes a few seconds, so run inspect again if a log is behind",
    ]
    for title, examples in sections:
        lines.append("")
        lines.append(title)
        for command, what in examples:
            lines.append(f"  {command.ljust(32)}  {what}")
    lines.append("")
    lines.append("help COMMAND explains one command (e.g. help status), quit stops everything")
    return "\n".join(lines) + "\n"
