"""`python -m lectrace` starts the API on http://127.0.0.1:8000 (local machine only)."""

import os
import sys

import uvicorn

from .config import get_settings
from .security import host_name, is_loopback


def main() -> None:
    settings = get_settings()
    host = os.environ.get("LECTRACE_HOST", "127.0.0.1").strip()
    try:
        port = int(os.environ.get("LECTRACE_PORT", "8000"))
        if not 1 <= port <= 65535:
            raise ValueError
    except ValueError:
        sys.exit("LECTRACE_PORT must be a port number between 1 and 65535.")

    if not is_loopback(host):
        # The API has no login: anyone who can reach it can read and change every course.
        if not settings.allow_remote:
            sys.exit(
                f"Refusing to listen on {host}: the Lectrace API has no login, so anyone on the network could "
                "read your exam papers. Keep LECTRACE_HOST=127.0.0.1, or set LECTRACE_ALLOW_REMOTE=true if this "
                "network is private and you accept that."
            )
        hosts = {host_name(h) for h in settings.allowed_host_list}
        if "*" not in hosts and not hosts - {"localhost", "127.0.0.1", "::1"}:
            print(
                "Warning: LECTRACE_ALLOWED_HOSTS names only this machine, so requests from other machines will be "
                "refused. Add the host name or address they use.",
                file=sys.stderr,
            )
        print(f"Warning: the API is reachable from other machines on {host}:{port} and has no login.", file=sys.stderr)

    uvicorn.run(
        "lectrace.main:app",
        host=host,
        port=port,
        reload=False,
        # Close idle keep-alive connections and stop accepting work while shutting down.
        timeout_keep_alive=10,
        timeout_graceful_shutdown=15,
        server_header=False,
    )


if __name__ == "__main__":
    main()
