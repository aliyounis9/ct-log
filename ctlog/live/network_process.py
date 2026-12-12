import asyncio
import json
import random
from functools import partial
from typing import Callable

from ctlog.faults import NetworkConditions
from ctlog.interfaces import Endpoint
from ctlog.live.asyncio_scheduler import AsyncioScheduler
from ctlog.live.config import CONTROL_PORT_OFFSET, HOST, NETWORK_PORT, load_cluster
from ctlog.live.udp_endpoint import Address, UdpReceiver
from ctlog.network import Network
from ctlog.recording import CountingEndpoint, TrafficCounter


def forward_to(
    transport: asyncio.DatagramTransport, address: Address
) -> Callable[[dict], None]:
    """What Network does with a message for a node in another process: send it there."""

    def deliver(msg: dict) -> None:
        transport.sendto(json.dumps(msg).encode(), address)

    return deliver


def count_and_forward(
    traffic: TrafficCounter, node_id: str, forward: Callable[[dict], None], msg: dict
) -> None:
    """Counts a message the network delivers to node_id (for the recorder),
    then sends it on."""
    traffic.count_delivered(msg["from"], node_id)
    forward(msg)


def pass_to_network(
    endpoints_by_address: dict[Address, Endpoint], packet: dict, sender: Address
) -> None:
    """A message from a node: hand it to the Network as coming from that node."""
    # the sender is whoever owns the port it came from, so it can't be faked
    endpoint = endpoints_by_address.get(sender)
    if endpoint is not None:
        endpoint.send(packet["to"], packet["msg"])


def handle_network_command(
    network: Network, traffic: TrafficCounter, request: dict, sender: Address
) -> dict:
    """Commands from the prompt: partitions, conditions and stats. "traffic" also
    sends the messages per pair since the last "traffic" (for the recorder)."""
    try:
        if request["cmd"] == "partition":
            network.partition(request["nodes"])
        elif request["cmd"] == "heal":
            network.heal()
        elif request["cmd"] == "conditions":
            conditions = NetworkConditions(
                drop_probability=request["drop_probability"],
                duplicate_probability=request["duplicate_probability"],
                latency_ms=tuple(request["latency_ms"]),
            )
            network.set_conditions(conditions)
        elif request["cmd"] not in ("stats", "traffic"):
            return {"ok": False, "error": "unknown command"}
    except ValueError as error:
        return {"ok": False, "error": str(error)}

    conditions = network.get_conditions()
    reply = {
        "ok": True,
        "partitions": network.get_partitions(),
        "conditions": {
            "drop_probability": conditions.drop_probability,
            "duplicate_probability": conditions.duplicate_probability,
            "latency_ms": conditions.latency_ms,
        },
        "stats": network.get_stats(),
    }
    if request["cmd"] == "traffic":
        reply["traffic"] = traffic.take()
    return reply


async def run_network() -> None:
    ports, conditions = load_cluster()
    loop = asyncio.get_running_loop()
    network = Network(
        AsyncioScheduler(loop), seed=random.randrange(2**32), conditions=conditions
    )

    # messages from the nodes
    endpoints_by_address = {}
    transport, _ = await loop.create_datagram_endpoint(
        lambda: UdpReceiver(partial(pass_to_network, endpoints_by_address)),
        local_addr=(HOST, NETWORK_PORT),
    )
    traffic = TrafficCounter()
    for node_id, port in ports.items():
        address = (HOST, port)
        deliver = partial(count_and_forward, traffic, node_id, forward_to(transport, address))
        endpoint = network.connect(node_id, deliver)
        endpoints_by_address[address] = CountingEndpoint(endpoint, node_id, traffic)

    # commands from the prompt
    await loop.create_datagram_endpoint(
        lambda: UdpReceiver(partial(handle_network_command, network, traffic)),
        local_addr=(HOST, NETWORK_PORT + CONTROL_PORT_OFFSET),
    )

    print(f"network: running on port {NETWORK_PORT}", flush=True)
    await asyncio.Event().wait()
