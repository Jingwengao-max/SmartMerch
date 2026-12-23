"""Limit memory-intensive image jobs per server worker."""

import os
import threading

from anyio import CapacityLimiter

_image_jobs = CapacityLimiter(2)


async def limit_image_jobs():
    async with _image_jobs:
        yield


def _background_generation_capacity() -> int:
    try:
        value = int(os.getenv("TEMPLATE_GENERATION_MAX_CONCURRENCY", "2"))
    except ValueError:
        value = 2
    return max(1, min(8, value))


_workers = _background_generation_capacity()
_background_generation_slots = threading.BoundedSemaphore(_workers)
# Bound both running and waiting threads, including the upload preparation phase.
generation_admission = threading.BoundedSemaphore(_workers + 8)


def background_generation_slot() -> threading.BoundedSemaphore:
    """Limit concurrent heavy template-generation background jobs."""
    return _background_generation_slots
