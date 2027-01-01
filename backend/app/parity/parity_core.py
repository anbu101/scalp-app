# backend/app/parity/parity_core.py
#
# ── PARITY_V1_20261030 ── replay ONE recorded day through a strategy's real
# backtest runner and line its trades up against what the app did that day.
#
#   1. DAY PACK — a temporary SQLite file with the corpus table: NIFTY spot
#      for the day + WARM_DAYS calendar days before it (indicator warm-up),
#      and every option bar of the day, read through rec_db.open_union_ro
#      (Dhan corpus ∪ recorder; the corpus wins on overlap). backtest.db and
#      the recorder are only read.
#   2. CONFIG — the strategy's config as of the session open: the recorder's
#      09:14 snapshot, superseded by any Settings save logged before 09:15.
#      Saves during the session are reported, not applied.
#   3. REPLAY — queue_worker._dispatch_run (the same chokepoint every queued
#      backtest uses; audit-muted) with DB_OVERRIDE pointing at the pack.
#   4. APP TRADES — the dashboard's own leg reader (fleet_today_routes._legs_for):
#      legs entered that day and closed, per book (PAPER / LIVE).
#   5. MATCH, per book — a backtest leg and an app leg pair when they trade
#      the same side (SELL/BUY) and option type within ENTRY_TOL_S of each
#      other: same contract first (MATCHED), else the nearest strike
#      (DIFF_STRIKE). Leftovers are MISSED (backtest only) or EXTRA (app only).
#      Backtest legs on synthetic contracts (SYN-…) are listed, never paired.
#      When the backtest emits no BUY legs (Velvet folds its hedge wing into
#      the SELL row), the app's hedge buys beside a paired SELL are HEDGE.
#
# Supported: TSG_V1 (Tigris), EMC_V1 (Ember), VET_V1 (Velvet).
#
# ── PARITY_V2_20261030 ── (first real run, 30 Oct):
#   * the runners see the REAL session calendar (trading_calendar.CAL_OVERRIDE):
#     the pack's own calendar stopped at the replayed day, so sessions-to-expiry
#     was 0 and a DTE-0 skip silently skipped Tigris' whole day
#   * positions carried INTO the day (Velvet's 22900PE from 29 Oct) make the
#     replay start on the day the oldest one was entered (≤ MAX_CARRY_DAYS),
#     so the backtest carries the same position instead of starting flat
#   * compared: legs that EXITED that day (whenever entered) and legs still
#     OPEN at the end of the day (entry only: backtest RANGE_END_OPEN vs app open)
#   * no backtest trade → the runner's own skip counters are shown
#
# ── PARITY_V3_20261030 ── (second run, 30 Oct):
#   * the LIVE config is translated into the runner's config (to_runner_config)
#     the way the Backtest page's form would: Tigris' live config sizes every
#     leg from the top-level lots (expiry_lots on expiry day) while its runner
#     reads lots PER LEG — so the runner saw no leg with lots > 0 and aborted;
#     Velvet's live lots live at quantity.lots while its runner reads "lots"
#     (default 1) — so the replay traded 65 units against the app's 650
#   * a runner abort ("aborted"/"reason") is shown in the notes
#   * when sizes still differ (e.g. the Paper+Live twin's own paper lots),
#     each pair shows both quantities and the backtest P/L is also given at the
#     app's size (per-unit × app qty) — the summary compares like for like
#
# ── PARITY_V4_20261030 ── (Ember, 30 Oct: backtest 11:09 @217 vs app 11:07 @201):
#   Ember's option EMA (7/20 on 5-minute bars) is warmed on the selected
#   contract's bars from `opt_warmup_sessions` (3) PRIOR sessions — the live
#   engine and a normal backtest both do this. The day pack held options for
#   the replayed day only, so the replay started that EMA cold at 09:15
#   (~23 five-minute bars by 11:10, nowhere near converged) and crossed later.
#   On the synthetic corpus the same omission moves Ember's entries by 1–5
#   minutes and can drop a trade. The pack now carries every option bar of
#   the OPT_WARM_DAYS calendar days before the replay start as well.
#
# ── PARITY_RECHECK_20261202 ── (IC_V2 on Dhivakar's Mac, 16 Nov–1 Dec 2026):
#   * DEF-126 a replay spanning days uses each day's own opening config
#     (16 Nov was replayed with 13 Nov's 3 lots although it opened on 1)
#   * DEF-127 the daily job re-runs a stored result of the last LOOKBACK_DAYS
#     when the app legs it compared have changed since (leg_fp): 16 Nov kept
#     "1 missed" for weeks after its phantom BROKER_EXIT row was corrected
#   * DEF-128 the daily job also compares earlier sessions that have a final
#     pull but no result (23 Nov's final pull landed on 25 Nov)
#   * app_legs reads a past day as of its END: a leg closed on a later day is
#     open on d (a re-run of a past day no longer reads its carry as "missed")

from __future__ import annotations

import os
import re
import shutil
import sqlite3
import tempfile
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import List, Optional, Tuple

FENCE = "PARITY_V1_20261030"
IST = timezone(timedelta(hours=5, minutes=30))
SUPPORTED = {"TSG_V1": "Tigris", "EMC_V1": "Ember", "VET_V1": "Velvet"}
WARM_DAYS = 30
ENTRY_TOL_S = 15 * 60
# ── PARITY_OPEN_PAIR_20261102 ── exits a person made (Dashboard square-off,
# kill switch) — a legitimate reason for the app's exit to differ.
MANUAL_REASONS = {"MANUAL", "KILL", "KILL_SWITCH", "MANUAL_EXIT", "SQUAREOFF", "SQUARE_OFF", "USER"}
MAX_CARRY_DAYS = 7
MIN_REPLAY_SESSIONS: dict = {}       # strategy → sessions its runner needs in range (PARITY_DAILY_20261030)
OPT_WARM_DAYS = 16          # ≥ 10 sessions (the runners' maximum option warm-up)
OPEN_REASONS = {"RANGE_END_OPEN", "OPEN", "EOR"}
_TYPE_RE = re.compile(r"(\d+(?:\.\d+)?)(CE|PE)$")
# ── VPS_PARITY_20261229 ── year + month name, or year + month sign + day, then the strike: SENSEX26D3182300CE, SENSEX26DEC100000CE
_STRIKE_RE = re.compile(r"^[A-Z]+\d{2}(?:[A-Z]{3}|[1-9OND]\d{2})(\d+(?:\.\d+)?)(?:CE|PE)$")


def day_start(d: date) -> int:
    return int(datetime(d.year, d.month, d.day, tzinfo=IST).timestamp())


def hhmm(ts: Optional[int]) -> Optional[str]:
    return datetime.fromtimestamp(int(ts), IST).strftime("%H:%M") if ts else None


# ─────────────────────────────────────────────────────────────────────
# 1. day pack
# ─────────────────────────────────────────────────────────────────────
HISTORY_ONLY_SIDS = {"VET_V1", "TMA_V2"}                  # ── VET_FEED_PARITY_20261109 ── cross-day indicators


def _drop_special_spot(pack: str, days: List[str]) -> None:
    """Remove special-session spot rows from a pack (strategies without
    cross-day indicators keep their previous replay shape)."""
    p = sqlite3.connect(pack)
    try:
        for x in days:
            ds = day_start(date.fromisoformat(x))
            p.execute("DELETE FROM backtest_candles_1m WHERE instrument_type='SPOT' AND ts>=? AND ts<?", (ds, ds + 86400))
        p.commit()
    finally:
        p.close()


def build_pack(d: date, main_path=None, warm_days: int = WARM_DAYS, d_from: Optional[date] = None,
               skip_opt_days=(), rec_skip_opt_days=()) -> Tuple[str, dict]:
    """── RECORDED_PACK_COPY_20261212 ── (DEF-161) the copy runs inside SQLite
    (INSERT … SELECT from the read-only corpus, then the recorder rows it lacks,
    checked against the pack) and the other indexes are built once after it, instead of fetching every row into Python
    and inserting it into an indexed table (45 s for Sep–Oct 2026). Option rows of
    `skip_opt_days` (ISO days) are never copied — recorded-data backtests leave the
    partial days out here instead of deleting them afterwards (75 s).
    ── DAY_SOURCE_20261226 ── the recorder's option rows of `rec_skip_opt_days` are not
    copied either: those days are read from the download alone (one source a day)."""
    from app.recorder import rec_db as RD
    main = Path(str(main_path)) if main_path else RD.main_db_path()
    fd, pack = tempfile.mkstemp(prefix=f"parity_{d.isoformat()}_", suffix=".db")
    os.close(fd)
    try:
        schema = RD._SCHEMA.split("CREATE TABLE IF NOT EXISTS band")[0]
        idx = [x.strip() for x in schema.split(";") if x.strip().upper().startswith("CREATE INDEX")]
        tbl = ";".join(x for x in schema.split(";") if not x.strip().upper().startswith("CREATE INDEX"))
        p = sqlite3.connect(pack)
        p.executescript(tbl)
        p.close()
        ds = day_start(d)
        fs = day_start(d_from) if d_from else ds
        skip = sorted({(day_start(date.fromisoformat(str(x)[:10])) + 19800) // 86400 for x in (skip_opt_days or ())})
        skip_sql = (" AND ((ts + 19800) / 86400) NOT IN (" + ",".join(str(int(n)) for n in skip) + ")") if skip else ""
        rskip = sorted({(day_start(date.fromisoformat(str(x)[:10])) + 19800) // 86400 for x in (rec_skip_opt_days or ())})
        rskip_sql = (" AND ((ts + 19800) / 86400) NOT IN (" + ",".join(str(int(n)) for n in rskip) + ")") if rskip else ""
        src = RD.open_union_ro(main, "NIFTY")
        try:
            src.execute("ATTACH DATABASE ? AS pk", (pack,))
            for pr in ("journal_mode=OFF", "synchronous=OFF", "cache_size=-65536"):   # a throw-away file
                src.execute(f"PRAGMA pk.{pr}")
            has_rec = "rec" in RD.attached(src)
            spot_w = ("WHERE underlying='NIFTY' AND instrument_type='SPOT' AND ts>=? AND ts<?",
                      (fs - warm_days * 86400, ds + 86400))
            opt_w = ("WHERE underlying='NIFTY' AND instrument_type IN ('CE','PE') AND ts>=? AND ts<?" + skip_sql,
                     (fs - OPT_WARM_DAYS * 86400, ds + 86400))
            ins = f"INSERT OR IGNORE INTO pk.backtest_candles_1m ({RD.COLS}) SELECT {RD.COLS} FROM "
            # the corpus first, then the recorder's rows the corpus does not hold — the
            # union's rule (corpus wins on (tradingsymbol, ts)), checked against the pack's
            # own (tradingsymbol, ts) index: every corpus row that could clash is in the
            # pack already, so the multi-GB corpus is never probed row by row
            for w, a in (spot_w, opt_w):
                src.execute(ins + "main.backtest_candles_1m " + w, a)
            src.commit()
            if has_rec:
                src.execute("CREATE INDEX IF NOT EXISTS pk.idx_bt1m_sym_ts ON backtest_candles_1m (tradingsymbol, ts)")
                for w, a in (spot_w, (opt_w[0] + rskip_sql, opt_w[1])):
                    src.execute(ins + "rec.backtest_candles_1m r " + w.replace("WHERE ", "WHERE NOT EXISTS (SELECT 1 FROM "
                                "pk.backtest_candles_1m m WHERE m.tradingsymbol = r.tradingsymbol AND m.ts = r.ts) AND ", 1), a)
                src.commit()
            src.execute("DETACH DATABASE pk")
        finally:
            src.close()
        p = sqlite3.connect(pack)
        try:
            for pr in ("journal_mode=OFF", "synchronous=OFF", "cache_size=-65536"):
                p.execute(f"PRAGMA {pr}")
            for x in idx:
                p.execute(x)
            p.commit()
            spot_days = [r[0] for r in p.execute(
                "SELECT DISTINCT (ts + 19800) / 86400 FROM backtest_candles_1m WHERE instrument_type='SPOT'")]
            spot_n = p.execute("SELECT COUNT(*) FROM backtest_candles_1m WHERE instrument_type='SPOT'").fetchone()[0]
            day_spot = p.execute("SELECT COUNT(*) FROM backtest_candles_1m WHERE underlying='NIFTY' "
                                 "AND instrument_type='SPOT' AND ts>=?", (ds,)).fetchone()[0]
            opt_n = p.execute("SELECT COUNT(*) FROM backtest_candles_1m WHERE instrument_type IN ('CE','PE')").fetchone()[0]
            day_opt, day_con = p.execute("SELECT COUNT(*), COUNT(DISTINCT tradingsymbol) FROM backtest_candles_1m "
                                         "WHERE underlying='NIFTY' AND instrument_type IN ('CE','PE') AND ts>=?",
                                         (ds,)).fetchone()
        finally:
            p.close()
    except BaseException:
        try:                                    # never leave a half-built pack behind (DEF-157)
            os.unlink(pack)
        except OSError:
            pass
        raise
    # ── VET_FEED_PARITY_20261109 ── special sessions (spot on a non-trading day, e.g. Muhurat)
    try:
        from app.utils.market_hours import is_trading_day as _itd
    except Exception:
        def _itd(x):
            return x.weekday() < 5
    special = sorted({x for x in (datetime.fromtimestamp(int(n) * 86400 - 19800, IST).date() for n in spot_days)
                      if not _itd(x)})
    special = [x.isoformat() for x in special]
    return pack, {"special_days": special,                                         # ── VET_FEED_PARITY_20261109 ──
                  "spot_rows": spot_n, "day_spot_bars": day_spot, "option_rows": day_opt,
                  "warm_option_rows": opt_n - day_opt, "contracts": day_con}


# ─────────────────────────────────────────────────────────────────────
# 2. config as of the open
# ─────────────────────────────────────────────────────────────────────
def config_for(d: date, sid: str, until: Optional[date] = None) -> Tuple[Optional[dict], List[str]]:
    import json
    from app.recorder import rec_db as RD
    notes: List[str] = []
    if not RD.db_path().exists():
        return None, ["no recorder database"]
    c = RD.connect()
    try:
        snap = c.execute("SELECT config_json, captured_at FROM session_config WHERE day=? AND strategy_id=?",
                         (d.isoformat(), sid)).fetchone()
        open_ts = day_start(d) + (9 * 60 + 15) * 60
        try:                                               # config_changes arrives with PARITY_CAPTURE
            pre = c.execute("SELECT config_json, ts FROM config_changes WHERE strategy_id=? AND ts<=? "
                            "ORDER BY ts DESC, id DESC LIMIT 1", (sid, open_ts)).fetchone()
            during = c.execute("SELECT ts FROM config_changes WHERE strategy_id=? AND ts>? AND ts<? ORDER BY ts",
                               (sid, open_ts, day_start(until if (until and until > d) else d) + 86400)).fetchall()   # ── VET_NEAR_OBS_20261106 ── whole replayed span
        except sqlite3.OperationalError:
            pre, during = None, []
    finally:
        c.close()
    cfg = None
    if snap:
        cfg = json.loads(snap[0])
        if pre and pre[1] > (snap[1] or 0):
            cfg = json.loads(pre[0])
            notes.append(f"config from the Settings save at {hhmm(pre[1])}")
    elif pre:
        cfg = json.loads(pre[0])
        notes.append(f"no 09:14 snapshot — using the Settings save at {hhmm(pre[1])}")
    elif until is not None and until > d:
        # ── PARITY_CFG_FALLBACK_20261102 ── a position carried in from a day
        # BEFORE the recorder captured configs (it started on 29 Oct) used to
        # fail the whole comparison ("no saved config for VET_V1 on 2026-10-26")
        # although the day asked about had one. Use the EARLIEST snapshot
        # between that day and the compared day, and say so.
        c = RD.connect()
        try:
            later = c.execute("SELECT config_json, day FROM session_config WHERE strategy_id=? AND day>? AND day<=? "
                              "AND config_json IS NOT NULL ORDER BY day LIMIT 1",
                              (sid, d.isoformat(), until.isoformat())).fetchone()
        finally:
            c.close()
        if later:
            cfg = json.loads(later[0])
            notes.append(f"no config was recorded for {d.isoformat()} (the position was opened before the "
                         f"recorder captured configs) — replayed with the one captured on {later[1]}; a "
                         f"Settings change before that day would not be reflected")
    if during:                                             # ── VET_NEAR_OBS_20261106 ── say WHEN (a replay can span days)
        by_day: dict = {}                                  # ── PARITY_POLISH_20261107 ── the date once per day
        for t in during:
            dt = datetime.fromtimestamp(int(t[0]), IST)
            by_day.setdefault(dt.date().isoformat(), []).append(dt.strftime("%H:%M"))
        stamps = "; ".join(f"on {k} at {', '.join(v)}" for k, v in by_day.items())
        notes.append(f"Settings were saved after the open of {d.isoformat()} ({stamps}) — the replay uses "
                     f"{d.isoformat()}'s opening config throughout")
    return cfg, notes


# ─────────────────────────────────────────────────────────────────────
# 3. replay
# ─────────────────────────────────────────────────────────────────────
def session_calendar(d_from: date, d_to: date) -> List[str]:
    """NSE sessions around the replay (the app's own holiday calendar)."""
    try:
        from app.utils.market_hours import is_trading_day
    except Exception:
        def is_trading_day(x):
            return x.weekday() < 5
    out, x = [], d_from - timedelta(days=120)
    while x <= d_to + timedelta(days=60):
        try:
            if is_trading_day(x):
                out.append(x.isoformat())
        except Exception:
            if x.weekday() < 5:
                out.append(x.isoformat())
        x += timedelta(days=1)
    return out


def to_runner_config(sid: str, cfg: dict, d: date) -> Tuple[dict, List[str]]:
    """Live strategy config → the keys its backtest runner reads."""
    out = dict(cfg or {})
    notes: List[str] = []
    try:
        if sid in ("TSG_V1", "TSG_V2"):                    # ── TRUST_TSG2_20261218 ── Tigris 2: same runner, same shape
            lots = int(out.get("lots") or 0)
            try:
                from app.backtest.engine.expiry_calendar import expected_expiry_for_day
                if expected_expiry_for_day(d) == d and int(out.get("expiry_lots") or 0) > 0:
                    lots = int(out["expiry_lots"])
                    notes.append(f"expiry day: legs sized with expiry_lots = {lots}")
            except Exception:
                pass
            legs = []
            for l in (out.get("legs") or []):
                l = dict(l)
                if not int(l.get("lots") or 0) and lots:
                    l["lots"] = lots
                legs.append(l)
            if legs:
                out["legs"] = legs
        elif sid == "TMA_V2":
            # ── PARITY_TW_20261102 ── live Timberwolf is SELL + hedge only and
            # its config carries no "mode"; the runner's default is BUY (a
            # single long leg) — every replayed signal would have been the
            # wrong trade
            if str(out.get("mode") or "").upper() != "SELL":
                out["mode"] = "SELL"
                notes.append("live runs SELL + hedge only — replayed in SELL mode")
        elif sid == "VET_V1":
            q = out.get("quantity") or {}
            if isinstance(q, dict) and int(q.get("lots") or 0) > 0:
                out["lots"] = int(q["lots"])
                if q.get("lot_size"):
                    out.setdefault("lot_size", q["lot_size"])
            # ── PARITY_VET_EXPIRY_20261103 ── live and the runner name these
            # differently. 2026-11-03: live squared off the expiring short at
            # 15:15 and (entry cutoff 15:00) opened nothing; the replay exited
            # at 15:04 (runner roll_time default 15:00) and re-entered next
            # week's 23750PE at 15:04 (runner entry_cutoff_time default 15:30
            # = no cutoff, the live "entry_cutoff" key unread).
            if out.get("entry_cutoff") and not out.get("entry_cutoff_time"):
                out["entry_cutoff_time"] = str(out["entry_cutoff"])
            if not bool(out.get("rollover_enabled", False)):
                # live: a contract is closed on its own expiry day at
                # min(exit_time, 15:20) — vet_selection_loop.expiry_exit_min.
                # The runner checks roll_time on 5m bar decisions (the bar
                # ending at T is decided at T−1m), so roll_time = that minute
                # − one signal bar lands the exit on the live minute.
                ex = str(out.get("exit_time") or "15:15")
                try:
                    hh, mm = (int(x) for x in ex.split(":")[:2])
                    em = min(hh * 60 + mm, 15 * 60 + 20)
                    tf = int(out.get("signal_tf") or 5)
                    rm = em - tf
                    out["rollover_enabled"] = False
                    out["roll_time"] = f"{rm // 60:02d}:{rm % 60:02d}"
                except (TypeError, ValueError):
                    pass
            try:
                from app.backtest.engine.expiry_calendar import expected_expiry_for_day
                if expected_expiry_for_day(d) == d:
                    notes.append(f"expiry day: live squares off at {out.get('exit_time') or '15:15'} "
                                 f"and opens nothing after {out.get('entry_cutoff_time') or '—'} — "
                                 f"replayed the same (no rollover)")
            except Exception:
                pass
        elif sid in OWN_STORES:                           # ── VPS_PARITY_20261229 ── flat settings, bought and sold when the app does
            out["fill_moment"] = "open"
            if sid == "SNX_V1":                           # ── SNX_LOT25_20270101 ── no lot in the app's settings = the contract's own, not the 25 of a new backtest
                out["lot_size"] = int(out.get("lot_size") or 0)
    except Exception as e:
        notes.append(f"config translation incomplete: {type(e).__name__}")
    return out, notes


# ── VPS_PARITY_20261229 BEGIN ── (TD-424) Sphinx and Beacon ───────────────────────────────────────────────
# They trade Sensex and BankNifty options, which no NIFTY day pack holds: their own runners read the stores beside the main
# db_path, read-only. What the parity report adds:
#   * a day whose candles this computer does not have is "cannot be compared yet", never a difference
#   * the runner is told which session comes next (held_into) and reads nothing after the day, so an option bought at 15:15 and
#     sold tomorrow comes back as open, today and in a later re-run alike
#   * Sphinx's option-chain memory (sphinx_lines.db) is worked on in a throw-away copy: the app's own file is not touched
OWN_STORES = {"SNX_V1": ("S", "N", "B"), "BB_V3": ("B",)}
_STORE_WORDS = {"S": "Sensex", "N": "NIFTY", "B": "BankNifty"}


# ── EMBER_F_20270101 ── (TD-438) Ember's new rules read those stores too, one index a day: NIFTY's, or Sensex's on the day Sensex's own weekly
# contract ends. A day whose settings are from before them goes through the NIFTY day pack as it always did.
def stores_of(sid: str, d: date, cfg_provider=None) -> tuple:
    """The indexes whose candles of day d the strategy's own runner needs; () = it is replayed from the day pack."""
    if sid != "EMC_V1":
        return OWN_STORES.get(sid, ())
    from app.backtest.emc.backtest_emc_runner import older_rules
    try:
        cfg = (cfg_provider or config_for)(d, sid)[0]
    except Exception:
        cfg = None
    return () if not cfg or older_rules(cfg) else (ember_index(d, cfg),)


# said once on a day with a trade that only one side has. Measured on the stored days, read once with the minute's last prices and once with the
# next minute's first.
EMBER_DIFFERS = ("about one Ember trade in ten differs, one in six on Sensex days: the app reads the prices two seconds after the minute, "
                 "the backtest the minute's last ones")


EMBER_ON_NIFTY = "the app traded NIFTY, as it does when it cannot read Sensex before 09:15"


def ember_index(d: date, cfg: dict) -> str:
    """"N" or "S": the index the new Ember trades on day d, by the calendar and its settings."""
    from app.backtest.engine.expiry_calendar import expected_expiry_for_day
    from app.backtest.util.sensex_expiry import weekly_expiry_for_day
    from app.engine.emc import ember_core as EC
    from app.utils.market_hours import is_trading_day
    left = {}
    for ix, e in (("N", expected_expiry_for_day(d)), ("S", weekly_expiry_for_day(d))):
        while e and e > d and not is_trading_day(e):       # an expiry on a holiday is the session before
            e -= timedelta(days=1)
        left[ix] = None if e is None else (e - d).days
    return EC.index_of(left["N"], left["S"], cfg)


def ember_as_traded(provider, legs):
    """The provider of a day's settings, put right by what Ember's own trades of that day tell and the stored settings do not: that it traded by the
    new rules on a day whose settings were stored before the update came, and that it traded NIFTY on Sensex's expiry day (which it does when Sensex
    cannot be read before 09:15). `legs`: the store's own rows, with the way in."""
    from app.backtest.emc.backtest_emc_runner import older_rules
    from app.config.strategy_loader import ember_settings
    from app.engine.emc.ember_core import PARTS
    from app.utils.fo_exchange import fo_exchange
    bought: dict = {}
    for l in legs or []:
        if l.get("entry_ts") and l.get("leg") in PARTS:
            bought.setdefault(datetime.fromtimestamp(int(l["entry_ts"]), IST).date(), set()).add("S" if fo_exchange(l.get("symbol")) == "BFO" else "N")

    def read(d: date, sid: str, until: Optional[date] = None):
        cfg, notes = provider(d, sid, until=until)
        if cfg and d in bought:
            if older_rules(cfg):
                cfg, notes = ember_settings(cfg), notes + [f"the settings stored for {d:%d %b} are from before Ember's new rules, but it traded by the new "
                                                           "ones that day: it is compared by the new ones"]
            if bought[d] == {"N"} and ember_index(d, cfg) == "S":
                cfg, notes = {**cfg, "sensex_expiry_on": False}, notes + [f"on {d:%d %b}, Sensex's expiry day, {EMBER_ON_NIFTY}: it is compared with "
                                                                         "the backtest on NIFTY"]
        return cfg, notes
    return read


def _main_db(main_path=None) -> Path:
    from app.recorder import rec_db as RD
    return Path(str(main_path)) if main_path else RD.main_db_path()


def _no_candles(names, days) -> str:
    return (f"the {' and '.join(names)} candles of {', '.join(date.fromisoformat(str(x)).strftime('%d %b') for x in days)} "
            "are not on this computer")


def _day_ready(und: str, d: date) -> bool:
    """The index recorder's own word for a finished day; False when this version has no such recorder."""
    try:
        from app.recorder import rec_index as RX
    except Exception:
        return False
    for arg in (d, d.isoformat()):
        try:
            return bool(RX.day_ready(und, arg))
        except Exception:
            continue
    return False


def candles_missing(ixs, d: date, main_path=None) -> List[str]:
    """Which of these indexes ("S", "N", "B") have no whole day d here (index and options, up to 15:20), in words."""
    from app.backtest.snx import sphinx_data as SD
    from app.recorder import rec_db as RD
    main = _main_db(main_path)
    own = main == RD.main_db_path()                       # the index recorder writes beside this machine's own store only
    left = [ix for ix in ixs if not (own and _day_ready(SD.NAMES[ix], d))]
    if not left:
        return []
    try:
        src = SD.open_stores(main)
    except Exception:
        src = None
    if src is None:
        return [_STORE_WORDS[ix] for ix in left]
    try:
        src.load(d, d)
        never = ("not the monthly contract", "before 1 Aug 2023")      # a day neither side can read: nothing is missing here
        return [_STORE_WORDS[ix] for ix in left if src.index_day(ix, d) is None
                or (isinstance(src.chain_of(ix, d), str) and src.chain_of(ix, d) not in never)]
    finally:
        src.close()


def next_session(d: date) -> date:
    return next(x for x in (date.fromisoformat(s) for s in session_calendar(d, d)) if x > d)


def _in_book(cfg: Optional[dict], book: str) -> bool:
    mode = str((cfg or {}).get("trade_execution_mode") or "").upper()
    return mode == book or mode == "PAPER_LIVE"


def _lines_copy(src: Path, dst: Path) -> None:
    if not src.is_file():
        return                                             # the runner works the days out of the stores
    a = sqlite3.connect(f"file:{src}?mode=ro", uri=True, timeout=30)
    try:
        b = sqlite3.connect(str(dst))
        try:
            a.backup(b)
            return
        finally:
            b.close()
    except sqlite3.OperationalError:                       # nobody has it open: such a file cannot be opened read-only, and is whole
        dst.unlink(missing_ok=True)
    finally:
        a.close()
    for end in ("", "-wal"):
        p = Path(str(src) + end)
        if p.is_file():
            shutil.copyfile(p, str(dst) + end)


def _back(sid: str) -> int:
    """How many sessions before a day the strategy reads it against."""
    from app.engine.emc import ember_core as EC            # ── EMBER_F_20270101 ──
    from app.engine.snx_v1 import sphinx_core as SC
    return int(EC.BACK if sid == "EMC_V1" else SC.GAUGE_DAYS)


def _holes(sid: str, d: date, has, ixs) -> List[str]:
    """Which of the sessions the strategy reads a day against are not here, in words. has(index, "YYYY-MM-DD")."""
    back = [x for x in session_calendar(d, d) if x < d.isoformat()][-_back(sid):]
    gone = {ix: [x for x in back if not has(ix, x)] for ix in ixs}
    return [_no_candles([_STORE_WORDS[ix]], days[-3:]) for ix, days in gone.items() if days]


def _replay_own(sid: str, d: date, cfg: dict, d_from: date, summary_out: Optional[dict], main_path=None, ixs=()) -> List[dict]:
    main, s = _main_db(main_path), summary_out if summary_out is not None else {}
    kw = dict(db_path=str(main), strategy_id=sid, underlying="", date_from=d_from, date_to=d, config_override=cfg)
    if sid != "EMC_V1":                                    # ── EMBER_F_20270101 ── (Ember holds nothing overnight)
        kw["held_into"] = next_session(d)
    if sid == "BB_V3":
        from app.backtest.bb3.backtest_bb3_runner import run_bb3_backtest
        res = run_bb3_backtest(**kw)
        if not res.get("aborted"):
            from app.backtest.bb3.backtest_bb3_runner import Corpus, corpus_for
            src = Corpus(corpus_for(str(main)))
            try:
                here = {x.isoformat() for x in src.spot_days(d - timedelta(days=60), d)}
            finally:
                src.close()
            s["_holes"] = _holes(sid, d, lambda ix, x: x in here, ixs)
    else:
        if sid == "EMC_V1":                                # ── EMBER_F_20270101 ── the same way, with its own runner and its own memory
            from app.backtest.emc.ember_runner import run_ember_backtest as run
            from app.engine.emc import ember_lines as L
        else:
            from app.backtest.snx.backtest_snx_runner import run_snx_backtest as run
            from app.engine.snx_v1 import sphinx_lines as L
        with tempfile.TemporaryDirectory(prefix="parity_lines_") as tmp:
            lp = Path(tmp) / L.FILE_NAME
            _lines_copy(main.parent / L.FILE_NAME, lp)
            res = run(**kw, lines_path=str(lp))
            if not res.get("aborted"):
                with L.LinesStore(str(lp)) as st:
                    s["_holes"] = _holes(sid, d, lambda ix, x: st.signature(ix, x) is not None
                                         or not candles_missing((ix,), date.fromisoformat(x), main_path), ixs)
    s.update(res.get("summary") or {})
    if res.get("aborted"):
        s["_aborted_reason"] = str(res.get("reason") or "aborted")
    return [norm_bt(t) for t in res.get("trades") or []]


def _not_yet(sid: str, d: date, book: str, why: str, notes: List[str], fp: str) -> dict:
    return {"ok": False, "pending": True, "strategy_id": sid, "name": SUPPORTED[sid], "day": d.isoformat(), "book": book,
            "missing": why, "error": f"Cannot be compared yet: {why}", "notes": notes, "app_fp": fp}
# ── VPS_PARITY_20261229 END ──────────────────────────────────────────────────────────────────────────────


def replay(sid: str, d: date, pack: str, cfg: dict, d_from: Optional[date] = None, summary_out: Optional[dict] = None) -> List[dict]:
    from app.backtest import queue_worker as QW
    from app.backtest.repo import trading_calendar as TC
    d_from = d_from or d
    tok = QW.DB_OVERRIDE.set(pack)
    ctok = TC.CAL_OVERRIDE.set(session_calendar(d_from, d))
    try:
        res = QW._dispatch_run(strategy_id=sid, underlying="NIFTY", df=d_from, dt=d, config=cfg,
                               progress_cb=lambda *a, **k: None, cancel_cb=lambda: False)
    finally:
        TC.CAL_OVERRIDE.reset(ctok)
        QW.DB_OVERRIDE.reset(tok)
    if summary_out is not None:
        summary_out.update((res or {}).get("summary") or {})
        if (res or {}).get("aborted"):
            summary_out["_aborted_reason"] = str((res or {}).get("reason") or "aborted")
    return [norm_bt(t) for t in (res or {}).get("trades") or []]


# ── PARITY_TW_20261102 ── "blocked_*" (signal gates: warm-up, extension,
# slope, session) now explain a no-trade replay too — 02 Nov's Timberwolf
# said "no skip reason reported" while blocked_warmup held the answer
SKIP_TOKENS = ("skip", "uncovered", "no_", "absent", "fail", "blocked")


def skip_notes(summary: dict) -> List[str]:
    """The runner's own non-zero skip counters (why it traded nothing)."""
    out = []
    for k, v in (summary or {}).items():
        if isinstance(v, dict):
            for k2, v2 in v.items():
                if isinstance(v2, (int, float)) and v2 and any(t in k2 for t in SKIP_TOKENS):
                    out.append(f"{k2} = {v2:g}")
        elif isinstance(v, (int, float)) and v and any(t in k for t in SKIP_TOKENS):
            out.append(f"{k} = {v:g}")
    return out


def _g(t, *names):
    for n in names:
        v = t.get(n) if isinstance(t, dict) else getattr(t, n, None)
        if v not in (None, ""):
            return v
    return None


def _otype(sym: str) -> Optional[str]:
    m = _TYPE_RE.search(sym or "")
    return m.group(2) if m else None


def _strike(sym: str) -> Optional[float]:
    m = _STRIKE_RE.match(sym or "")                       # ── VPS_PARITY_20261229 ──
    if m:
        return float(m.group(1))
    m = _TYPE_RE.search(sym or "")
    if not m:
        return None
    digits = m.group(1)
    for n in (5, 4):                                       # NIFTY strikes are 4–5 digits at the end
        try:
            return float(digits[-n:])
        except ValueError:
            continue
    return None


def norm_bt(t) -> dict:
    sym = str(_g(t, "tradingsymbol", "symbol") or "")
    side = str(_g(t, "direction", "side") or "").upper()
    side = "SELL" if side in ("SELL", "SHORT") else "BUY"
    return {"symbol": sym, "side": side, "type": _otype(sym) or str(_g(t, "instrument_type") or ""),
            "strike": _g(t, "strike") or _strike(sym), "qty": int(_g(t, "qty", "quantity") or 0),
            "entry_ts": int(_g(t, "entry_ts") or 0), "exit_ts": _g(t, "exit_ts"),
            "entry": float(_g(t, "entry_price") or 0),
            # ── TRUST_PARITY_20261217 ── an exit AT ₹0 (a wing that expired worthless) is a price, not "no exit"
            "exit": (float(_g(t, "exit_price")) if _g(t, "exit_price") is not None else None),
            "reason": _g(t, "exit_reason"), "synthetic": sym.upper().startswith("SYN"),
            # VET flags the SELL row when only its hedge WING was modelled — the
            # sell leg itself is real and is matched normally
            "wing_modelled": bool(_g(t, "synthetic")) and not sym.upper().startswith("SYN"),
            # ── TRUST_PARITY_20261217 ── the wing a runner folds into this row (Velvet), when it says so
            **({"wing": {"symbol": str(_g(t, "wing_symbol")), "entry": _g(t, "wing_entry_price"),
                         "exit": _g(t, "wing_exit_price"), "gross": _g(t, "wing_gross"),
                         "charges": _g(t, "wing_charges")}} if _g(t, "wing_symbol") else {})}


# ─────────────────────────────────────────────────────────────────────
# 4. app trades
# ─────────────────────────────────────────────────────────────────────
def app_legs(sid: str, d: date, raw: Optional[List[dict]] = None) -> Tuple[List[dict], List[str]]:
    """Legs that EXITED on day d (entered that day or carried in) + legs still
    OPEN at the END of day d that were entered on or before d (open=True).
    `raw` = the store's legs already read (PARITY_RECHECK_20261202: one read
    per strategy when many days are re-checked)."""
    warns: list = []
    if raw is None:
        from app.api import fleet_today_routes as F
        legs = F._legs_for(sid, warns)
    else:
        legs = raw
    ds, de = day_start(d), day_start(d) + 86400
    out = []
    stale = []                                             # ── PARITY_STALE_20261107 ──
    for l in legs:
        et = int(l.get("entry_ts") or 0)
        xt = int(l["exit_ts"]) if l.get("exit_ts") else None
        # ── PARITY_STALE_20261107 ── trust the store's own open flag. A row the app never
        # closed and later marked STALE (no exit time, not OPEN) is not a
        # position: reading "no exit time" as open made a friend's 2026-09-09
        # Velvet intraday row (STALE since a later boot) show as "Extra in app ·
        # still open" every day, and pulled every replay back to d−7.
        if not l.get("open") and not xt:
            if et and ds - MAX_CARRY_DAYS * 86400 <= et < de:   # recent ones only, or the note never ends
                stale.append(l)
            continue
        # ── PARITY_RECHECK_20261202 ── a leg closed AFTER day d was still open at
        # its end. Re-running a past day used to drop it (its exit is not on d),
        # so 27 Nov's carried condor would read "missed" once it closed on 30 Nov.
        is_open = bool(l.get("open")) or bool(xt and xt >= de)
        if is_open:
            if not (et and et < de):
                continue
        elif not (ds <= xt < de):
            continue
        sym = str(l.get("symbol") or "")
        out.append({"symbol": sym, "side": "SELL" if l.get("short") else "BUY", "type": _otype(sym),
                    "strike": _strike(sym), "qty": int(l.get("qty") or 0), "entry_ts": et,
                    "exit_ts": None if is_open else xt, "entry": float(l.get("entry") or 0),
                    # ── TRUST_PARITY_20261217 ── a closed leg the store has no exit price for is "price unknown",
                    # never an exit at ₹0 (a short would read as its whole premium kept)
                    "exit": None if is_open or l.get("exit") in (None, "") else float(l["exit"]),
                    "reason": None if is_open else l.get("reason"),
                    "book": l.get("book") or "PAPER", "open": is_open, "carried_in": bool(et and et < ds)})
    _nopx = [x for x in out if not x["open"] and x["exit"] is None]   # ── TRUST_PARITY_20261217 ──
    if _nopx:
        warns.append(f"{len(_nopx)} closed leg(s) with no exit price in the app's records "
                     f"({', '.join(x['symbol'] for x in _nopx[:3])}{' …' if len(_nopx) > 3 else ''}): "
                     "their P/L is left out, not counted as an exit at ₹0")
    if stale:                                              # ── PARITY_STALE_20261107 ──
        shown = ", ".join(f"{l.get('symbol')} (entered "
                          f"{datetime.fromtimestamp(int(l.get('entry_ts') or 0), IST):%Y-%m-%d %H:%M})"
                          for l in stale[:3])
        why = str(stale[0].get("reason") or "no exit recorded")
        warns.append(f"ignored {len(stale)} leg(s) the app never closed and does not hold "
                     f"({why}): {shown}{' …' if len(stale) > 3 else ''}")
    return out, [str(w) for w in warns]


# ─────────────────────────────────────────────────────────────────────
# 5. match
# ─────────────────────────────────────────────────────────────────────
def _pnl(l: dict) -> Optional[float]:
    if l.get("exit") is None:
        return None
    per = (l["exit"] - l["entry"]) if l["side"] == "BUY" else (l["entry"] - l["exit"])
    return round(per * (l.get("qty") or 0), 2)


def match(bt: List[dict], app: List[dict]) -> List[dict]:
    rows: List[dict] = []
    real = [b for b in bt if not b["synthetic"]]
    rows += [{"status": "SYNTHETIC", "bt": b, "app": None} for b in bt if b["synthetic"]]
    free_app = list(app)
    pairs = []
    for strict in (True, False):                          # same contract first, then same side/type
        for b in list(real):
            cands = [a for a in free_app if a["side"] == b["side"] and a["type"] == b["type"]
                     and abs(a["entry_ts"] - b["entry_ts"]) <= ENTRY_TOL_S and (a["symbol"] == b["symbol"]) == strict]
            if not strict:
                cands = [a for a in cands if a["symbol"] != b["symbol"]]
            if not cands:
                continue
            a = min(cands, key=lambda x: (abs(x["entry_ts"] - b["entry_ts"]),
                                          abs((x["strike"] or 0) - (b["strike"] or 0))))
            pairs.append((b, a, "MATCHED" if strict else "DIFF_STRIKE"))
            real.remove(b)
            free_app.remove(a)
    for b, a, st in pairs:
        rows.append({"status": st, "bt": b, "app": a})
    rows += [{"status": "MISSED", "bt": b, "app": None} for b in real]
    # a backtest that emits no BUY legs (Velvet: the hedge wing is folded into
    # its SELL row) cannot "miss" the app's hedge buys — an app BUY entered
    # beside a paired SELL is the hedge, not an extra trade
    bt_has_buys = any(b["side"] == "BUY" for b in bt)
    sells = [a for _, a, _ in pairs if a["side"] == "SELL"]
    for a in free_app:
        hedge = (not bt_has_buys and a["side"] == "BUY"
                 and any(abs(a["entry_ts"] - s_["entry_ts"]) <= ENTRY_TOL_S for s_ in sells))
        rows.append({"status": "HEDGE" if hedge else "EXTRA", "bt": None, "app": a})
    for r in rows:
        _finish_row(r)
    order = {"MATCHED": 0, "DIFF_STRIKE": 1, "MISSED": 2, "EXTRA": 3, "HEDGE": 4, "SYNTHETIC": 5}
    rows.sort(key=lambda r: (order[r["status"]], (r["bt"] or r["app"])["entry_ts"]))
    return rows


def _apart(sec) -> float:
    """── VPS_PARITY_20261229 ── a gap in minutes, one decimal. Under 60 seconds it never reads 1.0: 59 seconds is the same minute."""
    m = round(sec / 60, 1)
    return m if abs(sec) >= 60 or abs(m) < 1 else (0.9 if sec > 0 else -0.9)


def _finish_row(r: dict) -> None:
    """Derived fields of one row (P/L, size scaling, deltas, display stamps)."""
    b, a = r["bt"], r["app"]
    r["bt_pnl"] = _pnl(b) if b else None
    r["app_pnl"] = _pnl(a) if a else None
    if b and a:
        if b.get("qty") and a.get("qty") and b["qty"] != a["qty"] and r["bt_pnl"] is not None:
            r["bt_pnl_at_app_qty"] = round(r["bt_pnl"] / b["qty"] * a["qty"], 2)
        r["entry_delta_min"] = _apart(a["entry_ts"] - b["entry_ts"])
        both_out = b.get("exit_ts") and a.get("exit_ts")         # one side may still be open
        r["exit_delta_min"] = (_apart(int(a["exit_ts"]) - int(b["exit_ts"])) if both_out else None)
        r["entry_px_diff"] = round(a["entry"] - b["entry"], 2)
        r["exit_px_diff"] = (round(a["exit"] - b["exit"], 2)
                             if b.get("exit") is not None and a.get("exit") is not None else None)
        r["same_reason"] = (str(a.get("reason") or "").upper() == str(b.get("reason") or "").upper())
    for side in ("bt", "app"):
        x = r[side]
        if x:
            x["entry_hhmm"], x["exit_hhmm"] = hhmm(x["entry_ts"]), hhmm(x.get("exit_ts"))
            x["entry_day"] = datetime.fromtimestamp(int(x["entry_ts"]), IST).date().isoformat() if x["entry_ts"] else None


def pair_across_open(rows: List[dict]) -> List[dict]:
    """── PARITY_OPEN_PAIR_20261102 ── closed and open legs are matched in two
    separate passes, so the SAME leg open on one side and closed on the other
    came out as one MISSED + one EXTRA. 2026-11-02 Icarus: the wings 23750CE /
    22400PE, entered by both at 09:18 — the backtest held them (NEXT_OPEN
    carry), the app had them squared off from the Dashboard at 13:59 — read
    "2 missed · 2 extra · trades differ". Pair them here (same contract,
    side, type, entries within ENTRY_TOL_S, open on exactly one side) as
    MATCHED with open_side = "bt" | "app"."""
    missed = [r for r in rows if r["status"] == "MISSED"]
    extra = [r for r in rows if r["status"] == "EXTRA"]
    if not missed or not extra:
        return rows
    gone = set()
    merged = []
    for m in missed:
        b, b_open = m["bt"], bool(m.get("open"))
        best = None
        for e in extra:
            if id(e) in gone:
                continue
            a, a_open = e["app"], bool(e.get("open"))
            if a_open == b_open or a["symbol"] != b["symbol"] or a["side"] != b["side"] or a["type"] != b["type"]:
                continue
            d = abs(int(a["entry_ts"]) - int(b["entry_ts"]))
            if d <= ENTRY_TOL_S and (best is None or d < best[0]):
                best = (d, e)
        if best is None:
            continue
        e = best[1]
        gone.add(id(m)); gone.add(id(e))
        r = {"status": "MATCHED", "bt": b, "app": e["app"], "open_side": "bt" if b_open else "app"}
        _finish_row(r)
        merged.append(r)
    out = [r for r in rows if id(r) not in gone] + merged
    order = {"MATCHED": 0, "DIFF_STRIKE": 1, "MISSED": 2, "EXTRA": 3, "HEDGE": 4, "SYNTHETIC": 5}
    out.sort(key=lambda r: (order[r["status"]], (r["bt"] or r["app"])["entry_ts"]))
    return out


# ── VET_NEAR_OBS_20261106 BEGIN ─────────────────────────────────────────────────────
NEAR_PTS = 3.0          # a missed / extra Velvet decision on a bar this close to the threshold is "near-threshold"


def reclass_hedges(rows: List[dict], bt_all: List[dict]) -> List[dict]:
    """An app hedge BUY entered beside a SELL that only got paired in
    pair_across_open (open on one side) stayed EXTRA — 2026-11-06 Velvet: the
    carried 22400PE wing read "Extra in app" next to its matched 23900PE short.
    Re-test EXTRA BUY legs against every paired SELL once pairing is final."""
    if any(b["side"] == "BUY" for b in bt_all):
        return rows
    # ── VET_FEED_PARITY_20261109 ── beside ANY app SELL, paired or not: on 2026-11-09 the wings of
    # two app-only shorts (22400PE, 25450CE) read "Extra in app" and were
    # counted in the app's P/L "excl. hedges"
    sells = [r["app"] for r in rows if r["app"] and r["app"]["side"] == "SELL"]
    for r in rows:
        a = r["app"]
        if r["status"] == "EXTRA" and a and a["side"] == "BUY" and any(
                abs(a["entry_ts"] - s_["entry_ts"]) <= ENTRY_TOL_S for s_ in sells):
            r["status"] = "HEDGE"
    order = {"MATCHED": 0, "DIFF_STRIKE": 1, "MISSED": 2, "EXTRA": 3, "HEDGE": 4, "SYNTHETIC": 5}
    rows.sort(key=lambda r: (order[r["status"]], (r["bt"] or r["app"])["entry_ts"]))
    return rows


def mark_exit_missed(rows: List[dict]) -> List[dict]:
    """A leg both sides entered, that the BACKTEST closed and the app still
    holds, is an exit the app did not take — no longer a green "Matched"."""
    for r in rows:
        if r["status"] == "MATCHED" and r.get("open_side") == "app":
            r["exit_missed"] = True
    return rows


def vet_bar_index(pack: str, cfg: dict, d_from: date, d: date) -> dict:
    """The replay's own 5m bars and VET states (runner shape: warm-up sessions
    before d_from, then d_from..d, continuous), keyed by each bar's decision
    minute (its last 1m ts)."""
    from app.backtest.engine.spot_resample import resample_spot
    from app.backtest.vet.backtest_vet_runner import _norm_cfg, SESSION_OPEN_MIN
    from app.backtest.vet.vet_v1_engine import vet_states
    from app.engine.vet.vet_live_signal_engine import bar_margins
    rc = _norm_cfg(cfg)
    con = sqlite3.connect(pack)
    con.row_factory = sqlite3.Row
    try:
        def days(sql, args):
            return [date.fromisoformat(r[0]) for r in con.execute(sql, args)]
        lo, hi = day_start(d_from), day_start(d) + 86400
        rng = days("SELECT DISTINCT date(ts,'unixepoch','+5 hours','+30 minutes') d FROM backtest_candles_1m "
                   "WHERE underlying='NIFTY' AND instrument_type='SPOT' AND ts>=? AND ts<? ORDER BY d", (lo, hi))
        warm = days("SELECT DISTINCT date(ts,'unixepoch','+5 hours','+30 minutes') d FROM backtest_candles_1m "
                    "WHERE underlying='NIFTY' AND instrument_type='SPOT' AND ts<? ORDER BY d DESC LIMIT ?",
                    (lo, int(rc["warmup_sessions"])))[::-1]
        bars = []
        for x in warm + rng:
            ds = day_start(x)
            rows = [dict(r) for r in con.execute(
                "SELECT ts, open, high, low, close FROM backtest_candles_1m WHERE underlying='NIFTY' "
                "AND instrument_type='SPOT' AND ts>=? AND ts<? ORDER BY ts", (ds, ds + 86400))]
            bars += resample_spot(rows, int(rc["timeframe_minutes"]), ds + SESSION_OPEN_MIN * 60)
    finally:
        con.close()
    st = vet_states(bars, ema_fast1=rc["ema_fast1"], ema_fast2=rc["ema_fast2"],
                    trend_len=rc["trend_len"], range_len=rc["range_len"])
    out = {}
    for i, (b, s_) in enumerate(zip(bars, st)):
        if s_.valid and b.ts >= day_start(d_from):
            out[int(b.last1m_ts)] = {"bar_ts": int(b.ts), "cond": int(s_.condition),
                                     "prev": int(st[i - 1].condition) if i else 0, **bar_margins(b, s_)}
    return {"bars": out, "sell": str(rc.get("leg_action") or "BUY").upper() == "SELL",
            "tf": int(rc["timeframe_minutes"])}


def _live_bar(d: date, bar_ts: int, tf: int = 5) -> Optional[dict]:
    """Velvet's own LIVE candle for that bar, from ~/.scalp-app/vet_capture
    (kept since VET_NEAR_OBS_20261106) — None for earlier days or when absent."""
    import json
    try:
        from app.utils.app_paths import APP_HOME
        f = Path(str(APP_HOME)) / "vet_capture" / f"{d.isoformat()}.jsonl"
        if not f.exists():
            return None
        mins = {}
        for ln in f.read_text().splitlines():
            try:
                c = json.loads(ln)
            except Exception:
                continue
            if c.get("sym") == "SPOT" and bar_ts <= int(c.get("ts") or 0) < bar_ts + tf * 60:
                mins[int(c["ts"])] = c
        if not mins:
            return None
        ks = sorted(mins)
        return {"open": float(mins[ks[0]]["open"]), "close": float(mins[ks[-1]]["close"]), "minutes": len(ks)}
    except Exception:
        return None


def tag_vet_near(rows: List[dict], idx: dict, d: date) -> List[dict]:
    """For every Velvet difference — a missed entry, a missed exit, an extra
    SELL — measure how close the deciding 5m bar was to the trend test. Under
    NEAR_PTS points the row is near-threshold: live and recorded candles
    differ by about that much, so landing either side of the line is normal."""
    bars, sell, tf = idx.get("bars") or {}, idx.get("sell", True), int(idx.get("tf") or 5)

    def want(leg) -> Optional[int]:
        t = (leg or {}).get("type")
        if t not in ("CE", "PE"):
            return None
        up = (t == "PE") if sell else (t == "CE")
        return 1 if up else -1

    def at(ts) -> Optional[dict]:
        if not ts:
            return None
        return bars.get(int(ts) - int(ts) % 60)

    for r in rows:
        b, a = r["bt"], r["app"]
        if r["status"] == "MISSED" and b and b["side"] == "SELL":
            bar, tgt = at(b["entry_ts"]), want(b)
        elif r.get("exit_missed") and b:
            bar = at(b.get("exit_ts"))
            tgt = bar["cond"] if bar else None
        elif r["status"] == "EXTRA" and a and a["side"] == "SELL":
            bar, tgt = at(a["entry_ts"]), want(a)
        else:
            continue
        if not bar or tgt is None:
            continue
        if tgt == 1:
            m = bar["to_up"]
        elif tgt == -1:
            m = bar["to_down"]
        else:                                              # a flat (0) exit: the EMA cross decides
            m = bar["ema_gap"]
        r["near_pts"] = round(abs(float(m)), 2)
        r["near"] = abs(float(m)) < NEAR_PTS
        r["near_bar"] = hhmm(bar["bar_ts"])
        r["near_detail"] = {k: bar[k] for k in ("open", "close", "ch_top", "ch_bot", "ema_gap", "to_up", "to_down")}
        lv = _live_bar(d, bar["bar_ts"], tf)
        if lv:
            r["near_live"] = lv

    # ── VET_FEED_PARITY_20261109 ── one-bar TIMING differences on paired legs: the side that acted
    # first did so on a bar the other side read the other way. Measure that bar
    # (2026-11-09: backtest flipped on the 14:10 bar by 0.04 pts, the app one
    # bar later). Entries always; exits only when the earlier side's exit was a
    # FLIP (an expiry exit 1 min apart is not a bar decision).
    def _tmark(r, bar, tgt, which, first):
        if not bar or tgt is None:
            return
        m = bar["to_up"] if tgt == 1 else bar["to_down"] if tgt == -1 else bar["ema_gap"]
        pts = round(abs(float(m)), 2)
        if r.get("tnear_pts") is None or pts < r["tnear_pts"]:
            r.update({"tnear_pts": pts, "tnear": pts < NEAR_PTS, "tnear_bar": hhmm(bar["bar_ts"]),
                      "tnear_which": which, "tnear_first": first})
            lv = _live_bar(d, bar["bar_ts"], tf)
            if lv:
                r["tnear_live"] = lv

    for r in rows:
        b, a = r["bt"], r["app"]
        if r["status"] not in ("MATCHED", "DIFF_STRIKE") or not b or not a or b["side"] != "SELL":
            continue
        ed = r.get("entry_delta_min")
        if ed is not None and abs(ed) >= 1:
            first = "backtest" if ed > 0 else "app"
            leg = b if ed > 0 else a
            _tmark(r, at(leg["entry_ts"]), want(leg), "entry", first)
        xd = r.get("exit_delta_min")
        if xd is not None and abs(xd) >= 1:
            first = "backtest" if xd > 0 else "app"
            leg = b if xd > 0 else a
            if str(leg.get("reason") or "").upper() == "FLIP" and leg.get("exit_ts"):
                bar = at(leg["exit_ts"])
                tgt = (bar["cond"] if (bar and first == "backtest") else
                       (-want(leg) if want(leg) is not None else None))
                _tmark(r, bar, tgt, "exit", first)
    return rows
# ── VET_NEAR_OBS_20261106 END ───────────────────────────────────────────────────────


# ── PICK_RECORD_20261218 BEGIN ── (TD-297) a different strike that was only a tie at the cap ──────
# Both sides pick the dearest premium at or under the leg's cap. The backtest reads the close of the
# minute before entry, the app a quote at the start of the entry minute (some seconds into it before
# ENTRY_ON_TIME_20270101), so a strike sitting at the cap can fall on either side. Such a row is still "Different strike", but it now says so, with
# the cap and the two prices: the app's from its pick record (exports/picks), the backtest's from
# the replay's own candles. A leg entered on an earlier day is marked "carried in", so the same
# pick is not read as a new difference on the day it is closed.
STRIKE_STEP = 50
CAP_TIE_MAX_S = 90          # picks further apart than this are a timing difference, not a tie


def cap_candles(pack: str, bt: List[dict], legs: List[dict]) -> dict:
    """{symbol: [(ts, open, high, low, close)]} around the entries, read while the pack exists."""
    both = [l for l in list(bt or []) + list(legs or []) if l.get("symbol") and l.get("entry_ts") and not l.get("synthetic")]
    if not both:
        return {}
    ts = [int(l["entry_ts"]) for l in both]
    out: dict = {}
    c = sqlite3.connect(pack)
    try:
        for sym in sorted({l["symbol"] for l in both})[:80]:
            out[sym] = [tuple(r) for r in c.execute(
                "SELECT ts, open, high, low, close FROM backtest_candles_1m WHERE tradingsymbol=? AND ts>=? AND ts<=? ORDER BY ts",
                (sym, min(ts) - 600, max(ts) + 120))]
    finally:
        c.close()
    return out


def _bt_view(cidx: dict, b: dict, other: str, max_age_s: int = 180) -> Tuple[float, List[float]]:
    """(the runner's price of its own strike, the prices it may have had for `other`; [] = cannot be told).
    The runners do not all pick on the same candle: the close of the candle before the entry minute
    (a morning entry, Tigris), or the open or the close of the entry minute's own candle (an Icarus /
    Icefield adjustment buy, a second condor). So no candle is assumed: a reading is used only when
    it reproduces the runner's own entry price for its own strike. More than one reading can do so
    (a close of 3.20 followed by an open of 3.20): every such price for the other strike is returned,
    and a tie is only called when all of them say so. No label is better than a comforting wrong one."""
    ts, own = int(b["entry_ts"]), float(b["entry"])

    def before(sym):
        best = None
        for c in cidx.get(sym) or []:
            if c[0] < ts and ts - c[0] <= max_age_s:
                best = c
        return float(best[4]) if best and best[4] else None

    def at(sym, k):
        for c in cidx.get(sym) or []:
            if c[0] <= ts < c[0] + 60:
                return float(c[k]) if c[k] else None
        return None

    reads = (before, lambda s: at(s, 1), lambda s: at(s, 4))
    seen = []
    for rd in reads:
        mine = rd(b["symbol"])
        if mine is not None and abs(mine - own) <= 0.011:
            seen.append(rd(other))
    if not seen or any(v is None for v in seen):
        return own, []
    return own, sorted(set(seen), key=seen.index)


def _cap_tie(b: dict, a: dict, rec: Optional[dict], cidx: dict) -> dict:
    own, others = _bt_view(cidx, b, a["symbol"])
    outs = [_cap_tie_at(b, a, rec, own, o) for o in (others or [None])]
    if len({o["tie"] for o in outs}) > 1:          # the readings disagree: not known
        outs[0].update(tie=None, text=None)
    return outs[0]


def by_cap(sid: str, side: str) -> bool:
    """── ENTRY_ON_TIME_20270101 ── is this leg's strike the dearest under a premium cap? Velvet's short is not: it is chosen by its
    distance from the index, so it can never be a tie at the cap."""
    return not (sid == "VET_V1" and side == "SELL")


def _left_out(rec: Optional[dict]) -> Optional[str]:
    """── ENTRY_ON_TIME_20270101 ── (DEF-445) LIVE: the strike the cap gives from the prices on record, when the app took a cheaper
    one. Nothing but the account guard does that (broker_truth.open_block): the contract was not free on the account, because a
    trade was open or on its way in it, or an old stop order stood in it. The record does not say which. A paper book has no
    guard, and a wing taken for want of any under the cap is no case of it."""
    if not rec or rec.get("book") != "LIVE" or not rec.get("pick") or rec.get("fallback") or rec.get("px") is None:
        return None
    under = [(float(x[1]), str(x[0])) for x in rec.get("near") or [] if len(x) >= 2 and float(x[1]) <= float(rec["cap"])]
    best = max(under, default=None)
    return best[1] if best and best[1] != rec["pick"] and best[0] > float(rec["px"]) else None


def _cap_tie_at(b: dict, a: dict, rec: Optional[dict], own: float, other: Optional[float]) -> dict:
    steps = int(round(abs((a.get("strike") or 0) - (b.get("strike") or 0)) / STRIKE_STEP))
    apart = abs(int(a["entry_ts"]) - int(b["entry_ts"]))
    bs, as_ = b["symbol"], a["symbol"]
    bt_saw = {bs: own, as_: other}
    near = {str(x[0]): float(x[1]) for x in ((rec or {}).get("near") or []) if len(x) >= 2}
    app_saw = {as_: ((rec or {}).get("px") or near.get(as_) or float(a["entry"])), bs: near.get(bs)}
    cap = float(rec["cap"]) if rec and rec.get("cap") is not None else None
    # the contract the cap decides on: the dearer of the two (a lower CE strike, a higher PE strike)
    if other is not None and own != other:
        hi = bs if own > other else as_
    else:
        lower = bs if (b.get("strike") or 0) < (a.get("strike") or 0) else as_
        hi = lower if str(a.get("type") or "").upper() == "CE" else (as_ if lower == bs else bs)
    out = {"tie": None, "steps": steps, "cap": cap, "sym": hi, "bt_px": bt_saw.get(hi), "app_px": app_saw.get(hi),
           "at": (rec or {}).get("at"), "recorded": bool(rec), "text": None}
    if apart > CAP_TIE_MAX_S:
        out["tie"] = "no"
        out["text"] = f"picked {apart / 60:.0f} min apart: a timing difference, not a tie at the cap"
        return out
    if _left_out(rec) == bs:                               # ── ENTRY_ON_TIME_20270101 ── (DEF-445)
        out.update(tie="blocked", sym=bs, bt_px=own, app_px=near.get(bs))
        out["text"] = (f"the app would have taken {bs} too (₹{near[bs]:.2f}, cap ₹{cap:g}), but it was not free on the account "
                       f"(another trade or an old stop order in it): it took the next strike")
        return out
    if cap is not None and other is not None and app_saw[bs] is not None:
        def rule(saw):
            ok = [s for s in (bs, as_) if saw[s] <= cap]
            return max(ok, key=lambda s: saw[s]) if ok else None
        tie = rule(bt_saw) == bs and rule(app_saw) == as_
        out["tie"] = "yes" if tie else "no"
        out["text"] = ((f"tie at the cap ₹{cap:g}: {hi} was ₹{bt_saw[hi]:.2f} on the backtest's candle and "
                        f"₹{app_saw[hi]:.2f} when the app picked" + (f" ({out['at']})" if out["at"] else ""))
                       if tie else f"the prices on record do not explain this by the app's cap ₹{cap:g}")
        return out
    # No record of what the app saw (an earlier day, or another machine's book). One case still follows
    # from the rule itself: the backtest passed over the dearer strike at a price ABOVE what the app then
    # took that same strike at, one strike apart. With one cap on both sides, the cap lies between the two.
    # The other direction (the backtest took the dearer strike) proves nothing without the cap: no label.
    if steps == 1 and other is not None and hi == as_ and other > float(a["entry"]) > own:
        out["tie"] = "likely"
        out["app_px"] = float(a["entry"])
        out["text"] = (f"likely a tie at the cap: {hi} was ₹{other:.2f} on the backtest's candle; "
                       f"the app took it at ₹{float(a['entry']):.2f}")
    return out


def tag_cap_ties(rows: List[dict], sid: str, book: str, d: date, cidx: dict, picks_root=None) -> List[dict]:
    """Marks carried-in legs and explains DIFF_STRIKE rows. Never raises; a row it cannot read is left as it is."""
    try:
        from app.engine import pick_record as PR
    except Exception:
        PR = None
    cache: dict = {}

    def recs(day: str) -> list:
        if day not in cache:
            cache[day] = PR.load(day, picks_root) if PR else []
        return cache[day]

    for r in rows:
        try:
            b, a = r.get("bt"), r.get("app")
            if r.get("status") in ("MATCHED", "DIFF_STRIKE") and a and a.get("entry_day") and a["entry_day"] < d.isoformat():
                r["carried_in"] = True
            if r.get("status") != "DIFF_STRIKE" or not a or not b or not by_cap(sid, a.get("side")):
                continue
            rec = PR.find(recs(a.get("entry_day") or d.isoformat()), sid, book, a["symbol"], a["entry_ts"], action=a.get("side")) if PR else None
            r["cap_tie"] = _cap_tie(b, a, rec, cidx or {})
        except Exception:
            continue
    return rows
# ── PICK_RECORD_20261218 END ────────────────────────────────────────────────────────────────


# ── PARITY_STOP_NEAR_20261221 BEGIN ── (DEF-234, TD-318) ─────────────────────────────────────
# 21 Dec 2026 Icarus "✗ 1 missed, 1 exit missed": both sides sold 25600PE at 09:18, the backtest at 79.95 (the
# 09:17 candle's close), the app at 81.25 (its tick at 09:18:02). A 42% stop is 113.53 against 115.38; the day's
# high, 113.95 at 10:23, lay between them. The backtest stopped out and bought its adjustment 25550PE; the app,
# rightly by its own entry, held on. Not a trading fault: the label says so, and the adjustment counts with it.
STOP_NEAR_SIDS = ("IC_V2", "IC_V4", "TSG_V2")     # ── PARITY_STOP_NEAR2_20261222 ── + Tigris 2 (its MTM stop)
STOP_TOL = 0.06               # a fill's rounding to the tick, and a stop's own rounding
STOP_FOLLOW_S = 300           # an adjustment opened this soon after a stop is that stop's follow-on


def stop_candles(pack: str, bt: List[dict], legs: List[dict], d: date) -> dict:
    """{symbol: [(ts, open, high, low, close)]} for the day of every leg a side closed on a stop that day."""
    ds, de = day_start(d), day_start(d) + 86400
    syms, first = set(), {}
    mtm = False
    for l in list(bt or []) + list(legs or []):
        why = str(l.get("reason") or "").upper()
        # ── PARITY_STOP_NEAR2_20261222 ── a trailing exit (TP) and the basket's MTM stop are read too
        if why in ("SL", "TP", "MTM_SL") and l.get("symbol") and l.get("exit_ts") and ds <= int(l["exit_ts"]) < de:
            syms.add(l["symbol"])
            mtm = mtm or why == "MTM_SL"
    if mtm:                                                # every leg held that day makes the basket's MTM
        for l in list(bt or []) + list(legs or []):
            if (l.get("symbol") and l.get("entry_ts") and int(l["entry_ts"]) < de
                    and (not l.get("exit_ts") or int(l["exit_ts"]) >= ds)):
                syms.add(l["symbol"])
    if not syms:
        return {}
    for l in list(bt or []) + list(legs or []):
        if l.get("symbol") in syms and l.get("entry_ts"):
            first[l["symbol"]] = min(first.get(l["symbol"], de), int(l["entry_ts"]))
    out: dict = {}
    c = sqlite3.connect(pack)
    try:
        for sym in sorted(syms)[:20]:
            out[sym] = [tuple(r) for r in c.execute(
                "SELECT ts, open, high, low, close FROM backtest_candles_1m WHERE tradingsymbol=? AND ts>=? AND ts<? ORDER BY ts",
                (sym, min(first.get(sym, ds), ds) - 60, de))]
    finally:
        c.close()
    return out


def _stop_setting(cfg: dict, side: str, typ: str) -> Optional[Tuple[float, str]]:
    """The one (sl_val, sl_mode) a leg of this side and type runs with; None when none, or more than one."""
    try:
        from app.backtest.ic import backtest_ic_runner as R
        legs = (cfg or {}).get("legs") or R.DEFAULT_LEGS
        adj = (cfg or {}).get("adjust") or (R.DEFAULT_ADJUST if (cfg or {}).get("adjust_on_sl") else {})
    except Exception:
        return None
    seen = set()
    for l in legs:
        if int(l.get("lots") or 0) <= 0 or str(l.get("opt_type") or "").upper() != typ:
            continue
        if str(l.get("action") or "").upper() == side and float(l.get("sl_val") or 0) > 0:
            seen.add((float(l["sl_val"]), str(l.get("sl_mode") or "pct")))
        a = adj.get(l.get("id")) if side == "BUY" and str(l.get("action") or "").upper() == "SELL" else None
        if (cfg or {}).get("adjust_on_sl") and a and a.get("enabled", True) and float(a.get("sl_val") or 0) > 0:
            seen.add((float(a["sl_val"]), str(a.get("sl_mode") or "pct")))
    return seen.pop() if len(seen) == 1 else None


def _stop_near(r: dict, cfg: dict, sidx: dict, d: date) -> Optional[dict]:
    b, a = r.get("bt"), r.get("app")
    if r.get("status") != "MATCHED" or not b or not a:
        return None
    ds, de = day_start(d), day_start(d) + 86400
    stopped = [k for k, x in (("bt", b), ("app", a)) if str(x.get("reason") or "").upper() == "SL"
               and x.get("exit_ts") and ds <= int(x["exit_ts"]) < de]
    if len(stopped) != 1:
        return None
    s = stopped[0]
    o = "app" if s == "bt" else "bt"
    xs, xo = r[s], r[o]
    if xo.get("exit_ts") and int(xo["exit_ts"]) < int(xs["exit_ts"]):
        return None                                        # the other side was out first: no stop to compare
    side, typ = b["side"], str(b.get("type") or "").upper()
    st = _stop_setting(cfg, side, typ)
    if not st:
        return None
    from app.backtest.ic.ic_v1_engine import sl_price
    lv = {k: sl_price(side, float(r[k]["entry"]), st[0], st[1]) for k in ("bt", "app")}
    if lv["bt"] is None or lv["app"] is None or xs.get("exit") is None:
        return None
    sell = side == "SELL"
    # the stopped side's exit must be its own stop (or a gap through it), or this is some other exit
    if (float(xs["exit"]) < lv[s] - STOP_TOL) if sell else (float(xs["exit"]) > lv[s] + STOP_TOL):
        return None
    t0 = max(int(b["entry_ts"]), int(a["entry_ts"]))
    t1 = int(xo["exit_ts"]) if xo.get("exit_ts") else de
    cs = [c for c in (sidx or {}).get(b["symbol"]) or [] if c[0] + 60 > t0 and c[0] < t1 and c[2] and c[3]]
    if not cs:
        return None
    ext = max(cs, key=lambda c: c[2]) if sell else min(cs, key=lambda c: c[3])
    x = float(ext[2] if sell else ext[3])
    word = "high" if sell else "low"
    who = {"bt": "backtest", "app": "app"}
    out = {"near": False, "stopped": s, "bt_stop": round(lv["bt"], 2), "app_stop": round(lv["app"], 2),
           "extreme": round(x, 2), "at": hhmm(int(ext[0])), "pct": st[0] if st[1] == "pct" else None}
    between = (lv[s] - STOP_TOL <= x < lv[o]) if sell else (lv[o] < x <= lv[s] + STOP_TOL)
    if between:
        out["near"] = True
        out["text"] = (f"the entries put the stops at backtest {lv['bt']:.2f} / app {lv['app']:.2f}; "
                       f"the {word} {x:.2f} ({out['at']}) passed only the {who[s]}'s")
    else:
        out["text"] = (f"the stops were backtest {lv['bt']:.2f} / app {lv['app']:.2f} and the {word} {x:.2f} "
                       f"({out['at']}): not explained by the two entry prices")
    return out


# ── PARITY_STOP_NEAR2_20261222 BEGIN ── (TD-323) ─────────────────────────────────────────────────────────
# Two more levels hang on each side's own entry price. 22 Dec 2026, Dhivakar's VPS:
#  · Icefield's adjustment buy 25550PE: the backtest at 76.55, the app at 86.75. The trailing exit arms on a close
#    75% over entry (133.96 / 151.81); the morning's best close, 139.6 at 10:33, armed only the backtest's, which
#    trailed out at 10:46 (+3,250); the app's armed at 11:19 and trailed out at 13:28 (+16,744).
#  · Tigris 2: the basket's MTM stop ₹3,500. At the 10:04 close the backtest's MTM was −3,526, the app's −3,367
#    (its entries took ₹159 more credit): the backtest stopped at 10:05, the app at 10:33.
def _trail_setting(cfg: dict, typ: str) -> Optional[Tuple[float, float]]:
    """The one (trail_arm %, trail_pct %) an adjustment buy of this type runs with; None when none, or several."""
    try:
        from app.backtest.ic import backtest_ic_runner as R
        legs = (cfg or {}).get("legs") or R.DEFAULT_LEGS
        adj = (cfg or {}).get("adjust") or (R.DEFAULT_ADJUST if (cfg or {}).get("adjust_on_sl") else {})
    except Exception:
        return None
    if not (cfg or {}).get("adjust_on_sl"):
        return None
    seen = set()
    for l in legs:
        if (int(l.get("lots") or 0) <= 0 or str(l.get("action") or "").upper() != "SELL"
                or str(l.get("opt_type") or "").upper() != typ):
            continue
        a = adj.get(l.get("id")) or {}
        if a.get("enabled", True) and float(a.get("trail_arm") or 0) > 0 and float(a.get("trail_pct") or 0) > 0:
            seen.add((float(a["trail_arm"]), float(a["trail_pct"])))
    return seen.pop() if len(seen) == 1 else None


def _trail_near(r: dict, cfg: dict, sidx: dict, d: date) -> Optional[dict]:
    """A bought adjustment trailed out by one side well before the other: the arm level is a % over each side's
    own entry, and the best close lay between the two."""
    b, a = r.get("bt"), r.get("app")
    if r.get("status") != "MATCHED" or not b or not a or b.get("side") != "BUY":
        return None
    ds, de = day_start(d), day_start(d) + 86400
    tp = [k for k, x in (("bt", b), ("app", a)) if str(x.get("reason") or "").upper() == "TP"
          and x.get("exit_ts") and ds <= int(x["exit_ts"]) < de]
    if not tp:
        return None
    e = min(tp, key=lambda k: int(r[k]["exit_ts"]))
    o = "app" if e == "bt" else "bt"
    xe, xo = r[e], r[o]
    if xo.get("exit_ts") and int(xo["exit_ts"]) - int(xe["exit_ts"]) < 60:
        return None                                        # out in the same minute: nothing to explain
    st = _trail_setting(cfg, str(b.get("type") or "").upper())
    if not st or xe.get("exit") is None:
        return None
    arm = {k: float(r[k]["entry"]) * (1 + st[0] / 100.0) for k in ("bt", "app")}
    t0, t1 = max(int(b["entry_ts"]), int(a["entry_ts"])), int(xe["exit_ts"])
    cs = [c for c in (sidx or {}).get(b["symbol"]) or [] if c[0] + 60 > t0 and c[0] <= t1 and c[4]]
    if not cs:
        return None
    best = max(cs, key=lambda c: c[4])
    bc = float(best[4])
    # the earlier side's exit must be a trailing exit off that best close (a fixed target is something else)
    if float(xe["exit"]) > bc * (1 - st[1] / 100.0) + STOP_TOL:
        return None
    who = {"bt": "backtest", "app": "app"}
    out = {"near": False, "kind": "trail", "stopped": e, "bt_arm": round(arm["bt"], 2), "app_arm": round(arm["app"], 2),
           "extreme": round(bc, 2), "at": hhmm(int(best[0])), "pct": st[0]}
    if arm[e] - STOP_TOL <= bc < arm[o]:
        out["near"] = True
        out["text"] = (f"the trailing exit arms {st[0]:g}% over entry: backtest at {arm['bt']:.2f}, app at "
                       f"{arm['app']:.2f}; the best close {bc:.2f} ({out['at']}) armed only the {who[e]}'s, "
                       f"which trailed out at {float(xe['exit']):.2f}")
    else:
        out["text"] = (f"trailing exit armed at backtest {arm['bt']:.2f} / app {arm['app']:.2f}, best close {bc:.2f} "
                       f"({out['at']}): not explained by the two entry prices")
    return out


def _mtm_level(cfg: dict) -> float:
    """Tigris 2's basket stop in ₹, as its runner reads it on the first day (per lot × the sold lots, else the total)."""
    c = cfg or {}
    pl = c.get("mtm_sl_per_lot")
    if pl is not None and str(pl).strip() != "":
        lots = max([int(l.get("lots") or 0) for l in c.get("legs") or [] if str(l.get("action") or "").upper() == "SELL"]
                   or [int(c.get("lots") or 0)])
        return abs(float(pl)) * lots
    return abs(float(c.get("mtm_sl") or 0))


def _mark(cs: list, t: int) -> Optional[float]:
    px = None
    for c in cs or []:
        if c[0] > t:
            break
        if c[4]:
            px = float(c[4])
    return px


def _mtm_near(rows: List[dict], cfg: dict, sidx: dict, d: date) -> None:
    """Tigris 2: the basket stopped on its MTM by one side, the other held. Each side's day MTM is marked on the
    same minute closes from its own entries; when the stopped side's close crossed the stop and the other side's
    never did, every leg of the basket is labelled. A stop only the hard (intraminute) check made gets no label."""
    lv = _mtm_level(cfg)
    if lv <= 0:
        return
    ds, de = day_start(d), day_start(d) + 86400
    who = {"bt": "backtest", "app": "app"}
    for e in ("bt", "app"):
        o = "app" if e == "bt" else "bt"
        hits = [r for r in rows if r.get("status") in ("MATCHED", "DIFF_STRIKE") and r.get(e)
                and str(r[e].get("reason") or "").upper() == "MTM_SL" and r[e].get("exit_ts")
                and ds <= int(r[e]["exit_ts"]) < de]
        if not hits:
            continue
        tm = min(int(r[e]["exit_ts"]) for r in hits) // 60 * 60
        basket = [r for r in hits if int(r[e]["exit_ts"]) // 60 * 60 == tm]
        if any(r[o].get("exit_ts") and int(r[o]["exit_ts"]) - tm < 60 for r in basket):
            continue                                       # the other side was out in that minute too
        legs = {k: [r[k] for r in rows if r.get(k) and r.get("status") != "SYNTHETIC"] for k in ("bt", "app")}
        if any(int(x.get("entry_ts") or 0) < ds for k in legs for x in legs[k]):
            continue                                       # a leg carried in: the day MTM is not this sum
        t0 = max(int(r[k]["entry_ts"]) for r in basket for k in ("bt", "app")) // 60 * 60
        ts = [c[0] for c in (sidx or {}).get(basket[0]["bt"]["symbol"]) or [] if t0 <= c[0] < tm]
        if not ts:
            continue

        def mtm(k, t):
            tot = 0.0
            for x in legs[k]:
                if int(x["entry_ts"]) >= t + 60:
                    continue
                if x.get("exit_ts") and int(x["exit_ts"]) <= t:
                    tot += _pnl(x) or 0.0
                    continue
                px = _mark((sidx or {}).get(x["symbol"]), t)
                if px is None:
                    return None
                tot += ((px - x["entry"]) if x["side"] == "BUY" else (x["entry"] - px)) * (x.get("qty") or 0)
            return tot

        path = [(t, mtm(e, t), mtm(o, t)) for t in ts]
        if any(m is None or n is None for _, m, n in path):
            continue
        cross = next((p for p in path if p[1] <= -lv), None)
        if cross is None:
            continue                                       # only the hard stop: not told from the closes
        low = min(path, key=lambda p: p[2])
        sn = {"near": low[2] > -lv, "kind": "mtm", "stopped": e, "level": round(lv, 2), "at": hhmm(cross[0]),
              "bt_mtm": round(cross[1] if e == "bt" else cross[2], 2),
              "app_mtm": round(cross[2] if e == "bt" else cross[1], 2)}
        gap = cross[2] - cross[1]
        if sn["near"]:
            later = (f"stopped at {hhmm(int(basket[0][o]['exit_ts']))}" if basket[0][o].get("exit_ts") else "held on")
            sn["text"] = (f"MTM stop −₹{lv:,.0f}: at the {sn['at']} close the {who[e]}'s MTM was −₹{abs(cross[1]):,.0f}, "
                          f"the {who[o]}'s −₹{abs(cross[2]):,.0f} (its entries ₹{abs(gap):,.0f} apart); "
                          f"the {who[o]} {later}")
        else:
            sn["text"] = (f"MTM stop −₹{lv:,.0f}: the {who[o]}'s MTM also reached it by the {hhmm(low[0])} close "
                          f"(−₹{abs(low[2]):,.0f}): not explained by the two entry prices")
        for r in basket:
            if not (r.get("stop_near") or {}).get("near"):
                r["stop_near"] = dict(sn)
# ── PARITY_STOP_NEAR2_20261222 END ───────────────────────────────────────────────────────────────────────


def tag_stop_near(rows: List[dict], sid: str, cfg: dict, sidx: dict, d: date) -> List[dict]:
    """A stop taken by one side only because the two entry prices put the stop levels either side of the
    bar's high (a SELL) or low (a BUY). The adjustment that side opened after it counts as the same event.
    Icarus / Icefield only; report only; never raises."""
    if sid not in STOP_NEAR_SIDS or not sidx:
        return rows
    if sid == "TSG_V2":                                    # ── PARITY_STOP_NEAR2_20261222 ── the basket's MTM stop
        try:
            _mtm_near(rows, cfg, sidx, d)
        except Exception:
            pass
    else:
        for r in rows:
            try:
                sn = _stop_near(r, cfg, sidx, d) or _trail_near(r, cfg, sidx, d)   # ── PARITY_STOP_NEAR2_20261222 ──
                if sn:
                    r["stop_near"] = sn
            except Exception:
                continue
    for r in rows:
        sn = r.get("stop_near") or {}
        if not sn.get("near") or sn.get("kind") == "trail" or not (r.get(sn.get("stopped")) or {}).get("exit_ts"):
            continue
        s = sn["stopped"]
        x = r[s]
        want = "MISSED" if s == "bt" else "EXTRA"
        for f in rows:
            g = f.get(s)
            if (f.get("status") == want and g and g["side"] == "BUY" and g.get("type") == x.get("type")
                    and 0 <= int(g["entry_ts"]) - int(x["exit_ts"]) <= STOP_FOLLOW_S and not f.get("stop_follow")):
                f["stop_follow"] = {"text": f"the {('backtest' if s == 'bt' else 'app')}'s adjustment after its "
                                            f"{x['symbol'][-7:]} stop at {hhmm(int(x['exit_ts']))}",
                                    "of": x["symbol"]}
                break
    return rows
# ── PARITY_STOP_NEAR_20261221 END ───────────────────────────────────────────────────────────────


def summarise(rows: List[dict]) -> dict:
    cnt = {k: sum(1 for r in rows if r["status"] == k) for k in ("MATCHED", "DIFF_STRIKE", "MISSED", "EXTRA", "HEDGE", "SYNTHETIC")}
    paired = [r for r in rows if r["status"] in ("MATCHED", "DIFF_STRIKE")]
    bt_pnl = sum((r.get("bt_pnl_at_app_qty") if r.get("bt_pnl_at_app_qty") is not None else (r["bt_pnl"] or 0))
                 for r in rows if r["bt"] and r["status"] != "SYNTHETIC")
    app_pnl = sum(r["app_pnl"] or 0 for r in rows if r["app"] and r["status"] != "HEDGE")
    hedge_pnl = sum(r["app_pnl"] or 0 for r in rows if r["app"] and r["status"] == "HEDGE")   # ── VET_NEAR_OBS_20261106 ──
    exit_missed = sum(1 for r in rows if r.get("exit_missed"))
    differ = [r for r in rows if r["status"] in ("MISSED", "EXTRA") or r.get("exit_missed")]
    near = [r for r in differ if r.get("near")]
    # ── PARITY_STOP_NEAR_20261221 ── a stop one side took only because its entry put the stop lower / higher
    stop_near = [r for r in rows if (r.get("stop_near") or {}).get("near")]
    stop_follow = [r for r in rows if r.get("stop_follow")]
    stop_explained = [r for r in differ if (r.get("stop_near") or {}).get("near") or r.get("stop_follow")]
    # ── VET_FEED_PARITY_20261109 ── paired legs whose timing was measured (Velvet)
    timing = [r for r in paired if r.get("tnear_pts") is not None]
    tnear = [r for r in timing if r.get("tnear")]
    same_min = sum(1 for r in paired if abs(r["entry_delta_min"]) < 1 and not r.get("open_side")
                   and (r["exit_delta_min"] is None or abs(r["exit_delta_min"]) < 1))
    # ── PARITY_POLISH_20261107 ── what the screen shows: entries and exits counted separately.
    # same_min (both ends) still decides "match"; a leg one side still holds
    # has no exit to compare, so it no longer reads as "not same minute".
    entry_same = sum(1 for r in paired if abs(r["entry_delta_min"]) < 1)
    exit_cmp = [r for r in paired if r["exit_delta_min"] is not None]
    exit_same = sum(1 for r in exit_cmp if abs(r["exit_delta_min"]) < 1)
    # ── PARITY_OPEN_PAIR_20261102 ── every exit difference is a person's exit
    exit_diff = [r for r in paired if r.get("open_side")
                 or (r["exit_delta_min"] is not None and abs(r["exit_delta_min"]) >= 1)]
    manual = [r for r in exit_diff if str((r["app"] or {}).get("reason") or "").upper() in MANUAL_REASONS]
    # ── PARITY_STOP_NEAR2_20261222 ── every exit the engines took at different times is a stop near the line
    auto_exit = [r for r in exit_diff if r not in manual]
    stop_timing = bool(auto_exit) and all((r.get("stop_near") or {}).get("near") for r in auto_exit)
    if not [r for r in rows if r["status"] not in ("HEDGE", "SYNTHETIC")]:
        verdict = "no trades on either side"
    elif (differ or timing) and len(near) + len(tnear) == len(differ) + len(timing):   # ── VET_FEED_PARITY_20261109 ── incl. timing
        verdict = "differs at a near-threshold bar"
    elif differ and stop_near and len(stop_explained) == len(differ):   # ── PARITY_STOP_NEAR_20261221 ──
        verdict = "stop near the line"
    elif cnt["MISSED"] or cnt["EXTRA"] or exit_missed:
        verdict = "trades differ"
    elif cnt["DIFF_STRIKE"]:
        verdict = "same trades, different strikes"
    elif paired and same_min == len(paired):
        verdict = "match"
    elif (paired and exit_diff and len(manual) == len(exit_diff)
          and all(abs(r["entry_delta_min"]) < 1 for r in paired)):
        verdict = "same trades, app exited manually"
    else:
        verdict = "same trades, timing differs"
    return {**{k.lower(): v for k, v in cnt.items()}, "same_minute": same_min, "paired": len(paired),
            "size_differs": sum(1 for r in rows if r.get("bt_pnl_at_app_qty") is not None),
            "open": sum(1 for r in rows if r.get("open")),
            "manual_exits": len(manual), "open_side": sum(1 for r in rows if r.get("open_side")),
            "bt_pnl": round(bt_pnl, 2), "app_pnl": round(app_pnl, 2), "verdict": verdict,
            "hedge_pnl": round(hedge_pnl, 2), "exit_missed": exit_missed,                  # ── VET_NEAR_OBS_20261106 ──
            "near_threshold": len(near) + len(tnear),                                       # ── VET_FEED_PARITY_20261109 ──
            "near_min_pts": (min([r["near_pts"] for r in near] + [r["tnear_pts"] for r in tnear])
                             if (near or tnear) else None),
            "timing_near": len(tnear),
            "entry_same_minute": entry_same, "exit_compared": len(exit_cmp), "exit_same_minute": exit_same,   # ── PARITY_POLISH_20261107 ──
            # ── PICK_RECORD_20261218 ── different strikes that were a tie at the cap; legs entered on an earlier day
            "cap_ties": sum(1 for r in rows if r["status"] == "DIFF_STRIKE" and (r.get("cap_tie") or {}).get("tie") in ("yes", "likely")),
            "cap_ties_likely": sum(1 for r in rows if r["status"] == "DIFF_STRIKE" and (r.get("cap_tie") or {}).get("tie") == "likely"),
            "cap_blocked": sum(1 for r in rows if r["status"] == "DIFF_STRIKE" and (r.get("cap_tie") or {}).get("tie") == "blocked"),   # ── ENTRY_ON_TIME_20270101 ──
            "diff_strike_carried": sum(1 for r in rows if r["status"] == "DIFF_STRIKE" and r.get("carried_in")),
            # ── PARITY_STOP_NEAR_20261221 ── stops either side of the bar's high / low, and their adjustments
            "stop_near": len(stop_near), "stop_follow": len(stop_follow), "stop_explained": len(stop_explained),
            "stop_timing": stop_timing}                                                     # ── PARITY_STOP_NEAR2_20261222 ──


# ─────────────────────────────────────────────────────────────────────
# one strategy-day
# ─────────────────────────────────────────────────────────────────────
def _bt_open(b: dict) -> bool:
    return str(b.get("reason") or "").upper() in OPEN_REASONS or not b.get("exit_ts")


# ── PARITY_RECHECK_20261202 BEGIN ── helpers (DEF-126, DEF-127) ───────────────
def leg_fp(legs: List[dict]) -> str:
    """Fingerprint of the app legs a comparison was made against: contract,
    side, size, times, prices, reason, open. A trade row corrected later (a
    tradebook recon, a fill fixed) changes it, and the stored result is
    re-run (DEF-127)."""
    import hashlib
    import json
    items = sorted([str(l.get("symbol") or ""), str(l.get("side") or ""), int(l.get("qty") or 0),
                    int(l.get("entry_ts") or 0), int(l["exit_ts"]) if l.get("exit_ts") else 0,
                    round(float(l.get("entry") or 0), 2),
                    round(float(l["exit"]), 2) if l.get("exit") is not None else None,
                    str(l.get("reason") or ""), bool(l.get("open"))] for l in (legs or []))
    return hashlib.sha1(json.dumps(items, default=str).encode()).hexdigest()[:16]


def stored_fp(res: dict) -> Optional[str]:
    """The fingerprint of a stored result: its own app_fp, else (results stored
    before PARITY_RECHECK) rebuilt from the app side of its rows. None = cannot
    tell (an error result from before PARITY_RECHECK)."""
    if res.get("app_fp"):
        return str(res["app_fp"])
    if not res.get("ok"):
        return None
    return leg_fp([r["app"] for r in res.get("rows") or [] if r.get("app")])


def _cfg_key(cfg: dict) -> str:
    import json
    return json.dumps(cfg, sort_keys=True, default=str)


def _day_variants(sid: str, cfg_day: date, d: date, cfg_raw: dict, cfg0: dict,
                  notes: List[str], cfg_provider=None) -> Tuple[List[dict], dict]:
    """Runner configs for a replay from cfg_day to d: [cfg0, …] and
    {day ISO: index} for the sessions after cfg_day (cfg_day itself and any
    earlier warm-up session use index 0). A day with no snapshot keeps the
    config of the day before it."""
    variants, keys, day_var = [cfg0], [_cfg_key(cfg0)], {}
    if d <= cfg_day:
        return variants, day_var
    raw = cfg_raw
    for iso in session_calendar(cfg_day, d):
        e = date.fromisoformat(iso)
        if not (cfg_day < e <= d):
            continue
        try:
            got, enotes = (cfg_provider or config_for)(e, sid)   # ── TRUST_PARITY_20261217 ──
        except Exception:
            got, enotes = None, []
        if got is not None:
            raw = got
            # saves during a session are already listed by cfg_day's note (it spans to d)
            notes += [f"{iso}: {n}" for n in enotes if "saved after the open" not in n]
        try:
            ce, tn = to_runner_config(sid, raw, e)
        except Exception:
            continue
        k = _cfg_key(ce)
        if k not in keys:
            keys.append(k)
            variants.append(ce)
            notes += [n for n in tn if n not in notes]
        day_var[iso] = keys.index(k)
    return variants, day_var


def _variant_of(b: dict, day_var: dict) -> int:
    ts = int(b.get("entry_ts") or 0)
    if not ts:
        return 0
    return int(day_var.get(datetime.fromtimestamp(ts, IST).date().isoformat(), 0))
# ── PARITY_RECHECK_20261202 END ──


# ── PARITY_FLAT_START_20261221 ── (DEF-233, TD-317) Velvet 21 Dec 2026: "✗ 1 extra", app −₹55,152 against a
# backtest ₹0. The replay began on the entry day of the oldest leg carried into the day (18 Dec), FLAT. But
# Velvet holds a position every night: on 18 Dec the app already held 25750PE from 17 Dec. The flat backtest
# re-opened that side at 09:19 (VET·START), which used one of the day's max_trades_per_day (2): the 09:24 flip
# was the second, so the 11:04 flip into 25900PE was blocked and the app's 21 Dec exit of it had nothing to
# pair with. Replayed from 17 Dec the day matched exactly. Now the replay starts on the last day the app
# began with NO position of that book (the chain of carries walked back, within MAX_CARRY_DAYS); when the
# chain is longer than that, the backtest's re-opening entry on the first day is not counted against Velvet's
# daily trade cap (parity_start_uncapped), as the live app never counted the position it carried.
def flat_start(sid: str, start: date, book: str, floor: date, raw: List[dict]) -> Tuple[date, bool]:
    """(day, held): walk back from `start` while the app began the day holding a leg of `book` entered on an
    earlier day, never past `floor`. held=True when it still held one on the morning of the day returned."""
    cur = start
    while True:
        legs, _ = app_legs(sid, cur, raw=raw)
        prev = [datetime.fromtimestamp(l["entry_ts"], IST).date() for l in legs
                if l["book"] == book and l["carried_in"] and l["entry_ts"]]
        if not prev:
            return cur, False
        if cur <= floor:
            return cur, True
        cur = max(min(prev), floor)


def run_day(sid: str, d: date, book: str = "PAPER", main_path=None, legs_raw: Optional[List[dict]] = None,
            cfg_provider=None, picks_root=None) -> dict:
    """── TRUST_PARITY_20261217 ── (TD-278) `legs_raw`: the app-side legs of this strategy in the store's shape
    (what fleet_today_routes._legs_for returns), for trades that did not happen on this machine (a VPS's LIVE
    book read from its mirror). `cfg_provider(day, sid, until=None) -> (settings | None, notes)`: the settings
    those trades ran with, in place of this machine's recorder. Both default to this machine's own, as before."""
    t0 = time.time()
    if sid not in SUPPORTED:
        return {"ok": False, "error": f"{sid} has no parity support (backtest runner missing or not wired)"}
    legs, anotes = app_legs(sid, d) if legs_raw is None else app_legs(sid, d, raw=legs_raw)
    legs = [l for l in legs if l["book"] == book]
    fp = leg_fp(legs)                                      # ── PARITY_RECHECK_20261202 ── what was compared
    if sid == "EMC_V1":                                    # ── EMBER_F_20270101 ──
        if legs_raw is None:
            from app.api import fleet_today_routes as F
        cfg_provider = ember_as_traded(cfg_provider or config_for, [l for l in (F._legs_for(sid, []) if legs_raw is None else legs_raw)
                                                                    if (l.get("book") or "PAPER") == book])
    # replay from the day the oldest position carried into d was entered
    first = min([datetime.fromtimestamp(l["entry_ts"], IST).date() for l in legs if l["entry_ts"]] + [d])
    d_from = max(first, d - timedelta(days=MAX_CARRY_DAYS))
    notes: List[str] = []
    if d_from < d:
        notes.append(f"position carried in from {d_from.isoformat()} — the backtest is replayed from that day")
    if first < d_from:
        notes.append(f"a leg entered on {first.isoformat()} is older than {MAX_CARRY_DAYS} days — not replayed from its entry")
    held_at_start = False                                  # ── PARITY_FLAT_START_20261221 ── (DEF-233)
    if d_from < d:
        try:
            if legs_raw is not None:
                _all = legs_raw
            else:
                from app.api import fleet_today_routes as F
                _all = F._legs_for(sid, [])
            d_flat, held_at_start = flat_start(sid, d_from, book, d - timedelta(days=MAX_CARRY_DAYS), _all)
        except Exception as _fe:
            d_flat = d_from
            notes.append(f"the carry before {d_from.isoformat()} could not be read ({type(_fe).__name__}): "
                         "replayed from that day")
        if d_flat < d_from:
            notes.append(f"the app already held a position on the morning of {d_from.isoformat()} — replayed from "
                         f"{d_flat.isoformat()}, the last day it started with none, so the backtest carries the same one")
            d_from = d_flat
        if held_at_start:
            notes.append(f"the app already held a position on the morning of {d_from.isoformat()}, more than "
                         f"{MAX_CARRY_DAYS} days back — the backtest starts that day flat")
    stores = stores_of(sid, d, cfg_provider)               # ── EMBER_F_20270101 ──
    if stores:                                             # ── VPS_PARITY_20261229 ──
        gone = candles_missing(stores, d, main_path)
        if gone:
            return _not_yet(sid, d, book, _no_candles(gone, [d.isoformat()]), notes + anotes, fp)
        if d_from == d and sid in OWN_STORES:              # an option the backtest bought last evening is sold today
            prev = [x for x in session_calendar(d, d) if x < d.isoformat()][-1]
            try:
                before = (cfg_provider or config_for)(date.fromisoformat(prev), sid)[0]
            except Exception:
                before = None
            if _in_book(before, book) and not candles_missing(OWN_STORES[sid], date.fromisoformat(prev), main_path):
                d_from = date.fromisoformat(prev)
                notes.append(f"replayed from {prev}, so that an option the backtest bought that evening is sold today")
        for x in session_calendar(d_from, d):              # a day in between that is not here would leave its trades out
            if d_from.isoformat() <= x < d.isoformat():
                gone = candles_missing(stores_of(sid, date.fromisoformat(x), cfg_provider), date.fromisoformat(x), main_path)
                if gone:
                    return _not_yet(sid, d, book, _no_candles(gone, [x]), notes + anotes, fp)
    cfg_day = d_from
    need = int(MIN_REPLAY_SESSIONS.get(sid, 1))
    if need > 1:
        prev = [date.fromisoformat(x) for x in session_calendar(d, d) if x < d.isoformat()]
        if len(prev) >= need - 1 and prev[-(need - 1)] < d_from:
            d_from = prev[-(need - 1)]
            notes.append(f"replayed from {d_from.isoformat()} (the runner needs {need} sessions in range)")
    cfg, cnotes = (cfg_provider or config_for)(cfg_day, sid, until=d)   # ── PARITY_CFG_FALLBACK_20261102 ── ── TRUST_PARITY_20261217 ──
    notes += cnotes
    if cfg is None:
        return {"ok": False, "error": f"no saved config for {sid} on {d_from} — the recorder captures it at 09:14",
                "notes": notes, "app_fp": fp}
    cfg_raw = cfg
    cfg, tnotes = to_runner_config(sid, cfg, d_from)
    notes += tnotes
    # ── PARITY_RECHECK_20261202 ── (DEF-126) a replay that spans days used the
    # FIRST day's config for every day: 16 Nov 2026 Icarus was replayed from 13
    # Nov (3 lots) although 16 Nov opened on 1 lot. Each later day now gets its
    # own opening config; one replay per distinct config, and each leg is taken
    # from the replay whose config was in force on the day it was entered.
    variants, day_var = _day_variants(sid, cfg_day, d, cfg_raw, cfg, notes, cfg_provider=cfg_provider)
    if len(variants) > 1:
        notes[:] = [n.replace(f"the replay uses {cfg_day.isoformat()}'s opening config throughout",
                              "each day is replayed with its own opening config") for n in notes]
        changed = sorted(k for k, v in day_var.items() if v)
        notes.append(f"Settings differ between the replayed days: legs entered on {', '.join(changed)} are "
                     f"replayed with that day's own opening config ({len(variants)} replays)")
    if held_at_start and sid == "VET_V1":                  # ── PARITY_FLAT_START_20261221 ── (DEF-233)
        # The live app held that position overnight: it was no entry of that day, so the backtest's re-opening
        # of it (VET·START) must not use up one of the day's max_trades_per_day either.
        cfg = dict(cfg, parity_start_uncapped=True)
        variants = [dict(v, parity_start_uncapped=True) for v in variants]
    own = bool(stores)                                     # ── VPS_PARITY_20261229 ── no day pack: the runner's own stores
    pack, pinfo = (None, {}) if own else build_pack(d, main_path, d_from=d_from)
    summ: dict = {}
    vidx = None                                            # ── VET_NEAR_OBS_20261106 ──
    cidx: dict = {}                                        # ── PICK_RECORD_20261218 ── candles around each entry
    sidx: dict = {}                                        # ── PARITY_STOP_NEAR_20261221 ── the day of each stopped leg
    try:
        # ── VET_FEED_PARITY_20261109 ── a special session inside the replay: Velvet / Timberwolf read
        # it as indicator history only (exactly what their live warm-up does);
        # strategies with no cross-day indicators replay without it, as before.
        sp = [x for x in pinfo.get("special_days") or [] if d_from.isoformat() <= x <= d.isoformat()]
        if pinfo.get("special_days"):
            if sid in HISTORY_ONLY_SIDS:
                if sp:
                    cfg = dict(cfg, history_only_days=sp)
                    variants = [dict(v, history_only_days=sp) for v in variants]   # ── PARITY_RECHECK_20261202 ──
                notes.append(f"special session(s) {', '.join(pinfo['special_days'])} included as indicator history "
                             f"only — live warm-up includes them; nothing is traded on them")
            else:
                _drop_special_spot(pack, pinfo["special_days"])
        if not own and pinfo["day_spot_bars"] < 300:       # ── VPS_PARITY_20261229 ──
            notes.append(f"only {pinfo['day_spot_bars']} spot bars that day — the replay may be incomplete")
        if not own and not pinfo["option_rows"]:           # ── VPS_PARITY_20261229 ──
            return {"ok": False, "error": f"no option data recorded for {d}", "pack": pinfo, "notes": notes,
                    "app_fp": fp}
        def one(c, s):                                    # ── VPS_PARITY_20261229 ──
            return (_replay_own(sid, d, c, d_from, s, main_path, stores) if own
                    else replay(sid, d, pack, c, d_from=d_from, summary_out=s))
        if len(variants) == 1:
            bt = one(cfg, summ)
        else:                                              # ── PARITY_RECHECK_20261202 ── (DEF-126)
            v_d = day_var.get(d.isoformat(), 0)
            bt = []
            for i, v in enumerate(variants):
                s_i: dict = summ if i == v_d else {}
                legs_i = one(v, s_i)
                if i != v_d and s_i.get("_aborted_reason"):
                    summ.setdefault("_aborted_reason", s_i["_aborted_reason"])
                bt += [b for b in legs_i if _variant_of(b, day_var) == i]
            bt.sort(key=lambda b: int(b.get("entry_ts") or 0))
            cfg = variants[v_d]
        if sid == "VET_V1":                                # ── VET_NEAR_OBS_20261106 ── bars while the pack exists
            try:
                vidx = vet_bar_index(pack, cfg, d_from, d)
            except Exception as _ve:
                notes.append(f"near-threshold check unavailable: {type(_ve).__name__}: {_ve}")
        if own and summ.get("_aborted_reason"):            # ── VPS_PARITY_20261229 ── nothing was replayed: no difference to show
            return {"ok": False, "error": f"the backtest could not run: {summ['_aborted_reason']}", "notes": notes, "app_fp": fp}
        try:                                               # ── PICK_RECORD_20261218 ── read while the pack exists
            cidx = {} if own else cap_candles(pack, bt, legs)
        except Exception:
            cidx = {}
        if sid in STOP_NEAR_SIDS:                          # ── PARITY_STOP_NEAR_20261221 ── read while the pack exists
            try:
                sidx = stop_candles(pack, bt, legs, d)
            except Exception:
                sidx = {}
    except Exception as e:
        return {"ok": False, "error": f"replay failed: {type(e).__name__}: {e}", "pack": pinfo, "notes": notes,
                "app_fp": fp}
    finally:
        try:
            if pack:                                       # ── VPS_PARITY_20261229 ── (a temporary file, never a store)
                os.unlink(pack)
        except Exception:
            pass
    ds, de = day_start(d), day_start(d) + 86400
    bt_closed = [b for b in bt if not _bt_open(b) and ds <= int(b["exit_ts"]) < de]
    bt_open = [dict(b, exit_ts=None, exit=None, reason=None, open=True) for b in bt if _bt_open(b) and b["entry_ts"] < de]
    app_closed = [l for l in legs if not l["open"]]
    app_open = [l for l in legs if l["open"]]
    rows = match(bt_closed, app_closed)
    for r in match(bt_open, app_open):
        r["open"] = True
        rows.append(r)
    rows = pair_across_open(rows)                          # ── PARITY_OPEN_PAIR_20261102 ──
    rows = mark_exit_missed(reclass_hedges(rows, bt))      # ── VET_NEAR_OBS_20261106 ──
    rows = tag_cap_ties(rows, sid, book, d, cidx, picks_root)   # ── PICK_RECORD_20261218 ── (TD-297)
    if vidx:
        rows = tag_vet_near(rows, vidx, d)
    rows = tag_stop_near(rows, sid, cfg, sidx, d)          # ── PARITY_STOP_NEAR_20261221 ── (TD-318)
    _de = summ.get("diag_emc") or {}                       # ── EMC_WARM_CLIP_20261030 ──
    if _de.get("opt_tracks"):
        notes.append(f"backtest option warm-up: {_de.get('opt_warm_bars_sum', 0)} bars over {_de['opt_tracks']} contract(s) "
                     "(compare with the live log's \"option warm bars N from K session(s)\")")
    if summ.get("_aborted_reason"):
        notes.append(f"the backtest runner aborted: {summ['_aborted_reason']}")
    elif not bt:
        sk = skip_notes(summ)
        notes.append("the backtest took no trade" + (": " + ", ".join(sk) if sk else " (no skip reason reported)"))
    total = summarise(rows)
    if sid == "EMC_V1" and stores and (total["missed"] or total["extra"] or total["diff_strike"]) and not any(l["carried_in"] or l["open"] for l in legs):
        notes.append(EMBER_DIFFERS)                        # ── EMBER_F_20270101 ── (one held overnight differs for another reason)
    if summ.get("_holes"):                                 # ── VPS_PARITY_20261229 ── the backtest had less to read than the app
        if total["verdict"] not in ("match", "no trades on either side"):
            return _not_yet(sid, d, book, "; ".join(summ["_holes"]) + f", and {SUPPORTED[sid]} reads each day against the {_back(sid)} before it",
                            notes + anotes, fp)
        notes.append("; ".join(summ["_holes"]))
    return {"ok": True, "strategy_id": sid, "name": SUPPORTED[sid], "day": d.isoformat(), "book": book,
            "replayed_from": d_from.isoformat(), "summary": total, "rows": rows, "pack": pinfo,
            "notes": notes + anotes, "took_s": round(time.time() - t0, 1), "app_fp": fp}


# ─────────────────────────────────────────────────────────────────────
# ── PARITY_DAILY_20261030 ── automatic daily parity: stored results, the
# 15:50 job, the Telegram line, history. Icarus (IC_V2) and Timberwolf
# (TMA_V2) join — their live configs already use the runners' lots shape
# (legs.N.lots / s1.main.lots), so they need no translation.
# ─────────────────────────────────────────────────────────────────────
SUPPORTED.update({"IC_V2": "Icarus", "TMA_V2": "Timberwolf"})
SUPPORTED.update({"IC_V4": "Icefield"})   # ── IC4_ICEFIELD_20261211 ──
SUPPORTED.update({"TSG_V2": "Tigris 2"})  # ── TRUST_TSG2_20261218 ──
SUPPORTED.update({"SNX_V1": "Sphinx", "BB_V3": "Beacon"})  # ── VPS_PARITY_20261229 ──
# ── PARITY_TW_20261102 ── Timberwolf used to be replayed from the session
# before the day (its runner refused a 1-session range). That gave the
# backtest ONE session of EMA warm-up against live's FIVE, so on 2026-11-02
# its EMA144 was unwarmed at 14:20 and the app's 14:21 entry read "extra".
# The runner now seeds the 5 prior sessions itself (TMA2_PRERANGE_WARMUP_
# 20261102) and accepts a 1-session range — the day is replayed on its own,
# like every other strategy (a position carried in still pulls d_from back).

_RES_SCHEMA = """
CREATE TABLE IF NOT EXISTS parity_results (
    day          TEXT NOT NULL,
    strategy_id  TEXT NOT NULL,
    book         TEXT NOT NULL,
    ok           INTEGER NOT NULL,
    verdict      TEXT,
    line         TEXT,
    result_json  TEXT NOT NULL,
    ran_at       INTEGER NOT NULL,
    source       TEXT,
    PRIMARY KEY (day, strategy_id, book)
);
"""


def _res_conn():
    from app.recorder import rec_db as RD
    c = RD.connect()
    c.executescript(_RES_SCHEMA)
    return c


def line_for(res: dict) -> str:
    """One short status for a stored result: ✓ / ⚠ / ✗ / — / !"""
    name = res.get("name") or SUPPORTED.get(res.get("strategy_id"), res.get("strategy_id"))
    tag = "" if res.get("book", "PAPER") == "PAPER" else " (live)"
    if res.get("pending"):                                 # ── VPS_PARITY_20261229 ──
        return f"{name}{tag} — not compared yet"
    if not res.get("ok"):
        return f"{name}{tag} ! {str(res.get('error') or 'error')[:60]}"
    s = res.get("summary") or {}
    v = s.get("verdict")
    paired = s.get("paired", 0)
    if v == "no trades on either side":
        return f"{name}{tag} — no trades"
    if v == "match":
        return f"{name}{tag} ✓ {paired}/{paired}"
    if v == "same trades, timing differs":
        deltas = [abs(r.get("entry_delta_min") or 0) for r in res.get("rows") or [] if r.get("entry_delta_min") is not None]
        worst = max(deltas) if deltas else 0
        if worst < 1 and s.get("stop_timing"):            # ── PARITY_STOP_NEAR2_20261222 ──
            n_man = s.get("manual_exits", 0)
            return f"{name}{tag} ⚠ stop near the line" + (f" · {n_man} manual exit{'s' if n_man != 1 else ''}" if n_man else "")
        if worst < 1:                                      # ── PARITY_OPEN_PAIR_20261102 ── entries agree:
            rws = res.get("rows") or []                    # say what differs — engine exits vs a person's
            man = lambda r: str((r.get("app") or {}).get("reason") or "").upper() in MANUAL_REASONS  # noqa: E731
            xd = [abs(r["exit_delta_min"]) for r in rws if r.get("exit_delta_min") is not None and not man(r)]
            n_open = sum(1 for r in rws if r.get("open_side") and not man(r))
            n_man = s.get("manual_exits", 0)
            parts = ([f"exit {max(xd):g} min apart"] if xd and max(xd) >= 1 else [])                 + ([f"{n_open} open on one side"] if n_open else [])                 + ([f"{n_man} manual exit{'s' if n_man != 1 else ''}"] if n_man else [])
            if parts:
                return f"{name}{tag} ⚠ " + " · ".join(parts)
        return f"{name}{tag} ⚠ entry {worst:g} min apart"
    if v == "same trades, app exited manually":            # ── PARITY_OPEN_PAIR_20261102 ──
        n = s.get("manual_exits", 0)
        return f"{name}{tag} ⚠ manual exit · {n} leg{'s' if n != 1 else ''}"
    if v == "differs at a near-threshold bar":             # ── VET_NEAR_OBS_20261106 ──
        return f"{name}{tag} ⚠ near-threshold ({s.get('near_min_pts') or 0:g} pts)"
    if v == "stop near the line":                          # ── PARITY_STOP_NEAR_20261221 ──
        return f"{name}{tag} ⚠ stop near the line"
    if v == "same trades, different strikes":
        # ── PICK_RECORD_20261218 ── say when they were ties at the cap (kept short: the evening card shows 30 characters)
        n, k = s.get("diff_strike", 0), s.get("cap_ties", 0)
        sn_ = " · stop near the line" if s.get("stop_near") else ""   # ── PARITY_STOP_NEAR2_20261222 ──
        if k and k >= n:
            return f"{name}{tag} ⚠ {n} strike tie{'s' if n != 1 else ''} at the cap" + sn_
        if n and s.get("cap_blocked", 0) >= n:             # ── ENTRY_ON_TIME_20270101 ──
            return f"{name}{tag} ⚠ {n} strike{'s' if n != 1 else ''} not free" + sn_
        return f"{name}{tag} ⚠ {n} different strike" + (f" · {k} tie{'s' if k != 1 else ''}" if k else "")
    parts = [f"{s[k]} {k}" for k in ("missed", "extra") if s.get(k)]
    if s.get("exit_missed"):                               # ── VET_NEAR_OBS_20261106 ──
        parts.append(f"{s['exit_missed']} exit missed")
    if s.get("stop_explained") and v == "trades differ":   # ── PARITY_STOP_NEAR_20261221 ── some of them, not all
        parts.append(f"{s['stop_explained']} by a stop near the line")
    return f"{name}{tag} ✗ " + (", ".join(parts) or (v or "differs"))


def store(res: dict, source: str = "manual") -> None:
    import json
    if not res.get("strategy_id") or not res.get("day"):
        return
    c = _res_conn()
    try:
        c.execute("INSERT OR REPLACE INTO parity_results (day, strategy_id, book, ok, verdict, line, result_json, ran_at, source) "
                  "VALUES (?,?,?,?,?,?,?,?,?)",
                  (res["day"], res["strategy_id"], res.get("book", "PAPER"), 1 if res.get("ok") else 0,
                   (res.get("summary") or {}).get("verdict"), line_for(res), json.dumps(res, default=str),
                   int(time.time()), source))
        c.commit()
    finally:
        c.close()


def load(d: str, sid: str, book: str) -> Optional[dict]:
    import json
    c = _res_conn()
    try:
        r = c.execute("SELECT result_json, ran_at, source FROM parity_results WHERE day=? AND strategy_id=? AND book=?",
                      (d, sid, book)).fetchone()
    finally:
        c.close()
    if not r:
        return None
    out = json.loads(r[0])
    out["stored_at"], out["stored_source"] = r[1], r[2]
    return out


def history(days: int = 10) -> List[dict]:
    c = _res_conn()
    try:
        ds = [r[0] for r in c.execute("SELECT DISTINCT day FROM parity_results ORDER BY day DESC LIMIT ?", (int(days),))]
        out = []
        for d in ds:
            out.append({"day": d, "results": [
                {"strategy_id": r[0], "name": SUPPORTED.get(r[0], r[0]), "book": r[1], "ok": bool(r[2]), "verdict": r[3],
                 "line": r[4], "ran_at": r[5], "source": r[6]}
                for r in c.execute("SELECT strategy_id, book, ok, verdict, line, ran_at, source FROM parity_results "
                                   "WHERE day=? ORDER BY strategy_id, book", (d,))]})
        return out
    finally:
        c.close()


def books_for(d: date, sid: str) -> List[str]:
    """Books to compare: from the mode saved at 09:14, plus any book in which
    the app actually holds or closed legs that day."""
    from app.recorder import rec_db as RD
    books: List[str] = []
    try:
        c = RD.connect()
        try:
            r = c.execute("SELECT mode FROM session_config WHERE day=? AND strategy_id=?", (d.isoformat(), sid)).fetchone()
        finally:
            c.close()
        mode = str(r[0] or "").upper() if r else ""
    except Exception:
        mode = ""
    if mode in ("PAPER", "PAPER_LIVE"):
        books.append("PAPER")
    if mode in ("LIVE", "PAPER_LIVE"):
        books.append("LIVE")
    try:
        legs, _ = app_legs(sid, d)
        for b in ("PAPER", "LIVE"):
            if b not in books and any(l["book"] == b for l in legs):
                books.append(b)
    except Exception:
        pass
    return books


def daily_run(d: date, source: str = "daily") -> List[str]:
    lines: List[str] = []
    for sid in SUPPORTED:
        for book in books_for(d, sid):
            try:
                res = run_day(sid, d, book)
            except Exception as e:                       # never let one strategy stop the rest
                res = {"ok": False, "strategy_id": sid, "name": SUPPORTED[sid], "day": d.isoformat(), "book": book,
                       "error": f"{type(e).__name__}: {e}"}
            res.setdefault("strategy_id", sid)
            res.setdefault("name", SUPPORTED[sid])
            res.setdefault("day", d.isoformat())
            res.setdefault("book", book)
            store(res, source)
            lines.append(line_for(res))
    return lines


def _notify(text: str) -> None:
    """── PARITY_TG_ROUTE_20261102 ── the text fallback follows the card: Daily
    Summary channels first, the personal chat only when none takes it."""
    try:
        from app.api.telegram_api import _fanout, NOTIF_DAILY_SUMMARY
        if _fanout(NOTIF_DAILY_SUMMARY, text):
            return
    except Exception:
        pass
    try:
        from app.api.telegram_api import notify_critical
        notify_critical({"severity": "info", "message": text, "mode": "LIVE", "personal": True})
    except Exception:
        pass


def parity_daily_job(now: Optional[int] = None) -> Optional[List[str]]:
    """15:50 and 16:10, Mon–Fri. Admin only; waits for the recorder's final
    pull; runs once per day (a stored daily result means done). Never raises."""
    try:
        from app.license import license_state
        if license_state.ui_level() != "admin":
            return None
        from app.recorder import rec_db as RD
        now = int(now or time.time())
        d = datetime.fromtimestamp(now, IST).date()
        if not RD.db_path().exists():
            return None
        c = _res_conn()
        try:
            st = c.execute("SELECT final_at FROM day_status WHERE day=?", (d.isoformat(),)).fetchone()
            done = c.execute("SELECT 1 FROM parity_results WHERE day=? AND source='daily' LIMIT 1", (d.isoformat(),)).fetchone()
        finally:
            c.close()
        lines: List[str] = []
        if not done and st and st[0]:
            try:                                           # ── PARITY_CARD_20261031 ── today's live fills first
                from app.slippage.slip_store import slip_fill_job
                slip_fill_job()
            except Exception:
                pass
            lines = daily_run(d, "daily")
            if lines:
                sent = False
                try:                                       # the picture; the text lines only as a fallback
                    from app.parity.parity_card import send_card
                    sent = send_card(d, lines)
                except Exception:
                    sent = False
                if not sent:
                    _notify(f"🧪 Parity · {d.strftime('%d %b')}\n" + "\n".join(lines))
            try:
                from app.event_bus.audit_logger import write_audit_log
                write_audit_log("[PARITY] daily: " + " · ".join(lines))
            except Exception:
                pass
        # ── PARITY_RECHECK_20261202 ── earlier days: never compared (DEF-128) or
        # compared against trade rows that have since been corrected (DEF-127)
        extra = catch_up(d) + recheck(d)
        if extra:
            _notify("🧪 Parity · earlier days\n" + "\n".join(extra))
            try:
                from app.event_bus.audit_logger import write_audit_log
                write_audit_log("[PARITY] earlier days: " + " · ".join(extra))
            except Exception:
                pass
        return (lines + extra) or None
    except Exception:
        return None


# ── PARITY_RECHECK_20261202 BEGIN ── earlier days (DEF-127, DEF-128) ───────────
LOOKBACK_DAYS = 10          # calendar days before today that are caught up / re-checked
MAX_RECHECKS = 12           # replays per job run (each takes seconds to a minute)


def _earlier_days(d: date) -> List[date]:
    cal = set(session_calendar(d - timedelta(days=LOOKBACK_DAYS), d))
    return [d - timedelta(days=k) for k in range(LOOKBACK_DAYS, 0, -1)
            if (d - timedelta(days=k)).isoformat() in cal]


def catch_up(d: date) -> List[str]:
    """DEF-128: a session whose recorder 'final' pull landed after 16:10 (23 Nov
    2026: on 25 Nov 07:32) was never compared — the job only looked at today.
    Any of the last LOOKBACK_DAYS sessions with a final pull and no stored
    result is compared now (source 'catchup')."""
    out: List[str] = []
    try:
        c = _res_conn()
        try:
            todo = []
            for e in _earlier_days(d):
                st = c.execute("SELECT final_at FROM day_status WHERE day=?", (e.isoformat(),)).fetchone()
                has = c.execute("SELECT 1 FROM parity_results WHERE day=? LIMIT 1", (e.isoformat(),)).fetchone()
                if st and st[0] and not has:
                    todo.append(e)
        finally:
            c.close()
        for e in todo:
            out += [f"{e.strftime('%d %b')} · {ln}" for ln in daily_run(e, "catchup")]
    except Exception:
        pass
    return out


def recheck(d: date) -> List[str]:
    """DEF-127: a stored result is re-run when the app legs it was compared
    against have changed since (a tradebook recon, a corrected fill). 16 Nov
    2026 Icarus read '1 missed' for weeks after the leg's phantom BROKER_EXIT
    was corrected to its real NEXT_OPEN exit (+₹15,132). Source 'recheck'."""
    import json
    out: List[str] = []
    try:
        days = [e.isoformat() for e in _earlier_days(d)] + [d.isoformat()]   # ── VPS_PARITY_20261229 ── d: only one still waiting for candles
        if not days:
            return out
        c = _res_conn()
        try:
            stored = c.execute("SELECT day, strategy_id, book, result_json FROM parity_results "
                               f"WHERE day IN ({','.join('?' * len(days))}) ORDER BY day", days).fetchall()
        finally:
            c.close()
        raw: dict = {}
        n = 0
        for day, sid, book, rj in stored:
            if sid not in SUPPORTED or n >= MAX_RECHECKS:
                continue
            try:
                had = json.loads(rj)
                waits = bool(had.get("pending"))          # ── VPS_PARITY_20261229 ── its candles were not here
                if waits and candles_missing(stores_of(sid, date.fromisoformat(day)), date.fromisoformat(day)):
                    continue
                if day == d.isoformat() and not waits:
                    continue
                was = stored_fp(had)
                if was is None:
                    continue
                if sid not in raw:
                    from app.api import fleet_today_routes as F
                    raw[sid] = F._legs_for(sid, [])
                e = date.fromisoformat(day)
                legs, _ = app_legs(sid, e, raw=raw[sid])
                if not waits and leg_fp([l for l in legs if l["book"] == book]) == was:
                    continue
            except Exception:
                continue                                   # cannot tell → keep what is stored
            n += 1
            try:
                res = run_day(sid, e, book)
            except Exception as ex:
                res = {"ok": False, "error": f"{type(ex).__name__}: {ex}"}
            res.setdefault("strategy_id", sid)
            res.setdefault("name", SUPPORTED[sid])
            res.setdefault("day", day)
            res.setdefault("book", book)
            if waits and res.get("pending"):               # ── VPS_PARITY_20261229 ── still something missing: nothing new to say
                continue
            store(res, "recheck")
            out.append(f"{date.fromisoformat(day).strftime('%d %b')} · {line_for(res)} "
                       f"({'its candles came later' if waits else 'trades corrected, re-run'})")
    except Exception:
        pass
    return out
# ── PARITY_RECHECK_20261202 END ──
