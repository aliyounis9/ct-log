import asyncio
import random
from functools import partial

from ctlog.live.asyncio_scheduler import AsyncioScheduler
from ctlog.live.config import (
    CONTROL_PORT_OFFSET,
    DATA_DIR,
    HOST,
    NETWORK_PORT,
    load_cluster,
)
from ctlog.live.udp_endpoint import Address, UdpEndpoint, UdpReceiver
from ctlog.node import Node
from ctlog.storage import FileStorage


def handle_node_command(node: Node, request: dict, sender: Address) -> dict:
    """Commands from the prompt: submit an entry, or send back the log, status or a proof."""
    if request["cmd"] == "submit":
        try:
            node.submit(request["entry"])
        except (TypeError, ValueError) as error:
            return {"ok": False, "error": str(error)}
        return {"ok": True}
    if request["cmd"] == "log":
        return {"ok": True, "entries": node.entries(), "root": node.root().hex()}
    if request["cmd"] == "status":
        return {"ok": True, "status": node.status()}
    if request["cmd"] == "proof":
        return inclusion_proof_reply(node, request["index"])
    if request["cmd"] == "consistency":
        return consistency_proof_reply(node, request["old_size"])
    return {"ok": False, "error": "unknown command"}


def inclusion_proof_reply(node: Node, index: int) -> dict:
    """The entry at index, the size of the log and the proof that the entry is in it."""
    entries = node.entries()
    if index < 0 or index >= len(entries):
        return {"ok": False, "error": f"no entry {index}, the log has {len(entries)}"}
    proof = node.inclusion_proof(index)
    return {
        "ok": True,
        "entry": entries[index],
        "size": len(entries),
        "proof": [h.hex() for h in proof],
    }


def consistency_proof_reply(node: Node, old_size: int) -> dict:
    """The size and root of the log, and the proof that its first old_size entries
    are the log another node has."""
    size = len(node.entries())
    if old_size < 1 or old_size > size:
        return {"ok": False, "error": f"can't prove size {old_size}, the log has {size}"}
    proof = node.consistency_proof(old_size)
    return {
        "ok": True,
        "size": size,
        "root": node.root().hex(),
        "proof": [h.hex() for h in proof],
    }


async def run_node(node_id: str) -> None:
    ports, _ = load_cluster()

    def print_entry(entry: dict) -> None:
        print(f"{node_id}: delivered {entry}", flush=True)

    loop = asyncio.get_running_loop()
    scheduler = AsyncioScheduler(loop)
    node = Node(
        node_id,
        list(ports),
        scheduler,
        FileStorage(DATA_DIR / f"{node_id}.jsonl"),
        seed=random.randrange(2**32),
        on_new_entry=print_entry,
    )

    # messages between nodes, which all go through the network process
    transport, _ = await loop.create_datagram_endpoint(
        lambda: UdpReceiver(lambda msg, sender: node.on_message(msg)),
        local_addr=(HOST, ports[node_id]),
    )
    endpoint = UdpEndpoint((HOST, NETWORK_PORT), transport)
    node.set_endpoint(endpoint)
    node.start_timers()

    # commands from the prompt
    await loop.create_datagram_endpoint(
        lambda: UdpReceiver(partial(handle_node_command, node)),
        local_addr=(HOST, ports[node_id] + CONTROL_PORT_OFFSET),
    )

    print(f"{node_id}: running on port {ports[node_id]}", flush=True)
    await asyncio.Event().wait()  # keeps the node running until it's stopped
