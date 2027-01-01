# backend/app/recorder/rec_index.py
#
# ── INDEX_RECORDER_20261229 ── (TD-423, DEF-410) the Sensex and BankNifty candles of the day, kept every trading evening.
"""Why: a Sphinx, Beacon or (since EMBER_F_20270101) Ember backtest over the last days reads Sensex and BankNifty from the Dhan downloads, which are made by
hand. On 28 and 29 Dec 2026 BankNifty was not there, the range break was judged on two indexes instead of three, and the
backtest bought at 13:02 what the live engine had bought at 12:15. Kite has these candles until the contract expires.

WHAT   the index and the options of the nearest expiry (Sensex weekly, BankNifty monthly), calls and puts, from 16 strikes under
       the day's low to 16 over its high, and every contract of the two that a strategy of this app held that day: 1-minute
       candles with open interest, the index 09:15..15:29, options to 15:44 (15:29 when they expire that day).
WHERE  recorder/SENSEX.db and recorder/BANKNIFTY.db beside NIFTY.db, the same tables (rec_db.py). corpus/*.db is only read.
WHEN   on the recorder's worker, after the NIFTY pass (so never two pulls at once, one pace for all): from 15:50 on a trading
       day, before 08:55, or on a day without trading. Never in market hours, also not when a long pull runs into them.
       A day that did not come whole is tried again every 20 minutes, TRIES times; a try that did not reach Kite does not count.
       Missed days of the last 14 are fetched too, unless the download has them. While today is not whole the Mac stays awake
       for all the tries. A day given up as incomplete is told to the owner on Telegram once and stays on the card (watch, status).
WHO    whoever records NIFTY: rec_jobs.active() (admin licence, switched on, not a server).

A day is whole ("clean" in day_status) when the index is there from 09:15 to 15:29, the list of contracts of that day is
known, every contract was answered, none had expired (a trade left open in the app in a contract that expired before that day does
not count), and the strikes around the money have candles. Readers take the options
of whole days only (backtest/util/index_days.py); a download of the same day goes before it."""
from __future__ import annotations

import json
import math
import os
from datetime import date, timedelta
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from app.recorder import rec_db as RD
from app.recorder import rec_pull as RP

FENCE = "INDEX_RECORDER_20261229"
SPEC = {"SENSEX": {"token": 265, "exch": "BFO", "step": 100, "say": "Sensex", "monthly": False},
        "BANKNIFTY": {"token": 260105, "exch": "NFO", "step": 100, "say": "BankNifty", "monthly": True}}
STRIKES = 16                             # each side of the day's range
FROM_MIN, UNTIL_MIN = 15 * 60 + 50, 8 * 60 + 55      # on a trading day Kite is asked from ... and until ...
OPT_CLOSE_MIN = 15 * 60 + 45
TRIES, RETRY_S = 5, 20 * 60
AWAKE_RETRY = 17 * 60 + 25               # while today is not whole the Mac stays awake for all the tries (rec_jobs.AWAKE_FOR_INDEX: the first)
DAYS_BACK, CATCHUP_PER_PASS = 14, 3
LIST_DAYS = 10                           # a contract list this many days old still names the day's contracts
INDEX_WHOLE = 370                        # of 375 index minutes, the first and the last among them


ALERTED_KEY, FROM_KEY = "missed_alerted", "watched_from"      # meta: the days told on Telegram; the first day this computer recorded this index


class _State:
    last_error: Optional[str] = None
    last_try = 0
    awake_day: Optional[date] = None


STATE = _State()


# ---------------------------------------------------------------- where, and what is there
def path_for(underlying: str, main_path=None) -> Path:
    """recorder/<UNDERLYING>.db beside a backtest.db (None = the app's own)."""
    return RD.db_path_for(main_path or RD.main_db_path()).with_name(f"{underlying.upper()}.db")


def whole_days(underlying: str, main_path=None) -> set:
    """The days (ISO) this computer recorded whole. Read-only, never raises."""
    from app.backtest.util import index_days as ID
    return ID.whole_days(path_for(underlying, main_path))


def corpus_has(underlying: str, day: date, main_path=None) -> bool:
    """Does the Dhan download hold this day whole (index and options)? Read-only, never raises."""
    from app.backtest.util import day_source as DS
    main = Path(str(main_path or RD.main_db_path()))
    p = main if underlying == RD.UNDERLYING else main.parent / "corpus" / f"{underlying}.db"
    try:
        if not p.is_file():
            return False
        if not DS.spot_days_held([p], day.isoformat(), day.isoformat(), underlying):
            return False
        c = DS.open_ro(p)
        try:
            return DS.dhan_chain_whole(c, day.isoformat(), underlying)
        finally:
            c.close()
    except Exception:
        return False


def day_ready(underlying: str, day) -> bool:
    """Can a backtest on this computer read this day whole: downloaded, or recorded whole? SENSEX, BANKNIFTY or NIFTY."""
    und = str(underlying).upper()
    d = date.fromisoformat(day[:10]) if isinstance(day, str) else day
    return d.isoformat() in whole_days(und) or corpus_has(und, d)


# ---------------------------------------------------------------- the contracts of a day
class Lists:
    """The contract lists, read once for a pass."""

    def __init__(self):
        self._df, self._rows = None, {}

    def now(self, und: str) -> List[dict]:
        if self._df is None:
            from app.fetcher.zerodha_instruments import load_instruments_df
            self._df = load_instruments_df()
        return RP._rows_from_df(self._df, und, SPEC[und]["exch"])

    def kept(self, und: str, d: date) -> Tuple[Optional[date], List[dict]]:
        """The newest kept list of day d or of up to LIST_DAYS before it. -> (its day, rows), (None, []) without one."""
        for n in range(LIST_DAYS + 1):
            x = d - timedelta(days=n)
            p = RP._snapshot_dir() / f"{SPEC[und]['exch']}_{x.isoformat()}.csv"
            if (und, x) not in self._rows and p.exists():
                import pandas as pd
                self._rows[(und, x)] = RP._rows_from_df(pd.read_csv(p), und, SPEC[und]["exch"])
            if self._rows.get((und, x)):
                return x, self._rows[(und, x)]
        return None, []


def contracts_of(und: str, d: date, today: date, lists: Lists) -> Tuple[List[dict], Optional[str], List[str]]:
    """-> (contracts that existed on day d and had not expired, the expiry the strategies trade that day, notes). The notes
    are empty only when the list is known to be that day's: an expired contract is in no list of today."""
    notes: List[str] = []
    try:
        cur = lists.now(und)
    except Exception as e:
        cur = []
        notes.append(f"the contract list cannot be read ({type(e).__name__})")
    try:
        _, kept = lists.kept(und, d)
    except Exception:
        kept = []
    if d < today and not kept:
        notes.append("no contract list of that day was kept")
    by = {}
    for r in kept + cur:
        if r["expiry"] >= d.isoformat():
            by.setdefault(r["token"], r)
    exps = sorted({r["expiry"] for r in by.values()})
    if not exps:
        return [], None, notes or ["no contract in the list"]
    e = max(x for x in exps if x[:7] == exps[0][:7]) if SPEC[und]["monthly"] else exps[0]
    return list(by.values()), e, notes


def band(rows: List[dict], expiry: str, lo: float, hi: float, step: int) -> List[dict]:
    a, b = (math.floor(lo / step) - STRIKES) * step, (math.ceil(hi / step) + STRIKES) * step
    return [dict(r, kind="near") for r in rows if r["expiry"] == expiry and a <= r["strike"] <= b]


# ---------------------------------------------------------------- one day of one index
def allowed(ts: int) -> bool:
    """May Kite be asked now? Never between 08:55 and 15:50 of a trading day."""
    from app.recorder import rec_jobs as RJ
    return not (RJ.is_trading_day(RP.ist_date(ts)) and UNTIL_MIN <= RP.mod_of(ts) < FROM_MIN)


def _write(conn, und: str, inst: dict, rows: list, lo: int, hi: int) -> int:
    out = []
    for r in rows or []:
        ts = RP._epoch(r)
        try:
            if ts is None or ts % 60 or not lo <= ts <= hi:
                continue
            out.append((int(inst["token"]), ts, und, inst["tradingsymbol"], inst["instrument_type"], float(inst.get("strike") or 0.0),
                        inst.get("expiry") or "", float(r["open"]), float(r["high"]), float(r["low"]), float(r["close"]),
                        int(r.get("volume") or 0), int(r.get("oi") or 0)))
        except Exception:
            continue
    if out:
        RD.write_candles(conn, out)
        conn.commit()
    return len(out)


def _index(conn, token: int, d: date) -> Tuple[int, Optional[int], Optional[int], float, float]:
    """(candles, first, last minute start, low, high) of the index on a day."""
    ds = RP.day_start(d)
    n, a, b, lo, hi = conn.execute("SELECT COUNT(*), MIN(ts), MAX(ts), MIN(low), MAX(high) FROM main.backtest_candles_1m WHERE instrument_token=? "
                                   "AND ts>=? AND ts<?", (token, ds, ds + 86400)).fetchone()
    return int(n or 0), a, b, float(lo or 0), float(hi or 0)


def _index_whole(ix: tuple, first: int, end: int) -> bool:
    return ix[0] >= INDEX_WHOLE and ix[1] == first and ix[2] == end


def pull_day(conn, kite, und: str, d: date, *, now: Optional[int] = None, lists: Optional[Lists] = None) -> dict:
    """Ask Kite for everything of day d that is not there yet, and grade the day. Never raises on a Kite error."""
    now = RP.now_ts() if now is None else int(now)
    today, ds, key, spec = RP.ist_date(now), RP.day_start(d), d.isoformat(), SPEC[und]
    first, idx_end, opt_end = ds + RP.OPEN_MIN * 60, ds + (RP.CLOSE_MIN - 1) * 60, ds + (OPT_CLOSE_MIN - 1) * 60
    lists = lists or Lists()
    said = {int(t): (s, int(e or 0)) for t, s, e in conn.execute(
        "SELECT instrument_token, status, to_ts FROM pull_log WHERE day=? ORDER BY id", (key,))}
    errors = offline = streak = lost = 0
    stopped = False

    def ask(inst, end) -> bool:
        """One contract. False = stop asking (Kite cannot be reached, or the market is about to open)."""
        nonlocal errors, offline, streak, stopped
        s, upto = said.get(int(inst["token"]), ("", 0))
        if s == "ok" and upto >= end and not (inst is spot and not _index_whole(_index(conn, spec["token"], d), first, idx_end)):
            return True
        if not allowed(RP.now_ts()):
            stopped = True
            return False
        rows, err = RP.fetch(kite, inst["token"], first, end)
        n = _write(conn, und, inst, rows, first, end)
        bad = bool(err and not rows)
        RP._log(conn, d, inst, first, end, n, "error" if bad else "ok" if n else "empty", err)
        errors += bad
        off = bad and RP._offline(err)
        offline += off
        streak = streak + 1 if off else 0
        return streak < RP.OFFLINE_STREAK

    spot = {"token": spec["token"], "tradingsymbol": f"{und}SPOT", "instrument_type": "SPOT", "strike": 0.0, "expiry": "", "kind": "spot"}
    go = ask(spot, idx_end)
    ix = _index(conn, spec["token"], d)
    n_ix, _, _, lo, hi = ix
    notes: List[str] = []
    todo: List[dict] = [spot]
    expiry = None
    if n_ix:
        rows, expiry, notes = contracts_of(und, d, today, lists)
        near = band(rows, expiry, lo, hi, spec["step"]) if expiry else []
        got = {r["token"] for r in near}
        try:
            held = RP.app_contracts(d, und)
        except Exception as e:
            held = set()
            notes.append(f"the contracts held that day cannot be read ({type(e).__name__})")
        by = {r["tradingsymbol"]: r for r in rows}
        alive = {s[:-len(f"{r['strike']:g}{r['instrument_type']}")] for s, r in by.items()}      # "SENSEX26D17": the expiries that lived on day d
        for sym in sorted(held):
            if sym not in by and alive and not sym.startswith(tuple(alive)):
                continue                                  # a trade never closed in the app, its contract expired before day d: no part of the day
            if sym not in by:
                lost += 1
                notes.append(f"held, but in no contract list: {sym}")
            elif by[sym]["token"] not in got:
                near.append(dict(by[sym], kind="held"))
        todo += near
        for r in near:
            if r["expiry"] < today.isoformat():           # Kite has forgotten it
                if said.get(r["token"], ("",))[0] not in ("ok", "empty"):
                    lost += 1
                    if said.get(r["token"], ("",))[0] != "expired":
                        RP._log(conn, d, r, None, None, 0, "expired", "expired before it was recorded")
            elif go:
                go = ask(r, idx_end if r["expiry"] == key else opt_end)
    else:
        notes.append("no index candles")
    conn.executemany("INSERT OR IGNORE INTO band (day, instrument_token, tradingsymbol, instrument_type, strike, expiry, kind, reason, added_at) "
                     "VALUES (?,?,?,?,?,?,?,?,?)", [(key, r["token"], r["tradingsymbol"], r["instrument_type"], r["strike"], r["expiry"],
                                                     r["kind"], "evening", now) for r in todo])
    conn.commit()
    if n_ix and not _index_whole(ix, first, idx_end):
        notes.append(f"{n_ix} of {RP.EXPECTED_BARS} index minutes")
    thin = _thin(conn, und, d, expiry, lo, hi) if expiry else None
    if thin:
        notes.append(thin)
    return _grade(conn, d, now, todo, notes=notes, errors=errors, lost=lost, n_ix=n_ix, offline=bool(offline), stopped=stopped)


def _thin(conn, und: str, d: date, expiry: str, lo: float, hi: float) -> Optional[str]:
    """The strikes from CHAIN_STEPS under the day's low to as many over its high: 80 % of them need candles on each side."""
    step, ds = SPEC[und]["step"], RP.day_start(d)
    a, b = (math.floor(lo / step) - RP.CHAIN_STEPS) * step, (math.ceil(hi / step) + RP.CHAIN_STEPS) * step
    have = dict(conn.execute("SELECT instrument_type, COUNT(DISTINCT strike) FROM main.backtest_candles_1m WHERE underlying=? AND expiry=? AND ts>=? AND ts<? "
                             "AND strike BETWEEN ? AND ? AND instrument_type IN ('CE','PE') GROUP BY instrument_type", (und, expiry, ds, ds + 86400, a, b)).fetchall())
    want = int((b - a) // step) + 1
    ce, pe = int(have.get("CE") or 0), int(have.get("PE") or 0)
    return None if min(ce, pe) >= RP.CHAIN_MIN_SHARE * want else f"only {ce} calls and {pe} puts of the {want} strikes around the money"


def _grade(conn, d: date, now: int, todo: list, *, notes: list, errors: int, lost: int, n_ix: int, offline: bool, stopped: bool) -> dict:
    ds, key = RP.day_start(d), d.isoformat()
    per = dict(conn.execute("SELECT instrument_token, COUNT(*) FROM main.backtest_candles_1m WHERE ts>=? AND ts<? GROUP BY instrument_token",
                            (ds, ds + 86400)).fetchall())
    whole = not (notes or errors or lost or offline or stopped)
    quality = "clean" if whole else "partial" if per else "lost"
    tries = int(RP.day_status(conn, d).get("attempts") or 0) + (0 if offline or stopped else 1)
    final = now if whole or tries >= TRIES else None
    conn.execute("INSERT OR REPLACE INTO day_status (day, band_n, pulled_n, lost_n, error_n, bars, spot_bars, completeness, quality, last_pull_at, final_at, "
                 "attempts, notes) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                 (key, len(todo), sum(1 for r in todo if per.get(r["token"])), lost, errors, sum(per.values()), n_ix, None, quality, now, final, tries,
                  json.dumps(sorted(set(notes)))[:2000] if notes else None))
    conn.commit()
    return dict(RP.day_status(conn, d), offline=offline, stopped=stopped)


# ---------------------------------------------------------------- which days, and the pass
_HAS: Dict[tuple, bool] = {}             # (index, day, the download's size and time) -> the download has the day


def _downloaded(und: str, d: date) -> bool:
    p = RD.main_db_path().parent / "corpus" / f"{und}.db"
    try:
        st = os.stat(p)
    except OSError:
        return False
    k = (und, d, st.st_size, st.st_mtime_ns)
    if k not in _HAS:
        if len(_HAS) > 200:
            _HAS.clear()
        _HAS[k] = corpus_has(und, d)
    return _HAS[k]


def due_days(now: int) -> List[Tuple[str, date]]:
    """What is still to be fetched: today from 15:50, then the missed days (newest first)."""
    from app.recorder import rec_jobs as RJ
    today, today_, back = RP.ist_date(now), [], []
    for und in SPEC:
        conn = RD.connect(path_for(und))
        try:
            for n in range(DAYS_BACK + 1):
                d = today - timedelta(days=n)
                if d < RD.CUTOVER or not RJ.is_trading_day(d) or (n == 0 and RP.mod_of(now) < FROM_MIN):
                    continue
                st = RP.day_status(conn, d)
                if st.get("final_at") or (st.get("last_pull_at") and now - int(st["last_pull_at"]) < RETRY_S):
                    continue
                if n and _downloaded(und, d):
                    continue
                (today_ if n == 0 else back).append((und, d))
        finally:
            conn.close()
    return today_ + sorted(back, key=lambda x: x[1], reverse=True)[:CATCHUP_PER_PASS]


def run(now: Optional[int] = None, *, kite_factory=None) -> dict:
    """One pass on the recorder's worker, after the NIFTY one. The caller has asked rec_jobs.active(). Never raises."""
    from app.recorder import rec_jobs as RJ
    out: dict = {"days": []}
    left: set = set()                         # indexes whose today is not over yet
    try:
        now = RP.now_ts() if now is None else int(now)
        if not allowed(now) or now < RJ.STATE.kite_backoff_until or now - STATE.last_try < RJ.KITE_BACKOFF_S and STATE.last_error:
            return out
        due = due_days(now)
        if not due:
            return out
        STATE.last_try = now
        left = {u for u, d in due if d == RP.ist_date(now)}
        kite = (kite_factory or RP.resolve_kite)()
        if kite is None:
            raise RuntimeError("no Kite session (log in to Zerodha)")
        lists = Lists()
        STATE.last_error = None
        for und, d in due:
            conn = RD.connect(path_for(und))
            try:
                if not RD.get_meta(conn, FROM_KEY):
                    RD.set_meta(conn, FROM_KEY, RP.ist_date(now).isoformat())
                r = pull_day(conn, kite, und, d, now=now, lists=lists)
            finally:
                conn.close()
            out["days"].append((und, d.isoformat(), r["quality"]))
            if d == RP.ist_date(now) and r["final_at"]:
                left.discard(und)
            RJ._audit(f"{SPEC[und]['say']} {d.isoformat()}: {'recorded whole' if r['quality'] == 'clean' else 'not whole yet' if not r['final_at'] else 'recorded in part'}"
                      f", {r['pulled_n']} of {r['band_n']} contracts" + (f" ({'; '.join(json.loads(r['notes']))})" if r.get("notes") else ""))
            if r["offline"]:
                STATE.last_error = "Kite could not be reached"
            if r["offline"] or r["stopped"]:
                break
    except Exception as e:
        STATE.last_error = f"{type(e).__name__}: {e}"[:300]
        RJ._audit(f"Sensex and BankNifty not recorded (next try in {RJ.KITE_BACKOFF_S // 60} min): {STATE.last_error}")
    if left:
        _stay_awake(now)
    return out


def _stay_awake(now: int) -> None:
    """Today is not whole after this pass: keep the Mac awake until the last try is over (once, a longer one for the running one)."""
    from app.recorder import rec_jobs as RJ
    today = RP.ist_date(now)
    if STATE.awake_day == today or RP.mod_of(now) >= AWAKE_RETRY:
        return
    old, RJ.STATE.awake = RJ.STATE.awake, None
    if RJ.ensure_awake(now, AWAKE_RETRY):
        STATE.awake_day = today
        if old is not None and old.poll() is None:
            old.terminate()
    else:
        RJ.STATE.awake = old


def missed_days(conn, und: str, today: date) -> List[dict]:
    """[{"day", "why": partial | lost}]: the days of the last DAYS_BACK this computer owed, did not get whole and tries no more, and
    that are not downloaded either. Not before its first evening."""
    since = RD.get_meta(conn, FROM_KEY)
    if not since:
        return []
    stop = max(str(since), (today - timedelta(days=DAYS_BACK)).isoformat())
    return [{"day": d, "why": q or "partial"} for d, q in conn.execute(
        "SELECT day, quality FROM day_status WHERE day>=? AND final_at IS NOT NULL AND quality<>'clean' ORDER BY day", (stop,)).fetchall()
        if not _downloaded(und, date.fromisoformat(d))]


def watch(now: Optional[int] = None, *, notify=None) -> List[tuple]:
    """After the pass: one Telegram message to the owner for the days that stay incomplete. -> the (index, day) told. The day a login or
    the network is missing is told with the NIFTY one (rec_jobs.watch_missed). Never raises."""
    from app.recorder import rec_jobs as RJ
    told: List[tuple] = []
    try:
        now = RP.now_ts() if now is None else int(now)
        if not allowed(now) or not RJ.active():
            return told
        words = []
        for und, spec in SPEC.items():
            if not path_for(und).is_file():
                continue
            conn = RD.connect(path_for(und))
            try:
                seen = json.loads(RD.get_meta(conn, ALERTED_KEY) or "{}")
                due = [m for m in missed_days(conn, und, RP.ist_date(now))
                       if not (seen.get(m["day"]) or {}).get("sent") and now - int((seen.get(m["day"]) or {}).get("at") or 0) >= RJ.ALERT_RETRY_S]
            finally:
                conn.close()
            if due:
                told += [(und, m["day"]) for m in due]
                words.append(f"{spec['say']}: " + ", ".join(f"{RJ._day_words(m['day'])} ({RJ._WHY_DAY.get(m['why'], RJ._WHY_DAY['partial'])})" for m in due) + ".")
        if told:
            sent = bool((notify or RJ._tell_owner)("MARKET DATA NOT RECORDED", "\n".join(words + [
                "The app has stopped trying. A Sphinx, Ember or Beacon backtest reads " + ("this day" if len({d for _, d in told}) == 1 else "these days")
                + " only after a download: Backtest, Backfill."])))
            for und in {u for u, _ in told}:
                conn = RD.connect(path_for(und))
                try:
                    keep = (RP.ist_date(now) - timedelta(days=2 * DAYS_BACK)).isoformat()
                    seen = {k: v for k, v in json.loads(RD.get_meta(conn, ALERTED_KEY) or "{}").items() if k >= keep}
                    seen.update({d: {"at": now, "sent": sent} for u, d in told if u == und})
                    RD.set_meta(conn, ALERTED_KEY, json.dumps(seen, sort_keys=True))
                finally:
                    conn.close()
            RJ._audit(f"Sensex or BankNifty days not whole, told on Telegram ({'sent' if sent else 'no chat took it'}): {', '.join(' '.join(x) for x in told)}")
    except Exception as e:
        RJ._audit(f"Sensex and BankNifty missed-day check failed: {e!r}")
    return told


def status() -> dict:
    """For the recorder card: {"SENSEX": {"say", "day", "quality", "at", "open", "missed"}, ...} and why the last try failed. Reads only."""
    out: dict = {"why": None, "files": {}}
    if STATE.last_error:
        from app.recorder import rec_jobs as RJ
        out["why"] = RJ.why_not(STATE.last_error)
    from app.backtest.util import day_source as DS
    for und, spec in SPEC.items():
        r, p, miss = None, path_for(und), []
        if p.is_file():
            try:
                c = DS.open_ro(p)
                try:
                    r = c.execute("SELECT day, quality, last_pull_at, final_at FROM day_status ORDER BY day DESC LIMIT 1").fetchone()
                    miss = missed_days(c, und, RP.ist_date(RP.now_ts()))
                finally:
                    c.close()
            except Exception:
                r = None
        out["files"][und] = {"say": spec["say"], "day": r and r[0], "quality": r and r[1], "at": r and r[2], "open": bool(r and not r[3]),
                             "missed": miss}
    return out
