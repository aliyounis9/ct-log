import asyncio
import json
from typing import Callable

Address = tuple[str, int]  # (host, port), e.g. ("127.0.0.1", 9001)


class UdpReceiver(asyncio.DatagramProtocol):
    """Opens every UDP message that arrives on a socket and passes it to handle.
    If handle returns a reply, it's sent back to whoever sent the message."""

    def __init__(self, handle: Callable[[dict, Address], dict | None]) -> None:
        self._handle = handle
        self._transport: asyncio.DatagramTransport | None = None

    def connection_made(self, transport: asyncio.DatagramTransport) -> None:
        self._transport = transport

    def datagram_received(self, data: bytes, addr: Address) -> None:
        reply = self._handle(json.loads(data.decode()), addr)
        if reply is not None:
            self._transport.sendto(json.dumps(reply).encode(), addr)


class UdpEndpoint:
    """A node's way of sending: every message goes to the network process,
    which decides what happens to it."""

    def __init__(
        self, network_address: Address, transport: asyncio.DatagramTransport
    ) -> None:
        self._network_address = network_address
        self._transport = transport

    def send(self, to: str, msg: dict) -> None:
        packet = {"to": to, "msg": msg}
        self._transport.sendto(json.dumps(packet).encode(), self._network_address)
