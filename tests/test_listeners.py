import errno
import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from unchosen import __main__ as launcher
from unchosen import api, auth, database, listeners, web


class ListenerTests(unittest.TestCase):
    def test_reload_reuses_bound_ports(self):
        backend = MagicMock(server_port=8001, gateway=None)
        frontend = MagicMock(server_port=3001)
        backend.__enter__.return_value = backend
        frontend.__enter__.return_value = frontend
        with (patch.dict(os.environ, {}, clear=True),
              patch("sys.argv", ["unchosen", "--reload"]),
              patch.object(launcher, "bind", side_effect=[backend, frontend]),
              patch.object(api, "configure"), patch.object(web, "configure"),
              patch.object(launcher, "Thread"), patch.object(launcher, "wait_for_change"),
              patch.object(os, "execv") as restart):
            launcher.main()
            self.assertEqual(os.environ["UNCHOSEN_API_PORT"], "8001")
            self.assertEqual(os.environ["UNCHOSEN_WEB_PORT"], "3001")
            self.assertEqual(restart.call_args.args[1][-3:], ["-m", "unchosen", "--reload"])
        backend.shutdown.assert_called_once()
        frontend.shutdown.assert_called_once()

    def test_local_startup_does_not_create_shared_token(self):
        server = type("Server", (), {"server_port": 8000})()
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {}, clear=True), \
                patch.object(database, "DATA", Path(directory)), \
                patch.object(database, "DB", Path(directory) / "tracker.sqlite3"):
            api.configure(server, 3000)
            self.assertFalse((Path(directory) / "token").exists())
            self.assertTrue(database.DB.exists())

    def test_busy_port_retries(self):
        busy = OSError(errno.EADDRINUSE, "Address already in use")
        with patch.dict(os.environ, {}, clear=True), \
                patch.object(listeners, "ThreadingHTTPServer", side_effect=[busy, "bound"]) as server:
            self.assertEqual(listeners.bind("API", object, automatic=True), "bound")
            self.assertEqual(server.call_args[0][0], ("127.0.0.1", 8001))

    def test_explicit_port_stays_fixed(self):
        busy = OSError(errno.EADDRINUSE, "Address already in use")
        with patch.dict(os.environ, {"UNCHOSEN_API_PORT": "8100"}), \
                patch.object(listeners, "ThreadingHTTPServer", side_effect=busy) as server:
            with self.assertRaisesRegex(SystemExit, "Port 8100 is in use"):
                listeners.bind("API", object, automatic=True)
            self.assertEqual(server.call_count, 1)

    def test_browser_uses_bound_api_port(self):
        handler = web.WebHandler.__new__(web.WebHandler)
        handler.server = type("Server", (), {"server_port": 3001})()
        web.configure(handler.server, 8001)
        handler.rfile = io.BytesIO(b"GET / HTTP/1.1\r\nHost: 127.0.0.1:3001\r\n\r\n")
        handler.wfile = io.BytesIO()
        handler.client_address = ("127.0.0.1", 0)
        handler.handle_one_request()
        response = handler.wfile.getvalue()
        self.assertIn(b'data-api-origin="http://127.0.0.1:8001"', response)
        self.assertIn(b"connect-src http://127.0.0.1:8001", response)

    def test_proxy_web_requires_authenticated_human(self):
        secret = "test" * 12
        gateway = auth.Gateway("https://tracker.example", secret)
        server = type("Server", (), {"server_port": 3000})()
        with patch("unchosen.web.auth.gateway", return_value=gateway):
            web.configure(server, 8000)

        def request(headers):
            handler = web.WebHandler.__new__(web.WebHandler)
            handler.server = server
            handler.rfile = io.BytesIO(b"GET / HTTP/1.1\r\nHost: 127.0.0.1:3000\r\n" + headers + b"\r\n")
            handler.wfile = io.BytesIO()
            handler.client_address = ("127.0.0.1", 0)
            handler.handle_one_request()
            return handler.wfile.getvalue()

        verified = f"X-Unchosen-Proxy-Secret: {secret}\r\n".encode()
        self.assertIn(b"401", request(b"X-Unchosen-User: Fake\r\n"))
        self.assertIn(b"403", request(verified + b"X-Unchosen-Agent: Worker\r\n"))
        response = request(verified + b"X-Unchosen-User: Reviewer\r\n")
        self.assertIn(b'data-api-origin="https://tracker.example"', response)
        self.assertNotIn(secret.encode(), response)

    def test_proxy_configuration_fails_closed(self):
        with patch.dict(os.environ, {"UNCHOSEN_AUTH": "proxy"}, clear=True):
            with self.assertRaisesRegex(SystemExit, "Proxy mode requires"):
                auth.gateway()
        with patch.dict(os.environ, {"UNCHOSEN_PUBLIC_URL": "https://tracker.example"}, clear=True):
            with self.assertRaisesRegex(SystemExit, "UNCHOSEN_AUTH=proxy"):
                auth.gateway()
