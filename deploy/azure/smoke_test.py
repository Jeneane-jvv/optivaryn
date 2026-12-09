"""Start the packaged application on Linux and verify its model, UI and demo video."""
import argparse
import json
import os
from pathlib import Path
import socket
import signal
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
import zipfile

from package import validate


def smoke(zip_path):
    with tempfile.TemporaryDirectory(prefix="optivaryn-smoke-") as temp:
        root = Path(temp)
        app = root / "app"
        with zipfile.ZipFile(zip_path) as archive:
            validate(archive)
            archive.extractall(app)
        script = app / "deploy/azure/start.sh"
        subprocess.run(["bash", "-n", str(script)], check=True)
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        url = f"http://127.0.0.1:{port}"
        env = dict(os.environ, APP_PATH=str(app), PORT=str(port),
                   OPTIVARYN_ALLOWED_HOSTS="127.0.0.1",
                   OPTIVARYN_ALLOWED_ORIGINS=url,
                   OPTIVARYN_DATA_DIR=str(root / "data"),
                   OPTIVARYN_MODELS_DIR=str(root / "models"),
                   OPTIVARYN_FRONTEND_DIR=str(app / "frontend/dist/optivaryn/browser"),
                   OPTIVARYN_CONFIDENCE_THRESHOLD="0.25",
                   PYTHONUNBUFFERED="1")
        with (root / "startup.log").open("w+b") as log:
            process = subprocess.Popen(["bash", "-c", 'bash "$APP_PATH/deploy/azure/start.sh"'],
                                       cwd=root, env=env, stdout=log, stderr=subprocess.STDOUT,
                                       start_new_session=True)
            try:
                deadline = time.monotonic() + 180
                while time.monotonic() < deadline:
                    if process.poll() is not None:
                        raise RuntimeError(f"Startup exited with code {process.returncode}")
                    try:
                        with urllib.request.urlopen(url + "/api/health", timeout=3) as response:
                            health = json.load(response)
                        break
                    except (OSError, urllib.error.URLError):
                        time.sleep(1)
                else:
                    raise RuntimeError("Startup did not respond before deadline")
                if not health["model"]["loaded"] or not health["demo_available"]:
                    raise RuntimeError(f"Required model or demo unavailable: {health}")
                with urllib.request.urlopen(url + "/lab", timeout=10) as response:
                    if b"Optivaryn" not in response.read():
                        raise RuntimeError("Frontend entry page missing")
                req = urllib.request.Request(url + "/optivaryn-demo.mp4", headers={"Range": "bytes=0-15"})
                with urllib.request.urlopen(req, timeout=10) as response:
                    if response.status != 206 or response.headers.get_content_type() != "video/mp4" or len(response.read()) != 16:
                        raise RuntimeError("Demo video range request failed")
                print("PASS: Linux startup, loaded model, Lab page and demo video range response")
            finally:
                if process.poll() is None:
                    os.killpg(process.pid, signal.SIGTERM)
                    try:
                        process.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        os.killpg(process.pid, signal.SIGKILL)
                        process.wait()
                log.seek(0)
                print(log.read().decode("utf-8", errors="replace"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("zip", type=Path)
    args = parser.parse_args()
    smoke(args.zip)
