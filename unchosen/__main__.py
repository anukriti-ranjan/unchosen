"""Start the two local listeners together."""
import argparse
import os
import sys
import time
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from threading import Thread

from . import api, web
from .listeners import bind


def source_files():
    package = Path(__file__).parent
    paths = list(package.glob("*.py")) + list((package / "static").glob("*"))
    return {path: path.stat().st_mtime_ns for path in paths if path.is_file()}


def wait_for_change(original):
    while source_files() == original:
        time.sleep(0.5)


def main():
    parser = argparse.ArgumentParser(description="Run the Unchosen web app, REST API and MCP server.")
    try:
        release = version("unchosen")
    except PackageNotFoundError:
        release = "source checkout"
    parser.add_argument("--version", action="version", version=f"Unchosen {release}")
    parser.add_argument("--reload", action="store_true", help="Reload local source changes during development.")
    args = parser.parse_args()
    with bind("API", api.Handler, automatic=True) as backend, \
            bind("WEB", web.WebHandler, automatic=True) as frontend:
        api.configure(backend, frontend.server_port)
        web.configure(frontend, backend.server_port)
        if args.reload and backend.gateway:
            parser.error("--reload is for local development only")
        original = source_files() if args.reload else None
        if args.reload:
            print("Watching Python and web files for changes", flush=True)
            backend.reload_id = str(time.time_ns())
        Thread(target=backend.serve_forever, daemon=True).start()
        try:
            if not args.reload:
                frontend.serve_forever()
                return
            Thread(target=frontend.serve_forever, daemon=True).start()
            try:
                wait_for_change(original)
            finally:
                frontend.shutdown()
        except KeyboardInterrupt:
            return
        finally:
            backend.shutdown()
    print("Source changed. Reloading Unchosen…", flush=True)
    os.environ["UNCHOSEN_API_PORT"] = str(backend.server_port)
    os.environ["UNCHOSEN_WEB_PORT"] = str(frontend.server_port)
    os.execv(sys.executable, [sys.executable, "-m", "unchosen", "--reload"])


if __name__ == "__main__":
    main()
