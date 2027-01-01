# backend/app/trust/trust_job.py
#
# ── TRUST_BRIDGE_20261217 ── (TD-277, phase P2 of the backtest-trust design TD-273)
# The evening job on the admin's Mac. After the LIVE machine's nightly backup has reached the licence droplet
# it: pulls the read-only copy (trust_mirror), reads what LIVE did from it (trust_live), replays the same
# sessions here at the settings each session ran with (trust_replay), prices every fill and builds the bridge
# (trust_core), splits S into delay and spread from the order stamps, checks bookings and prints, stores the
# result in trust.db (trust_store) and sends the report to the Telegram channel "Market Makers" (trust_words.py has its
# words, telegram_api.notify_channel_report the way there; ── SLIP_REPORT_20261229 ──, TD-407: it was a personal alert).
#
# Admin licence only; a standard licence, a holiday or a copy already worked on is a no-op. Never raises into
# the scheduler. Nothing here touches the LIVE machine or this machine's own trades.
#
#   settings (~/.scalp-app/trust/settings.json, all optional):
#     "era_start": "2026-12-16"   first LIVE session of the machine being mirrored
#     "mirror_source": "<id or label>"   which backup, when more than one is offered
#     "sender": true              ── SLIP_SENDER_20261229 ── this Mac sends the reports. Without it a Mac works them out for its own Trust
#                                 page and sends nothing: every admin's Mac runs this job, and the channel wants one report, not two
#     "telegram": true            false = the sender sends nothing for now
#     "enabled": true             the evening job
#     "telegram_channel": "Market Makers"   the name of the channel the reports go to
#   the admin's own notes, beside it: calendar.csv (day, strategy, live_status, lots, flags, defect_ids,
#   clean, note) and marks.csv (day, strategy, symbol, which, cls, cause); same columns as the Mac-month study.
from __future__ import annotations

import json
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Dict, List, Optional

FENCE = "TRUST_BRIDGE_20261217"
IST = timezone(timedelta(hours=5, minutes=30))
ERA_START = "2026-12-16"                 # the VPS went LIVE on 16 Dec 2026
MAX_SESSIONS = 45                        # a run replays at most this many sessions back from the copy's day
JOB_TIMES = ((17, 10), (18, 10), (20, 10), (22, 10))      # the VPS backup uploads at 16:30 IST
BOOKING_TOL = 0.051                      # ₹: a booked price this far from the broker's is a booking difference
PRINT_TOL = 0.051                        # ₹: a fill this far outside its minute's candle is an odd print


def _audit(msg: str) -> None:
    try:
        from app.event_bus.audit_logger import write_audit_log
        write_audit_log(f"[TRUST] {msg}")
    except Exception:
        pass


def on_vps() -> bool:
    """A VPS trades LIVE: it never replays (same test as the setup routes: started by systemd)."""
    import os
    return os.environ.get("SCALP_SUPERVISED", "") == "systemd"


def is_admin() -> bool:
    from app.trust import trust_keep
    return trust_keep.is_admin()


def _trust_dir() -> Path:
    from app.utils.app_paths import APP_HOME
    return Path(APP_HOME) / "trust"


def _settings() -> dict:
    try:
        from app.trust import trust_mirror
        s = trust_mirror.load_settings()
        return s if isinstance(s, dict) else {}
    except Exception:
        return {}


def _recorder() -> Path:
    from app.recorder import rec_db
    return rec_db.db_path()


def _sessions_back(d2: date, n: int) -> date:
    """The n-th session at or before d2 (weekdays when the holiday calendar cannot be read)."""
    try:
        from app.utils.market_hours import is_trading_day
    except Exception:
        def is_trading_day(x):
            return x.weekday() < 5
    x, k = d2, 0
    while True:
        try:
            ok = is_trading_day(x)
        except Exception:
            ok = x.weekday() < 5
        if ok:
            k += 1
            if k >= n:
                return x
        x -= timedelta(days=1)
        if (d2 - x).days > 3 * n + 30:
            return x


# ── S split and the checks ───────────────────────────────────────────────────────────────────────────────
def split_delay_spread(fill_rows: List[dict], stamps: Dict[str, dict]) -> Dict[str, dict]:
    """For a priced fill whose order has a stamp (the last traded price the app saw when it sent the order):
    c = delay + spread, delay = g·(ref − D) (the price moved between the backtest's price and the send),
    spread = g·(F − ref) (what the fill paid beyond the price seen). The row gets ref_ltp, c_delay, c_spread;
    -> {sid: {"n", "S_delay", "S_spread", "S_stamped"}} over RULE fills of main legs and adjustments."""
    agg: Dict[str, list] = {}
    for r in fill_rows:
        oids = [o for o in str(r.get("order_ids") or "").split("|") if o]
        if len(oids) != 1 or r.get("c") is None or r.get("D") is None:
            continue
        ref = (stamps.get(oids[0]) or {}).get("ref_ltp")
        try:
            ref = float(ref)
        except (TypeError, ValueError):
            continue
        if ref <= 0:
            continue
        g = 1 if r["side"] == "BUY" else -1
        r["ref_ltp"] = ref
        r["c_delay"] = round(g * (ref - r["D"]), 4)
        r["c_spread"] = round(g * (r["F"] - ref), 4)
        if r.get("cls") == "RULE" and r.get("role") in ("MAIN", "ADJ"):
            agg.setdefault(r["strategy"], []).append(r)
    out = {}
    for sid, rows in agg.items():
        q = sum(x["qty"] for x in rows)
        out[sid] = {"n": len(rows), "S_delay": round(sum(x["qty"] * x["c_delay"] for x in rows) / q, 3),
                    "S_spread": round(sum(x["qty"] * x["c_spread"] for x in rows) / q, 3),
                    "S_stamped": round(sum(x["qty"] * x["c"] for x in rows) / q, 3)}
    return out


def check_rows(fill_rows: List[dict], fills: List[dict], recorder, prices=None) -> Dict[str, dict]:
    """Bookings and prints per strategy: sides with no broker fill found (unlinked), sides the app booked at
    another price than the broker's (booking_diff, and the ₹ that is), fills outside the recorder's candle of
    their minute (odd_print), sides with no recorder candle to price against (no_ref)."""
    from app.trust import trust_core as TC
    by_oid: Dict[str, list] = {}
    for f in fills:
        by_oid.setdefault(str(f.get("order_id") or ""), []).append(f)
    out: Dict[str, dict] = {}
    bars = TC.Bars(recorder, prices)
    try:
        for r in fill_rows:
            o = out.setdefault(r["strategy"], {"sides": 0, "unlinked": 0, "booking_diff": 0, "booking_rs": 0.0,
                                               "odd_print": 0, "no_ref": 0})
            o["sides"] += 1
            if "NO_REF" in str(r.get("flags") or ""):
                o["no_ref"] += 1
            if r.get("broker_px") is None:
                o["unlinked"] += 1
                continue
            diff = float(r["booked_px"]) - float(r["broker_px"])
            if abs(diff) > BOOKING_TOL:
                o["booking_diff"] += 1
                o["booking_rs"] = round(o["booking_rs"] + (1 if r["side"] == "SELL" else -1) * diff * r["qty"], 2)
                r["booking_diff"] = round(diff, 2)
            for oid in [x for x in str(r.get("order_ids") or "").split("|") if x]:
                for f in by_oid.get(oid, []):
                    t = f["ts"].replace(second=0, microsecond=0)
                    row = bars.day(r["symbol"], t.date()).get(TC._epoch(t))
                    if row and not (row[2] - PRINT_TOL <= f["px"] <= row[1] + PRINT_TOL):
                        o["odd_print"] += 1
                        r["odd_print"] = 1
    finally:
        bars.close()
    return out


# ── one run ──────────────────────────────────────────────────────────────────────────────────────────────
# ── ENTRY_ON_TIME_20270101 ── (TD-298) "Other strike": how much of it is only a tie at the cap
def other_strikes(pairs: List[dict], picks_root, recorder, prices=None, kills=(), cal=None) -> Dict[str, dict]:
    """Per strategy and view: the legs on another strike than the backtest's ("n", "rs" = their ₹, the table's own line), how many
    of them were a tie at the premium cap ("ties") or had the backtest's strike not free on the account ("blocked"), and the ₹ of
    each. What a leg was is worked out as in the parity report (parity_core), from the machine's own pick records and the
    recorder's candles, and noted on the pair; what is left over cannot be told."""
    from app.engine import pick_record as PR
    from app.parity import parity_core as PC
    from app.trust import trust_core as TC

    def leg(r, side):
        sym, at = r[f"{side}_symbol"], datetime.fromisoformat(r[f"{side}_entry"])
        p = TC.parse_symbol(sym)
        return {"symbol": sym, "strike": p["strike"], "type": p["opt"], "entry": float(r[f"{side}_entry_px"]), "entry_ts": TC._epoch(at)}
    out: Dict[str, dict] = {}
    todo = [r for r in pairs if r.get("line") == "contract"]
    if not todo:
        return out
    bars = TC.Bars(recorder, prices)
    try:
        for r in todo:
            sid, tie = r["strategy"], None
            try:
                if not PC.by_cap(sid, "SELL"):             # (Velvet's pairs are its shorts)
                    raise LookupError("no cap")
                b, a = leg(r, "bt"), leg(r, "live")
                day = datetime.fromisoformat(r["live_entry"]).date()
                rec = PR.find(PR.load(day, picks_root), sid, "LIVE", a["symbol"], a["entry_ts"])
                cidx = {s: sorted((t, *c) for t, c in bars.day(s, day).items() if abs(t - b["entry_ts"]) <= 600) for s in (b["symbol"], a["symbol"])}
                tie = PC._cap_tie(b, a, rec, cidx)["tie"]
            except Exception:
                pass
            r["cap_tie"] = tie or ""
            for view in TC.VIEWS:
                if all(TC.in_view(view, d, sid, kills, cal or {}) for d in str(r.get("days") or "").split(";") if d):
                    v = out.setdefault(sid, {}).setdefault(view, {"n": 0, "rs": 0.0, "ties": 0, "ties_rs": 0.0, "blocked": 0, "blocked_rs": 0.0})
                    rupees = float(r.get("contract") or 0)
                    v["n"], v["rs"] = v["n"] + 1, round(v["rs"] + rupees, 2)
                    k = "ties" if tie in ("yes", "likely") else "blocked" if tie == "blocked" else None
                    if k:
                        v[k], v[f"{k}_rs"] = v[k] + 1, round(v[f"{k}_rs"] + rupees, 2)
    finally:
        bars.close()
    return out


def analyse(tree, d_from: str, d_to: str, recorder=None, replay: Optional[Callable] = None,
            calendar_csv=None, marks_csv=None, label: str = "VPS", config_src: str = "RECORDED",
            cfg_by_sid: Optional[Dict[str, Dict[str, dict]]] = None, overrides=None,
            edition: Optional[Callable] = None) -> dict:
    """The whole calculation for a copy of a LIVE machine's app folder (`tree`, a .scalp-app folder) over
    d_from..d_to. `replay(sid, d1, d2, cfg_by_day)` defaults to this machine's runner (trust_replay);
    `cfg_by_sid` replaces the copy's own settings record (the Mac month has none).
    -> {"summary", "fills", "legs", "days", "pairs", "notes"}; nothing is stored."""
    from app.trust import trust_core as TC, trust_live as TL, trust_replay as TR
    tree = Path(tree)
    notes: List[str] = []
    legs, n = TL.read_legs(TL.first_path(tree / "data" / "app.db", tree / "db" / "app.db"), d_from=d_from)   # ── TRUST_VIEW_20261217 ──
    notes += n
    late = [lg for lg in legs if lg["exit_dt"] and lg["exit_dt"].date().isoformat() > d_to]
    if late:
        notes.append(f"{len(late)} leg(s) closed after {d_to} left for the next run")
        legs = [lg for lg in legs if lg not in late]
    fills, books, stamps = TL.read_fills(tree)
    if (tree / "exports" / "trust_config.json").is_file() or not (tree / "db" / "recorder_meta.db").is_file():
        cfgs, sessions, n = TL.read_configs(tree / "exports" / "trust_config.json")
    else:                                                  # ── TRUST_VIEW_20261217 ── a rescue kit's own session table
        cfgs, sessions, n = TL.read_session_configs(tree / "db" / "recorder_meta.db", d_from, d_to)
    if cfg_by_sid is not None:
        cfgs = cfg_by_sid
    else:
        notes += n
    sessions = {k: v for k, v in sessions.items() if d_from <= k[0] <= d_to}
    over = dict(TL.read_calendar_csv(calendar_csv) if calendar_csv else {})
    over.update(overrides or {})
    cal = TL.build_calendar(sessions, legs, {k: v for k, v in over.items() if d_from <= k[0] <= d_to})
    marks = TC.read_marks(str(marks_csv)) if marks_csv and Path(marks_csv).is_file() else {}
    fill_days = {f["ts"].date().isoformat() for f in fills}
    days = sorted({k[0] for k in cal})
    no_book = [d for d in days if d not in books and d in fill_days]
    if no_book:
        notes.append(f"{len(no_book)} day(s) without a day book ({no_book[0]} to {no_book[-1]}): broker prices "
                     "come from the order stamps")
    part = [d for d in days if d in books and not books[d].get("complete")]
    if part:
        notes.append("the day book was not complete when the copy was taken: " + ", ".join(part))
    sids = sorted(x for x in {lg["strategy"] for lg in legs} | {
        s for (_, s), row in cal.items() if str(row.get("live_status", "")).upper().startswith("LIVE")}
        if x in TL.SIDS)
    d1, d2 = date.fromisoformat(d_from), date.fromisoformat(d_to)
    bt, replays = {}, {}
    used_cfg: Dict[str, Dict[str, dict]] = {}              # ── TRUST_EDITION_20261218 ── the settings each replay ran with
    run = replay or (lambda sid, a, b, by_day: TR.replay_window(sid, a, b, by_day, lots=1))
    for sid in sids:
        if sid in TL.PRICE_ONLY:                           # ── SLIP_REPORT_20261229 ──
            notes.append(f"{sid}: its orders are measured; its days are not replayed (this computer has no daily BankNifty or Sensex history)")
            continue
        by_day = {k: v for k, v in (cfgs.get(sid) or {}).items() if k <= d_to}
        if not by_day:
            notes.append(f"{sid}: no settings recorded for these sessions; S is measured, the bridge is not")
            continue
        try:
            res = run(sid, d1, d2, by_day)
        except Exception as e:
            notes.append(f"{sid}: the replay failed ({type(e).__name__}); S is measured, the bridge is not")
            continue
        bt[sid] = TR.to_core_legs(res)
        used_cfg[sid] = by_day
        replays[sid] = {"legs": len(bt[sid]), "variants": res.get("variants"), "took_s": res.get("took_s")}
        notes += [f"{sid}: {x}" if not str(x).startswith(sid) else str(x) for x in res.get("notes") or []]
    recorder = Path(recorder) if recorder else _recorder()
    tag = {"era": label.lower(), "machine": label, "study": 0, "config_src": config_src}
    from app.trust import trust_prices                     # ── SLIP_REPORT_20261229 ──
    prices = trust_prices.gather(tree / "slippage" / "raw", legs, notes)
    out = TC.compute(legs, fills, cal, marks, bt, str(recorder), tag, replay_files=len(bt), prices=prices)
    s = out["summary"]
    s["window"] = {"from": d_from, "to": d_to}
    s["replays"] = replays
    s["S_split"] = split_delay_spread(out["fills"], stamps)
    s["checks"] = check_rows(out["fills"], fills, recorder, prices)
    s["last_day"] = {}                                     # ── SLIP_SENDER_20261229 ── the last day each strategy really traded
    for x in out["fills"]:
        s["last_day"][x["strategy"]] = max(x["day"], s["last_day"].get(x["strategy"], ""))
    s["live_now"] = sorted({sid for (d, sid), row in cal.items() if d == max(k[0] for k in cal)
                            and str(row.get("live_status", "")).upper().startswith("LIVE")})   # ── SLIP_REPORT_20261229 ──
    s["inputs"].update({"day_books": len(books), "order_stamps": len(stamps),
                        "sessions_recorded": len(sessions)})
    worst = max((abs(float(r.get("unexplained") or 0)) for r in out["days"]), default=0.0)
    s["unexplained_max"] = round(worst, 2)
    # ── TRUST_EDITION_20261218 ── the same sessions replayed at the app's current default settings (the shipped Edition)
    s["edition"] = {}
    kills = {tuple(x.split(" ", 1)) for x in s.get("kill_days") or []}
    try:                                                   # ── ENTRY_ON_TIME_20270101 ──
        s["other_strike"] = other_strikes(out["pairs"], tree / "exports" / "picks", recorder, prices, kills, cal)
    except Exception as e:
        notes.append(f"the legs on another strike could not be told apart ({type(e).__name__}); the other numbers stand")
    for sid in sorted(bt):
        try:
            s["edition"][sid] = edition_effect(sid, bt[sid], used_cfg.get(sid) or {}, cal, kills, d1, d2, run,
                                               (edition or _edition_cfg)(sid))
        except Exception as e:
            notes.append(f"{sid}: the Edition replay failed ({type(e).__name__}); the other numbers stand")
    # ── TRUST_WIDEN_20261217 ── a strategy outside the bridge that traded LIVE in this window is named
    s["uncovered"] = TL.uncovered(TL.first_path(tree / "data" / "app.db", tree / "db" / "app.db"), d_from)
    if worst > 0.01:
        notes.append(f"the bridge does not add up on at least one day (largest gap ₹{worst:.2f})")
    out["notes"] = notes
    return out


# ── TRUST_EDITION_20261218 ── (TD-282) the Edition replay
ED_IGNORE = ("trade_execution_mode", "enabled", "paper_lots")   # not rules: which book, on / off, the paper size


def _edition_cfg(sid: str) -> Optional[dict]:
    """The app's current default settings of a strategy (the shipped Edition), a copy; None when it has none."""
    import json
    try:
        from app.config.strategy_loader import DEFAULT_STRATEGY_CONFIGS
        c = DEFAULT_STRATEGY_CONFIGS.get(sid)
        return json.loads(json.dumps(c)) if c else None
    except Exception:
        return None


def _rules_key(sid: str, cfg: dict) -> str:
    """The settings as rules, at one lot: two sessions with the same key replay to the same trades."""
    import json
    from app.trust import trust_replay as TR
    c = TR.with_lots(sid, {k: v for k, v in (cfg or {}).items() if k not in ED_IGNORE}, 1)
    return json.dumps(c, sort_keys=True, default=str)


def _leg_net(lg: dict, cm) -> Optional[float]:
    """A replay leg's net at the replay's own size: the runner's figures when it gave them (Velvet folds its wing
    into the short), else LOCKED v4 on the leg's prices. None while it has no exit."""
    from app.trust import trust_core as TC
    if lg.get("exit_px") is None or lg.get("entry_px") is None or lg.get("exit_dt") is None:
        return None
    if lg.get("gross") is not None:
        return float(lg["gross"]) - float(lg.get("charges") or 0.0)
    return TC.leg_pnl(lg["direction"], lg["entry_px"], lg["exit_px"], lg["qty"], cm)[2]


def edition_effect(sid: str, as_run: List[dict], by_day: Dict[str, dict], cal: dict, kills: set,
                   d1: date, d2: date, run: Callable, ed_cfg: Optional[dict]) -> dict:
    """The backtest of the window's LIVE sessions twice, both at one lot: as the sessions ran (`as_run`, the
    bridge's replay legs) and at the Edition's settings (`ed_cfg`, replayed here). A leg counts on the session
    it was ENTERED; a leg still open at the window's end stays out (counted in `open`).
    -> {"same", "views": {view: {"sessions", "as_run", "edition", "diff", "diff_per_session"}}, "open", "note"}"""
    from app.trust import trust_core as TC, trust_replay as TR
    out = {"same": False, "views": {}, "open": {"as_run": 0, "edition": 0}, "note": ""}
    if not ed_cfg:
        out["note"] = "no default settings for this strategy"
        return out
    key = _rules_key(sid, ed_cfg)
    lo, hi = d1.isoformat(), d2.isoformat()
    sess = [d for d in TC.live_days(cal, sid, lo, hi)] or sorted(
        {lg["entry_dt"].date().isoformat() for lg in as_run if lg.get("entry_dt")})
    # a session with no settings of its own ran on the previous session's (as the replay does)
    cur, ran = None, {}
    for d in sorted(set(sess) | set(by_day)):
        cur = by_day.get(d, cur)
        ran[d] = cur
    out["same"] = bool(sess) and all(ran.get(d) is not None and _rules_key(sid, ran[d]) == key for d in sess)
    if out["same"]:
        ed = as_run
        out["note"] = "every session ran at the Edition's settings"
    else:
        x, every = d1, {}
        while x <= d2:
            every[x.isoformat()] = ed_cfg
            x += timedelta(days=1)
        ed = TR.to_core_legs(run(sid, d1, d2, every))
    cm = TC._charges_mod()

    def per_day(legs, which):
        tot: Dict[str, float] = {}
        for lg in legs:
            if not lg.get("entry_dt"):
                continue
            n = _leg_net(lg, cm)
            if n is None or lg["exit_dt"].date().isoformat() > hi:
                out["open"][which] += 1
                continue
            d = lg["entry_dt"].date().isoformat()
            tot[d] = tot.get(d, 0.0) + n
        return tot
    a, e = per_day(as_run, "as_run"), (per_day(ed, "edition") if not out["same"] else None)
    if e is None:
        e = a
        out["open"]["edition"] = out["open"]["as_run"]
    for view in TC.VIEWS:
        days = [d for d in sess if TC.in_view(view, d, sid, kills, cal)]
        sa, se = sum(a.get(d, 0.0) for d in days), sum(e.get(d, 0.0) for d in days)
        n = len(days)
        out["views"][view] = {"sessions": n, "as_run": round(sa, 2), "edition": round(se, 2),
                              "diff": round(se - sa, 2),
                              "as_run_per_session": round(sa / n, 1) if n else None,
                              "edition_per_session": round(se / n, 1) if n else None,
                              "diff_per_session": round((se - sa) / n, 1) if n else None}
    return out


def pick_view(views: dict, metric: str = "S") -> str:
    """CLEAN when it has anything to show, else EXCL_KILL, else ALL."""
    for v in ("CLEAN", "EXCL_KILL", "ALL"):
        d = views.get(v) or {}
        n = (d.get(metric) or {}).get("n") if metric in ("S", "W") else d.get("sessions")
        if n:
            return v
    return "ALL"


def _codename(sid: str) -> str:
    try:
        from app.config.strategy_display import codename
        return codename(sid) or sid
    except Exception:
        return sid


def line_for(summary: dict, label: str = "VPS") -> str:
    """── SLIP_REPORT_20261229 ── The evening report (trust_words.py); its second line names the machine that traded (── SLIP_SENDER_20261229 ──)."""
    from app.trust import trust_words
    return trust_words.evening(summary, _codename, label)


def _sent(sid: str, value: Optional[int] = None) -> Optional[int]:
    """── LIVE_DAY1_20261229 ── The copy (its time) whose report the channel got last; 0 = the last one did not get there; -1 = the app stopped before it was sent (── SLIP_SENDER_20261229 ──); None = not known. value: remember it."""
    p = _trust_dir() / "sent.json"
    try:
        d = json.loads(p.read_text())
    except Exception:
        d = {}
    if value is not None:
        try:
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(json.dumps({**d, sid: value}))
        except Exception as e:
            _audit(f"sent.json not written: {type(e).__name__}")
        return value
    return d.get(sid)


def _sends() -> bool:
    """── SLIP_SENDER_20261229 ── (TD-425) Is this the one Mac that sends the reports?"""
    st = _settings()
    return st.get("sender") is True and st.get("telegram", True) is not False


def _notify(text: str) -> bool:
    """── SLIP_REPORT_20261229 ── To the channel of the trust settings, "Market Makers" unless they name another."""
    try:
        from app.api.telegram_api import notify_channel_report
        return bool(notify_channel_report(text, str(_settings().get("telegram_channel") or "Market Makers")))
    except Exception as e:
        _audit(f"report not sent: {type(e).__name__}")
        return False


def run(source: Optional[str] = None, now: Optional[float] = None, pull: bool = True,
        replay: Optional[Callable] = None, notify: bool = True, force: bool = False) -> dict:
    """Pull the copy, analyse it, store the run and send the line. Never raises:
    {"state": "ok" | "current" | "off" | "failed" | "empty", …}. A copy already worked on is 'current'
    unless force."""
    from app.trust import trust_mirror as TM, trust_store as TS
    now = time.time() if now is None else now
    t0 = time.time()
    if not is_admin():
        return {"state": "off", "message": "admin licence only"}
    st = _settings()
    try:
        got = TM.pull(source or st.get("mirror_source"), now=now) if pull else {"state": "current"}
        if got.get("state") in ("off", "failed"):
            _audit(f"evening job: no copy ({got.get('message') or got.get('state')})")
            return {"state": got["state"], "message": got.get("message")}
        sid = got.get("id")
        if not sid:                                        # pull=False: the copy already held
            held = sorted(p.name for p in TM.root().iterdir() if (p / "meta.json").exists()) if TM.root().is_dir() else []
            want = source or st.get("mirror_source")
            sid = want if want in held else (held[0] if len(held) == 1 else None)
        tree = TM.tree(sid) if sid else None
        if tree is None:
            return {"state": "failed", "message": "no copy on this Mac yet"}
        meta = TM.read_meta(sid)
        label = str(meta.get("label") or "VPS")
        mirror_at = int(meta.get("latest_at") or 0) or None
        last = TS.last_run(sid, status="ok")
        if last and not force and last.get("mirror_at") == mirror_at:
            if notify and _sends() and _sent(sid) == -1:   # ── SLIP_SENDER_20261229 ── (DEF-412) worked out, then the app was closed
                _sent(sid, 0 if _notify(line_for(last.get("summary") or {}, label)) is False else int(mirror_at or 0))
            return {"state": "current", "id": sid, "run_id": last["id"]}
        d_to = datetime.fromtimestamp(mirror_at or now, IST).date()
        d_from = max(date.fromisoformat(str(st.get("era_start") or ERA_START)), _sessions_back(d_to, MAX_SESSIONS))
        if d_from > d_to:
            return {"state": "empty", "message": f"the copy is from {d_to}, before the first LIVE session {d_from}"}
        tdir = _trust_dir()
        res = analyse(tree, d_from.isoformat(), d_to.isoformat(), replay=replay, calendar_csv=tdir / "calendar.csv",
                      marks_csv=tdir / "marks.csv", label=label)
        summary, notes = res["summary"], res["notes"]
        had = _sent(sid)
        if had is None and last:
            had = last.get("mirror_at")
        send = notify and _sends() and (mirror_at is None or had != mirror_at)
        if send:
            _sent(sid, -1)                                 # ── SLIP_SENDER_20261229 ── before the run is stored: a later try of the evening sends it
        rid = TS.save_run(sid, label, d_from.isoformat(), d_to.isoformat(), mirror_at, "ok", time.time() - t0,
                          summary, notes, res, int(now))
        text = line_for(summary, label)
        _audit("evening job: " + text.replace("\n", " | "))
        # ── LIVE_DAY1_20261229 ── the channel gets the report of a copy once: "Run now" works it out again, and sends only what did not get there
        if send:
            _sent(sid, 0 if _notify(text) is False else int(mirror_at or 0))
        return {"state": "ok", "id": sid, "run_id": rid, "from": d_from.isoformat(), "to": d_to.isoformat(),
                "line": text, "notes": notes}
    except Exception as e:
        _audit(f"evening job failed: {type(e).__name__}")
        try:
            TS.save_run(str(source or "?"), None, None, None, None, "failed", time.time() - t0, None,
                        [type(e).__name__], None, int(now))
        except Exception:
            pass
        return {"state": "failed", "message": type(e).__name__}


# ── TRUST_VIEW_20261217 ── (TD-279) run on request, a rescue kit as its own source, the Friday line ──────────
_RUNNING = {"on": False}
FRIDAY_TIME = (17, 40)


def is_running() -> bool:
    return bool(_RUNNING["on"])


def run_async(**kw) -> bool:
    """run() in the background (Analytics → Trust → Run now). False when one is already going."""
    import threading
    if _RUNNING["on"]:
        return False
    _RUNNING["on"] = True

    def work():
        try:
            run(**kw)
        except Exception as e:                             # run() never raises; nothing may escape a thread
            _audit(f"run now failed: {type(e).__name__}")
        finally:
            _RUNNING["on"] = False
    threading.Thread(target=work, name="trust-run", daemon=True).start()
    return True


def import_kit(folder, d_from: str, d_to: str, source: str = "mac-month", label: str = "Mac month",
               calendar_csv=None, marks_csv=None, replay: Optional[Callable] = None, now: Optional[float] = None) -> dict:
    """Store a rescue kit (trust_export_machine.command's folder: db/app.db, db/slippage.db,
    db/recorder_meta.db) as its own source beside the VPS. Settings come from the kit's session table; the
    calendar and marks are the study's files. Admin only. -> {"state": "ok" | "off" | "failed", …}"""
    from app.trust import trust_store as TS
    now = time.time() if now is None else now
    t0 = time.time()
    if not is_admin():
        return {"state": "off", "message": "admin licence only"}
    if not (Path(folder) / "db" / "app.db").is_file():
        return {"state": "failed", "message": "not a rescue kit folder (no db/app.db)"}
    try:
        res = analyse(folder, d_from, d_to, replay=replay, calendar_csv=calendar_csv, marks_csv=marks_csv,
                      label=label, config_src="RECORDED")
        rid = TS.save_run(source, label, d_from, d_to, None, "ok", time.time() - t0, res["summary"], res["notes"],
                          res, int(now))
        _audit(f"kit imported as {source}: " + line_for(res["summary"], label).replace("\n", " | "))
        return {"state": "ok", "run_id": rid, "notes": res["notes"], "line": line_for(res["summary"], label)}
    except Exception as e:
        _audit(f"kit import failed: {type(e).__name__}")
        return {"state": "failed", "message": type(e).__name__}


def import_async(folder, d_from: str, d_to: str, source: str, label: str) -> bool:
    """── TRUST_WIDEN_20261217 ── import_kit() in the background (Analytics → Trust). False when a run or an
    import is already going. The kit's own calendar.csv / marks.csv are used when the folder has them."""
    import threading
    if _RUNNING["on"]:
        return False
    _RUNNING["on"] = True
    folder = Path(folder)

    def work():
        try:
            import_kit(folder, d_from, d_to, source=source, label=label,
                       calendar_csv=folder / "calendar.csv", marks_csv=folder / "marks.csv")
        except Exception as e:
            _audit(f"kit import failed: {type(e).__name__}")
        finally:
            _RUNNING["on"] = False
    threading.Thread(target=work, name="trust-import", daemon=True).start()
    return True


def week_text(run: dict, day_rows: List[dict], today: date) -> str:
    """The Friday report: each strategy's week (Mon..today) from the stored days (── SLIP_REPORT_20261229 ── trust_words.py)."""
    from app.trust import trust_words
    return trust_words.week(run.get("summary") or {}, day_rows, today, _codename, str(run.get("label") or ""))


def friday_job(now: Optional[float] = None) -> Optional[str]:
    """Fridays 17:40 (the week's last evening run is at 17:10): one line per strategy for the week. Admin
    machine, never a VPS, once per week (a marker file), nothing when there is no good run yet."""
    try:
        from app.trust import trust_store as TS
        if on_vps() or not is_admin() or not _sends():
            return None
        now = time.time() if now is None else now
        today = datetime.fromtimestamp(now, IST).date()
        mark = _trust_dir() / f".friday-{today.isocalendar()[0]}-{today.isocalendar()[1]:02d}"
        if mark.exists():
            return None
        runs = [r for r in TS.sources() if r.get("mirror_at")]          # the mirrored machine, not an imported kit
        if not runs:
            return None
        text = week_text(runs[0], TS.day_rows(runs[0]["source"]), today)
        mark.parent.mkdir(parents=True, exist_ok=True)
        mark.write_text(str(int(now)))
        _notify(text)
        return text
    except Exception:
        return None


def evening_job(now: Optional[float] = None) -> Optional[dict]:
    """The scheduled run (JOB_TIMES, Mon–Fri): an admin machine that is not a VPS and has a recorder, a trading
    day, the job not switched off ("enabled": false). The later
    times are retries: once a copy has been worked on they answer 'current'."""
    try:
        if on_vps() or not is_admin() or _settings().get("enabled", True) is False:
            return None
        if not _recorder().is_file():                      # nothing to price against on this machine
            return None
        now = time.time() if now is None else now
        try:
            from app.utils.market_hours import is_trading_day
            if not is_trading_day(datetime.fromtimestamp(now, IST).date()):
                return None
        except Exception:
            pass
        out = run(now=now)
        try:                                               # ── VPS_PARITY_20261229 ── (TD-424) the copy is here: that machine's day against the backtest
            from app.parity import vps_parity
            vps_parity.evening(now=now)
        except Exception as e:
            _audit(f"parity of the copy stopped: {type(e).__name__}")
        try:                                               # ── SNX_HANDOUT_20261230 ── (TD-427) Sphinx's option days for the machines that lack them
            from app.engine.snx_v1 import sphinx_share
            sphinx_share.evening(now)
        except Exception as e:
            _audit(f"Sphinx's days were not handed out: {type(e).__name__}")
        try:                                               # ── EMBER_F_20270101 ── (TD-438) and Ember's
            from app.engine.emc import ember_share
            ember_share.evening(now)
        except Exception as e:
            _audit(f"Ember's days were not handed out: {type(e).__name__}")
        try:                                               # ── STOCK_SCREENER_20261231 ── (TD-434) the 10-year highs for the Fleet Monitor's stock screener
            from app.monitor import screener_highs
            screener_highs.evening(now)
        except Exception as e:
            _audit(f"the 10-year highs were not sent: {type(e).__name__}")
        return out
    except Exception:
        return None
