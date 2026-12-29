"""Loopback port selection for the local services."""
import errno
import os
from http.server import ThreadingHTTPServer

HOST = "127.0.0.1"


def port(service):
    name = f"UNCHOSEN_{service}_PORT"
    default = 8000 if service == "API" else 3000
    try:
        value = int(os.environ.get(name, default))
        if 1 <= value <= 65535:
            return value
    except ValueError:
        pass
    raise SystemExit(f"{name} must be a port number between 1 and 65535")


def bind(service, handler, automatic=False):
    first = port(service)
    fixed = not automatic or f"UNCHOSEN_{service}_PORT" in os.environ
    last = first if fixed else min(first + 19, 65535)
    for candidate in range(first, last + 1):
        try:
            return ThreadingHTTPServer((HOST, candidate), handler)
        except OSError as error:
            if error.errno != errno.EADDRINUSE:
                raise SystemExit(f"Cannot start {service} on {HOST}:{candidate}: {error.strerror}")
    occupied = f"Port {first} is" if first == last else f"Ports {first}–{last} are"
    raise SystemExit(f"{occupied} in use. Set UNCHOSEN_{service}_PORT to a free port.")


def origin(port_number):
    return f"http://{HOST}:{port_number}"
