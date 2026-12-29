"""The limiter behaves the same in memory and in Redis."""

from collections import defaultdict, deque

import pytest

from app.core import limits


@pytest.fixture(params=["memory", "redis"])
def clock(request, monkeypatch):
    import fakeredis

    r = fakeredis.FakeRedis() if request.param == "redis" else None
    monkeypatch.setattr(limits, "_redis", lambda: r)
    monkeypatch.setattr(limits, "_hits", defaultdict(deque))
    now = [1_000_000.0]
    monkeypatch.setattr(limits.time, "time", lambda: now[0])
    return now


def test_window_slides_and_keys_are_separate(clock):
    assert [limits._allowed("a", 3, 60)[0] for _ in range(4)] == [True, True, True, False]
    assert limits._allowed("b", 3, 60)[0]
    clock[0] += 61
    assert limits._allowed("a", 3, 60)[0]


def test_retrying_while_blocked_does_not_extend_the_block(clock):
    assert limits._allowed("a", 1, 60)[0]
    for _ in range(5):
        clock[0] += 10
        ok, wait = limits._allowed("a", 1, 60)
        assert not ok and 0 < wait <= 61
    clock[0] += 11
    assert limits._allowed("a", 1, 60)[0]


def test_wrong_passwords_are_counted_per_account_and_address(clock, monkeypatch):
    from types import SimpleNamespace as NS

    from fastapi import HTTPException

    monkeypatch.setattr(limits, "_active", lambda r: True)
    school, home = NS(client=NS(host="10.0.0.1")), NS(client=NS(host="10.0.0.2"))
    for _ in range(limits.FailedLogins.LIMIT):
        limits.FailedLogins.check(school, "A@b.c")
        limits.FailedLogins.record(school, "a@b.c ")
    with pytest.raises(HTTPException) as e:
        limits.FailedLogins.check(school, "a@b.c")
    assert e.value.status_code == 429
    limits.FailedLogins.check(home, "a@b.c")
    limits.FailedLogins.check(school, "other@b.c")
