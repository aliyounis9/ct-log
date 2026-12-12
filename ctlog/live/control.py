"""Requests to the control port of a node or of the network process (the prompt and
the recorder use these to ask questions and give commands)."""

import json
import socket

from ctlog.live.config import CONTROL_PORT_OFFSET, HOST


def ask(port: int, request: dict, timeout: float = 1.0) -> dict | None:
    """Sends request to port's control port and returns the reply, or None if
    nothing came back within timeout seconds."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.settimeout(timeout)
        sock.sendto(json.dumps(request).encode(), (HOST, port + CONTROL_PORT_OFFSET))
        try:
            return json.loads(sock.recv(65535).decode())
        except socket.timeout:
            return None
