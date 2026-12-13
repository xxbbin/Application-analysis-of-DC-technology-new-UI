"""Start the same-origin workbench and open it after its health check passes."""

import json
import os
from pathlib import Path
import socket
import sys
from threading import Event, Thread
from urllib.request import ProxyHandler, build_opener
import webbrowser


ROOT = Path(__file__).resolve().parents[1]
HOST = "127.0.0.1"
PORT = 8530
URL = f"http://{HOST}:{PORT}/"


def open_when_ready(stop):
    opener = build_opener(ProxyHandler({}))
    for _ in range(60):
        if stop.wait(.5):
            return
        try:
            with opener.open(URL + "api/health", timeout=1) as response:
                health = json.load(response)
        except (OSError, ValueError):
            continue
        if health.get("ok") is True and health.get("status") == "ok" and health.get("spec_version"):
            if not webbrowser.open(URL):
                print(f"Open {URL} in your browser.", flush=True)
            return
    print(f"Health check timed out. Review the server output and open {URL} when ready.", flush=True)


def main():
    if not (ROOT / "frontend" / "dist" / "index.html").is_file():
        print("Frontend build is missing. Run npm run build in frontend first.", file=sys.stderr)
        return 1
    try:
        import uvicorn
    except ImportError:
        print("Install requirements.txt in the workbench Python environment first.", file=sys.stderr)
        return 1

    os.chdir(ROOT)
    sys.path.insert(0, str(ROOT))
    # Uvicorn owns this bound socket during startup, closing the port-check race.
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        if os.name == "nt":
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        else:
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            listener.bind((HOST, PORT))
        except OSError as error:
            print(f"Port {PORT} is in use or unavailable: {error}", file=sys.stderr)
            return 1

        stop = Event()
        Thread(target=open_when_ready, args=(stop,), daemon=True).start()
        try:
            server = uvicorn.Server(uvicorn.Config("backend.app:app", host=HOST, port=PORT))
            server.run(sockets=[listener])
            return 0 if server.started else 1
        except KeyboardInterrupt:
            return 0
        finally:
            stop.set()


if __name__ == "__main__":
    raise SystemExit(main())
