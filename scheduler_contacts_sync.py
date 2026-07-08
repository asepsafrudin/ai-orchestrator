#!/usr/bin/env python3
# =============================================================================
# TASK-052: Contacts Sync Scheduler — CLI wrapper untuk systemd timer
# =============================================================================
# Lokasi: services/ai-orchestrator/scheduler_contacts_sync.py
# Tanggal: 2026-07-08
# Deskripsi: Entry point untuk systemd timer. Memanggil contacts_sync_v2.py
#            dengan flag sesuai environment. Output ke journald (systemd).
#
# Usage:
#   python3 scheduler_contacts_sync.py              # Default (dari Google)
#   python3 scheduler_contacts_sync.py --no-google  # Skip Google
# =============================================================================

import os
import sys
import subprocess
import logging
from datetime import datetime, timezone

LOG_DIR = "/home/aseps/MCP/storage/logs/contacts_sync"
os.makedirs(LOG_DIR, exist_ok=True)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
log = logging.getLogger("scheduler_contacts_sync")

SCRIPT_DIR = "/home/aseps/MCP/services/ai-orchestrator"


def main():
    no_google = "--no-google" in sys.argv
    ts = datetime.now(timezone.utc).astimezone().strftime("%Y%m%d_%H%M%S")
    log_file = os.path.join(LOG_DIR, f"sync_{ts}.log")

    log.info(f"⏰ Scheduled contacts sync started (no_google={no_google})")
    log.info(f"📝 Log file: {log_file}")

    cmd = ["python3", os.path.join(SCRIPT_DIR, "contacts_sync_v2.py")]
    if no_google:
        cmd.append("--no-google")

    log.info(f"🚀 Running: {' '.join(cmd)}")
    with open(log_file, "w") as f:
        result = subprocess.run(cmd, stdout=f, stderr=subprocess.STDOUT, cwd=SCRIPT_DIR)

    if result.returncode == 0:
        log.info("✅ Contacts sync SUCCESS")
    else:
        log.error(f"❌ Contacts sync FAILED (exit code: {result.returncode})")
        sys.exit(result.returncode)


if __name__ == "__main__":
    main()
