"""Structured telemetry.

Producers (the runtime controller, the agent/tool layer and the native
runtime) send small JSON datagrams to a UDP port on the loopback interface.
The optional hub (``dsq4.telemetry.hub``) receives them, keeps a bounded
history and serves them to the Workstation.

Sending is fire-and-forget. With no hub listening the datagram is dropped by
the kernel, so an idle installation pays one failed ``sendto`` per event and
nothing else. Telemetry never blocks, never raises and never carries prompt
text, tool arguments, file contents or credentials.
"""
from __future__ import annotations

import json
import os
import socket
import time

from dsq4.identity import SERVICE_PORT, TELEMETRY_PORT, Production

SCHEMA_VERSION = 1
DEFAULT_EVENT_PORT = TELEMETRY_PORT  # UDP, producers -> hub (never production DwarfStar's port)
DEFAULT_HTTP_PORT = SERVICE_PORT  # HTTP + SSE, hub -> Workstation (never production DwarfStar's port)

MAX_DATAGRAM = 8192

_socket: socket.socket | None = None


def _port(variable: str, default: int) -> int:
    """An override from the environment, unless it is unparsable or one of production DwarfStar's ports: Q4 events must
    never reach production's telemetry hub, and Q4's service never binds production's port."""
    try:
        value = int(os.environ.get(variable, default))
    except ValueError:
        return default
    return default if value in Production.PORTS else value


def event_port() -> int:
    return _port("DSQ4_TELEMETRY_PORT", DEFAULT_EVENT_PORT)


def http_port() -> int:
    """The Workstation service's loopback HTTP port."""
    return _port("DSQ4_HTTP_PORT", DEFAULT_HTTP_PORT)


def enabled() -> bool:
    """Telemetry is on unless DSQ4_TELEMETRY=0 or config/local.json sets "telemetry": false. Off, nothing is sent and
    the service's inference sampler never reads the model's /status; inference itself is the same either way."""
    if os.environ.get("DSQ4_TELEMETRY", "1") == "0":
        return False
    try:
        from dsq4.paths import local_config

        return local_config().get("telemetry", True) is not False
    except Exception:
        return True


def emit(kind: str, **fields) -> None:
    """Send one event. Never blocks or raises."""
    global _socket
    if not enabled():
        return
    try:
        if _socket is None:
            _socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            _socket.setblocking(False)
        payload = {"v": SCHEMA_VERSION, "t": time.time(), "src": "controller", "kind": kind}
        if os.environ.get("DSQ4_MODEL"):
            payload["model"] = os.environ["DSQ4_MODEL"]
        payload.update(fields)
        data = json.dumps(payload, separators=(",", ":")).encode()
        if len(data) <= MAX_DATAGRAM:
            _socket.sendto(data, ("127.0.0.1", event_port()))
    except (OSError, ValueError, TypeError):
        pass
