from pathlib import Path
from getpass import getpass
import re

ROOT=Path(__file__).resolve().parents[1]
env=ROOT/".env"
print("Paste your Upstox Analytics Token. Input is hidden and saved only to this PC.")
token=getpass("Analytics Token: ").strip()
if not token or any(ch.isspace() for ch in token):
    raise SystemExit("Token is blank or contains whitespace. Nothing was saved.")
existing=env.read_text(encoding="utf-8") if env.exists() else ""
lines=[line for line in existing.splitlines() if not line.startswith("UPSTOX_ACCESS_TOKEN=")]
lines.append("UPSTOX_ACCESS_TOKEN="+token)
env.write_text("\n".join(lines)+"\n",encoding="utf-8")
print("Token saved to this project's .env. It was not printed.")
print("Next: run check_connection.bat")
