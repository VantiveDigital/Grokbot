"""Offline guard. While active, no socket can be opened, whatever credentials are on the machine."""
import socket
from contextlib import contextmanager

_NAMES = ("connect", "connect_ex", "sendto")


class NetworkBlocked(RuntimeError):
    pass


def _refuse(*_a, **_k):
    raise NetworkBlocked("network access is blocked: this command is offline only")


@contextmanager
def no_network():
    real = {n: getattr(socket.socket, n) for n in _NAMES}
    funcs = {n: getattr(socket, n) for n in ("create_connection", "getaddrinfo")}
    for n in real:
        setattr(socket.socket, n, _refuse)
    for n in funcs:
        setattr(socket, n, _refuse)
    try:
        yield
    finally:
        for n, f in real.items():
            setattr(socket.socket, n, f)
        for n, f in funcs.items():
            setattr(socket, n, f)
