import json
from datetime import datetime, timezone

import pytest

from optoparts import store
from optoparts.bom import build_bom


USD = "edmund:65-648"
EUR = "eksma:462-4232D12"
SPEC = "knight:LPV2525-AV2"
LENS = "thorlabs:AC254-050-A"


@pytest.fixture
def parts(monkeypatch):
    # Restrict the local store to real records; never depend on the full index.
    records = {}
    for pid in (USD, EUR, SPEC, LENS):
        vendor, sku = pid.split(":")
        records[pid] = json.loads((store.PARTS_DIR / vendor / f"{sku}.json").read_text())
    monkeypatch.setattr(store, "load_all", lambda: tuple(records.values()))
    return records


def test_group_in_request_order_apply_inventory_then_quantity_tier(parts):
    parts[USD]["offer"]["tiers"].reverse()  # price breaks need not be sorted
    ids = [USD.upper(), SPEC, *([USD] * 11)]
    inventory = {USD.upper(): 1, USD: 1, SPEC.lower(): 3, "other:X": 9}
    result = build_bom(ids, inventory, budget=930)
    order, covered = result["lines"]
    assert (order["id"], order["quantity"], order["on_hand"], order["to_buy"]) == (USD, 12, 2, 10)
    assert order["tier_min_quantity"] == 10 and order["unit_price"] == 93
    assert order["line_total"] == result["known_subtotal"] == result["total"] == 930
    assert (covered["id"], covered["quantity"], covered["on_hand"], covered["to_buy"]) == (SPEC, 1, 3, 0)
    assert covered["unit_price"] is None and covered["line_total"] == 0
    assert result["missing_prices"] == [] and result["budget_status"] == "within_budget"
    assert inventory[USD] == inventory[USD.upper()] == 1

    below = build_bom(ids, {USD: 3})["lines"][0]
    assert below["to_buy"] == 9 and below["unit_price"] == 105
    assert below["line_total"] == 9 * 105


def test_spec_only_historical_price_and_unknown_ids_are_not_free(parts):
    assert parts[SPEC]["checks"]["historical_price"]["unit_price"] > 0
    result = build_bom([SPEC, "missing:ABC", "MISSING:abc"], budget=5000)
    spec, unknown = result["lines"]
    assert spec["spec_only"] and not spec["catalog_price"]
    assert spec["sources"] == parts[SPEC]["sources"]
    assert spec["url"] == spec["sources"][0]["url"]
    assert spec["price_status"] == "missing_price"
    assert spec["price_stale"] is spec["price_retrieved_at"] is None
    assert unknown["price_status"] == "unknown_part" and unknown["to_buy"] == 2
    assert unknown["sources"] == [] and unknown["url"] is None
    assert all(line["unit_price"] is line["line_total"] is None for line in result["lines"])
    assert result["missing_prices"] == [SPEC, "missing:ABC"]
    assert result["unknown_parts"] == ["missing:ABC"]
    assert result["known_subtotal"] == 0 and result["total"] is None
    assert result["budget_status"] == "unknown"
    json.dumps(result, allow_nan=False)


@pytest.mark.parametrize("budget,status", [(None, "not_set"), (0, "over_budget"),
                                            (105, "unknown"), (999, "unknown")])
def test_partial_budget_and_foreign_prices(parts, budget, status):
    result = build_bom([USD, EUR], budget=budget)
    assert result["known_subtotal"] == 105 and result["currency"] == "USD"
    assert result["total"] is None and result["missing_prices"] == [EUR]
    assert result["budget"] == budget and result["budget_status"] == status
    foreign = result["lines"][1]
    assert foreign["price_status"] == "currency_mismatch"
    assert foreign["currency"] == "EUR" and foreign["unit_price"] == 90
    assert foreign["line_total"] is None


def test_stale_catalog_provenance_and_stock_are_snapshots(parts):
    result = build_bom([EUR.lower(), EUR], currency="eur")
    line, = result["lines"]
    offer = parts[EUR]["offer"]
    assert result["currency"] == "EUR" and result["total"] == 180
    assert line["price_retrieved_at"] == offer["retrieved_at"]
    assert line["price_age_days"] > store.PRICE_STALE_DAYS
    assert line["price_stale"] and line["catalog_price"]
    assert line["in_stock_at_retrieval"] is None
    assert line["url"] == offer["url"] and line["sources"] == parts[EUR]["sources"]
    assert "availability" in " ".join(result["warnings"])
    json.dumps(result, allow_nan=False)


@pytest.mark.parametrize("stock", [True, False, None])
def test_storefront_stock_does_not_change_price_or_replace_inventory(parts, stock):
    offer = parts[LENS]["offer"]
    offer.update(in_stock=stock, unit_price=0.1, tiers=[],
                 retrieved_at=datetime.now(timezone.utc).isoformat())
    result = build_bom([LENS] * 3, budget=0.3)
    line, = result["lines"]
    assert line["in_stock_at_retrieval"] is stock
    assert line["to_buy"] == 3 and line["on_hand"] == 0
    assert not line["catalog_price"] and line["price_stale"] is False
    assert result["total"] == line["line_total"] == 0.3
    assert result["budget_status"] == "within_budget"
    line["sources"][0]["url"] = "changed"
    assert parts[LENS]["sources"][0]["url"] != "changed"


def test_undated_or_invalid_offer_data_is_not_treated_as_fresh_or_free(parts):
    parts[LENS]["offer"].update(unit_price=float("inf"), tiers=[], retrieved_at="2025-03-01")
    result = build_bom([LENS], budget=100)
    line, = result["lines"]
    assert line["price_stale"] is line["price_age_days"] is None
    assert line["unit_price"] is line["line_total"] is None
    assert result["missing_prices"] == [LENS] and result["budget_status"] == "unknown"
    json.dumps(result, allow_nan=False)


def test_empty_and_inventory_only(parts):
    empty = build_bom([])
    assert empty["lines"] == [] and empty["total"] == 0 and empty["budget_status"] == "not_set"
    covered = build_bom([EUR, SPEC], {EUR: 2, SPEC: 1}, budget=0)
    assert covered["missing_prices"] == [] and covered["budget_status"] == "within_budget"
    assert covered["known_subtotal"] == covered["total"] == 0


@pytest.mark.parametrize("count", [-1, 1.5, True, "1"])
def test_invalid_inventory(count):
    with pytest.raises(ValueError, match="inventory"):
        build_bom([USD], inventory={USD: count})


@pytest.mark.parametrize("budget", [-1, float("inf"), float("nan"), True])
def test_invalid_budget(budget):
    with pytest.raises(ValueError, match="budget"):
        build_bom([USD], budget=budget)


@pytest.mark.parametrize("ids,currency", [(USD, "USD"), ([" "], "USD"), ([USD], "US"), ([USD], "U$D")])
def test_invalid_request(ids, currency):
    with pytest.raises(ValueError):
        build_bom(ids, currency=currency)
