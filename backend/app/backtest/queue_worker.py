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


# ── DHAN_RECORDED_SPAN_20261212 ── no day cap: a recorded run's pack copy is ~9.5k option rows a day (a year ≈ 2.4M rows, seconds)
# (RECORDED_MAX_DAYS = 120 until then — RECORDED_SOURCE_20261031)


# ── RECORDED_PACK_FAST_20261212 ── the pack is NIFTY only and indexed on
# (underlying, instrument_type, ts); a query without underlying scans the whole
# pack (1.1 GB for Sep–Dec 2026: 16 s per skipped day, 30 s per DISTINCT-date pass,
# ~5 minutes before the first recorded block ran). Every pack query names it.
_OPT_DAY = ("SELECT 1 FROM backtest_candles_1m WHERE underlying='NIFTY' AND instrument_type IN ('CE','PE') "
            "AND ts>=? AND ts<? LIMIT 1")


def _ist_day_start(d_iso: str) -> int:
    from datetime import datetime as _dt, timedelta as _td, timezone as _tz
    y, m, d = (int(x) for x in str(d_iso)[:10].split("-"))
    return int(_dt(y, m, d, tzinfo=_tz(_td(hours=5, minutes=30))).timestamp())


def _has_options(p, d_iso: str) -> bool:
    ds = _ist_day_start(d_iso)
    return p.execute(_OPT_DAY, (ds, ds + 86400)).fetchone() is not None


def _partial_days(conns, d_to=None) -> list:
    """── RECORDED_SKIP_PARTIAL_20261031 ── days the recorder graded anything but
    'clean' held only part of the chain (5–54 % of contracts in mid-October):
    a backtest on them picks from whatever strikes happened to be recorded
    (31 Oct: all four strikes different on 16 Oct; shorts and wings on the
    same strike on 26 Oct). Their option rows are left out of the pack, so
    every runner skips those days (spot stays, for indicator warm-up).
    `conns`: connections holding backtest_candles_1m that are probed for
    never-graded post-cutover days with option rows (DEF-155)."""
    from datetime import date as _date, timedelta as _td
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
            graded = {r[0] for r in c.execute("SELECT day FROM day_status")}
        finally:
            c.close()
    except Exception:
        return []
    # ── CAPTURE_IMPORT_20261212 ── (DEF-155) a post-cutover day with option rows but no
    # day_status was never graded (14 Oct 2026: one replay-filled contract) and was traded
    # as if whole; it is partial too.
    # ── RECORDED_PACK_FAST_20261212 ── one indexed probe per calendar day instead of a DISTINCT scan
    for p in conns:
        # ── COMPACT_EDGES_20261225 ── one index step in either format (36 s each through the compact view)
        from app.backtest.util import compact_store as _cs
        _last = max([t for t in (_cs.edge_ts(p, "MAX", "NIFTY", k) for k in ("CE", "PE")) if t is not None] or [0])
        if d_to is not None:
            _last = min(_last, _ist_day_start(_date.fromisoformat(str(d_to)[:10]).isoformat()))
        _x = _RD.CUTOVER
        while _ist_day_start(_x.isoformat()) <= _last:
            if _x.isoformat() not in graded and _has_options(p, _x.isoformat()):
                bad.append(_x.isoformat())
            _x += _td(days=1)
    return sorted(set(bad))


def _source_partial_days(d_to, dhan_out=None, d_from=None) -> list:
    """── RECORDED_PACK_COPY_20261212 ── (DEF-161) the partial days, read before the
    pack is built (from the recorder and backtest.db, each read-only and on its own
    indexes), so build_pack never copies their option rows.
    ── DAY_SOURCE_20261226 ── a day the recorder did not grade clean is no longer left
    out when backtest.db holds a whole downloaded chain for it (util/day_source.py):
    such a day is not returned, and is added to `dhan_out` so the pack takes its option
    candles from the download alone. Days before `d_from`'s warm-up are not looked at."""
    import sqlite3 as _sq
    from app.recorder import rec_db as _RD
    conns, main = [], None
    try:
        for path in (_RD.db_path(), _RD.main_db_path()):
            if path.exists():
                conns.append(_sq.connect(f"file:{path}?mode=ro", uri=True, timeout=30))
                if path == _RD.main_db_path():
                    main = conns[-1]
        bad = _partial_days(conns, d_to)
        if main is not None and bad:
            try:
                from datetime import date as _date, timedelta as _td
                from app.backtest.util import day_source as _DS
                from app.parity.parity_core import OPT_WARM_DAYS as _OW
                lo = (_date.fromisoformat(str(d_from)[:10]) - _td(days=_OW + 1)).isoformat() if d_from else ""
                whole = set(_DS.dhan_whole_days(main, [d for d in bad if d >= lo]))
            except Exception:
                whole = set()                        # fail-closed: the day stays left out
            if whole:
                if dhan_out is not None:
                    dhan_out.extend(sorted(whole))
                bad = [d for d in bad if d not in whole]
        return bad
    finally:
        for c in conns:
            c.close()


def _capture_contract_days(d0, d1) -> frozenset:
    """── VOL_UNKNOWN_20261212 ── (DEF-160) the (tradingsymbol, ISO day) pairs in
    [d0, d1] the recorder imported from the strategies' chain captures
    (rec_capture_import logs each one in capture_import): their candles carry no
    volume. Empty when the recorder or the table is missing."""
    try:
        from app.recorder import rec_db as _RD
        if not _RD.db_path().exists():
            return frozenset()
        c = _RD.connect()
        try:
            return frozenset((str(a), str(b)) for b, a in c.execute(
                "SELECT day, tradingsymbol FROM capture_import WHERE day>=? AND day<=?",
                (str(d0)[:10], str(d1)[:10])))
        finally:
            c.close()
    except Exception:
        return frozenset()


def _drop_partial_days(pack) -> list:
    """The partial days' option rows removed from an already-built pack (the
    recorded-data dispatch leaves them out of the copy instead: _source_partial_days)."""
    import sqlite3 as _sq
    p = _sq.connect(pack)
    try:
        bad = _partial_days([p])
        for d in bad:
            ds = _ist_day_start(d)
            p.execute("DELETE FROM backtest_candles_1m WHERE underlying='NIFTY' AND instrument_type IN ('CE','PE') "
                      "AND ts>=? AND ts<?", (ds, ds + 86400))   # ── RECORDED_PACK_FAST_20261212 ── indexed
        p.commit()
    finally:
        p.close()
    return bad


def _usable_blocks(pack, d0, d1, sessions) -> list:
    """── RECORDED_BLOCKS_20261031 ── [(start, end)] of consecutive NSE sessions in
    [d0, d1] whose option data is in the pack (after partial days were dropped)."""
    import sqlite3 as _sq
    from datetime import date as _date
    days = [x for x in sessions if d0.isoformat() <= x <= d1.isoformat()]
    p = _sq.connect(pack)
    try:
        have = {x for x in days if _has_options(p, x)}   # ── RECORDED_PACK_FAST_20261212 ── indexed probe per session
    finally:
        p.close()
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
    """Concatenate trades; add the additive summary numbers; recompute the win rate
    and the max drawdown over the whole stretch (DHAN_RECORDED_SPAN_20261212)."""
    base = dict(results[0])
    base["trades"] = [t for r in results for t in (r.get("trades") or [])]
    summ = dict(results[0].get("summary") or {})
    if len(results) > 1:
        for k in ("total_trades", "wins", "losses", "gross_pnl", "total_charges", "net_pnl", "ambiguous_fills"):
            if all(isinstance((r.get("summary") or {}).get(k), (int, float)) for r in results):
                summ[k] = round(sum((r.get("summary") or {}).get(k) for r in results), 2)
        dds = [(r.get("summary") or {}).get("max_drawdown") for r in results]
        if all(isinstance(x, (int, float)) for x in dds):
            # ── DHAN_RECORDED_SPAN_20261212 ── one equity curve over every part's trades
            # (booked at exit, as each runner does), not the worst part's. Runners differ in
            # sign (VET/EMC/… positive, V1/V3 negative), so the sign follows theirs.
            from app.backtest.engine.lot_compounding import _tget, _trade_net
            closed = [t for t in base["trades"] if _trade_net(t) is not None]
            closed.sort(key=lambda t: (_tget(t, "exit_ts") or 0, _tget(t, "entry_ts") or 0))
            eq = peak = mdd = 0.0
            for t in closed:
                eq += _trade_net(t)
                peak = max(peak, eq)
                mdd = max(mdd, peak - eq)
            summ["max_drawdown"] = round(-mdd if any(x < 0 for x in dds) else mdd, 2)
        if summ.get("total_trades"):
            summ["win_rate"] = round(100.0 * (summ.get("wins") or 0) / summ["total_trades"], 2)
        if all((r.get("summary") or {}).get("diag_fib") for r in results):   # ── FIB_V1_20261224 ──
            from app.backtest.fib.backtest_fib_runner import merge_diag
            summ["diag_fib"] = merge_diag([r["summary"]["diag_fib"] for r in results])
    base["summary"] = summ
    return base


def _recorded_cutover(_RD):
    """First day the Dhan corpus lacks a full chain (the seam check reads it the same way)."""
    from datetime import date as _date
    try:
        if _RD.db_path().exists():
            c = _RD.connect()
            try:
                v = _RD.get_meta(c, "cutover")
            finally:
                c.close()
            if v:
                return _date.fromisoformat(str(v)[:10])
    except Exception:
        pass
    return _RD.CUTOVER


# ── RECORDED_AUTO_20261216 ── (DEF-190) Dhan + recorded data is the default: the
# "Use recorded data" box is gone (Anbu, 16 Dec) and a queued, swept or portfolio run
# left the recorded part out — only the Run button put data_source in the config.
# A run now takes the recorded part by itself when its range reaches the recorder's
# cutover: NIFTY, a recorder on this machine, a passed seam check, a runner that
# reads the pack. data_source "recorded" / "dhan" in a config still decide.
_NO_PACK = ("SCALP_V1", "SCALP_V3", "BB_V3", "SNX_V1")   # ── BB3_BACKTEST_20261226 ── BB_V3 reads the BankNifty download itself, ── SNX_V1_20261228 ── SNX_V1 all three and the recorder     # runners that open backtest.db themselves (no db_path)


def recorded_wanted(strategy_id, underlying, dt, config) -> bool:
    if strategy_id == "EMC_V1":                          # ── EMBER_F_20270101 ── the new rules read the recorder themselves, like Sphinx
        from app.backtest.emc.backtest_emc_runner import older_rules
        if not older_rules(config):
            return False
    ds = str((config or {}).get("data_source") or "").strip().lower()
    if ds == "recorded":
        return True
    if ds or DB_OVERRIDE.get() is not None:
        return False
    if strategy_id in _NO_PACK or str(underlying or "NIFTY").upper() != "NIFTY":
        return False
    try:
        from app.recorder import rec_db as _RD
        if not _RD.db_path().exists():
            return False
        d1 = dt if isinstance(dt, date) else date.fromisoformat(str(dt)[:10])
        if d1 < _recorded_cutover(_RD):
            return False
        from app.recorder import rec_seam
        sc = rec_seam.last()
        return bool(sc and sc.get("ok"))
    except Exception:
        return False


class _PackPrep:
    """── RECORDED_AUTO_20261216 ── (DEF-189) the recorded part's pack, built on a
    thread while the Dhan part runs. On 16 Dec a 2020 → 13 Dec VET run sat at 100 %
    for ~100 s after the Dhan part: 63 s building the pack, then 31 s in the first
    recorded block, which ran the corpus sanitizer over the whole fresh pack (every
    runner's CandleSource does, the first time it opens a file). Both now happen here,
    in the same order and on the same file, so the blocks find the pack ready and
    stamped. The thread runs in a copy of the caller's context (audit mute)."""

    def __init__(self, r0, d1):
        self.r0, self.d1 = r0, d1
        self.pack = None
        self.err = None
        self.skipped: list = []
        self.dhan_days: list = []                                 # ── DAY_SOURCE_20261226 ──
        self.vunk = frozenset()
        self._lock = threading.Lock()
        self._closed = False
        self._t = None

    def start(self):
        import contextvars as _cvm
        ctx = _cvm.copy_context()
        self._t = threading.Thread(target=lambda: ctx.run(self._run), name="recorded-pack", daemon=True)
        self._t.start()
        return self

    def _run(self):
        pack = None
        try:
            from app.parity.parity_core import build_pack
            dh: list = []
            self.skipped = _source_partial_days(self.d1, dh, self.r0)   # ── RECORDED_SKIP_PARTIAL_20261031 ──
            self.dhan_days = dh                                   # ── DAY_SOURCE_20261226 ── days read from the download
            # ── RECORDED_PACK_COPY_20261212 ── (DEF-161) partial days are never copied
            pack, _info = build_pack(self.d1, d_from=self.r0, skip_opt_days=self.skipped, rec_skip_opt_days=dh)
            with self._lock:
                if self._closed:
                    return
                self.pack = pack
            from app.backtest.tools.corpus_sanitizer import ensure_corpus_sane
            ensure_corpus_sane(pack)                              # fail-open, like CandleSource's own call
            # ── VOL_UNKNOWN_20261212 ── (DEF-160)
            # ── DAY_SOURCE_20261226 ── a day read from the download has real volume
            self.vunk = frozenset(x for x in _capture_contract_days(self.r0, self.d1) if x[1] not in set(dh))
        except BaseException as e:                                # noqa: BLE001 — handed to wait()
            self.err = e
        finally:
            with self._lock:
                if self._closed and pack:
                    self.pack = None
                    _unlink_quiet(pack)

    def wait(self, tick, cancel_cb):
        """The pack's path once built; None when cancelled first. tick() about once a second."""
        while self._t.is_alive():
            if cancel_cb and cancel_cb():
                return None
            tick()
            self._t.join(1.0)
        if self.err is not None:
            raise self.err
        return self.pack

    def close(self):
        """Delete the pack now, or (still building) as soon as it is built."""
        with self._lock:
            self._closed = True
            if self.pack:
                _unlink_quiet(self.pack)
                self.pack = None


def _unlink_quiet(p):
    import os as _os
    try:
        _os.unlink(p)
    except Exception:
        pass


def _dispatch_recorded(*, strategy_id, underlying, df, dt, config, progress_cb, cancel_cb):
    """── RECORDED_SOURCE_20261031 ── config data_source = "recorded": the run
    reads Dhan corpus ∪ recorder with the real NSE calendar. Allowed only
    after a passed seam check, for NIFTY, any length.
    ── DHAN_RECORDED_SPAN_20261212 ── ONE stretch across the seam: the part of the
    range before the recorder's cutover (31 Aug 2026 for the live app) runs straight
    on backtest.db — Dhan data first, no pack, no day cap — and only the part from
    the cutover on goes through the parity day pack (recorded data where Dhan has
    none). No day limit. Each segment is its own run (a position is
    closed at a segment's end, as at any block end); trades are concatenated and the
    summary re-added.
    ── RECORDED_AUTO_20261216 ── the pack is built while the Dhan part runs
    (_PackPrep) and the progress bar runs once over the whole stretch."""
    from datetime import date as _date, timedelta as _td
    cfg = {k: v for k, v in (config or {}).items() if k != "data_source"}
    if str(underlying or "NIFTY").upper() != "NIFTY":
        return {"trades": [], "summary": {}, "aborted": True, "reason": "recorded data exists for NIFTY only"}
    d0 = df if isinstance(df, _date) else _date.fromisoformat(str(df)[:10])
    d1 = dt if isinstance(dt, _date) else _date.fromisoformat(str(dt)[:10])
    from app.recorder import rec_db as _RD
    cut = _recorded_cutover(_RD)
    dhan_to = min(d1, cut - _td(days=1))            # Dhan segment: d0 … day before the cutover
    r0 = max(d0, cut)                               # recorded segment: cutover … d1
    has_dhan, has_rec = d0 <= dhan_to, r0 <= d1
    if has_rec:
        try:
            from app.recorder import rec_seam
            sc = rec_seam.last()
        except Exception:
            sc = None
        if not (sc and sc.get("ok")):
            return {"trades": [], "summary": {}, "aborted": True,
                    "reason": "recorded data needs a passed seam check first (Backtest → Backfill → Run seam check)"}
    results, dhan_seg, blocks, skipped, dhan_days = [], None, [], [], []
    vunk = frozenset()                              # ── VOL_UNKNOWN_20261212 ──
    # ── DHAN_RECORDED_SPAN_20261212 ── lot sizing runs on through the parts: calendar
    # tiers off the whole run's start (also for sharded runners, via the config), and
    # each later part resumes equity / drawdown guard / tax from the earlier parts.
    from app.backtest.engine import lot_compounding as _LC
    from app.parity.parity_core import session_calendar
    _anchored = any(str(k).startswith("lot_comp_") for k in cfg) and not cfg.get(_LC.KEY_ANCHOR)
    if _anchored:
        cfg[_LC.KEY_ANCHOR] = d0.isoformat()
    done_days: list = []
    # ── RECORDED_AUTO_20261216 ── one progress bar over the whole stretch: each part's
    # own day count is placed at its sessions' share (the bar no longer reaches 100 %
    # at the end of the Dhan part and starts again)
    sess = [x for x in session_calendar(d0, d1) if d0.isoformat() <= x <= d1.isoformat()]
    n_all = max(1, len(sess))

    def _prog(a, b):
        off = sum(1 for x in sess if x < a.isoformat())
        n = sum(1 for x in sess if a.isoformat() <= x <= b.isoformat())

        def cb(p):
            if isinstance(p, dict) and p.get("total_days"):
                fr = min(1.0, max(0.0, float(p.get("day") or 0) / float(p["total_days"])))
                p = {**p, "day": off + int(round(fr * n)), "total_days": n_all}
            return progress_cb(p) if progress_cb else None
        return cb

    def _part(a, b):
        prior = [t for r_ in results for t in (r_.get("trades") or [])]
        rtok = _LC.RESUME.set({"anchor": d0.isoformat(), "trades": prior, "days": list(done_days)} if results else None)
        try:   # data_source "dhan": a part never routes back here (RECORDED_AUTO_20261216); stripped before the runner
            r_ = _dispatch_run_impl(strategy_id=strategy_id, underlying=underlying, df=a, dt=b,
                                    config={**cfg, "data_source": "dhan"},
                                    progress_cb=_prog(a, b), cancel_cb=cancel_cb)
        finally:
            _LC.RESUME.reset(rtok)
        if isinstance(r_, dict) and not r_.get("aborted"):
            results.append(r_)
            done_days.extend(x for x in session_calendar(a, b) if a.isoformat() <= x <= b.isoformat())
            return True
        return False

    prep = _PackPrep(r0, d1).start() if has_rec else None     # ── RECORDED_AUTO_20261216 ── built meanwhile
    try:
        if has_dhan:                                # DB_OVERRIDE is still None here → backtest.db, real calendar
            if _part(d0, dhan_to):
                dhan_seg = [d0.isoformat(), dhan_to.isoformat()]
        n_dhan = sum(1 for x in sess if x < r0.isoformat())
        _tick = lambda: progress_cb and progress_cb({"day": n_dhan, "total_days": n_all, "date": r0.isoformat(),
                                                     "stage": "preparing recorded data"})
        pack = prep.wait(_tick, cancel_cb) if prep is not None and not (cancel_cb and cancel_cb()) else None
        if pack is not None:
            from app.backtest.repo import trading_calendar as _TC
            skipped = list(prep.skipped)
            dhan_days = [x for x in prep.dhan_days if r0.isoformat() <= x <= d1.isoformat()]   # ── DAY_SOURCE_20261226 ──
            tok = DB_OVERRIDE.set(pack)
            ctok = _TC.CAL_OVERRIDE.set(session_calendar(r0, d1))
            try:
                # ── RECORDED_BLOCKS_20261031 ── a position must never be carried across
                # a skipped / missing day (31 Oct: Icarus's 22 Oct condor "closed" on
                # 28 Oct at 09:16 with expired legs at ₹0.05). The range is split into
                # blocks of consecutive sessions that hold option data; each block is
                # its own run (its runner closes what is open at the block's end, as at
                # any range end); trades are concatenated and the summary re-added.
                blocks = _usable_blocks(pack, r0, d1, session_calendar(r0, d1))
                # ── VOL_UNKNOWN_20261212 ── (DEF-160) capture-imported contract-days carry
                # prices only (volume 0): volume gates are not applied to them
                from app.backtest.repo import volume_unknown as _VU
                vunk = prep.vunk
                vtok = _VU.UNKNOWN.set(vunk or None)
                try:
                    for b0, b1 in blocks:
                        _part(b0, b1)
                finally:
                    _VU.UNKNOWN.reset(vtok)
            finally:
                _TC.CAL_OVERRIDE.reset(ctok)
                DB_OVERRIDE.reset(tok)
    finally:
        if prep is not None:
            prep.close()                            # deletes the pack (or, still building, once built)
    skipped = [x for x in skipped if r0.isoformat() <= x <= d1.isoformat()]
    if not results:
        if has_rec and not blocks and not has_dhan:
            return {"trades": [], "summary": {"recorded_skipped_days": skipped},
                    "aborted": True, "reason": "no clean recorded day with option data in this range"}
        return {"trades": [], "summary": {}, "aborted": True,
                "reason": "every segment was refused by the runner" if (has_dhan or blocks) else "no usable data in this range"}
    res = _merge_block_results(results)
    if _anchored:                                   # the anchor is this run's plumbing, not a setting to save
        for r_ in [res] + results:
            if isinstance(r_.get("config"), dict):
                r_["config"] = {k: v for k, v in r_["config"].items() if k != _LC.KEY_ANCHOR}
    if isinstance(res.get("summary"), dict):
        res["summary"]["recorded_skipped_days"] = skipped
        res["summary"]["downloaded_days"] = dhan_days      # ── DAY_SOURCE_20261226 ── recorder-era days read from the download
        res["summary"]["recorded_blocks"] = [[b0.isoformat(), b1.isoformat()] for b0, b1 in blocks]
        # ── VOL_UNKNOWN_20261212 ── (DEF-160) how many contract-days ran without a volume check
        res["summary"]["volume_unknown_contract_days"] = len(vunk)
        if dhan_seg:
            res["summary"]["dhan_segment"] = dhan_seg      # ── DHAN_RECORDED_SPAN_20261212 ──
    return res


# ── STRAT_PRUNE_20261216 ── strategies removed from the app: a job queued before
# the update fails with a plain reason instead of falling through to the
# SCALP_V1 runner's "Phase 1" guard.
REMOVED_STRATEGIES = ("GC_V1", "CBO_V1", "FVG_V1")


def _dispatch_run_impl(*, strategy_id, underlying, df, dt, config, progress_cb, cancel_cb):
    if strategy_id in REMOVED_STRATEGIES:   # ── STRAT_PRUNE_20261216 ──
        raise ValueError(f"{strategy_id} was removed from the app (Dec 2026); its backtest no longer runs")
    from app.utils.app_paths import APP_HOME
    if DB_OVERRIDE.get() is None and recorded_wanted(strategy_id, underlying, dt, config):   # ── RECORDED_AUTO_20261216 ──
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

    if strategy_id in ("TSG_V1", "TSG_V2"):   # ── TSG_V2_20261216 ── same runner, V2 rules by config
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


    if strategy_id in ("IC_V1", "IC_V2", "IC_V4"):   # ── IC4_ICEFIELD_20261211 ──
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

    if strategy_id == "FIB_V1":
        # ── FIB_V1_20261224 ── "Firebird", opening-candle Fibonacci breakout, backtest only.
        # Same arm in backtest_routes.
        from app.backtest.fib.backtest_fib_runner import run_fib_backtest
        return run_fib_backtest(db_path=str(db), strategy_id=strategy_id, underlying=underlying,
                                date_from=df, date_to=dt, config_override=(config or {}),
                                progress_cb=progress_cb, cancel_cb=cancel_cb)

    if strategy_id == "BB_V3":
        # ── BB3_BACKTEST_20261226 ── "Beacon", BankNifty monthly options on BankNifty index signals (TD-370).
        # Same arm in backtest_routes. The runner reads backtest/corpus/BANKNIFTY.db beside db.
        from app.backtest.bb3.backtest_bb3_runner import run_bb3_backtest
        return run_bb3_backtest(db_path=str(db), strategy_id=strategy_id, underlying=underlying,
                                date_from=df, date_to=dt, config_override=(config or {}),
                                progress_cb=progress_cb, cancel_cb=cancel_cb)

    if strategy_id == "SNX_V1":
        # ── SNX_V1_20261228 ── "Sphinx", Sensex weekly options, bought: evening, morning and break trades (TD-390).
        # Same arm in backtest_routes. The runner reads corpus/SENSEX.db, corpus/BANKNIFTY.db and recorder/NIFTY.db beside db.
        from app.backtest.snx.backtest_snx_runner import run_snx_backtest
        return run_snx_backtest(db_path=str(db), strategy_id=strategy_id, underlying=underlying,
                                date_from=df, date_to=dt, config_override=(config or {}),
                                progress_cb=progress_cb, cancel_cb=cancel_cb)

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
        # ── EMC_V1_20261011 ── "Ember", weekly options, bought. ── EMBER_F_20270101 ── Edition F, and a
        # saved run of the older rules as it was: run_emc_backtest knows which. Keep this chain in sync
        # with backtest_routes — two hand-maintained copies.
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