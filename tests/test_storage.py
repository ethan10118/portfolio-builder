"""Browser workspace ownership survives writes, deletion and process restart."""

import pytest

from storage import PortfolioStore, StoreError


def test_new_saved_portfolios_are_owned_and_configs_are_independent(tmp_path):
    store = PortfolioStore(tmp_path / "portfolios.sqlite")
    first = store.save("owner-a", "First", {"positions": [{"symbol": "AAA", "weight": 1}]})
    store.save("owner-b", "Second", {"positions": [{"symbol": "BBB", "weight": 1}]})
    assert [record["name"] for record in store.list("owner-a")] == ["First"]
    assert [record["name"] for record in store.list("owner-b")] == ["Second"]
    first["config"]["positions"][0]["symbol"] = "MUTATED"
    assert store.list("owner-a")[0]["config"]["positions"][0]["symbol"] == "AAA"


def test_same_owner_update_keeps_identity_and_does_not_duplicate(tmp_path):
    store = PortfolioStore(tmp_path / "portfolios.sqlite")
    first = store.save("a", "First", {"value": 1})
    second = store.save("a", "Renamed", {"value": 2}, first["id"])
    assert first["id"] == second["id"]
    assert len(store.list("a")) == 1
    assert store.list("a")[0]["config"] == {"value": 2, "name": "Renamed"}


def test_other_owner_cannot_update_or_delete_even_with_known_id(tmp_path):
    store = PortfolioStore(tmp_path / "portfolios.sqlite")
    saved = store.save("a", "Private", {"value": 1})
    with pytest.raises(StoreError):
        store.save("b", "Changed", {"value": 2}, saved["id"])
    assert store.delete("b", saved["id"]) is False
    assert store.list("a")[0]["config"]["value"] == 1
    assert store.delete("a", saved["id"]) is True
    assert store.list("a") == []


def test_saved_state_survives_new_store_instance(tmp_path):
    path = tmp_path / "portfolios.sqlite"
    original = PortfolioStore(path).save("a", "Persistent", {"value": 1})
    restarted = PortfolioStore(path)
    assert restarted.list("a") == [original]
    assert restarted.list("b") == []


def test_owner_and_name_sql_metacharacters_are_data(tmp_path):
    store = PortfolioStore(tmp_path / "portfolios.sqlite")
    owner = "owner' OR 1=1 --"
    name = "Robert'); DROP TABLE portfolios;--"
    saved = store.save(owner, name, {"value": 1})
    assert store.list(owner)[0]["id"] == saved["id"]
    assert store.list("someone else") == []
    assert store.list(owner)[0]["name"] == name


def test_capacity_limit_is_per_owner_and_existing_portfolio_remains_editable(tmp_path):
    store = PortfolioStore(tmp_path / "portfolios.sqlite")
    records = [store.save("a", f"Portfolio {i}", {"value": i}) for i in range(20)]
    with pytest.raises(StoreError):
        store.save("a", "Too many", {})
    store.save("a", "Edited", {"value": 100}, records[0]["id"])
    store.save("b", "Other owner", {})
    assert len(store.list("a")) == 20
    assert len(store.list("b")) == 1


def test_failed_write_does_not_corrupt_previous_saved_record(tmp_path):
    store = PortfolioStore(tmp_path / "portfolios.sqlite")
    record = store.save("a", "Valid", {"value": 1})
    with pytest.raises(ValueError):
        store.save("a", "Invalid", {"value": float("nan")}, record["id"])
    assert store.list("a")[0]["config"]["value"] == 1