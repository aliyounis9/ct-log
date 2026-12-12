"""The menu shown by python -m ctlog: one place to run the tests, the chaos script,
a live cluster and the visualization."""

import subprocess
import sys
from pathlib import Path

from ctlog.chaos_script.report import run_and_report
from ctlog.chaos_script.run import CHAOS_CONDITIONS, CHAOS_MAX_CRASHED, CHAOS_NODES, SEED_RANGE
from ctlog.live.config import ROOT
from ctlog.live.shell import start
from ctlog.prompts import ask_conditions, ask_int, ask_yes_no
from ctlog.recording import MAX_NODES
from ctlog.visualization import open_page

MENU = """
CT log: a Certificate Transparency log replicated across several nodes
  1  run all the tests (pytest, about 3 minutes)
  2  run the chaos script: a simulated run with random crashes, restarts and
     partitions on a lossy network, then checks on the result (about 10 s)
  3  start a live cluster: one process per node over UDP, and a prompt to submit
     entries, inspect the logs, crash and restart nodes, split the network
  4  open the visualization: plays back a saved run in the browser
  q  quit"""


def run_tests() -> None:
    """Runs the whole pytest suite from the repo root."""
    print("running python -m pytest -q (each dot is a passing test)")
    result = subprocess.run([sys.executable, "-m", "pytest", "-q"], cwd=ROOT)
    print("all tests passed" if result.returncode == 0 else "some tests FAILED")


def run_chaos_script() -> None:
    """Asks for the settings, then runs, checks and saves one chaos run."""
    print("Press Enter to take the default in [brackets].")
    seed = ask_int("seed (the same seed gives the same run)", 0, 0, SEED_RANGE - 1)
    num_nodes = ask_int("number of nodes", CHAOS_NODES, 2, MAX_NODES)
    max_crashed = ask_int(
        "most nodes crashed at the same time", min(CHAOS_MAX_CRASHED, num_nodes - 1), 1, num_nodes - 1
    )
    conditions = ask_conditions(CHAOS_CONDITIONS)
    _, path = run_and_report(seed, num_nodes, max_crashed, conditions)
    offer_to_open(path)


def run_live_cluster() -> None:
    """Starts a live cluster; if the session was recorded, offers to open it."""
    path = start()
    if path is not None:
        offer_to_open(path)


def offer_to_open(recording_path: Path) -> None:
    """Asks whether to open the recording in the browser right away."""
    if ask_yes_no("open it in the visualization?", True):
        open_page(recording_path)


def open_visualization() -> None:
    """Opens the empty page, where any file from recordings/ can be loaded."""
    open_page()


CHOICES = {"1": run_tests, "2": run_chaos_script, "3": run_live_cluster, "4": open_visualization}


def choose() -> str:
    """Asks until the answer is one of the menu keys. Ctrl-D counts as q."""
    while True:
        try:
            answer = input("choose: ").strip().lower()
        except EOFError:
            print()
            return "q"
        if answer in CHOICES or answer == "q":
            return answer
        print("  please type 1, 2, 3, 4 or q")


def menu() -> None:
    """Shows the menu until q. Ctrl-C stops the item that is running and comes back
    here; Ctrl-C at the menu itself quits."""
    while True:
        print(MENU)
        try:
            choice = choose()
        except KeyboardInterrupt:
            print()
            return
        if choice == "q":
            return
        try:
            CHOICES[choice]()
        except KeyboardInterrupt:
            print("\nstopped")
