"""Serve the app with Waitress on Windows, macOS, Linux, or a container."""

import os

from waitress import serve

from app import app


if __name__ == "__main__":
    host = os.environ.get("BIND_HOST", "127.0.0.1")
    port = int(os.environ.get("PORT", "8000"))
    print(f"Catan Board Builder listening on http://{host}:{port}", flush=True)
    serve(app, host=host, port=port, threads=4)
