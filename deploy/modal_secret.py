"""Stores GEMINI_API_KEY from backend/.env as the Modal secret `lectrace-gemini`.

    python deploy/modal_secret.py

Only the key is sent. The key is never printed.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ENV = Path(__file__).resolve().parents[1] / "backend" / ".env"


def main() -> None:
    key = ""
    if ENV.exists():
        for line in ENV.read_text(encoding="utf-8").splitlines():
            if line.strip().startswith("GEMINI_API_KEY="):
                key = line.split("=", 1)[1].strip().strip('"').strip("'")
    if not key:
        sys.exit("backend/.env has no GEMINI_API_KEY.")
    fd, path = tempfile.mkstemp(suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump({"GEMINI_API_KEY": key}, f)
        modal = Path(sys.executable).with_name("modal.exe" if os.name == "nt" else "modal")
        cmd = [str(modal) if modal.exists() else "modal", "secret", "create", "lectrace-gemini", "--from-json", path, "--force"]
        subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL)
    finally:
        os.remove(path)
    print("Stored GEMINI_API_KEY as the Modal secret 'lectrace-gemini'.")


if __name__ == "__main__":
    main()
