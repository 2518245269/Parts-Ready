"""Run the shared intake smoke test across a real service process restart."""

import os
from pathlib import Path
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from urllib.error import URLError
from urllib.request import urlopen

with socket.socket() as listener:
    listener.bind(("127.0.0.1", 0))
    port = listener.getsockname()[1]

origin = f"http://127.0.0.1:{port}"
sys.argv[1:] = [origin]
from intake_smoke import main

with TemporaryDirectory(prefix="parts-shared-restart-") as state:
    process = None

    def stop():
        if process is not None and process.poll() is None:
            process.terminate()
            process.wait(timeout=10)

    def restart():
        global process
        stop()
        process = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "backend.main:app", "--host", "127.0.0.1",
             "--port", str(port), "--no-access-log"],
            env={**os.environ, "INVENTORY_DB": str(Path(state) / "inventory.sqlite3")},
        )
        deadline = monotonic() + 15
        while process.poll() is None and monotonic() < deadline:
            try:
                with urlopen(origin + "/openapi.json", timeout=1):
                    return
            except (URLError, TimeoutError):
                sleep(0.2)
        raise RuntimeError("Shared warehouse service failed to start")

    try:
        restart()
        main(restart)
    finally:
        stop()
