"""Private Vercel Python schedule entrypoint, not an HTTP handler."""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for name in ("", "src", "canary", "journal"):
    sys.path.insert(0, str(ROOT / name))

from heartbeat import SCHEDULE, execute_heartbeat


def main(env):
    execution_id = env.get("VERCEL_SCHEDULE_EXECUTION_ID", "")
    if (env.get("VERCEL_SCHEDULE_EVENT_VERSION") != "1"
            or env.get("VERCEL_SCHEDULE_NAME") != SCHEDULE
            or env.get("VERCEL_SCHEDULE_NAMESPACE") != "default"
            or not 0 < len(execution_id) <= 256):
        return 2
    receipt = execute_heartbeat(execution_id)
    return 0 if receipt["status"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main(os.environ))
