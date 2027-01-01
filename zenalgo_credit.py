"""One external PAPER cash flow, never a trade or a reset."""
from math import isfinite
import zenalgo_config as C

KEY = "paper_credit_20270101"
LEDGER = "bzu-paper-20261229-01"


def credited(state):
    if KEY not in state:
        return 0.
    r = state[KEY]
    if (not isinstance(r, dict) or state.get("ledger") != LEDGER or
            r.get("ledger") != LEDGER or r.get("target") != 100 or
            type(r.get("at")) is not int or r["at"] <= 0 or
            any(type(r.get(k)) not in (float, int) or not isfinite(r[k])
                for k in ("before", "amount")) or
            r["amount"] != max(0., 100. - r["before"])):
        raise ValueError("invalid PAPER cash flow")
    return r["amount"]


def reconcile(state, now, balance):
    if KEY in state:
        credited(state)
        return
    if (state.get("mode") != "PAPER" or state.get("ledger") != LEDGER or
            state.get("start") != C.START or state["updated"] < 1798783975 or
            now <= state["updated"] or not isfinite(balance)):
        raise ValueError("unexpected PAPER credit context")
    # Consume the request even when no credit is needed. Never withdraw.
    state[KEY] = dict(ledger=LEDGER, before=balance, target=100.,
                      amount=max(0., 100. - balance), at=now)
    credited(state)
