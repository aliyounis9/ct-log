import asyncio
import json
from typing import Callable

from ctlog.faults import NetworkConditions
from ctlog.interfaces import Endpoint
from ctlog.live.udp_endpoint import Address
from ctlog.network import Network


def forward_to(
    transport: asyncio.DatagramTransport, address: Address
) -> Callable[[dict], None]:
    """What Network does with a message for a node in another process: send it there."""

    def deliver(msg: dict) -> None:
        transport.sendto(json.dumps(msg).encode(), address)

    return deliver


def pass_to_network(
    endpoints_by_address: dict[Address, Endpoint], packet: dict, sender: Address
) -> None:
    """A message from a node: hand it to the Network as coming from that node."""
    # the sender is whoever owns the port it came from, so it can't be faked
    endpoint = endpoints_by_address.get(sender)
    if endpoint is not None:
        endpoint.send(packet["to"], packet["msg"])


def handle_network_command(network: Network, request: dict, sender: Address) -> dict:
    """Commands from the prompt: partitions, conditions and stats."""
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
        elif request["cmd"] != "stats":
            return {"ok": False, "error": "unknown command"}
    except ValueError as error:
        return {"ok": False, "error": str(error)}

    conditions = network.get_conditions()
    return {
        "ok": True,
        "partitions": network.get_partitions(),
        "conditions": {
            "drop_probability": conditions.drop_probability,
            "duplicate_probability": conditions.duplicate_probability,
            "latency_ms": conditions.latency_ms,
        },
        "stats": network.get_stats(),
    }
