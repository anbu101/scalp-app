# backend/app/parity/vps_parity.py
#
# ── VPS_PARITY_20261229 ── (TD-424) the daily parity report of the LIVE VPS, made on the admin's Mac (Anbu, 29 Dec 2026: "I also
# want Parity report for Dhivakar's VPS daily").
#
# The evening job of the backtest trust (trust/trust_job.py, 17:10 and three retries) brings a read-only copy of the VPS's nightly
# backup to this Mac. After it, evening() here takes every strategy that was on, traded or held something on the VPS that day,
# replays the day with the settings the VPS had (parity_core.run_day) and lines the trades up. The VPS itself is never asked.
#
#   * the trades: the app's own reader (fleet_today_routes._legs_for) on a throw-away copy of the backup's app.db
#   * a strategy whose candles are not on this Mac yet is "not compared yet" and is tried again at the later runs, and on the
#     next evenings: never shown as a difference
#   * the results have a table of their own (parity_machine_results, by machine): the Mac's own days are never mixed with them
#   * ONE message a day, where the 15:50 parity card goes: when everything is compared, else at the last run of the evening. When the
#     day's copy has not come by then, the message says that. A machine that never held such a copy says nothing.
#   * a comparison that failed is tried once more before the message goes. What was told about each strategy and day is kept
#     (parity_machine_told): a result that changes afterwards is told on the next evening, one that stays the same is not repeated
#   * only the Mac that sends the evening reports sends it (trust settings, "sender"): every admin's Mac may hold a copy and works the
#     days out for its own Parity page, and the channel gets one message, not two
#
# Admin licence only, never on a VPS, never raises into the scheduler. Reads trades, places none.
#   ~/.scalp-app/trust/settings.json: "vps_parity": false switches it off; "enabled": false (the evening job) does too.
from __future__ import annotations

import json
import shutil
import sqlite3
import tempfile
import threading
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from app.parity import parity_core as PC

FENCE = "VPS_PARITY_20261229"
IST = PC.IST
LOOK_BACK = 5                              # so many sessions before today are finished when something was missing
TRIES = 5                                  # a comparison that fails the same way so often (its evening, and once more) is left alone
COPY_FROM = 15 * 60 + 45                   # a copy made before the market closed (15:45) is not the whole day
_BUSY = threading.Lock()

_SCHEMA = """
CREATE TABLE IF NOT EXISTS parity_machine_results (
    machine TEXT NOT NULL, label TEXT, day TEXT NOT NULL, strategy_id TEXT NOT NULL, book TEXT NOT NULL,
    ok INTEGER NOT NULL, verdict TEXT, line TEXT, result_json TEXT NOT NULL, ran_at INTEGER NOT NULL, source TEXT,
    PRIMARY KEY (machine, day, strategy_id, book));
CREATE TABLE IF NOT EXISTS parity_machine_sent (
    machine TEXT NOT NULL, day TEXT NOT NULL, sent_at INTEGER NOT NULL, PRIMARY KEY (machine, day));
CREATE TABLE IF NOT EXISTS parity_machine_told (
    machine TEXT NOT NULL, day TEXT NOT NULL, strategy_id TEXT NOT NULL, book TEXT NOT NULL, said TEXT NOT NULL,
    PRIMARY KEY (machine, day, strategy_id, book));
"""


def _audit(msg: str) -> None:
    try:
        from app.event_bus.audit_logger import write_audit_log
        write_audit_log(f"[PARITY][VPS] {msg}")
    except Exception:
        pass


def _conn() -> sqlite3.Connection:
    from app.recorder import rec_db as RD
    c = RD.connect()
    c.executescript(_SCHEMA)
    return c


# ── the copies held here ─────────────────────────────────────────────────────────────────────────────────
def held() -> List[dict]:
    """[{"id", "label", "at"}]: the machines this Mac holds a copy of."""
    from app.trust import trust_mirror as TM
    out = []
    root = TM.root()
    for p in sorted(root.iterdir()) if root.is_dir() else []:
        m = TM.read_meta(p.name)
        if m and TM.tree(p.name) is not None:
            out.append({"id": p.name, "label": _plain(m.get("label") or "VPS"), "at": int(m.get("latest_at") or 0)})
    return out


def _plain(s) -> str:
    return " ".join(str(s or "").replace("&", " and ").replace("<", " ").replace(">", " ").split())[:40]


def _the_one() -> Optional[dict]:
    """The copy the evening job works on: the one named in the trust settings, else the only one."""
    from app.trust import trust_mirror as TM
    have, want = held(), TM.load_settings().get("mirror_source")
    if want:
        return next((m for m in have if m["id"] == want), None)
    return have[0] if len(have) == 1 else None


# ── reading one copy ─────────────────────────────────────────────────────────────────────────────────────
def read_legs(app_db, sids) -> Tuple[Dict[str, List[dict]], List[str]]:
    """{strategy: legs} in the store's shape, by the app's own reader on a throw-away copy of the file."""
    from app.api import fleet_today_routes as F
    from app.api.trade_history_routes import READ_DB
    out: Dict[str, List[dict]] = {}
    warns: List[str] = []
    src = Path(app_db)
    if not src.is_file():
        raise FileNotFoundError("the copy holds no trades file")
    with tempfile.TemporaryDirectory(prefix="vps_parity_") as tmp:
        for end in ("", "-wal", "-shm"):
            p = Path(str(src) + end)
            if p.is_file():
                shutil.copyfile(p, Path(tmp) / ("app.db" + end))
        tok = READ_DB.set(str(Path(tmp) / "app.db"))
        try:
            for sid in sids:
                w: List[str] = []
                out[sid] = F._legs_for(sid, w)
                warns += [f"{sid}: {x}" for x in w]
        finally:
            READ_DB.reset(tok)
    return out, warns


class Copy:
    """What a held copy says: the trades, and the settings of each session."""

    def __init__(self, tree, sids=None):
        from app.api.fleet_today_routes import FLEET_IDS
        from app.trust import trust_live as TL
        self.tree = Path(tree)
        self.sids = list(sids or dict.fromkeys([*PC.SUPPORTED, *FLEET_IDS]))
        rec = self.tree / "exports" / "trust_config.json"
        self.cfgs, self.sessions, self.notes = TL.read_configs(rec)
        try:
            self.changes = [x for x in json.loads(rec.read_text(encoding="utf-8")).get("changes") or [] if isinstance(x, dict)]
        except Exception:
            self.changes = []
        self.legs, self.warns = read_legs(self.tree / "data" / "app.db", self.sids)

    def settings(self, day: date, sid: str, until: Optional[date] = None):
        """parity_core's cfg_provider: the settings the machine had that session; else the last ones before it; with `until`
        (a position carried in from a day without a record) else the first ones after it, said in the notes."""
        by, iso, notes = self.cfgs.get(sid) or {}, day.isoformat(), []
        start, end = PC.day_start(day) + (9 * 60 + 15) * 60, PC.day_start(day) + (15 * 60 + 30) * 60
        saved = [x for x in self.changes if x.get("strategy_id") == sid and start < int(x.get("ts") or 0) < end]
        if saved:
            notes.append(f"Settings were saved after the open of {iso} (" + ", ".join(PC.hhmm(x["ts"]) for x in saved)
                         + f"): the replay uses {iso}'s opening settings")
        if iso in by:
            return by[iso], notes
        before = [x for x in by if x < iso]
        if before:
            return by[max(before)], notes + [f"no settings were recorded for {iso}: those of {max(before)} are used"]
        after = [x for x in by if until is not None and iso < x <= until.isoformat()]
        if after:
            return by[min(after)], notes + [f"no settings were recorded for {iso}: those of {min(after)} are used"]
        return None, notes + ["the copy has no settings for this strategy"]

    def books(self, d: date, sid: str) -> List[str]:
        """PAPER / LIVE: as it was set at the open, and wherever it closed or held something that day."""
        mode = str((self.sessions.get((d.isoformat(), sid)) or {}).get("mode") or "").upper()
        out = [b for b in ("PAPER", "LIVE") if mode in (b, "PAPER_LIVE")]
        legs, _ = PC.app_legs(sid, d, raw=self.legs.get(sid) or [])
        return out + [b for b in ("PAPER", "LIVE") if b not in out and any(l["book"] == b for l in legs)]

    def fingerprint(self, d: date, sid: str, book: str) -> str:
        legs, _ = PC.app_legs(sid, d, raw=self.legs.get(sid) or [])
        return PC.leg_fp([l for l in legs if l["book"] == book])


def _nifty_missing(d: date, main_path=None) -> bool:
    """No whole NIFTY day here yet: the recorder has not made its last pull and the download does not have the day."""
    from app.recorder import rec_db as RD
    p = RD.db_path_for(PC._main_db(main_path))
    try:
        c = sqlite3.connect(f"file:{p}?mode=ro", uri=True, timeout=30)
        try:
            r = c.execute("SELECT final_at FROM day_status WHERE day=?", (d.isoformat(),)).fetchone()
        finally:
            c.close()
        if r and r[0]:
            return False
    except sqlite3.Error:
        pass
    return bool(PC.candles_missing(("N",), d, main_path))


def compare(cp: Copy, sid: str, d: date, book: str, main_path=None) -> dict:
    """One strategy, one day, one book of the copied machine. Never raises."""
    try:
        if not PC.stores_of(sid, d, cp.settings) and _nifty_missing(d, main_path):      # ── EMBER_F_20270101 ── stores_of
            res = PC._not_yet(sid, d, book, PC._no_candles(["NIFTY"], [d.isoformat()]), [], cp.fingerprint(d, sid, book))
        else:
            res = PC.run_day(sid, d, book, main_path=main_path, legs_raw=cp.legs.get(sid) or [], cfg_provider=cp.settings,
                             picks_root=str(cp.tree / "exports" / "picks"))
    except Exception as e:
        res = {"ok": False, "error": f"the comparison stopped ({type(e).__name__})"}
    for k, v in (("strategy_id", sid), ("name", PC.SUPPORTED.get(sid, sid)), ("day", d.isoformat()), ("book", book)):
        res.setdefault(k, v)
    return res


def not_supported(cp: Copy, d: date) -> List[str]:
    """Strategies that were on, or traded, that day and have no parity support, by name."""
    from app.config.strategy_display import codename
    return [codename(s) or s for s in cp.sids if s not in PC.SUPPORTED and cp.books(d, s)]


# ── the results ──────────────────────────────────────────────────────────────────────────────────────────
def store(machine: str, label: str, res: dict, source: str) -> None:
    c = _conn()
    try:
        c.execute("INSERT OR REPLACE INTO parity_machine_results VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                  (machine, label, res["day"], res["strategy_id"], res["book"], 1 if res.get("ok") else 0,
                   (res.get("summary") or {}).get("verdict"), PC.line_for(res), json.dumps(res, default=str), int(time.time()), source))
        c.commit()
    finally:
        c.close()


def load(machine: str, day: str, sid: str, book: str) -> Optional[dict]:
    c = _conn()
    try:
        r = c.execute("SELECT result_json, ran_at, source FROM parity_machine_results WHERE machine=? AND day=? AND strategy_id=? AND book=?",
                      (machine, day, sid, book)).fetchone()
    finally:
        c.close()
    return {**json.loads(r[0]), "stored_at": r[1], "stored_source": r[2]} if r else None


def stored_days(machine: str, upto: Optional[str] = None, n: int = 10) -> Dict[tuple, dict]:
    """{(day, strategy, book): result} of the last n days that have one: what the card draws."""
    c = _conn()
    try:
        days = [r[0] for r in c.execute("SELECT DISTINCT day FROM parity_machine_results WHERE machine=? AND day<=? ORDER BY day DESC LIMIT ?",
                                        (machine, upto or "9999", int(n)))]
        return {(r[0], r[1], r[2]): json.loads(r[3]) for x in days for r in c.execute(
            "SELECT day, strategy_id, book, result_json FROM parity_machine_results WHERE machine=? AND day=?", (machine, x))}
    finally:
        c.close()


def history(machine: str, days: int = 10) -> List[dict]:
    c = _conn()
    try:
        ds = [r[0] for r in c.execute("SELECT DISTINCT day FROM parity_machine_results WHERE machine=? ORDER BY day DESC LIMIT ?",
                                      (machine, int(days)))]
        return [{"day": d, "results": [
            {"strategy_id": r[0], "name": PC.SUPPORTED.get(r[0], r[0]), "book": r[1], "ok": bool(r[2]), "verdict": r[3], "line": r[4],
             "ran_at": r[5], "source": r[6], "pending": bool(json.loads(r[7]).get("pending"))}
            for r in c.execute("SELECT strategy_id, book, ok, verdict, line, ran_at, source, result_json FROM parity_machine_results "
                               "WHERE machine=? AND day=? ORDER BY strategy_id, book", (machine, d))]} for d in ds]
    finally:
        c.close()


def machines() -> List[dict]:
    """[{"id", "label"}] for the page: every machine with a copy or a stored result."""
    c = _conn()
    try:
        out = {r[0]: r[1] or "VPS" for r in c.execute("SELECT machine, label FROM parity_machine_results ORDER BY ran_at")}
    finally:
        c.close()
    out.update({m["id"]: m["label"] for m in held()})
    return [{"id": k, "label": v} for k, v in out.items()]


def _was_sent(machine: str, d: date) -> bool:
    c = _conn()
    try:
        return c.execute("SELECT 1 FROM parity_machine_sent WHERE machine=? AND day=?", (machine, d.isoformat())).fetchone() is not None
    finally:
        c.close()


def _mark_sent(machine: str, d: date) -> None:
    c = _conn()
    try:
        c.execute("INSERT OR IGNORE INTO parity_machine_sent VALUES (?,?,?)", (machine, d.isoformat(), int(time.time())))
        c.commit()
    finally:
        c.close()


def _sign(res: dict) -> str:
    """What a result says, short enough to compare: the same sign = nothing new to tell."""
    if not res.get("ok"):
        return "waiting" if res.get("pending") else "failed"
    v = res["summary"]["verdict"]
    side = lambda x: x and [x.get(k) for k in ("side", "symbol", "entry_day", "entry_hhmm", "exit_hhmm")]      # noqa: E731
    return v if v == "match" else json.dumps([v, sorted(json.dumps([r["status"], side(r.get("bt")), side(r.get("app"))]) for r in res.get("rows") or [])])


def _news(machine: str, results: List[dict]) -> List[dict]:
    """The results that no message has told yet, or that say something else now."""
    c = _conn()
    try:
        told = {tuple(r[:3]): r[3] for r in c.execute("SELECT day, strategy_id, book, said FROM parity_machine_told WHERE machine=?", (machine,))}
    finally:
        c.close()
    out = []
    for r in results:
        was, now = told.get((r["day"], r["strategy_id"], r["book"])), _sign(r)
        if was != now and (was, now) != ("failed", "waiting"):       # it was told that it could not be compared: still so
            out.append(r)
    return out


def _mark_told(machine: str, results: List[dict]) -> None:
    c = _conn()
    try:
        c.executemany("INSERT OR REPLACE INTO parity_machine_told VALUES (?,?,?,?,?)",
                      [(machine, r["day"], r["strategy_id"], r["book"], _sign(r)) for r in results])
        c.commit()
    finally:
        c.close()


def day_run(m: dict, cp: Copy, d: date, source: str = "daily", main_path=None) -> Tuple[List[dict], List[dict]]:
    """(all results of the day, the ones worked out now that say something else than before). A result that stands is kept: only what
    is new, was waiting for its candles, failed (up to TRIES times the same way), or was made against trades that have been corrected
    since, is worked out."""
    every, new = [], []
    for sid in PC.SUPPORTED:
        for book in cp.books(d, sid):
            had, fp = load(m["id"], d.isoformat(), sid, book) or {}, cp.fingerprint(d, sid, book)
            if (had.get("ok") or (had.get("tries") or 0) >= TRIES) and PC.stored_fp(had) == fp:
                every.append(had)
                continue
            res = compare(cp, sid, d, book, main_path)
            as_before = bool(had) and not had.get("ok") and not res.get("ok") and had.get("error") == res.get("error")
            if not res.get("ok") and not res.get("pending"):
                res.update(app_fp=fp, tries=1 + ((had.get("tries") or 0) if as_before else 0))
            store(m["id"], m["label"], res, source)
            every.append(res)
            if not as_before:
                new.append(res)
    return every, new


# ── the words ────────────────────────────────────────────────────────────────────────────────────────────
def _what(l: dict) -> str:
    return f"{int(l['strike'])} {l['type']}" if l.get("strike") else str(l.get("symbol") or "")


def _at(l: dict, day: str) -> str:
    d = l.get("entry_day")
    return (l.get("entry_hhmm") or "?") + (f" on {date.fromisoformat(d).strftime('%d %b')}" if d and d != day else "")


def _did(l: dict) -> str:
    return "sold" if l["side"] == "SELL" else "bought"


def _gone(l: dict, at: str) -> str:
    return f"bought it back {at}" if l["side"] == "SELL" else f"sold it {at}"


def differences(res: dict) -> List[str]:
    """The trades of one result that are not the same on both sides, side by side in plain words, in the order of the day."""
    day, rows, out = res["day"], res.get("rows") or [], []

    def left(b, a, r, what, entry_ts):                     # the way out of a pair, when it is not the same
        if r.get("open_side"):
            x, still, sold = (a, "backtest", "VPS") if r["open_side"] == "bt" else (b, "VPS", "backtest")
            out.append((entry_ts, f"{what}: {sold} {_gone(x, x.get('exit_hhmm') or '')}, {still} still holds it"))
        elif abs(r.get("exit_delta_min") or 0) >= 1:
            near = " (its stop was close by)" if (r.get("stop_near") or {}).get("near") else ""
            out.append((entry_ts, f"{what}: backtest {_gone(b, b['exit_hhmm'])}, VPS {a['exit_hhmm']}{near}"))

    def both(b, a, more=""):
        out.append((b["entry_ts"], f"backtest {_did(b)} {_what(b)} {_at(b, day)}, VPS {_did(a)} {_what(a)} {_at(a, day)}{more}"))

    extra = [r["app"] for r in rows if r["status"] == "EXTRA"]
    for r in sorted((r for r in rows if r["status"] == "MISSED"), key=lambda r: r["bt"]["entry_ts"]):
        b = r["bt"]
        a = min((x for x in extra if x["side"] == b["side"] and x["type"] == b["type"]),      # the VPS's nearest trade of its kind
                key=lambda x: abs(x["entry_ts"] - b["entry_ts"]), default=None)
        if a is None:
            out.append((b["entry_ts"], f"backtest {_did(b)} {_what(b)} {_at(b, day)}, VPS did not"))
        else:
            extra.remove(a)
            both(b, a)
    out += [(a["entry_ts"], f"VPS {_did(a)} {_what(a)} {_at(a, day)}, backtest did not") for a in extra]
    for r in rows:
        b, a = r.get("bt"), r.get("app")
        if r["status"] == "DIFF_STRIKE":
            tie = (r.get("cap_tie") or {}).get("tie")
            both(b, a, " (one price was within the limit, the other over it)" if tie in ("yes", "likely")      # ── ENTRY_ON_TIME_20270101 ──
                 else " (the backtest's strike was not free on its account)" if tie == "blocked" else "")
            left(b, a, r, f"{_what(b)} / {_what(a)}" if _what(b) != _what(a) else _what(a), b["entry_ts"])
        elif r["status"] == "MATCHED":
            if abs(r.get("entry_delta_min") or 0) >= 1:
                both(b, a)
            left(b, a, r, _what(a), a["entry_ts"])
    return [w for _, w in sorted(out, key=lambda x: x[0])]


def _names(rs: List[dict]) -> str:
    return ", ".join(r["name"] + (" (paper)" if r["book"] == "PAPER" else "") for r in rs)


def caption(label: str, d: date, results: List[dict], others=(), earlier=(), most: int = 99) -> List[str]:
    """The message under the picture, a line each. most: so many differences a strategy, the rest is counted."""
    lines = [f"🧪 {label} against the backtest · {d.strftime('%d %b')}"]
    done = [r for r in results if r.get("ok")]
    same = [r for r in done if r["summary"]["verdict"] == "match"]
    none = [r for r in done if r["summary"]["verdict"] == "no trades on either side"]
    wait = [r for r in results if r.get("pending")]
    bad = [r for r in results if not r.get("ok") and not r.get("pending")]
    differ = [r for r in done if r not in same and r not in none]
    if not results:
        lines.append("No strategy was on, and none traded.")
    elif len(same) + len(none) == len(results):
        lines.append(("Every trade is the same as in the backtest: " + _names(same) + "." if same else "No trades, and none in the backtest.")
                     + (" No trades on either side: " + _names(none) + "." if same and none else ""))
    else:
        for r in differ:
            said = differences(r) or [r["summary"]["verdict"]]
            left = len(said) - most
            lines.append(f"{_names([r])}: " + "; ".join(said[:most]) + (f"; and {left} more" if left > 0 else "") + ".")
            for n in r.get("notes") or ():                 # ── EMBER_F_20270101 ──
                if n == PC.EMBER_DIFFERS or PC.EMBER_ON_NIFTY in n:
                    lines[-1] += " " + n[0].upper() + n[1:] + "."
        if same:
            lines.append("Same as the backtest: " + _names(same) + ".")
        if none:
            lines.append("No trades on either side: " + _names(none) + ".")
    why: Dict[str, List[dict]] = {}
    for r in wait:
        why.setdefault(r.get("missing") or "", []).append(r)
    lines += [f"Cannot be compared yet: {_names(rs)}, because {w}." for w, rs in why.items()]
    lines += [f"{_names([r])} could not be compared: {_plain(r.get('error'))}." for r in bad]
    if others:
        lines.append("Not part of this report: " + ", ".join(others) + ".")
    if earlier:
        lines += ["Earlier days:", *earlier]
    return lines


def _clean(line: str) -> str:
    return line.replace("&", "and").replace("<", "").replace(">", "")


def message(label: str, d: date, results: List[dict], others=(), earlier=(), limit: int = 960) -> str:
    """caption() at the length Telegram takes under a picture: every strategy keeps its line, a long one shows fewer differences."""
    more = "More on Backtest, Parity."
    for most in (99, 8, 6, 5, 4, 3, 2, 1):
        lines = [_clean(ln) for ln in caption(label, d, results, others, earlier, most)]
        text = "\n".join(lines + ([more] if most < 99 else []))
        if len(text) <= limit:
            return text
    while len("\n".join([*lines, more])) > limit and len(lines) > 1:
        lines.pop()
    if lines[-1] == "Earlier days:":
        lines.pop()
    return "\n".join([*lines, more])


def _send_text(text: str) -> bool:
    from app.api import telegram_api as TA
    if TA._fanout(TA.NOTIF_DAILY_SUMMARY, text):
        return True
    sent = [TA.send_telegram_message(tok, chat, text) for tok, chat, _ in TA._iter_active_channels(TA.NOTIF_PERSONAL_ALERTS, mode="LIVE")]
    return any(sent)


def send(m: dict, d: date, text: str) -> bool:
    from app.parity.parity_card import send_card
    try:
        if send_card(d, [], machine=m, caption=text):
            return True
    except Exception as e:
        _audit(f"picture not sent: {type(e).__name__}")
    return _send_text(text)


# ── the evening ──────────────────────────────────────────────────────────────────────────────────────────
def _last_run(now: float) -> bool:
    from app.trust.trust_job import JOB_TIMES
    t = datetime.fromtimestamp(now, IST)
    return (t.hour, t.minute) >= max(JOB_TIMES)


def _finish_earlier(m: dict, cp: Copy, d: date, main_path=None) -> List[Tuple[str, dict]]:
    """Days before d that were left with something missing, or whose copy came too late: worked out now. -> [(line, result)] of what no
    message has told yet, a result that was worked out after its day's message or on the page among them."""
    c = _conn()
    try:
        first = c.execute("SELECT MIN(x) FROM (SELECT MIN(day) x FROM parity_machine_results WHERE machine=? UNION ALL "
                          "SELECT MIN(day) FROM parity_machine_sent WHERE machine=?)", (m["id"], m["id"])).fetchone()[0]
    finally:
        c.close()
    out = []
    for iso in [x for x in PC.session_calendar(d, d) if first and first <= x < d.isoformat()][-LOOK_BACK:]:
        e = date.fromisoformat(iso)
        every, _new = day_run(m, cp, e, "catchup", main_path)
        out += [(_clean(f"{e.strftime('%d %b')} · {PC.line_for(r).replace(' (live)', '')}"), r) for r in _news(m["id"], every)]
    return out


def evening(now: Optional[float] = None, main_path=None) -> dict:
    """After the evening pull. Never raises. {"state": "off" | "none" | "busy" | "waiting" | "kept" | "sent" | "done" | "failed", …}"""
    now = time.time() if now is None else now
    if not _BUSY.acquire(blocking=False):
        return {"state": "busy"}
    try:
        from app.trust import trust_job as TJ
        if TJ.on_vps() or not TJ.is_admin() or TJ._settings().get("vps_parity", True) is False:
            return {"state": "off"}
        m = _the_one()
        if m is None:                                      # this computer looks after no other machine
            return {"state": "none"}
        t = datetime.fromtimestamp(now, IST)
        d, last, told = t.date(), _last_run(now), _was_sent(m["id"], t.date())
        at = datetime.fromtimestamp(m["at"], IST)
        if at.date() < d or (at.date() == d and at.hour * 60 + at.minute < COPY_FROM):
            if told or not last or not TJ._sends():
                return {"state": "done" if told else "waiting", "why": "no copy"}
            ok = _send_text(f"🧪 {m['label']} against the backtest · {d.strftime('%d %b')}\nToday's copy of its trades has not come to this "
                            "computer, so nothing was compared. The next evening run makes up for it.")
            if ok:
                _mark_sent(m["id"], d)
            _audit(f"{d}: the day's copy has not come" + ("" if ok else ", and the message did not get out"))
            return {"state": "sent" if ok else "failed", "why": "no copy"}
        from app.trust import trust_mirror as TM
        cp = Copy(TM.tree(m["id"]))
        every, new = day_run(m, cp, d, "daily", main_path)
        _audit(f"{d}: " + " · ".join(PC.line_for(r) for r in every))
        if told:
            return {"state": "done"}
        if not TJ._sends():                                # another Mac sends it; this one has it on its page
            _finish_earlier(m, cp, d, main_path)
            return {"state": "kept"}
        if any(r.get("pending") for r in every) and not last:
            return {"state": "waiting", "why": "candles"}
        if any(not r.get("ok") for r in new) and not last:   # it may only have been a busy file: once more before it is told
            return {"state": "waiting", "why": "failed"}
        earlier = _finish_earlier(m, cp, d, main_path)
        text = message(m["label"], d, every, not_supported(cp, d), [ln for ln, _ in earlier])
        if not send(m, d, text):
            _audit(f"{d}: the message did not get out")
            return {"state": "failed", "why": "not sent"}
        _mark_sent(m["id"], d)
        _mark_told(m["id"], every + [r for ln, r in earlier if ln in text.split("\n")])     # one cut for length comes the next evening
        return {"state": "sent"}
    except Exception as e:
        _audit(f"evening report stopped: {type(e).__name__}")
        return {"state": "failed", "why": type(e).__name__}
    finally:
        _BUSY.release()


# ── the page ─────────────────────────────────────────────────────────────────────────────────────────────
def run_one(machine: str, sid: str, d: date, book: str) -> dict:
    """Backtest, Parity: one comparison on request, stored."""
    from app.trust import trust_mirror as TM
    m = next((x for x in held() if x["id"] == machine), None)
    if m is None:
        return {"ok": False, "error": "There is no copy of that computer here."}
    if sid not in PC.SUPPORTED:
        return {"ok": False, "error": "This strategy cannot be compared."}
    at = datetime.fromtimestamp(m["at"], IST)
    if d > at.date():
        return {"ok": False, "error": f"The copy is from {at.strftime('%d %b')}: it does not have that day yet."}
    res = compare(Copy(TM.tree(machine), [sid]), sid, d, book)
    store(machine, m["label"], res, "manual")
    return res


def days(machine: str, limit: int = 20) -> List[dict]:
    """The sessions the held copy has settings for, newest first."""
    from app.trust import trust_live as TL, trust_mirror as TM
    tree = TM.tree(machine) if any(m["id"] == machine for m in held()) else None
    if tree is None:
        return []
    _, sessions, _ = TL.read_configs(tree / "exports" / "trust_config.json")
    n: Dict[str, int] = {}
    for (day, _sid) in sessions:
        n[day] = n.get(day, 0) + 1
    return [{"day": x, "quality": "copied", "configs": n[x]} for x in sorted(n, reverse=True)[:int(limit)]]
