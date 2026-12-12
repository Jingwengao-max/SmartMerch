"""Limit memory-intensive image jobs per server worker."""

from anyio import CapacityLimiter

_image_jobs = CapacityLimiter(2)


async def limit_image_jobs():
    async with _image_jobs:
        yield

