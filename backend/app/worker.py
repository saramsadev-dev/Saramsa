"""Worker entry point: runs every registered job as a Hatchet task.

    python -m app.worker
"""

from __future__ import annotations

import importlib
import os

from app.core.logging_setup import configure_logging
from app.features import JOB_MODULES
from app.infrastructure.observability import setup_observability


def main() -> None:
    configure_logging()
    setup_observability()
    for module in JOB_MODULES:
        importlib.import_module(module)

    from app.jobs.hatchet import get_hatchet, hatchet_tasks

    worker = get_hatchet().worker(
        os.environ.get("HATCHET_WORKER_NAME", "saramsa-worker"),
        slots=int(os.environ.get("HATCHET_WORKER_SLOTS", "10")),
        workflows=list(hatchet_tasks().values()),
    )
    worker.start()


if __name__ == "__main__":
    main()
