"""Bounded request budgets for one application process, not a distributed quota."""

from collections import OrderedDict
from dataclasses import dataclass
import math
import threading
import time


# (requests per client, requests across this process), each per 60 seconds.
# Token buckets allow an initial burst and replenish continuously.
DEFAULT_LIMITS = {
    "api": (120, 600),
    "analysis": (6, 30),
    "search": (40, 180),
    "rates": (10, 40),
    "save": (30, 120),
}


@dataclass
class _Bucket:
    tokens: float
    updated: float


class RequestLimiter:
    """Thread-safe token buckets with bounded client memory and global budgets.

    Clients are keyed by the WSGI remote address after the production server
    has processed only explicitly trusted proxy headers. Evicting old client
    entries cannot bypass the independent process-wide request budgets.
    """

    def __init__(self, limits=None, *, max_clients=4096, clock=time.monotonic):
        self.limits = dict(DEFAULT_LIMITS if limits is None else limits)
        if not self.limits or any(
            not isinstance(pair, (tuple, list)) or len(pair) != 2 or
            any(type(value) is not int or value < 1 for value in pair)
            for pair in self.limits.values()
        ):
            raise ValueError("Request limits must be positive client/global integer pairs.")
        if type(max_clients) is not int or max_clients < 1:
            raise ValueError("max_clients must be a positive integer.")
        self.max_clients = max_clients
        self.clock = clock
        self.clients = OrderedDict()
        self.global_buckets = {}
        self.lock = threading.Lock()

    @staticmethod
    def _refill(bucket, capacity, now):
        bucket.tokens = min(capacity, bucket.tokens + max(0, now - bucket.updated) * capacity / 60)
        bucket.updated = now

    def allow(self, client, category="api"):
        """Return zero when accepted, otherwise the minimum retry delay in seconds."""
        client_limit, global_limit = self.limits[category]
        with self.lock:
            now = self.clock()
            global_bucket = self.global_buckets.setdefault(category, _Bucket(global_limit, now))
            self._refill(global_bucket, global_limit, now)
            key = (client, category)
            bucket = self.clients.pop(key, None)
            if bucket is None:
                bucket = _Bucket(client_limit, now)
            self._refill(bucket, client_limit, now)
            self.clients[key] = bucket
            while len(self.clients) > self.max_clients:
                self.clients.popitem(last=False)
            retry = max((1 - bucket.tokens) * 60 / client_limit,
                        (1 - global_bucket.tokens) * 60 / global_limit)
            if retry > 1e-9:
                return max(1, math.ceil(retry))
            bucket.tokens = max(0, bucket.tokens - 1)
            global_bucket.tokens = max(0, global_bucket.tokens - 1)
            return 0
