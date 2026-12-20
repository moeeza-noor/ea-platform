"""Background worker: subscription renewals (SaaS) and licence enforcement (dedicated).

Run with ``python -m app.worker``. It is idempotent and safe to run as a single replica; the interval is
configurable with WORKER_INTERVAL_SECONDS (default one hour).
"""
from __future__ import annotations

import logging
import os
import signal
import time

from .core.config import get_settings
from .core.db import new_session, set_tenant_context
from .main import init_database
from .services import platform

log = logging.getLogger("ea.worker")
_stop = False


def _handle(_sig, _frm):
    global _stop
    _stop = True


def run_once() -> dict:
    s = get_settings()
    db = new_session()
    try:
        set_tenant_context(db, None, bypass=True)
        if s.is_saas:
            result = platform.run_renewals(db)
        else:
            platform.load_license_file(db)
            platform.enforce_license(db)
            result = platform.license_status(db)
        db.commit()
        return result
    finally:
        db.close()


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    signal.signal(signal.SIGTERM, _handle)
    signal.signal(signal.SIGINT, _handle)
    init_database()
    interval = int(os.environ.get("WORKER_INTERVAL_SECONDS", "3600"))
    while not _stop:
        try:
            log.info("cycle: %s", run_once())
        except Exception:  # keep the worker alive; the next cycle retries
            log.exception("worker cycle failed")
        for _ in range(interval):
            if _stop:
                break
            time.sleep(1)


if __name__ == "__main__":
    main()
