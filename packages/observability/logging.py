"""
Shared structured-logging configuration.

Every module in this codebase already does `logging.getLogger("docscanner.<x>")`
consistently (job_service, worker.processor, worker.sweeper) — this module
is only the single place that CONFIGURES those loggers (format, level),
so apps/api/main.py and apps/worker/main.py don't each hand-roll their
own logging.basicConfig() call with potentially different formats.

This does not wrap or intercept job-state transitions itself — JobService
and Worker already log those events directly at the point of transition,
which is the right place for that logic to live. This module's only job
is making the *output format* consistent and configurable in one place.
"""
import logging
import sys

_CONFIGURED = False


def configure_logging(level: str = "INFO") -> None:
    """Idempotent — safe to call from both apps/api/main.py and
    apps/worker/main.py without double-configuring handlers."""
    global _CONFIGURED
    if _CONFIGURED:
        return

    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(
        logging.Formatter(
            fmt="%(asctime)s %(levelname)s %(name)s: %(message)s",
            datefmt="%Y-%m-%dT%H:%M:%S%z",
        )
    )

    root = logging.getLogger("docscanner")
    root.setLevel(level)
    root.addHandler(handler)
    root.propagate = False

    _CONFIGURED = True
