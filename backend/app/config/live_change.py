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
    return ember_problem(before, after) if strategy_id == "EMC_V1" else ""


# ── EMBER_F_20270101 ── (TD-438) what else Ember's Settings can change: its mode, five ways in, Sensex's expiry day, the units in a lot, days × lots
EMBER_SWITCHES = {"sensex_expiry_on": "Sensex on its expiry day", "pause_on": "Pause", "trend_on": "Trend", "turn_on": "Turn", "trap_on": "Trap", "morning_on": "Morning put"}
EMBER_UNITS = {"lot_size_n": "NIFTY", "lot_size_s": "Sensex"}


def ember_problem(before: dict, after: dict) -> str:
    """Why one of those is refused, "" when they are fine; as in lots_problem only what the save changes is judged."""
    from app.backtest.engine.dte_lots import parse_dte_lot_mult
    new = {k: v for k, v in after.items() if k not in before or type(v) is not type(before[k]) or v != before[k]}
    if new.get(MODE_KEY, "OFF") not in ("OFF", "PAPER", "LIVE", "PAPER_LIVE"):
        return "The mode is OFF, PAPER or LIVE."
    for k, name in EMBER_SWITCHES.items():
        if not isinstance(new.get(k, True), bool):
            return f"{name} must be on or off."
    for k, name in EMBER_UNITS.items():
        v = new.get(k, 0)
        if isinstance(v, bool) or not isinstance(v, (int, float)) or v < 0 or v % 1:
            return f"Units in a {name} lot must be a whole number, 0 = the contract's own lot."
    days = new.get(DTE_KEY, {})
    if not isinstance(days, dict) or len(parse_dte_lot_mult(days)) != len(days) or any(float(v) < 0 for v in days.values()):
        return "DTE × lots must be like 0:2, 3:0 (trading days to expiry : times the lots, 0 = no trades that day)."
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
