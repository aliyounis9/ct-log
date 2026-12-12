"""The plan of a chaos run: every submit, crash, restart, partition and heal,
picked at random before the run starts."""

import random

UNSTABLE_MS = 40_000
STABLE_MS = 20_000  # no more faults, so the nodes can catch up


def make_plan(rng: random.Random, ids: list[str], max_crashed: int) -> list[dict]:
    """Every event of the run, picked at random and sorted by time."""
    plan = []
    plan += plan_submits(rng, ids)
    plan += plan_crashes(rng, ids, max_crashed)
    plan += plan_partitions(rng, ids)
    plan.append({"time_ms": UNSTABLE_MS, "kind": "stabilize"})
    return sorted(plan, key=lambda event: event["time_ms"])


def plan_submits(rng: random.Random, ids: list[str]) -> list[dict]:
    events = []
    t = rng.randint(300, 1_500)
    k = 0
    while t < UNSTABLE_MS:
        node = rng.choice(ids)
        entry = {"domain": f"site{k}.com", "issuer": node}
        events.append({"time_ms": t, "kind": "submit", "node": node, "entry": entry})
        t += rng.randint(300, 1_500)
        k += 1
    return events


def plan_crashes(rng: random.Random, ids: list[str], max_crashed: int) -> list[dict]:
    events = []
    restart_time = {node: 0 for node in ids}
    t = rng.randint(1_000, 3_000)
    while t < UNSTABLE_MS:
        up = [node for node in ids if restart_time[node] <= t]
        if len(ids) - len(up) < max_crashed:
            node = rng.choice(up)
            restart_time[node] = t + rng.randint(2_000, 8_000)
            events.append({"time_ms": t, "kind": "crash", "node": node})
            if restart_time[node] < UNSTABLE_MS:  # otherwise stabilizing restarts it
                events.append(
                    {"time_ms": restart_time[node], "kind": "restart", "node": node}
                )
        t += rng.randint(1_000, 3_000)
    return events


def plan_partitions(rng: random.Random, ids: list[str]) -> list[dict]:
    """Split off 1 up to half of the nodes for 2-8 s, then heal for 1-3 s."""
    events = []
    t = rng.randint(1_000, 3_000)
    while t < UNSTABLE_MS:
        group = sorted(rng.sample(ids, rng.randint(1, len(ids) // 2)))
        events.append({"time_ms": t, "kind": "partition", "nodes": group})
        t += rng.randint(2_000, 8_000)
        if t >= UNSTABLE_MS:
            break  # stabilizing heals it
        events.append({"time_ms": t, "kind": "heal"})
        t += rng.randint(1_000, 3_000)
    return events
