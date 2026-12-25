# backend/app/execution/margin_check.py
#
# ── MARGIN_CHECK_20261224 ── (TD-341) can the account afford the WHOLE basket?
# Asked once, before the first order of a new LIVE position, by Velvet, Tigris
# and Tigris 2 (Icarus, Icefield and Timberwolf have their own check). Without
# it a shortfall showed in the middle of the basket: some legs bought, one
# rejected, everything sold again at a loss.
#
# The rule is Icarus's: only a shortfall the broker CONFIRMS refuses the entry
# (required + 5 % headroom > available). An error, an answer without numbers or
# no answer in time → the entry goes on, exactly as before this check.
#
# What is different here:
#   * the broker gets LIMIT_S seconds in all, because a timed entry waits for it;
#   * margin from pledged holdings counts. It is not in the live cash balance
#     Icarus compares with, only in the broker's own free margin ("net");
#   * a shortfall is looked at twice: on a flip our closing order was filled a
#     moment ago and may not be in the balance yet.
from __future__ import annotations

import threading
import time
from typing import Callable, List, Optional

FENCE = "MARGIN_CHECK_20261224"
LIMIT_S = 2.0             # the longest an entry waits, both looks together
SECOND_LOOK_S = 0.5       # pause before the second look


def _ask(executor, basket: List[dict], limit_s: float) -> dict:
    """The broker's answer. Raises on an error, a useless answer or none in time
    (the call itself then ends in the background, on the connection's timeout)."""
    box: dict = {}

    def run():
        try:
            box["res"] = executor.get_basket_margin(basket)
        except Exception as e:
            box["err"] = e
    t = threading.Thread(target=run, name="margin-check", daemon=True)
    t.start()
    t.join(max(0.0, limit_s))
    if "err" in box:
        raise box["err"]
    if "res" not in box:
        raise TimeoutError("no answer in time")
    if not isinstance(box["res"], dict):
        raise ValueError(f"no usable answer ({type(box['res']).__name__})")
    return box["res"]


def shortfall(executor, basket: List[dict], cfg: dict, *, tag: str,
              log: Callable[[str], None]) -> Optional[str]:
    """None = go on with the entry. A text with the three numbers = the broker
    confirms the basket is not affordable, send nothing. Never raises.
    basket: [{"symbol", "qty", "transaction_type"}], every leg of the position."""
    cfg = cfg or {}
    if not cfg.get("margin_guard", False):            # OFF until it is switched on in Settings
        return None
    try:
        buf = max(0.0, float(cfg.get("margin_buffer_pct", 5) or 0.0))
    except (TypeError, ValueError):
        buf = 5.0
    t0 = time.monotonic()

    def left() -> float:
        return LIMIT_S - (time.monotonic() - t0)
    short = nums = ""
    for look in (1, 2):
        if look == 2:
            if left() <= SECOND_LOOK_S:
                break
            time.sleep(SECOND_LOOK_S)
        try:
            res = _ask(executor, basket, left())
            required = float(res.get("required") or 0.0)
            available = max(float(res.get("available") or 0.0), float(res.get("net") or 0.0))
            if not available > 0:
                raise ValueError(f"no free balance in the answer: required={required:.0f} available={available:.0f}")
        except Exception as e:
            if look == 2:
                break                            # the first answer stands
            log(f"{tag}[MARGIN][ERR] {e!r} — the entry goes on without the check (fail open)")
            return None
        need = required * (1.0 + buf / 100.0)
        nums = f"required={required:.0f} +{buf:g}% headroom={need:.0f} available={available:.0f}"
        if not (required > 0 and need > available):
            log(f"{tag}[MARGIN][OK] {nums} ({time.monotonic() - t0:.2f}s)")
            return None
        short = f"required ₹{required:,.0f} + {buf:g}% headroom = ₹{need:,.0f}, available ₹{available:,.0f}"
    log(f"{tag}[MARGIN][BLOCK] {nums} ({time.monotonic() - t0:.2f}s)")
    return short
