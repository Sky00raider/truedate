"""Propagate an item's forecast to the project's energization date. Owner: Rohan (taken over) | PRD 4"""
from __future__ import annotations

from datetime import date

from truedate.contracts import Forecast


def impact(forecasts: list[Forecast], energization: date, install_days: int = 21) -> dict:
    """Energization slips if any gear's P50 + install time passes it. Returns the driving item."""
    rows = []
    for f in forecasts:
        ready = f.truedate.p50.toordinal() + install_days
        rows.append({"item_id": f.item_id, "slip_days": max(0, ready - energization.toordinal()),
                     "p_miss_ros": f.p_miss_ros})
    rows.sort(key=lambda r: (-r["slip_days"], -r["p_miss_ros"]))
    worst = rows[0] if rows else None
    return {"energization": energization.isoformat(), "at_risk": bool(worst and worst["slip_days"] > 0),
            "driving_item": worst["item_id"] if worst else None, "slip_days": worst["slip_days"] if worst else 0,
            "items": rows}
