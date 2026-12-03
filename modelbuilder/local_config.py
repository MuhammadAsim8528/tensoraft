"""Explicit loopback development configuration; never accepts external origins."""
import os
PORT=int(os.environ.get("TENSORAFT_LOCAL_PORT","8765"))
if not 1024<=PORT<=65535:
    raise RuntimeError("TENSORAFT_LOCAL_PORT must be between 1024 and 65535")
HOST=f"127.0.0.1:{PORT}"
LOCAL_HOSTS={HOST,f"localhost:{PORT}","testserver"}
LOCAL_ORIGINS={f"http://127.0.0.1:{PORT}",f"http://localhost:{PORT}"}
BASE_URL=f"http://{HOST}"
