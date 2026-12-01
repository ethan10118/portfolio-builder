"""Creating new browser cookies cannot grow the saved-portfolio table forever."""

from concurrent.futures import ThreadPoolExecutor

import pytest

from storage import PortfolioStore, StoreError


def test_global_capacity_keeps_existing_records_editable_and_deletable(tmp_path):
    store = PortfolioStore(tmp_path / "data.sqlite3", max_total=2)
    first = store.save("one", "First", {})
    store.save("two", "Second", {})
    with pytest.raises(StoreError, match="storage is full"):
        store.save("three", "Third", {})
    store.save("one", "Updated", {}, first["id"])
    assert store.list("one")[0]["name"] == "Updated"
    assert store.delete("one", first["id"])
    store.save("three", "Third", {})


def test_global_capacity_is_atomic_across_concurrent_new_workspaces(tmp_path):
    store = PortfolioStore(tmp_path / "data.sqlite3", max_total=2)
    def save(index):
        try:
            store.save(str(index), f"Portfolio {index}", {})
            return True
        except StoreError:
            return False
    with ThreadPoolExecutor(max_workers=4) as pool:
        outcomes = list(pool.map(save, range(12)))
    assert sum(outcomes) == 2


def test_oversized_record_is_rejected_before_writing(tmp_path):
    store = PortfolioStore(tmp_path / "data.sqlite3")
    with pytest.raises(StoreError, match="too large"):
        store.save("owner", "Huge", {"data": "a" * 65536})
    assert store.list("owner") == []
