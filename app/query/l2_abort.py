"""Abort and retry signals shared by the L2 attempt loop and its callers.

``L2AttemptAborted`` means the task left WORKING, so the attempt must not
retry or degrade. ``RetryableL2Execution`` means the executor failed in a way
that can spend one remaining L2 attempt.
"""

from __future__ import annotations

from typing import Any


class L2AttemptAborted(RuntimeError):
    """The task left WORKING, so this attempt must not retry or degrade."""


class RetryableL2Execution(RuntimeError):
    """The executor failed in a way that can spend one remaining L2 attempt."""


def _l2_aborted(reporter: Any) -> bool:
    abort = getattr(reporter, "l2_abort", None)
    return callable(abort) and bool(abort())


def _raise_if_l2_aborted(reporter: Any) -> None:
    if _l2_aborted(reporter):
        raise L2AttemptAborted("task is no longer working")
