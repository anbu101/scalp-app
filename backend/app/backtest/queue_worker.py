# backend/app/backtest/queue_worker.py
from __future__ import annotations

import threading
import time
import uuid
from datetime import date

from app.event_bus.audit_logger import write_audit_log
from app.backtest.repo import backtest_queue_repo as q


class _QueueState:
    def __init__(self):
        self.lock = threading.Lock()
        self.thread: threading.Thread | None = None
        self.active = False
        self.cancel_all = False
        self.cancel_current = False
        self.current_job_id: str | None = None
        self.current_progress: dict | None = None
        self.started_at: float | None = None


STATE = _QueueState()


def _dispatch_run(*, strategy_id, underlying, df, dt, config, progress_cb, cancel_cb):
    """Mute audit logging for the whole replay, then delegate to the real
    dispatch. Muting at THIS single chokepoint silences every runner
    (V1/V3/V4/V5/HA/BB) WITHOUT editing any runner body.

    WHY: write_audit_log opens+closes the daily log file on EVERY call and the
    runners log per candle — that both slows multi-year runs (hundreds of
    thousands of file open/close cycles) AND pollutes TODAY's live audit log
    with mis-dated replay lines (the logger rotates on wall-clock date, not the
    simulated date). The mute flag defaults OFF and is restored on every exit
    path via the context manager, so LIVE logging is completely unaffected.

    Note: the [BACKTEST][QUEUE] orchestration lines live in _run_one, OUTSIDE
    this call, so job start/done/error auditing stays fully visible.
    """
    from app.event_bus.audit_logger import audit_muted
    with audit_muted():
        return _dispatch_run_impl(
            strategy_id=strategy_id, underlying=underlying, df=df, dt=dt,
            config=config, progress_cb=progress_cb, cancel_cb=cancel_cb,
        )


# ── PARITY_V1_20261030 ── the parity ledger replays ONE day on a temporary
# day pack (corpus spot + recorded chain). A ContextVar — not a module global —
# so only the parity call's own thread sees the pack; queued runs and the live
# app keep backtest.db.
import contextvars as _cv
DB_OVERRIDE: "_cv.ContextVar" = _cv.ContextVar("backtest_db_override", default=None)


RECORDED_MAX_DAYS = 120      # ── RECORDED_SOURCE_20261031 ── a recorded-data run copies its range into a pack


def _drop_partial_days(pack) -> list:
    """── RECORDED_SKIP_PARTIAL_20261031 ── days the recorder graded anything but
    'clean' held only part of the chain (5–54 % of contracts in mid-October):
    a backtest on them picks from whatever strikes happened to be recorded
    (31 Oct: all four strikes different on 16 Oct; shorts and wings on the
    same strike on 26 Oct). Their option rows are removed from the pack, so
    every runner skips those days (spot stays, for indicator warm-up)."""
    import sqlite3 as _sq
    from datetime import datetime as _dt, timedelta as _td, timezone as _tz
    try:
        from app.recorder import rec_db as _RD
        if not _RD.db_path().exists():
            return []
        c = _RD.connect()
        try:
            try:                                            # ── CHAIN_GAP_20261126 ── (DEF-077)
                from app.recorder import rec_pull as _RP
                _RP.regrade_chain_once(c)                   # a thin front-week chain is 'partial' too
            except Exception:
                pass
            bad = [r[0] for r in c.execute("SELECT day FROM day_status WHERE COALESCE(quality,'') <> 'clean' ORDER BY day")]
        finally:
            c.close()
    except Exception:
        return []
    if not bad:
        return []
    ist = _tz(_td(hours=5, minutes=30))
    p = _sq.connect(pack)
    try:
        for d in bad:
            y, mth, dd = (int(x) for x in d.split("-"))
            ds = int(_dt(y, mth, dd, tzinfo=ist).timestamp())
            p.execute("DELETE FROM backtest_candles_1m WHERE instrument_type IN ('CE','PE') AND ts>=? AND ts<?", (ds, ds + 86400))
        p.commit()
    finally:
        p.close()
    return bad


def _usable_blocks(pack, d0, d1, sessions) -> list:
    """── RECORDED_BLOCKS_20261031 ── [(start, end)] of consecutive NSE sessions in
    [d0, d1] whose option data is in the pack (after partial days were dropped)."""
    import sqlite3 as _sq
    from datetime import date as _date
    p = _sq.connect(pack)
    try:
        have = {r[0] for r in p.execute(
            "SELECT DISTINCT date(ts,'unixepoch','+5 hours','+30 minutes') FROM backtest_candles_1m "
            "WHERE instrument_type IN ('CE','PE')")}
    finally:
        p.close()
    days = [x for x in sessions if d0.isoformat() <= x <= d1.isoformat()]
    blocks, cur = [], []
    for x in days:
        if x in have:
            cur.append(x)
        elif cur:
            blocks.append(cur)
            cur = []
    if cur:
        blocks.append(cur)
    return [(_date.fromisoformat(b[0]), _date.fromisoformat(b[-1])) for b in blocks]


def _merge_block_results(results: list) -> dict:
    """Concatenate trades; add the additive summary numbers; recompute the win rate.
    Max drawdown is the worst block's (blocks are separate runs)."""
    base = dict(results[0])
    base["trades"] = [t for r in results for t in (r.get("trades") or [])]
    summ = dict(results[0].get("summary") or {})
    if len(results) > 1:
        for k in ("total_trades", "wins", "losses", "gross_pnl", "total_charges", "net_pnl", "ambiguous_fills"):
            if all(isinstance((r.get("summary") or {}).get(k), (int, float)) for r in results):
                summ[k] = round(sum((r.get("summary") or {}).get(k) for r in results), 2)
        dds = [(r.get("summary") or {}).get("max_drawdown") for r in results]
        if all(isinstance(x, (int, float)) for x in dds):
            summ["max_drawdown"] = max(dds)
        if summ.get("total_trades"):
            summ["win_rate"] = round(100.0 * (summ.get("wins") or 0) / summ["total_trades"], 2)
    base["summary"] = summ
    return base


def _dispatch_recorded(*, strategy_id, underlying, df, dt, config, progress_cb, cancel_cb):
    """── RECORDED_SOURCE_20261031 ── config data_source = "recorded": the run
    reads Dhan corpus ∪ recorder (the parity day pack, built for the whole
    range) with the real NSE calendar. Allowed only after a passed seam check,
    for NIFTY, ranges ≤ RECORDED_MAX_DAYS."""
    import os as _os
    from datetime import date as _date
    cfg = {k: v for k, v in (config or {}).items() if k != "data_source"}
    try:
        from app.recorder import rec_seam
        sc = rec_seam.last()
    except Exception:
        sc = None
    if not (sc and sc.get("ok")):
        return {"trades": [], "summary": {}, "aborted": True,
                "reason": "recorded data needs a passed seam check first (Backtest → Backfill → Run seam check)"}
    if str(underlying or "NIFTY").upper() != "NIFTY":
        return {"trades": [], "summary": {}, "aborted": True, "reason": "recorded data exists for NIFTY only"}
    d0 = df if isinstance(df, _date) else _date.fromisoformat(str(df)[:10])
    d1 = dt if isinstance(dt, _date) else _date.fromisoformat(str(dt)[:10])
    if (d1 - d0).days > RECORDED_MAX_DAYS:
        return {"trades": [], "summary": {}, "aborted": True,
                "reason": f"recorded-data runs are limited to {RECORDED_MAX_DAYS} days per run"}
    from app.parity.parity_core import build_pack, session_calendar
    from app.backtest.repo import trading_calendar as _TC
    pack, _info = build_pack(d1, d_from=d0)
    skipped = _drop_partial_days(pack)      # ── RECORDED_SKIP_PARTIAL_20261031 ──
    tok = DB_OVERRIDE.set(pack)
    ctok = _TC.CAL_OVERRIDE.set(session_calendar(d0, d1))
    try:
        # ── RECORDED_BLOCKS_20261031 ── a position must never be carried across
        # a skipped / missing day (31 Oct: Icarus's 22 Oct condor "closed" on
        # 28 Oct at 09:16 with expired legs at ₹0.05). The range is split into
        # blocks of consecutive sessions that hold option data; each block is
        # its own run (its runner closes what is open at the block's end, as at
        # any range end); trades are concatenated and the summary re-added.
        blocks = _usable_blocks(pack, d0, d1, session_calendar(d0, d1))
        if not blocks:
            return {"trades": [], "summary": {"recorded_skipped_days": [x for x in skipped if d0.isoformat() <= x <= d1.isoformat()]},
                    "aborted": True, "reason": "no clean recorded day with option data in this range"}
        results = []
        for b0, b1 in blocks:
            r = _dispatch_run_impl(strategy_id=strategy_id, underlying=underlying, df=b0, dt=b1, config=cfg,
                                   progress_cb=progress_cb, cancel_cb=cancel_cb)
            if isinstance(r, dict) and not r.get("aborted"):
                results.append(r)
        if not results:
            return {"trades": [], "summary": {}, "aborted": True, "reason": "every block was refused by the runner"}
        res = _merge_block_results(results)
        if isinstance(res.get("summary"), dict):
            res["summary"]["recorded_skipped_days"] = [x for x in skipped if d0.isoformat() <= x <= d1.isoformat()]
            res["summary"]["recorded_blocks"] = [[b0.isoformat(), b1.isoformat()] for b0, b1 in blocks]
        return res
    finally:
        _TC.CAL_OVERRIDE.reset(ctok)
        DB_OVERRIDE.reset(tok)
        try:
            _os.unlink(pack)
        except Exception:
            pass


def _dispatch_run_impl(*, strategy_id, underlying, df, dt, config, progress_cb, cancel_cb):
    from app.utils.app_paths import APP_HOME
    if str((config or {}).get("data_source") or "").lower() == "recorded" and DB_OVERRIDE.get() is None:
        return _dispatch_recorded(strategy_id=strategy_id, underlying=underlying, df=df, dt=dt, config=config,
                                  progress_cb=progress_cb, cancel_cb=cancel_cb)
    if isinstance(config, dict) and "data_source" in config:
        config = {k: v for k, v in config.items() if k != "data_source"}
    db = DB_OVERRIDE.get() or (APP_HOME / "backtest" / "backtest.db")

    if strategy_id in ("BB_V1", "BB_V2"):
        from app.backtest.bb.backtest_bb_runner import run_bb_backtest
        bb = run_bb_backtest(
            db_path=str(db), strategy_id=strategy_id,
            date_from=df, date_to=dt, config=(config or {}),
            progress_cb=progress_cb, cancel_cb=cancel_cb,
        )
        return {"run_id": str(uuid.uuid4()), "summary": bb["summary"],
                "config": (config or {}), "trades": bb["trades"],
                "strategy_id": strategy_id}

    if strategy_id == "SCALP_V3":
        from app.backtest.runner.backtest_hedge_runner import run_hedge_backtest
        return run_hedge_backtest(
            strategy_id=strategy_id, underlying=underlying,
            date_from=df, date_to=dt,
            config_override=config, progress_cb=progress_cb,
        )

    if strategy_id == "SCALP_V5":
        from app.backtest.scalpv5.backtest_scalpv5_runner import run_scalpv5_backtest
        v5 = run_scalpv5_backtest(
            db_path=str(db), strategy_id=strategy_id,
            underlying=underlying, date_from=df, date_to=dt,
            config_override=(config or {}), progress_cb=progress_cb,
            cancel_cb=cancel_cb,
        )
        return {"run_id": v5["run_id"], "summary": v5["summary"],
                "config": v5.get("config", (config or {})),
                "trades": v5["trades"], "strategy_id": strategy_id}

    if strategy_id == "HA_V1":
        from app.backtest.ha.backtest_ha_runner import run_ha_backtest
        ha = run_ha_backtest(
            db_path=str(db), strategy_id=strategy_id,
            underlying=underlying, date_from=df, date_to=dt,
            config_override=(config or {}), progress_cb=progress_cb,
            cancel_cb=cancel_cb,
        )
        return {"run_id": ha["run_id"], "summary": ha["summary"],
                "config": ha.get("config", (config or {})),
                "trades": ha["trades"], "strategy_id": strategy_id}

    # ── WICK_PST_V1_REMOVAL ── WICK_V1 / PST_V1 branches removed.
    # ── PST_REMOVAL_20260909 ── PST_SELL / PST_HEDGE retired (no runner). A stale
    # queued job must fail LOUDLY here rather than fall through to the
    # generic run_backtest at the bottom and replay as a SCALP run.
    if strategy_id in ("PST_SELL", "PST_HEDGE"):   # PST_REMOVAL_20260909
        raise ValueError(f"{strategy_id} retired (PST_REMOVAL_20260909) — no backtest runner")
    if strategy_id == "HA_SELL":   # HA_SELL_REMOVAL_20260922
        raise ValueError(f"{strategy_id} retired (HA_SELL_REMOVAL_20260922) — no backtest runner")

    if strategy_id == "TMA_V1":
        # ── TMA_V1 ── triple-EMA (5/13/89 @5m) spot-signal option buying;
        # independent C1/C2 condition slots, crossover + SL/TP + EOD exits.
        from app.backtest.tma.backtest_tma_runner import run_tma_backtest
        tma = run_tma_backtest(db_path=str(db), strategy_id=strategy_id, underlying=underlying,
                               date_from=df, date_to=dt, config_override=(config or {}),
                               progress_cb=progress_cb, cancel_cb=cancel_cb)
        return {"run_id": tma["run_id"], "summary": tma["summary"],
                "config": tma.get("config", (config or {})), "trades": tma["trades"],
                "strategy_id": strategy_id}

    if strategy_id == "TMA_V2":
        # ── TMA_V2 ── four-EMA STACK (13/55/89/144 @5m) spot signals;
        # option BUY (trend side) or SELL opposite + hedge (V1 SPREAD
        # mechanics); ONE slot; optional 13/89 crossover exit. Keep this
        # chain in sync with backtest_routes — two hand-maintained copies.
        from app.backtest.tma.backtest_tma_v2_runner import run_tma_v2_backtest
        tma2 = run_tma_v2_backtest(db_path=str(db), strategy_id=strategy_id, underlying=underlying,
                                   date_from=df, date_to=dt, config_override=(config or {}),
                                   progress_cb=progress_cb, cancel_cb=cancel_cb)
        return {"run_id": tma2["run_id"], "summary": tma2["summary"],
                "config": tma2.get("config", (config or {})), "trades": tma2["trades"],
                "strategy_id": strategy_id,
                # ── ABORT_REASON_PASSTHROUGH ── same contract as the IC arm
                "aborted": tma2.get("aborted"), "reason": tma2.get("reason")}

    if strategy_id == "TSG_V1":
        # ── TSG_V1 ── time strangle + hedges: 4 legs at a fixed entry time,
        # combined-MTM target OR EOD exit, no per-leg SL/TP. Keep this chain
        # in sync with backtest_routes — two hand-maintained copies.
        from app.backtest.tsg.backtest_tsg_runner import run_tsg_backtest
        tsg = run_tsg_backtest(db_path=str(db), strategy_id=strategy_id, underlying=underlying,
                               date_from=df, date_to=dt, config_override=(config or {}),
                               progress_cb=progress_cb, cancel_cb=cancel_cb)
        return {"run_id": tsg["run_id"], "summary": tsg["summary"],
                "config": tsg.get("config", (config or {})), "trades": tsg["trades"],
                "strategy_id": strategy_id,
                # ── ABORT_REASON_PASSTHROUGH ── same contract as the IC arm
                "aborted": tsg.get("aborted"), "reason": tsg.get("reason")}

    if strategy_id == "GC_V1":
        # ── GC_V1 ── first-candle breakout-retest with SL-flip re-entry
        # (spot signals @ selectable timeframe, option BUY/SELL execution).
        # Keep this chain in sync with backtest_routes — two hand-maintained
        # copies.
        from app.backtest.gc.backtest_gc_runner import run_gc_backtest
        gc = run_gc_backtest(db_path=str(db), strategy_id=strategy_id, underlying=underlying,
                             date_from=df, date_to=dt, config_override=(config or {}),
                             progress_cb=progress_cb, cancel_cb=cancel_cb)
        return {"run_id": gc["run_id"], "summary": gc["summary"],
                "config": gc.get("config", (config or {})), "trades": gc["trades"],
                "strategy_id": strategy_id,
                # ── ABORT_REASON_PASSTHROUGH ── same contract as the IC arm
                "aborted": gc.get("aborted"), "reason": gc.get("reason")}

    if strategy_id in ("IC_V1", "IC_V2"):
        # IC_V1: time-entry premium-defined iron condor (SELL body + BUY
        # wings), per-leg SL/TP, Move-To-Cost cross-leg rule, EOD square-off.
        # ── IC_V2 ── same runner, same engine: the CONFIG carries
        # exit_mode=NEXT_OPEN + adjust_on_sl, so one dispatch arm serves both
        # and an IC_V1 config still takes the legacy branch inside the runner.
        # WITHOUT this, IC_V2 fell through to backtest_runner.run_backtest and
        # died on its stale "Phase 1 supports SCALP_V1 only" guard — which is
        # also the generic fate of ANY future strategy_id added to the Run
        # path but not here. Keep this chain in sync with backtest_routes.
        from app.backtest.ic.backtest_ic_runner import run_ic_backtest
        ic = run_ic_backtest(db_path=str(db), strategy_id=strategy_id, underlying=underlying,
                             date_from=df, date_to=dt, config_override=(config or {}),
                             progress_cb=progress_cb, cancel_cb=cancel_cb)
        return {"run_id": ic["run_id"], "summary": ic["summary"],
                "config": ic.get("config", (config or {})), "trades": ic["trades"],
                "strategy_id": strategy_id,
                # ── ABORT_REASON_PASSTHROUGH ── _run_one's ABORTED_RUN_GUARD
                # reads these; the old repack dropped them, so a genuine abort
                # (uncovered range) surfaced as the generic fallback reason.
                "aborted": ic.get("aborted"), "reason": ic.get("reason")}

    if strategy_id == "IC_V3":
        # ── IC3_BACKTEST_20261205 ── IC_V3 ("Ionic"), backtest only: CE + PE
        # sold on the first 3 days after expiry, losers closed at 15:15 daily,
        # everything closed on expiry day. Keep in sync with backtest_routes.
        from app.backtest.ic3.backtest_ic3_runner import run_ic3_backtest
        ic3 = run_ic3_backtest(db_path=str(db), strategy_id=strategy_id, underlying=underlying,
                               date_from=df, date_to=dt, config_override=(config or {}),
                               progress_cb=progress_cb, cancel_cb=cancel_cb)
        return {"run_id": ic3["run_id"], "summary": ic3["summary"],
                "config": ic3.get("config", (config or {})), "trades": ic3["trades"],
                "strategy_id": strategy_id,
                "aborted": ic3.get("aborted"), "reason": ic3.get("reason")}

    if strategy_id == "EXS_V1":
        # ── EXS_BACKTEST_20261205 ── EXS_V1 ("Exodus"), backtest only: a credit
        # spread per weekly cycle chosen by the expiry-day candle colour (modes
        # A–E). Keep in sync with backtest_routes.
        from app.backtest.exs.backtest_exs_runner import run_exs_backtest
        exs = run_exs_backtest(db_path=str(db), strategy_id=strategy_id, underlying=underlying,
                               date_from=df, date_to=dt, config_override=(config or {}),
                               progress_cb=progress_cb, cancel_cb=cancel_cb)
        return {"run_id": exs["run_id"], "summary": exs["summary"],
                "config": exs.get("config", (config or {})), "trades": exs["trades"],
                "strategy_id": strategy_id,
                "aborted": exs.get("aborted"), "reason": exs.get("reason")}

    if strategy_id == "VAP_V1":
        # ── VAP_V1 ── anchored VWAP on the OPTION premium (5m signals);
        # BUY the signal side, or SELL the opposite side + same-side hedge.
        # Intraday only. Keep this chain in sync with backtest_routes — two
        # hand-maintained copies.
        from app.backtest.vap.backtest_vap_runner import run_vap_backtest
        vap = run_vap_backtest(db_path=str(db), strategy_id=strategy_id, underlying=underlying,
                               date_from=df, date_to=dt, config_override=(config or {}),
                               progress_cb=progress_cb, cancel_cb=cancel_cb)
        return {"run_id": vap["run_id"], "summary": vap["summary"],
                "config": vap.get("config", (config or {})), "trades": vap["trades"],
                "strategy_id": strategy_id,
                # ── ABORT_REASON_PASSTHROUGH ── same contract as the IC arm
                "aborted": vap.get("aborted"), "reason": vap.get("reason")}

    if strategy_id == "BRK_V1":
        # ── BRK_V1_20260830 ── 09:25 premium breakout scalp; option BUY only,
        # premium SL/TP, EOD square-off. Keep this chain in sync with
        # backtest_routes — two hand-maintained copies.
        from app.backtest.brk.backtest_brk_runner import run_brk_backtest
        brk = run_brk_backtest(db_path=str(db), strategy_id=strategy_id,
                               underlying=underlying, date_from=df, date_to=dt,
                               config_override=(config or {}),
                               progress_cb=progress_cb, cancel_cb=cancel_cb)
        return {"run_id": brk["run_id"], "summary": brk["summary"],
                "config": brk.get("config", (config or {})), "trades": brk["trades"],
                "strategy_id": strategy_id,
                # ── ABORT_REASON_PASSTHROUGH ── same contract as the IC arm
                "aborted": brk.get("aborted"), "reason": brk.get("reason")}

    if strategy_id == "STFC_V1":
        # ── STFC_OPT_20260913 ── SuperTrend flip-confirm on index SPOT with
        # ATM±offset weekly option BUY execution and premium exits. Keep this
        # chain in sync with backtest_routes — two hand-maintained copies.
        from app.backtest.stfc.backtest_stfc_runner import run_stfc_backtest
        stf = run_stfc_backtest(db_path=str(db), strategy_id=strategy_id,
                                underlying=underlying, date_from=df, date_to=dt,
                                config_override=(config or {}),
                                progress_cb=progress_cb, cancel_cb=cancel_cb)
        return {"run_id": stf["run_id"], "summary": stf["summary"],
                "config": stf.get("config", (config or {})), "trades": stf["trades"],
                "strategy_id": strategy_id,
                # ── ABORT_REASON_PASSTHROUGH ── same contract as the IC arm
                "aborted": stf.get("aborted"), "reason": stf.get("reason")}

    if strategy_id == "EMC_V1":
        # ── EMC_V1_20261011 ── spot EMA(9/21) cross → option EMA(9/21) trigger,
        # premium SL/TP. Keep this chain in sync with backtest_routes — two
        # hand-maintained copies.
        from app.backtest.emc.backtest_emc_runner import run_emc_backtest
        emc = run_emc_backtest(db_path=str(db), strategy_id=strategy_id,
                               underlying=underlying, date_from=df, date_to=dt,
                               config_override=(config or {}),
                               progress_cb=progress_cb, cancel_cb=cancel_cb)
        return {"run_id": emc["run_id"], "summary": emc["summary"],
                "config": emc.get("config", (config or {})), "trades": emc["trades"],
                "strategy_id": strategy_id,
                # ── ABORT_REASON_PASSTHROUGH ── same contract as the IC arm
                "aborted": emc.get("aborted"), "reason": emc.get("reason")}

    if strategy_id == "FVG_V1":
        # ── FVG_V1_20260916 ── Fair Value Gap / Inverse-FVG retest on NIFTY
        # SPOT with ATM weekly CE BUY, structural spot stop, timed exit. Keep
        # this chain in sync with backtest_routes — two hand-maintained copies.
        from app.backtest.fvg.backtest_fvg_runner import run_fvg_backtest
        fvg = run_fvg_backtest(db_path=str(db), strategy_id=strategy_id,
                               underlying=underlying, date_from=df, date_to=dt,
                               config_override=(config or {}),
                               progress_cb=progress_cb, cancel_cb=cancel_cb)
        return {"run_id": fvg["run_id"], "summary": fvg["summary"],
                "config": fvg.get("config", (config or {})), "trades": fvg["trades"],
                "strategy_id": strategy_id,
                # ── ABORT_REASON_PASSTHROUGH ── same contract as the IC arm
                "aborted": fvg.get("aborted"), "reason": fvg.get("reason")}

    if strategy_id == "ORB_V1":
        # ── ORB_V1_20260903 ── "Outrider" static opening-range breakout on
        # index SPOT: intrabar touch of the ORB high/low (CBO trigger
        # conventions) buys the CONTINUATION side's weekly option at the
        # next 1m open; CBO premium target + spot-level stop (range or
        # points) + optional additive premium stop; per-side re-arm only
        # after a tf close back inside. Keep this chain in sync with
        # backtest_routes — two hand-maintained copies.
        from app.backtest.orb.backtest_orb_runner import run_orb_backtest
        orb = run_orb_backtest(db_path=str(db), strategy_id=strategy_id,
                               underlying=underlying, date_from=df, date_to=dt,
                               config_override=(config or {}),
                               progress_cb=progress_cb, cancel_cb=cancel_cb)
        return {"run_id": orb["run_id"], "summary": orb["summary"],
                "config": orb.get("config", (config or {})), "trades": orb["trades"],
                "strategy_id": strategy_id,
                # ── ABORT_REASON_PASSTHROUGH ── same contract as the IC arm
                "aborted": orb.get("aborted"), "reason": orb.get("reason")}

    if strategy_id == "ORV_V1":
        # ── ORV_V1_20260903 ── "Orbit" ORB-Reversal on index SPOT: opening-range
        # + ATR% day filter; a breakout close arms a side, a reversal candle
        # (hammer / shooting star / engulfing) BUYS the nearest-below-premium
        # weekly option at the next bar's open; SPOT-level SL/TP, EOD
        # square-off, max 2 trades/day. Keep this chain in sync with
        # backtest_routes — two hand-maintained copies.
        from app.backtest.orv.backtest_orv_runner import run_orv_backtest
        orv = run_orv_backtest(db_path=str(db), strategy_id=strategy_id,
                               underlying=underlying, date_from=df, date_to=dt,
                               config_override=(config or {}),
                               progress_cb=progress_cb, cancel_cb=cancel_cb)
        return {"run_id": orv["run_id"], "summary": orv["summary"],
                "config": orv.get("config", (config or {})), "trades": orv["trades"],
                "strategy_id": strategy_id,
                # ── ABORT_REASON_PASSTHROUGH ── same contract as the IC arm
                "aborted": orv.get("aborted"), "reason": orv.get("reason")}

    if strategy_id == "CBO_V1":
        # ── CBO_V1_INIT_20260829 ── previous-candle breakout on index SPOT; option
        # BUY or SELL, spot-level SL and premium TP, daily MTM caps.
        # Keep this chain in sync with backtest_routes — two
        # hand-maintained copies.
        from app.backtest.cbo.backtest_cbo_runner import run_cbo_backtest
        cbo = run_cbo_backtest(db_path=str(db), strategy_id=strategy_id,
                               underlying=underlying, date_from=df, date_to=dt,
                               config_override=(config or {}),
                               progress_cb=progress_cb, cancel_cb=cancel_cb)
        return {"run_id": cbo["run_id"], "summary": cbo["summary"],
                "config": cbo.get("config", (config or {})), "trades": cbo["trades"],
                "strategy_id": strategy_id,
                # ── ABORT_REASON_PASSTHROUGH ── same contract as the IC arm
                "aborted": cbo.get("aborted"), "reason": cbo.get("reason")}

    if strategy_id == "VET_V1":
        # ── VET_V1 ── dual-EMA trend follower with an SMA±ATR regime
        # filter on SPOT (5m/15m), option BUYING on weeklies (index) or
        # monthlies (stock). Positions CARRY OVERNIGHT by default; EOD
        # square / SL / TP are optional overlays. Keep this chain in sync
        # with backtest_routes — two hand-maintained copies.
        from app.backtest.vet.backtest_vet_runner import run_vet_backtest
        vet = run_vet_backtest(db_path=str(db), strategy_id=strategy_id, underlying=underlying,
                               date_from=df, date_to=dt, config_override=(config or {}),
                               progress_cb=progress_cb, cancel_cb=cancel_cb)
        return {"run_id": vet["run_id"], "summary": vet["summary"],
                "config": vet.get("config", (config or {})), "trades": vet["trades"],
                "strategy_id": strategy_id,
                # ── ABORT_REASON_PASSTHROUGH ── same contract as the IC arm
                "aborted": vet.get("aborted"), "reason": vet.get("reason")}

    from app.backtest.runner.backtest_runner import run_backtest
    return run_backtest(
        strategy_id=strategy_id, underlying=underlying,
        date_from=df, date_to=dt,
        config_override=config, progress_cb=progress_cb,
    )


def _run_one(job: dict):
    from app.backtest.repo.backtest_repo import persist_run, mark_run_error

    job_id = job["job_id"]
    cfg = job["config"]
    strat = job["strategy_id"]
    underlying = job["underlying"]
    d_from = date.fromisoformat(job["date_from"])
    d_to = date.fromisoformat(job["date_to"])

    q.mark_running(job_id)
    STATE.current_job_id = job_id
    STATE.current_progress = {"day": 0, "total_days": 0}

    def _progress(p):
        STATE.current_progress = p

    def _cancelled():
        return STATE.cancel_current or STATE.cancel_all

    meta = {
        "strategy_id": strat, "underlying": underlying,
        "date_from": job["date_from"], "date_to": job["date_to"],
        "config": cfg, "created_at": int(time.time()),
    }

    try:
        result = _dispatch_run(
            strategy_id=strat, underlying=underlying, df=d_from, dt=d_to,
            config=cfg, progress_cb=_progress, cancel_cb=_cancelled,
        )
        result["meta"] = meta
        if STATE.cancel_current or STATE.cancel_all:
            run_id = result.get("run_id") or str(uuid.uuid4())
            mark_run_error(run_id, "cancelled", meta)
            q.mark_error(job_id, "cancelled")
            write_audit_log(f"[BACKTEST][QUEUE] job {job_id[:8]} cancelled")
        # ── ABORTED_RUN_GUARD (queue) BEGIN ── same contract as backtest_routes:
        # runners return {run_id: None, aborted: True, reason} when the corpus
        # has no data for the range. Never persist that shape — it mints a
        # NULL-run_id ghost in backtest_runs (all-zero row, undeletable from
        # the UI) and result["run_id"][:8] below would raise on None AFTER the
        # ghost landed. The queue JOB goes to error with the human-readable
        # reason so the Queue tab shows exactly which staged job hit an
        # uncovered range and why; the rest of the queue continues.
        elif result.get("aborted") or not result.get("run_id"):
            reason = result.get("reason") or "aborted: no data for the requested range"
            write_audit_log(f"[BACKTEST][QUEUE] job {job_id[:8]} aborted — {reason}")
            q.mark_error(job_id, reason)
        # ── ABORTED_RUN_GUARD (queue) END ──
        else:
            persist_run(result)
            q.mark_done(job_id, result["run_id"])
            write_audit_log(f"[BACKTEST][QUEUE] job {job_id[:8]} done -> run {result['run_id'][:8]}")
    except Exception as e:
        import traceback
        write_audit_log(f"[BACKTEST][QUEUE][ERROR] job {job_id[:8]}: {e!r}\n{traceback.format_exc()}")
        try:
            mark_run_error(str(uuid.uuid4()), str(e), meta)
        except Exception:
            pass
        q.mark_error(job_id, str(e))
    finally:
        STATE.current_job_id = None
        STATE.current_progress = None
        STATE.cancel_current = False
        try:
            from app.config.strategy_loader import clear_backtest_config_override
            clear_backtest_config_override()
        except Exception:
            pass


def _worker_loop():
    write_audit_log("[BACKTEST][QUEUE] worker started")
    STATE.active = True
    STATE.started_at = time.time()
    try:
        while True:
            if STATE.cancel_all:
                n = q.cancel_all_pending()
                write_audit_log(f"[BACKTEST][QUEUE] cancel_all - {n} pending cancelled")
                break
            job = q.next_pending()
            if not job:
                break
            _run_one(job)
    finally:
        STATE.active = False
        STATE.cancel_all = False
        STATE.cancel_current = False
        STATE.current_job_id = None
        write_audit_log("[BACKTEST][QUEUE] worker stopped")


def start_queue() -> bool:
    with STATE.lock:
        if STATE.active:
            return False
        STATE.cancel_all = False
        STATE.cancel_current = False
        STATE.thread = threading.Thread(target=_worker_loop, daemon=True,
                                        name="backtest-queue-worker")
        STATE.thread.start()
        return True


def cancel_current_job():
    STATE.cancel_current = True


def cancel_queue():
    if STATE.active:
        STATE.cancel_all = True
        STATE.cancel_current = True
    else:
        n = q.cancel_all_pending()
        write_audit_log(f"[BACKTEST][QUEUE] cancel_queue (idle) - {n} pending cancelled")


def status() -> dict:
    return {
        "active": STATE.active,
        "current_job_id": STATE.current_job_id,
        "progress": STATE.current_progress,
        "cancelling": STATE.cancel_all or STATE.cancel_current,
        "jobs": q.list_jobs(),
    }


def resume_on_startup():
    STATE.cancel_all = False
    STATE.cancel_current = False
    n = q.reset_orphaned_running()
    if n:
        write_audit_log(f"[BACKTEST][QUEUE] reset {n} orphaned running job(s) to pending")