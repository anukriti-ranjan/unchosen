"""Serve only the browser assets on the web port."""
from http.server import BaseHTTPRequestHandler
from pathlib import Path

from . import auth
from .service import Problem
from .listeners import bind, origin, port

ASSETS = {"/": ("index.html", "text/html"), "/app.js": ("app.js", "text/javascript"),
          "/style.css": ("style.css", "text/css")}


class WebHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.headers.get("Host") != self.server.host_header:
            return self.send_error(403)
        if self.server.gateway:
            try:
                human, _ = self.server.gateway.identity(self.headers)
            except Problem as error:
                return self.send_error(error.status)
            if not human:
                return self.send_error(403)
        if self.path not in ASSETS:
            return self.send_error(404)
        filename, mime = ASSETS[self.path]
        body = (Path(__file__).with_name("static") / filename).read_bytes()
        if self.path == "/":
            body = body.replace(b"__API_ORIGIN__", self.server.api_origin.encode())
        self.send_response(200)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Security-Policy",
                         f"default-src 'self'; connect-src {self.server.api_origin}; frame-ancestors 'none'")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def configure(server, api_port):
    server.host_header = f"127.0.0.1:{server.server_port}"
    server.gateway = auth.gateway()
    server.api_origin = server.gateway.public_url if server.gateway else origin(api_port)
    url = server.gateway.public_url if server.gateway else origin(server.server_port)
    print("Unchosen at", url, flush=True)


def serve():
    with bind("WEB", WebHandler) as server:
        configure(server, port("API"))
        server.serve_forever()


if __name__ == "__main__":
    serve()
