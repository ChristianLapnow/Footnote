"""Limits how often we call the SEC."""

import threading
import time
from collections.abc import Callable


class Throttle:
    """Spaces calls evenly so that at most `rate` of them happen per second.

    Call wait() before each request. It returns straight away if enough time
    has passed since the previous call, and otherwise sleeps for the remainder.

    The clock and sleep functions can be replaced, which lets the tests check
    the timing without actually waiting.
    """

    def __init__(
        self,
        rate: float,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        if rate <= 0:
            raise ValueError("rate must be greater than zero")
        self._interval = 1.0 / rate
        self._clock = clock
        self._sleep = sleep
        # FastAPI runs requests on several threads. The lock makes them take
        # turns, so two threads can never claim the same time slot.
        self._lock = threading.Lock()
        self._next_allowed = 0.0  # the earliest time the next call may start

    def wait(self) -> None:
        with self._lock:
            delay = self._next_allowed - self._clock()
            if delay > 0:
                self._sleep(delay)
            self._next_allowed = max(self._clock(), self._next_allowed) + self._interval
