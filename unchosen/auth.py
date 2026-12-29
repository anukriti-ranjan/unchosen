"""Authentication boundary for loopback and trusted private gateways."""
import hmac
import os
import re
from pathlib import Path

from .service import Problem


class Gateway:
    def __init__(self, public_url, secret):
        if not re.fullmatch(r"https://[a-zA-Z0-9.-]+(?::[0-9]{1,5})?", public_url):
            raise SystemExit("UNCHOSEN_PUBLIC_URL must be an HTTPS origin without a path")
        if not re.fullmatch(r"[!-~]{32,}", secret):
            raise SystemExit("The gateway secret must contain at least 32 printable ASCII characters")
        self.public_url = public_url
        self.secret = secret.encode("ascii")

    def identity(self, headers):
        secrets = headers.get_all("X-Unchosen-Proxy-Secret", [])
        if len(secrets) != 1 or not hmac.compare_digest(secrets[0].encode(), self.secret):
            raise Problem("Gateway authentication required", 401)
        users = headers.get_all("X-Unchosen-User", [])
        agents = headers.get_all("X-Unchosen-Agent", [])
        identities = users + agents
        if len(identities) != 1 or not identities[0].strip():
            raise Problem("Expected one verified identity", 403)
        return bool(users), identities[0].strip()


def gateway():
    mode = os.getenv("UNCHOSEN_AUTH", "local")
    if mode == "local":
        if "UNCHOSEN_PUBLIC_URL" in os.environ or "UNCHOSEN_PROXY_SECRET_FILE" in os.environ:
            raise SystemExit("Set UNCHOSEN_AUTH=proxy to use gateway settings")
        return None
    if mode != "proxy":
        raise SystemExit("UNCHOSEN_AUTH must be local or proxy")
    path = os.getenv("UNCHOSEN_PROXY_SECRET_FILE")
    if not path or not os.getenv("UNCHOSEN_PUBLIC_URL"):
        raise SystemExit("Proxy mode requires UNCHOSEN_PUBLIC_URL and UNCHOSEN_PROXY_SECRET_FILE")
    try:
        secret = Path(path).read_text(encoding="ascii").rstrip("\r\n")
    except (OSError, UnicodeError):
        raise SystemExit("Cannot read the gateway secret file")
    return Gateway(os.environ["UNCHOSEN_PUBLIC_URL"], secret)


def require_local():
    if gateway():
        raise SystemExit("Use authenticated HTTP access in proxy mode")
