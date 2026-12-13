"""Estimate purchases from local offer snapshots, not live vendor quotes."""
from __future__ import annotations

import math
import re
from collections import Counter
from decimal import Decimal

from . import store


def _key(part_id: str) -> str:
    if not isinstance(part_id, str) or not part_id.strip():
        raise ValueError("part IDs must be nonempty strings")
    return part_id.strip().casefold()


def _pricing(part: dict, to_buy: int, currency: str) -> dict:
    offer = part.get("offer") or {}
    # Discounts apply to the order, not to the total number used in the design.
    tier = max((t for t in offer.get("tiers", []) if t["min_quantity"] <= to_buy),
               key=lambda t: t["min_quantity"], default=None)
    price = (tier or offer).get("unit_price")
    if price is not None and (not math.isfinite(price) or price <= 0):
        price = None
    native = offer.get("currency")
    if not part:
        status = "unknown_part"
    elif price is None:
        status = "missing_price"
    elif not native or native.upper() != currency:
        status = "currency_mismatch"
    else:
        status = "priced"

    stamp = offer.get("retrieved_at")
    try:
        age, stale = store.price_age(stamp) if stamp else (None, None)
    except (TypeError, ValueError):  # A date without a time zone cannot establish freshness.
        age, stale = None, None
    sources = [dict(source) for source in part.get("sources", [])]
    catalog = (part.get("checks", {}).get("price_source") in ("catalog", "catalogue")
               or any(s["kind"] in ("catalog-pdf", "catalog-json") for s in sources))
    return {
        "price_status": status, "unit_price": price, "currency": native,
        "tier_min_quantity": tier["min_quantity"] if tier else None,
        "price_retrieved_at": stamp, "price_age_days": age, "price_stale": stale,
        "catalog_price": bool(offer and catalog), "spec_only": bool(part and not offer),
        "in_stock_at_retrieval": offer.get("in_stock"),
        "url": offer.get("url") or (sources[0]["url"] if sources else None),
        "sources": sources,
    }


def build_bom(part_ids: list[str], inventory: dict[str, int] | None = None,
              budget: float | None = None, currency: str = "USD") -> dict:
    """Group repeated IDs in first-request order and price only the shortfall.

    Inventory is caller-reported on-hand stock; case variants add together.
    Unit prices retain their original currency. Line totals, known_subtotal and
    budget use only the requested currency, with no conversion. missing_prices
    lists IDs still needing a price in that currency. The snapshot estimate can
    exceed budget even if incomplete, but cannot then establish a fit.
    """
    if not isinstance(part_ids, list):
        raise ValueError("part_ids must be a list of part IDs")
    if inventory is not None and not isinstance(inventory, dict):
        raise ValueError("inventory must map part IDs to counts")
    if not isinstance(currency, str) or not re.fullmatch(r"[a-zA-Z]{3}", currency.strip()):
        raise ValueError("currency must be a three-letter code")
    currency = currency.strip().upper()
    if budget is not None and (type(budget) not in (int, float) or not math.isfinite(budget) or budget < 0):
        raise ValueError("budget must be a finite nonnegative number")

    on_hand = Counter()
    for pid, count in (inventory or {}).items():
        if type(count) is not int or count < 0:
            raise ValueError("inventory counts must be nonnegative integers")
        on_hand[_key(pid)] += count

    quantities = Counter()
    names = {}
    for pid in part_ids:
        key = _key(pid)
        names.setdefault(key, pid.strip())  # retain spelling even for unresolved IDs
        quantities[key] += 1
    parts = {}
    if quantities:
        for part in store.load_all():
            key = part["id"].casefold()
            if key in quantities:
                parts.setdefault(key, part)

    lines, missing_prices, unknown_parts = [], [], []
    subtotal = Decimal(0)
    for key, quantity in quantities.items():
        part = parts.get(key, {})
        pid = part.get("id", names[key])
        if not part:
            unknown_parts.append(pid)
        to_buy = max(quantity - on_hand[key], 0)
        pricing = _pricing(part, to_buy, currency)
        if not to_buy:
            line_total = 0.0
        elif pricing["price_status"] == "priced":
            amount = Decimal(str(pricing["unit_price"])) * to_buy
            subtotal += amount
            line_total = float(amount)
        else:
            missing_prices.append(pid)
            line_total = None
        lines.append({"id": pid, "title": part.get("title"), "quantity": quantity,
                      "on_hand": on_hand[key], "to_buy": to_buy, "line_total": line_total,
                      **pricing})

    if not math.isfinite(float(subtotal)):
        raise ValueError("subtotal exceeds the supported numeric range")
    if budget is None:
        status = "not_set"
    elif subtotal > Decimal(str(budget)):
        status = "over_budget"
    elif missing_prices:
        status = "unknown"
    else:
        status = "within_budget"
    return {
        "lines": lines, "currency": currency, "known_subtotal": float(subtotal),
        "total": None if missing_prices else float(subtotal),
        "missing_prices": missing_prices, "unknown_parts": unknown_parts,
        "budget": budget, "budget_status": status,
        "warnings": ["Prices and stock are snapshots, not quotes or guarantees of availability. "
                     "Verify prices (especially stale or catalog prices) and stock with vendors."],
    }
