# backend/app/trust/trust_replay.py
#
# ── TRUST_BRIDGE_20261217 ── (TD-277, phase P2 of the backtest-trust design TD-273)
# The replay side of the bridge: what the backtest runner would have traded over a window of sessions, at the
# settings each session really ran with, on this machine's own data (corpus + recorder). It uses the parity
# module's day pack, settings translation and session calendar, and calls the same runner entry parity does;
# it keeps the runner's own gross / charges / net per leg, which parity's matcher does not need.
#
# One replay per distinct settings; a leg is taken from the replay whose settings were in force on the day it
# was ENTERED (parity's DEF-126 rule). A session with no settings keeps the previous session's.
# Read-only for the app's data; the temporary pack is removed when the replay ends.
from __future__ import annotations

import json
import os
import time
from datetime import date, datetime, timedelta, timezone
from typing import Dict, List, Optional

FENCE = "TRUST_BRIDGE_20261217"
IST = timezone(timedelta(hours=5, minutes=30))
EXTRA = ("condition", "expiry", "sl", "tp", "wing")      # ── TRUST_PARITY_20261217 ── + the folded wing


def with_lots(sid: str, cfg: dict, lots: Optional[int]) -> dict:
    """The settings (LIVE shape) at `lots` lots; the paper twin's own size is dropped,
    and so is the margin check: no backtest reads it (MARGIN_CHECK_20261224)."""
    out = json.loads(json.dumps(cfg or {}))
    # ── MARGIN_CHECK_20261224 ── (TD-341) a new key in a default must not make the days traded before
    # the update look like "other settings than the Edition's", nor replay them a second time
    out.pop("margin_guard", None)
    out.pop("margin_buffer_pct", None)
    if not lots:
        return out
    lots = int(lots)
    if sid in ("TMA_V1", "TMA_V2"):
        s1 = out.setdefault("s1", {})
        for leg in ("main", "hedge"):
            s1.setdefault(leg, {})["lots"] = lots
    elif sid == "VET_V1":
        out.setdefault("quantity", {})["lots"] = lots
        out["lots"] = lots
    elif sid in ("IC_V1", "IC_V2", "IC_V4", "TSG_V1", "TSG_V2"):
        for leg in out.get("legs") or []:
            leg["lots"] = lots
        for v in (out.get("adjust") or {}).values():
            if isinstance(v, dict) and "lots" in v:
                v["lots"] = lots
        if sid.startswith("TSG"):
            out["lots"] = lots
    else:
        out["lots"] = lots
    out.pop("paper_lots", None)
    return out


def _run(PC, sid: str, d_from: date, d_to: date, pack: str, rcfg: dict) -> dict:
    """One runner call over d_from..d_to on the pack (as parity_core.replay does), legs with the runner's money."""
    from app.backtest import queue_worker as QW
    from app.backtest.repo import trading_calendar as TC
    tok = QW.DB_OVERRIDE.set(pack)
    ctok = TC.CAL_OVERRIDE.set(PC.session_calendar(d_from, d_to))
    try:
        res = QW._dispatch_run(strategy_id=sid, underlying="NIFTY", df=d_from, dt=d_to, config=rcfg,
                               progress_cb=lambda *a, **k: None, cancel_cb=lambda: False) or {}
    finally:
        TC.CAL_OVERRIDE.reset(ctok)
        QW.DB_OVERRIDE.reset(tok)
    legs = []
    for t in res.get("trades") or []:
        b = PC.norm_bt(t)
        b.update({k: PC._g(t, k) for k in EXTRA})
        b.update({"gross": PC._g(t, "pnl", "gross"), "charges": PC._g(t, "charges"),
                  "net": PC._g(t, "net_pnl", "net"), "direction_raw": PC._g(t, "direction", "side")})
        legs.append(b)
    summ = res.get("summary") or {}
    return {"legs": legs, "aborted": (str(res.get("reason") or "aborted") if res.get("aborted") else None),
            "skip_notes": PC.skip_notes(summ)}


def replay_window(sid: str, d1: date, d2: date, cfg_by_day: Dict[str, dict], lots: Optional[int] = 1,
                  main_path=None) -> dict:
    """Replay legs of `sid` over d1..d2 at each session's settings ({ISO day: LIVE-shaped settings}).
    -> {"strategy_id", "from", "to", "legs", "variants", "day_variant", "notes", "pack", "took_s"}"""
    from app.parity import parity_core as PC
    t0 = time.time()
    sessions = [x for x in PC.session_calendar(d1, d2) if d1.isoformat() <= x <= d2.isoformat()]
    keys: List[str] = []
    cfgs: List[dict] = []
    day_var: Dict[str, int] = {}
    notes: List[str] = []
    cur = None
    for iso in sessions:
        cur = cfg_by_day.get(iso, cur)
        if cur is None:
            continue
        c = with_lots(sid, cur, lots)
        k = json.dumps(c, sort_keys=True, default=str)
        if k not in keys:
            keys.append(k)
            cfgs.append(c)
        day_var[iso] = keys.index(k)
    out = {"strategy_id": sid, "from": d1.isoformat(), "to": d2.isoformat(), "legs": [], "variants": len(cfgs),
           "day_variant": day_var, "notes": notes, "pack": {}, "took_s": 0.0}
    if not cfgs:
        notes.append(f"{sid}: no settings for any session of {d1}..{d2}; not replayed")
        return out
    pack, pinfo = PC.build_pack(d2, main_path, d_from=d1)
    try:
        special = [x for x in pinfo.get("special_days") or [] if d1.isoformat() <= x <= d2.isoformat()]
        if pinfo.get("special_days") and sid not in PC.HISTORY_ONLY_SIDS:
            PC._drop_special_spot(pack, pinfo["special_days"])
        for i, cfg in enumerate(cfgs):
            rcfg, n = PC.to_runner_config(sid, cfg, d1)
            if special and sid in PC.HISTORY_ONLY_SIDS:
                rcfg = dict(rcfg, history_only_days=special)
            run = _run(PC, sid, d1, d2, pack, rcfg)
            notes.extend(x for x in n if x not in notes)
            if run["aborted"]:
                notes.append(f"{sid}: replay {i + 1} of {len(cfgs)} stopped: {run['aborted']}")
            for b in run["legs"]:
                iso = datetime.fromtimestamp(int(b["entry_ts"]), IST).date().isoformat()
                if day_var.get(iso) == i:
                    out["legs"].append(b)
    finally:
        try:
            os.unlink(pack)
        except OSError:
            pass
    out["legs"].sort(key=lambda b: int(b.get("entry_ts") or 0))
    out["pack"] = {k: pinfo.get(k) for k in ("special_days", "opt_days", "source") if k in pinfo}
    out["took_s"] = round(time.time() - t0, 1)
    return out


def to_core_legs(res: dict) -> List[dict]:
    """Replay legs in trust_core's shape (IST wall times). Synthetic contracts never pair and are dropped."""
    out = []
    sid = res["strategy_id"]
    for lg in res.get("legs") or []:
        if lg.get("synthetic") or str(lg.get("symbol", "")).upper().startswith("SYN"):
            continue
        ent = datetime.fromtimestamp(int(lg["entry_ts"]), IST).replace(tzinfo=None)
        ext = datetime.fromtimestamp(int(lg["exit_ts"]), IST).replace(tzinfo=None) if lg.get("exit_ts") else None
        side = str(lg.get("side") or lg.get("direction_raw") or "").upper()

        def num(v):
            try:
                return float(v) if v not in (None, "") else None
            except (TypeError, ValueError):
                return None
        out.append({"strategy": sid, "symbol": str(lg["symbol"]).upper(),
                    "direction": "SHORT" if side == "SELL" else "LONG", "qty": int(lg.get("qty") or 65),
                    "entry_px": float(lg["entry"]), "exit_px": float(lg["exit"]) if lg.get("exit") is not None else None,
                    "entry_dt": ent, "exit_dt": ext, "reason": str(lg.get("reason") or "").upper(),
                    "gross": num(lg.get("gross")), "charges": num(lg.get("charges")),
                    "condition": lg.get("condition") or ""})
    return out
