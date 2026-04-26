"""
Periodic scheduling utilities built on top of the ``schedule`` library.
"""

from __future__ import annotations

import logging
import time
from typing import Callable

import schedule

logger = logging.getLogger(__name__)


def run_blocking_scheduler(job: Callable[[], None], interval_minutes: int) -> None:
    """
    Execute *job* repeatedly every *interval_minutes* minutes.

    This function blocks forever (until ``KeyboardInterrupt``) and should be
    used for long-running collectors.

    Args:
        job: Callable invoked on each schedule tick (no arguments).
        interval_minutes: Positive number of minutes between runs.
    """
    if interval_minutes <= 0:
        raise ValueError("interval_minutes must be positive")

    schedule.clear()
    schedule.every(interval_minutes).minutes.do(job)
    logger.info("Blocking scheduler started - every %s minute(s)", interval_minutes)

    try:
        while True:
            schedule.run_pending()
            time.sleep(1)
    except KeyboardInterrupt:
        logger.info("Scheduler interrupted by user - shutting down gracefully.")
        schedule.clear()
