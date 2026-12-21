from app.core.ratelimit import SlidingWindowLimiter


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def test_requests_within_the_limit_are_allowed():
    limiter = SlidingWindowLimiter(Clock())
    assert [limiter.hit("a", 3, 60) for _ in range(3)] == [None, None, None]


def test_request_over_the_limit_is_blocked_with_a_wait_time():
    clock = Clock()
    limiter = SlidingWindowLimiter(clock)
    for _ in range(2):
        limiter.hit("a", 2, 60)

    clock.now += 10
    wait = limiter.hit("a", 2, 60)

    assert wait == 50  # the first request leaves the window 60s after it was made


def test_allowed_again_after_the_window_passes():
    clock = Clock()
    limiter = SlidingWindowLimiter(clock)
    for _ in range(2):
        limiter.hit("a", 2, 60)
    assert limiter.hit("a", 2, 60) is not None

    clock.now += 61

    assert limiter.hit("a", 2, 60) is None


def test_keys_are_counted_separately():
    limiter = SlidingWindowLimiter(Clock())
    limiter.hit("alice", 1, 60)
    assert limiter.hit("alice", 1, 60) is not None
    assert limiter.hit("bob", 1, 60) is None


def test_blocked_requests_do_not_extend_the_block():
    clock = Clock()
    limiter = SlidingWindowLimiter(clock)
    limiter.hit("a", 1, 60)
    for _ in range(5):
        clock.now += 5
        assert limiter.hit("a", 1, 60) is not None
    clock.now = 1061
    assert limiter.hit("a", 1, 60) is None
