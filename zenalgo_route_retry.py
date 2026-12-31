"""Opt-in retry of strictly newer native alternatives after a used top plan."""
import os

FLAG = "MOON_USED_ROUTE_RETRY"

def newer_alternatives(row, used, trigger, *, enabled=None):
    """None = legacy path, [] = retry requested but no causally newer alternative."""
    if enabled is None:
        enabled = os.getenv(FLAG, "false").lower() == "true"
    if not enabled or row.get("setup_bar", trigger) != used:
        return None
    if (type(used) is not int or type(trigger) is not int or
            type(row.get('setup_bar',trigger)) is not int or
            type(row.get("side")) is not int or row["side"] not in (1, -1)):
        return []
    # Last-used timestamp does not prove older timestamps unused. No future setups.
    return [
        a for a in row.get("alternatives", [])
        if type(a.get("side")) is int and a["side"] == row["side"]
        and type(a.get("setup_bar")) is int
        and used < a["setup_bar"] <= trigger
    ]
