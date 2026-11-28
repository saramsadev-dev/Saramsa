"""Request/job context on log records, across thread pools, and in the job runner."""

from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor

from app.core import log_context
from app.core.log_context import ContextFilter
from app.jobs.runner import JobSpec, on_job_finished, run_job


class _Capture(logging.Handler):
    def __init__(self) -> None:
        super().__init__()
        self.addFilter(ContextFilter())
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)


def _capture() -> _Capture:
    handler = _Capture()
    logger = logging.getLogger("test.log_context")
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    return handler


def test_fields_reach_log_records_and_values_are_sanitised():
    handler = _capture()
    with log_context.scope(request_id="r1", user_id="u\n1"):
        logging.getLogger("test.log_context").info("hello")

    [record] = handler.records
    assert (record.request_id, record.user_id) == ("r1", "u1")


def test_thread_pool_work_keeps_the_callers_fields_only_through_in_context():
    with log_context.scope(run_id="run-7"):
        with ThreadPoolExecutor(max_workers=2) as pool:
            plain = pool.submit(log_context.current).result()
            wrapped = pool.submit(log_context.in_context(log_context.current)).result()

    assert plain.get("run_id") is None
    assert wrapped["run_id"] == "run-7"


def test_a_job_runs_in_its_own_context_and_finished_hooks_see_its_run_id():
    seen: list[tuple] = []
    hook = on_job_finished(lambda job, run_id: seen.append((job, run_id, log_context.current().get("job"))))
    spec = JobSpec("demo.job", lambda payload: log_context.current(), timeout_seconds=10, retries=0)
    try:
        with log_context.scope(request_id="req-9"):
            fields = run_job(spec, {"analysis_run_id": "abc"})
            after = log_context.current()
    finally:
        from app.jobs import runner

        runner._finished_hooks.remove(hook)

    assert fields == {"request_id": "req-9", "job": "demo.job", "run_id": "abc"}
    assert after == {"request_id": "req-9"}
    assert seen == [("demo.job", "abc", "demo.job")]
