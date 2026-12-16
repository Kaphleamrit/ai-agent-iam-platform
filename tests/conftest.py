import os
from pathlib import Path
import shutil
import socket
import subprocess
import time
import httpx
import pytest
from agent_iam.policy import PolicyClient


@pytest.fixture(scope="session")
def real_policy():
    binary = os.environ.get("OPA_BIN") or shutil.which("opa") or str(Path(".tools/opa").resolve())
    if not Path(binary).exists():
        pytest.fail("OPA required: install OPA 1.4.2 and set OPA_BIN (see README)")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    url = f"http://127.0.0.1:{port}"
    process = subprocess.Popen(
        [binary, "run", "--server", f"--addr=127.0.0.1:{port}", "policies"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )
    try:
        for _ in range(100):
            if process.poll() is not None:
                pytest.fail(process.stderr.read().decode())
            try:
                if httpx.get(f"{url}/health").status_code == 200:
                    break
            except httpx.HTTPError:
                pass
            time.sleep(0.05)
        else:
            pytest.fail("OPA did not become ready")
        yield PolicyClient(url)
    finally:
        process.terminate()
        process.wait(timeout=5)
