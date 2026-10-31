import logging
import sys

from celery import Celery
from celery.signals import worker_process_init, beat_init, setup_logging, task_prerun, task_postrun

from apis.config import settings
from ..observability.bootstrap import setup_observability


@task_prerun.connect
def _bind_task_log_context(task_id=None, **_kwargs):
    """Bind the Celery task id to the logging context."""
    try:
        from apis.observability.context import task_id_var
        task_id_var.set(task_id)
    except Exception:
        pass


@task_postrun.connect
def _clear_task_log_context(**_kwargs):
    try:
        from apis.observability.context import task_id_var, analysis_id_var, user_id_var, organization_id_var
        for var in (task_id_var, analysis_id_var, user_id_var, organization_id_var):
            var.set(None)
    except Exception:
        pass


@setup_logging.connect
def _configure_celery_logging(**_kwargs):
    """Apply our LOGGING dict to the celery worker.

    Celery normally hijacks Python's root logger when a worker starts, which
    silently overrides our dictConfig and every per-logger handler (e.g.
    `apis.pipeline` -> celery.log). Connecting to `setup_logging` makes Celery
    skip its own hijack, so the same LOGGING config drives the API and the
    worker and phase/heartbeat lines land in celery.log.
    """
    from apis.logging_config import configure_logging
    configure_logging()


app = Celery('saramsa', include=['feedback_analysis.tasks', 'feedback_analysis.services.task_service'])
# Make this the default app in every thread, not only the importing one: sync
# route handlers run in a thread pool, and there `@shared_task` would otherwise
# bind to Celery's unconfigured fallback app (broker amqp://localhost).
app.set_default()

logger = logging.getLogger(__name__)

app.conf.update(
    broker_url=settings.CELERY_BROKER_URL,
    result_backend=settings.CELERY_RESULT_BACKEND,
    broker_transport_options=settings.CELERY_BROKER_TRANSPORT_OPTIONS,
    result_backend_transport_options=settings.CELERY_RESULT_BACKEND_TRANSPORT_OPTIONS,
    redis_socket_timeout=5,
    redis_socket_connect_timeout=5,
    redis_retry_on_timeout=True,
    redis_socket_keepalive=True,
    redis_backend_health_check_interval=30,
    accept_content=['json'],
    task_serializer='json',
    result_serializer='json',
    timezone='UTC',
    task_default_queue=settings.CELERY_TASK_DEFAULT_QUEUE,
    task_default_exchange=settings.CELERY_TASK_DEFAULT_QUEUE,
    task_default_routing_key=settings.CELERY_TASK_DEFAULT_QUEUE,
    task_publish_retry=True,
    task_publish_retry_policy={
        'max_retries': 1,  # 2 attempts; worst-case publish ~10s, not ~16s
        'interval_start': 0,
        'interval_step': 0.5,
        'interval_max': 1,
    },
    # Reliability: ack a task only AFTER it finishes, so a worker that dies
    # mid-task doesn't silently lose the job (the broker re-delivers it). The
    # task is idempotent (TaskService skips an analysis that already has saved
    # results). reject_on_worker_lost re-delivers on a hard kill too. Safe
    # because task_time_limit (35m) < broker visibility_timeout (60m).
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    task_always_eager=settings.CELERY_TASK_ALWAYS_EAGER,
    task_eager_propagates=True,
    broker_connection_retry_on_startup=True,
    # Belt-and-suspenders with the setup_logging handler above.
    worker_hijack_root_logger=False,
    # Ensure events are sent so Celery Ops / Flower can observe runs
    worker_send_task_events=True,
    task_send_sent_event=True,
    # Task timeouts so a hung task can't block the queue forever (concurrency=1).
    # Soft limit (30min): SIGTERM, task can clean up. Hard limit (35min): SIGKILL.
    # Large analyses (150+ comments) take 23-24 minutes.
    task_soft_time_limit=1800,
    task_time_limit=2100,
    # Clean up task results from Redis after 24 hours.
    result_expires=86400,
)

# Windows compatibility: 'solo' pool (single process, no forking).
if sys.platform == 'win32':
    app.conf.worker_pool = 'solo'
    logger.info("Running on Windows - using 'solo' worker pool")


# Initialize OpenTelemetry inside each forked worker process — prefork workers
# inherit the parent's memory but BatchSpanProcessor's background threads don't
# survive fork, so each child must build its own pipeline. The bootstrap guard
# is per-process, so a fresh child re-initialises while a child that already
# has a pipeline does not build a second one.
@worker_process_init.connect
def _init_otel_worker(**_kwargs):
    setup_observability()


@beat_init.connect
def _init_otel_beat(**_kwargs):
    setup_observability()

# No scheduled tasks. All three previous entries were removed on 2026-08-06
# after 30 days of production telemetry showed what each actually did:
#
#   unsnooze-candidates    "Unsnoozed 0 candidates" every day for 30 days.
#                          Replaced, not deleted: an elapsed snooze is now
#                          derived at read time in
#                          WorkItemRepository.effective_status_q.
#
#   weekly-digest-email    sent=0 skipped=10 failed=1. Unscheduled rather than
#                          deleted — digest_service.py is intact. Re-enable
#                          once send_digest_email is fixed and the render verified.
#
#   cleanup-expired-invites  Superseded by the admin "revoke" button. Expired
#                          invites stay 'pending'; the service layer already
#                          rejects them at lookup.
#
# To restore any of them, add the entry back here and re-add the task.
app.conf.beat_schedule = {}


@app.task(bind=True, ignore_result=True)
def debug_task(self):
    logger.debug(f'Request: {self.request!r}')
