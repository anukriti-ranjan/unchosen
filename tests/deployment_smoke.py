"""Exercise the packaged image with Chromium and an isolated test gateway on Linux."""
import json
import secrets
import ssl
import subprocess
import tempfile
import time
from contextlib import contextmanager
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from urllib.error import URLError
from urllib.request import urlopen

WEB = "http://127.0.0.1:3000"
API = "http://127.0.0.1:8000"
PUBLIC = "https://127.0.0.1:3443"


@contextmanager
def image(*options):
    name = "unchosen-check-" + secrets.token_hex(5)
    subprocess.run(["docker", "run", "--rm", "--detach", "--network", "host", "--name", name,
                    *options, "unchosen:test"], check=True)
    try:
        for _ in range(60):
            try:
                with urlopen(API + "/health", timeout=1) as response:
                    if json.load(response)["status"] == "ok":
                        break
            except URLError:
                time.sleep(0.25)
        else:
            subprocess.run(["docker", "logs", name], check=False)
            raise RuntimeError("API did not become ready")
        yield
    finally:
        subprocess.run(["docker", "stop", name], check=True)


def browser_check(browser):
    page = browser.new_page()
    page.goto(WEB)
    page.locator("#new").click()
    page.locator("#form [name=title]").fill("Live review")
    page.locator("#form [name=description]").fill("Check another worker's changes")
    page.locator("#form .primary").click()
    page.get_by_role("heading", name="Live review").wait_for()
    page.locator("#members").click()
    page.locator("#member-form [name=actor]").fill("Worker")
    page.locator("#role").select_option("agent")
    page.locator("#grant-list input").check()
    page.locator("#member-form .primary").click()
    page.locator("#member-editor").wait_for(state="hidden")
    page.locator("#members").click()
    page.locator("#issue-credential").click()
    page.locator("#token-value").wait_for()
    token = page.locator("#token-value").input_value()
    page.locator("#cancel-members").click()
    agent = browser.new_context(extra_http_headers={"Authorization": "Bearer " + token})
    path = API + "/v1/workspaces/1/projects/1/issues/1"

    def post(suffix, body):
        response = agent.request.post(path + suffix, data=body)
        if not response.ok:
            raise AssertionError(f"Failed {suffix} with HTTP {response.status}")
        return response.json()

    run = post("/claim", {})["run"]
    plan = post("/plans", dict(run=run, previous=None, selected="Local", rationale="Check"))["id"]
    decision = post("/decisions", dict(run=run, plan=plan, title="Storage", selected="SQLite",
                                       alternatives=[dict(label="PostgreSQL", disposition="discarded", reason="Server")],
                                       rationale="Local", review_required=True))["id"]
    post("/evidence", dict(run=run, decision=decision, alternative_id="0", summary="Check",
                           test_results={"passed": 2}))
    page.locator("#agents").click()
    page.locator(".agent-row").get_by_text("Worker", exact=True).wait_for()
    page.locator(".agent-row [data-agent]").click()
    page.locator("#agent-filter").wait_for()
    page.locator("#board").click()
    page.locator(".choice-link").get_by_text("SQLite").wait_for()
    page.locator("#filter").fill("SQLite")
    page.locator(".choice-link").click()
    page.locator("#drawer").get_by_text(f"UNC-1 / Decision #{decision}").wait_for()
    page.locator("#review [name=reason]").fill("Reviewed in a browser")
    page.locator("#review .primary").click()
    page.locator("#review-history").get_by_text("Reviewed in a browser", exact=True).wait_for()
    page.locator("#close").click()
    page.locator("#execution").click()
    page.locator(".step-option.discarded").click()
    page.locator("#inspector").get_by_text("PostgreSQL", exact=True).wait_for()
    page.locator("#toggle-graph").click()
    page.locator(f'[data-compare="{decision}"]').click()
    page.locator("#comparison-rows").get_by_text("2 passed", exact=True).wait_for()
    page.locator("#comparison-rows").get_by_text("Not reported").first.wait_for()
    page.locator("#compare-editor [data-evidence]").click()
    page.locator("#evidence").get_by_text("Check", exact=True).wait_for()
    page.locator("#new-project").click()
    page.locator("#project-form [name=name]").fill("Second project")
    page.locator("#project-form [name=code]").fill("SEC")
    page.locator("#project-form .primary").click()
    page.locator("#projects [aria-current=page]").get_by_text("Second project").wait_for()
    page.locator("#projects").get_by_text("Unchosen", exact=True).click()
    page.locator("#results").get_by_text("Live review").wait_for()
    page.context.set_offline(True)
    page.locator("#sync").get_by_text("Reconnecting…").wait_for()
    post("/evidence", dict(run=run, decision=decision, summary="Evidence during disconnect"))
    post("/decisions", dict(run=run, plan=plan, title="Backup", selected="Snapshot", rationale="Restore"))
    page.context.set_offline(False)
    page.locator(".choice-link").get_by_text("Snapshot").wait_for()
    page.locator("#results").get_by_text("Live review").click()
    page.locator(".issue-tabs [data-evidence]").click()
    page.get_by_text("Evidence during disconnect", exact=True).wait_for()
    page.locator("#members").click()
    page.locator("[data-revoke]").click()
    page.locator("#credential-list").get_by_text("Revoked").wait_for()
    if agent.request.post(path + "/heartbeat", data={"run": run}).status != 401:
        raise AssertionError("Revoked token was accepted")
    agent.close()
    page.close()


def gateway_check(browser, directory):
    # Test-only HTTPS gateway with separate random session and service credentials.
    secret, user, agent = (secrets.token_hex(32) for _ in range(3))
    key = directory / "gateway-secret"
    key.write_text(secret)
    key.chmod(0o644)  # The container runs as a different UID inside a private temp directory.
    cert, private_key = directory / "cert.pem", directory / "key.pem"
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
                    "-subj", "/CN=127.0.0.1", "-keyout", private_key, "-out", cert],
                   stderr=subprocess.DEVNULL, check=True)

    class Gateway(BaseHTTPRequestHandler):
        def forward(self):
            headers = {"X-Unchosen-Proxy-Secret": secret}
            if self.headers.get("Cookie") == "session=" + user:
                headers["X-Unchosen-User"] = "owner"
            elif self.headers.get("Authorization") == "Bearer " + agent:
                headers["X-Unchosen-Agent"] = "worker"
            else:
                return self.send_error(401)
            for header in ("Origin", "Content-Type"):
                if header in self.headers:
                    headers[header] = self.headers[header]
            port = 8000 if self.path.startswith(("/v1/", "/mcp")) else 3000
            connection = HTTPConnection("127.0.0.1", port, timeout=20)
            try:
                payload = self.rfile.read(int(self.headers.get("Content-Length", 0)))
                connection.request(self.command, self.path, payload, headers)
                result = connection.getresponse()
                self.send_response(result.status)
                self.send_header("Content-Type", result.getheader("Content-Type"))
                self.end_headers()
                if self.path == "/v1/updates":
                    while line := result.readline():
                        self.wfile.write(line)
                        self.wfile.flush()
                else:
                    self.wfile.write(result.read())
            except (ConnectionError, TimeoutError):
                pass
            finally:
                connection.close()

        do_GET = do_POST = forward

    with ThreadingHTTPServer(("127.0.0.1", 3443), Gateway) as server:
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        tls.load_cert_chain(cert, private_key)
        server.socket = tls.wrap_socket(server.socket, server_side=True)
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with image("-e", "UNCHOSEN_AUTH=proxy", "-e", "UNCHOSEN_OWNER=owner",
                       "-e", "UNCHOSEN_PUBLIC_URL=" + PUBLIC, "-e", "UNCHOSEN_PROXY_SECRET_FILE=/run/key",
                       "-v", f"{key}:/run/key:ro"):
                page = browser.new_page(ignore_https_errors=True)
                if page.goto(PUBLIC).status != 401:
                    raise AssertionError("Gateway allowed a request without a session")
                page.context.add_cookies([dict(name="session", value=user, url=PUBLIC)])
                page.goto(PUBLIC)
                page.locator("#new").click()
                page.locator("#form [name=title]").fill("Gateway review")
                page.locator("#form [name=description]").fill("Check authenticated changes")
                page.locator("#form .primary").click()
                page.get_by_role("heading", name="Gateway review").wait_for()
                page.locator("#members").click()
                page.locator("#member-form [name=actor]").fill("worker")
                page.locator("#role").select_option("agent")
                page.locator("#grant-list input").check()
                page.locator("#member-form .primary").click()
                page.locator("#member-editor").wait_for(state="hidden")
                agent_client = browser.new_context(ignore_https_errors=True,
                                    extra_http_headers={"Authorization": "Bearer " + agent})
                response = agent_client.request.post(PUBLIC + "/v1/issues/1/claim", data={})
                if not response.ok:
                    raise AssertionError("Agent claim failed")
                page.locator('[data-section="runs"]').click()
                page.get_by_text("Run 1 · Active").wait_for()
                agent_client.close()
                page.close()
        finally:
            server.shutdown()


def main():
    from playwright.sync_api import sync_playwright
    with sync_playwright() as playwright, tempfile.TemporaryDirectory() as directory:
        browser = playwright.chromium.launch()
        try:
            with image():
                browser_check(browser)
            gateway_check(browser, Path(directory))
        finally:
            browser.close()


if __name__ == "__main__":
    main()
