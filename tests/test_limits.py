"""Limits remain bounded, refill predictably, and cannot be evaded by new clients."""

from concurrent.futures import ThreadPoolExecutor

from runtime_limits import RequestLimiter


def test_client_budget_refills_and_denied_requests_do_not_spend_global_tokens():
    now = [10.0]
    limits = RequestLimiter({"api": (2, 3)}, clock=lambda: now[0])
    assert limits.allow("first") == limits.allow("first") == 0
    assert limits.allow("first") == 30
    assert limits.allow("second") == 0
    assert limits.allow("third") == 20
    now[0] += 30
    assert limits.allow("first") == 0


def test_client_memory_is_bounded_and_eviction_does_not_reset_global_budget():
    limits = RequestLimiter({"api": (100, 3)}, max_clients=2, clock=lambda: 0)
    assert all(limits.allow(str(i)) == 0 for i in range(3))
    assert len(limits.clients) == 2
    assert limits.allow("a-new-client") == 20
    assert limits.allow("0") == 20
    assert len(limits.clients) == 2


def test_concurrent_clients_cannot_spend_the_same_global_token():
    limits = RequestLimiter({"api": (100, 10)}, clock=lambda: 0)
    with ThreadPoolExecutor(max_workers=8) as executor:
        decisions = list(executor.map(lambda n: limits.allow(str(n)), range(50)))
    assert decisions.count(0) == 10
    assert all(result == 6 for result in decisions if result)


def test_categories_have_independent_expensive_work_budgets():
    limits = RequestLimiter({"api": (100, 100), "analysis": (1, 5)}, clock=lambda: 0)
    assert limits.allow("visitor", "analysis") == 0
    assert limits.allow("visitor", "analysis") == 60
    assert limits.allow("visitor", "api") == 0
