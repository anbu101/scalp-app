# backend/app/config/live_change.py
"""
── LIVE_CONFIRM_20261224 ── (TD-340) The server's half of "ask before more real money is at risk":
  lots_problem()     why a save's lots are refused, "" when they are fine. Only a number the save CHANGES is judged, so
                     a file saved before this rule keeps working whatever it holds.
  log_live_change()  one audit line when a save changes a strategy's mode or lots: old → new, and from which screen.

The question itself is the app's (frontend/src/components/LiveConfirm.jsx, same rules in liveConfirmRules.js): a save
needs no confirmation flag here, so an older app page, Telegram and Fleet Support save as before.
"""
from app.config.lots_whitelist import LOTS_PATHS
from app.event_bus.audit_logger import write_audit_log

MODE_KEY = "trade_execution_mode"
DTE_KEY = "dte_lot_mult"      # days to expiry → lots multiplier
MAX_LOTS = 999                # the Setup screen's ceiling for a licence without its own


def _get(cfg, dotted):
    for seg in dotted.split("."):
        try:
            cfg = cfg[int(seg)] if isinstance(cfg, list) else cfg[seg]
        except (KeyError, IndexError, TypeError, ValueError):
            return None
    return cfg


def zero_ok(path: str) -> bool:
    """0 lots means something: a condor leg switched off, or an expiry day that uses the normal lots. Anywhere else it
    is not a size: some engines then trade a default of their own, others nothing at all."""
    return path == "expiry_lots" or path.startswith(("legs.", "adjust."))


def lots_problem(strategy_id: str, before: dict, after: dict) -> str:
    for p in LOTS_PATHS.get(strategy_id, []):
        v = _get(after, p)
        if v is None or v == _get(before, p) or (v == "" and zero_ok(p)):   # None = not sent
            continue
        try:
            n = float(v)
        except (TypeError, ValueError):
            return "Lots must be a whole number."
        if isinstance(v, bool) or not n.is_integer():
            return "Lots must be a whole number."
        if n < (0 if zero_ok(p) else 1):
            return "Lots must be 1 or more."
        if n > MAX_LOTS:
            return f"Lots must be {MAX_LOTS} or fewer."
    return ""


def log_live_change(strategy_id: str, before: dict, after: dict, source: str, request=None) -> None:
    """Never raises: the settings are already saved when this runs."""
    try:
        pairs = [(p, _get(before, p), _get(after, p)) for p in [MODE_KEY, *LOTS_PATHS.get(strategy_id, []), DTE_KEY]]
        changed = [f"{'mode' if p == MODE_KEY else p} {old} → {new}" for p, old, new in pairs if old != new]
        if changed:
            host = getattr(getattr(request, "client", None), "host", None)
            write_audit_log(f"[SETTINGS][{strategy_id}] mode/lots changed: {', '.join(changed)}, from {source}"
                            + (f" at {host}" if host else ""))
    except Exception:
        pass
