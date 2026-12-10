"""The throttle keeps the app under the SEC's request-rate limit."""

import threading

import pytest

from app.sec.throttle import Throttle


class FakeClock:
    """A clock the test controls. Sleeping moves time forward instantly."""

    def __init__(self) -> None:
        self.now = 100.0
        self.sleeps: list[float] = []

    def time(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


def make_throttle(rate: float) -> tuple[Throttle, FakeClock]:
    clock = FakeClock()
    return Throttle(rate, clock=clock.time, sleep=clock.sleep), clock


def test_first_call_does_not_wait() -> None:
    throttle, clock = make_throttle(rate=5)

    throttle.wait()

    assert clock.sleeps == []


def test_back_to_back_calls_are_spaced_one_interval_apart() -> None:
    throttle, clock = make_throttle(rate=5)  # 5 per second = one every 0.2 seconds

    for _ in range(4):
        throttle.wait()

    assert clock.sleeps == pytest.approx([0.2, 0.2, 0.2])


def test_no_wait_when_enough_time_has_already_passed() -> None:
    throttle, clock = make_throttle(rate=5)

    throttle.wait()
    clock.now += 1.0
    throttle.wait()

    assert clock.sleeps == []


def test_waits_only_for_the_time_still_remaining() -> None:
    throttle, clock = make_throttle(rate=5)

    throttle.wait()
    clock.now += 0.05
    throttle.wait()

    assert clock.sleeps == pytest.approx([0.15])


def test_calls_from_several_threads_are_still_spaced() -> None:
    # FastAPI handles requests on a pool of threads, so two visitors can reach
    # the throttle at the same moment.
    throttle, clock = make_throttle(rate=10)
    threads = [threading.Thread(target=throttle.wait) for _ in range(5)]

    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert clock.sleeps == pytest.approx([0.1, 0.1, 0.1, 0.1])


def test_rate_must_be_positive() -> None:
    with pytest.raises(ValueError):
        Throttle(rate=0)
