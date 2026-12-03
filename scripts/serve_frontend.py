"""Serve the frontend for development, telling browsers to always check for changes.

Usage (from the project root):
    python -m scripts.serve_frontend            # http://localhost:5500
    python -m scripts.serve_frontend --port 5600

Python's plain `http.server` sends no Cache-Control header, so browsers may keep using
an old copy of a JavaScript or CSS file for a while after it changes (a new page then
runs with old scripts). This server adds `Cache-Control: no-cache`: the browser still
caches files, but asks the server on every load and gets the new version as soon as a
file changes (unchanged files are answered with a quick 304).
"""

import argparse
import functools
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"


class NoCacheHandler(SimpleHTTPRequestHandler):
    """Static files with `Cache-Control: no-cache` (always revalidated)."""

    extensions_map = {
        **SimpleHTTPRequestHandler.extensions_map,
        ".js": "text/javascript; charset=utf-8",
        ".css": "text/css; charset=utf-8",
        ".html": "text/html; charset=utf-8",
    }

    def end_headers(self) -> None:
        """Add the caching header to every response."""
        self.send_header("Cache-Control", "no-cache")
        super().end_headers()


def main() -> None:
    """Parse arguments and serve until Ctrl+C."""
    parser = argparse.ArgumentParser(description="Serve the CEMF frontend (no stale caches).")
    parser.add_argument("--port", type=int, default=5500)
    parser.add_argument("--bind", default="", help="Address to listen on (default: all)")
    args = parser.parse_args()
    handler = functools.partial(NoCacheHandler, directory=str(FRONTEND_DIR))
    with ThreadingHTTPServer((args.bind, args.port), handler) as server:
        print(f"Serving {FRONTEND_DIR} at http://localhost:{args.port} (Ctrl+C to stop)")
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
