"""The processes of a running cluster: one per node, plus the network process that
every message between nodes goes through. Starts, crashes and restarts them, and
asks them questions."""

import shutil
import subprocess
import sys
import time

from ctlog.faults import NetworkConditions
from ctlog.live.config import DATA_DIR, LOG_DIR, NETWORK_PORT, ROOT, save_cluster
from ctlog.live.control import ask

BUSY_RETRY_TIMEOUT_S = 3.0  # how long a second try waits for a node that is running but slow
STARTUP_WAIT_S = 0.5
# shown when a process fails to start; the most likely reason is a cluster that is still running
PORTS_HINT = "(UDP ports 9000-9013 and 10000-10013 must be free; is another cluster still running?)"


def launch(name: str, command: list[str], log_mode: str) -> subprocess.Popen:
    """Starts `python -m ctlog <command>` with its output in logs/<name>.log.
    log_mode "w" starts a fresh log file, "a" adds to it after a restart."""
    log_file = open(LOG_DIR / f"{name}.log", log_mode)
    if log_mode == "a":
        log_file.write("--- restarted ---\n")
        log_file.flush()
    process = subprocess.Popen(
        [sys.executable, "-m", "ctlog", *command],
        stdout=log_file,
        stderr=subprocess.STDOUT,
        cwd=ROOT,
        # its own session, so Ctrl-C at the prompt only reaches the prompt; the
        # prompt then saves the recording and stops every process itself
        start_new_session=True,
    )
    print(f"{name}: pid {process.pid}, logs/{name}.log")
    return process


class Cluster:
    def __init__(self, ports: dict[str, int], conditions: NetworkConditions) -> None:
        self.ports = ports
        self.conditions = conditions
        self._processes: dict[str, subprocess.Popen] = {}
        self._network_process: subprocess.Popen | None = None

    # Starting and stopping

    def start(self) -> None:
        """A fresh cluster: wipes data/, then starts the network and every node."""
        shutil.rmtree(DATA_DIR, ignore_errors=True)
        save_cluster(self.ports, self.conditions)  # the processes read this
        LOG_DIR.mkdir(exist_ok=True)

        # the network process first, so the nodes have somewhere to send to
        self._network_process = launch("network", ["run-network"], "w")
        for _ in range(5):
            if ask(NETWORK_PORT, {"cmd": "stats"}) is not None:
                break
        for node in self.ports:
            self._processes[node] = launch(node, ["run-node", node], "w")

        time.sleep(STARTUP_WAIT_S)
        if self._network_process.poll() is not None:
            print(f"network failed to start, see logs/network.log {PORTS_HINT}")
        for node, process in self._processes.items():
            if process.poll() is not None:
                print(f"{node} failed to start, see logs/{node}.log {PORTS_HINT}")

    def stop(self) -> None:
        for process in self._processes.values():
            process.terminate()
        if self._network_process is not None:
            self._network_process.terminate()
        print("stopped all nodes and the network")

    # What happens to a node

    def is_running(self, node: str) -> bool:
        """False once its process has exited (crashed)."""
        return self._processes[node].poll() is None

    def crash(self, node: str) -> None:
        self._processes[node].kill()
        self._processes[node].wait()

    def restart(self, node: str) -> dict | None:
        """Starts a crashed node again. It replays data/<node>.jsonl, then catches up
        on what it missed. Waits until it answers and returns its log (the reply to
        "log"), or None if it died or doesn't answer yet."""
        self._processes[node] = launch(node, ["run-node", node], "a")
        for _ in range(5):
            if self._processes[node].poll() is not None:
                return None
            reply = ask(self.ports[node], {"cmd": "log"})
            if reply is not None:
                return reply
        return None

    # Asking nodes and the network

    def ask_node(self, node: str, request: dict) -> dict | None:
        """Asks a node. One that is running but slow (e.g. busy resending under
        heavy message loss) gets a second, longer try before we give up.
        A submit is never sent twice: the node may have added the entry and only
        answered late, and a second submit would add it again."""
        reply = ask(self.ports[node], request)
        if reply is None and request["cmd"] != "submit" and self.is_running(node):
            reply = ask(self.ports[node], request, timeout=BUSY_RETRY_TIMEOUT_S)
        return reply

    def reason_for_no_answer(self, node: str) -> str:
        """DOWN only if its process is dead. BUSY if it's running but didn't answer
        in time."""
        return "BUSY" if self.is_running(node) else "DOWN"

    def ask_network(self, request: dict) -> dict | None:
        return ask(NETWORK_PORT, request)
