"""One chaos run as you see it on screen: the settings, a progress bar, every check
with ok or FAIL, and where the recording was saved. Used by the menu and by
python -m ctlog.chaos_script."""

import tempfile
from pathlib import Path

from tqdm import tqdm

from ctlog.chaos_script.final_checks import check_run
from ctlog.chaos_script.plan import STABLE_MS, UNSTABLE_MS
from ctlog.chaos_script.run import ChaosRun
from ctlog.faults import NetworkConditions
from ctlog.recording import save_recording


def run_and_report(
    seed: int, num_nodes: int, max_crashed: int, conditions: NetworkConditions
) -> tuple[bool, Path]:
    """Runs, checks and saves one chaos run. Returns whether every check held,
    and where the recording was saved."""
    low, high = conditions.latency_ms
    print(
        f"seed {seed}, {num_nodes} nodes, at most {max_crashed} crashed, "
        f"drop {conditions.drop_probability}, duplicate {conditions.duplicate_probability}, "
        f"latency {low}-{high} ms"
    )
    print(
        f"{UNSTABLE_MS // 1000} s of random submits, crashes, restarts and partitions, then\n"
        f"{STABLE_MS // 1000} s with the network healed and every node restarted (messages are\n"
        "still lost), so the nodes can catch up. The time is simulated, so it runs faster."
    )

    with tempfile.TemporaryDirectory() as folder:
        chaos = ChaosRun(Path(folder), seed, num_nodes, max_crashed, conditions)
        # the bar counts seconds of simulated time
        with tqdm(total=chaos.end_ms // 1000, unit="s", desc="simulated seconds") as bar:

            def on_progress(done_ms: int) -> None:
                bar.update(done_ms / 1000 - bar.n)  # bar.n is where the bar is now

            chaos.run(on_progress)
        results = check_run(chaos)

    print("checks:")
    for holds, found in results:
        print(f"  {'ok' if holds else 'FAIL':<5} {found}")
    failed = [found for holds, found in results if not holds]
    if failed:
        print(f"{len(failed)} of {len(results)} checks FAILED")
    else:
        print(f"all {len(results)} checks hold")

    recording = chaos.recording()
    recording["results"] = [{"holds": holds, "found": found} for holds, found in results]
    path = save_recording(recording)
    print(f"saved {path} (to play it back: menu item 4, then LOAD RECORDING)")
    return all(holds for holds, _ in results), path
