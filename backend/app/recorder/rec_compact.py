# backend/app/recorder/rec_compact.py
#
# ── REC_COMPACT_20261227 ── (TD-378) the recorder's file in the smaller format.
#
# WHY
#   "Make history smaller" (TD-362) left the recorder's file out. On 27 Dec 2026 it held
#   5,951,682 candles in 1.27 GB: 211 bytes a candle, of which the candle's own figures are
#   a small part and the rest is the contract's name written into every candle and into four
#   indexes. In the smaller format the same candles take 0.42 GB (measured on a copy of that
#   file, every candle compared value for value).
#
# WHAT HAPPENS, IN THIS ORDER
#   1 room    refuses to start unless the disk has room for all of the steps below
#   2 copy    a whole copy of the file as it is now, beside the daily backups
#             (NIFTY_before_smaller_format_<date>.db); it is never removed by the app
#   3 sums    a checksum of every recorded day, read from that copy
#   4 change  compact_store.convert(): every candle copied into the new tables, each one
#             compared value for value with the old one, the old table dropped only when all
#             of them match, the file rewritten so the room goes back to the disk
#   5 check   the same checksum of every day, read from the changed file, compared with 3
#   A stop or a failure before the old table is dropped leaves the file exactly as it was
#   (and the copy of step 2 is removed again, since nothing changed).
#
# WHEN
#   By itself, once, from the recorder's own worker after a pass, when no recording is due:
#   a non-trading day, or a trading day after 15:45 once the day's final pull is stored
#   (or from 16:45). The worker runs one thing at a time, so a pass and the change never
#   overlap. Or by hand: Backtest → Backfill → Make history smaller, which calls the same
#   function (a machine whose recorder is switched off has only the button).
#
# A recorded day cannot be recorded again, so nothing here rounds, drops or re-derives a
# value, and the only copy is never the one being changed.
from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
import zlib
from datetime import date, datetime
from pathlib import Path
from typing import Callable, Dict, Optional

from app.backtest.util import compact_store as _cs
from app.recorder import rec_db as RD

FENCE = "REC_COMPACT_20261227"
META_KEY = "smaller_format"
RETRY_S = 6 * 3600                       # after a refusal (no room, another writer): not every minute
_LOCK = threading.Lock()
# what else is working on the history right now ("a backtest", …) or None: set by the app's
# backtest routes when they load, so this file needs none of them. The change by itself waits for it.
OTHER_WORK: Optional[Callable[[], Optional[str]]] = None


def other_work() -> Optional[str]:
    try:
        return OTHER_WORK() if OTHER_WORK else None
    except Exception:
        return None
STATE: Dict = {"running": False, "next_try": 0, "error": None, "error_at": None}
_SEEN_COMPACT: set = set()               # files already found in the smaller format (asked once per process)


def _audit(msg: str) -> None:
    try:
        from app.event_bus.audit_logger import write_audit_log
        write_audit_log(f"[RECORDER][SMALLER] {msg}")
    except Exception:
        pass


def _now() -> int:
    return int(time.time())


def backup_folder() -> Path:
    from app.recorder import rec_jobs as RJ
    return RJ.backup_dir()[0]


def file_format(path) -> Optional[str]:
    """'usual', 'compact' or None (no file, or no candles in it)."""
    p = Path(str(path))
    if not p.exists():
        return None
    c = sqlite3.connect(RD._uri(p), uri=True, timeout=30)
    try:
        return {"table": "usual", "view": "compact"}.get(_cs.kind(c))
    finally:
        c.close()


# ─────────────────────────────────────────────────────────────────────
# a checksum of every day
# ─────────────────────────────────────────────────────────────────────
def day_sums(path, progress_cb: Optional[Callable[[int], None]] = None) -> Dict[int, tuple]:
    """{day number: (candles, checksum)} of a recorder file in either format, read through
    the name every backtest reads. The checksum adds up a CRC of each whole candle (all 13
    columns, floats written in full), so it does not depend on the order the rows come in,
    and a single changed figure, name or minute anywhere in a day changes that day's sum."""
    out: Dict[int, list] = {}
    c = sqlite3.connect(RD._uri(Path(str(path))), uri=True, timeout=60)
    try:
        n = 0
        cur = c.execute(f"SELECT {RD.COLS} FROM main.backtest_candles_1m")
        while True:
            rows = cur.fetchmany(50_000)
            if not rows:
                break
            for r in rows:
                d = out.get((r[1] + 19800) // 86400)
                if d is None:
                    d = out[(r[1] + 19800) // 86400] = [0, 0]
                d[0] += 1
                d[1] += zlib.crc32(repr(r).encode())
            n += len(rows)
            if progress_cb:
                progress_cb(n)
    finally:
        c.close()
    return {k: (v[0], v[1]) for k, v in out.items()}


def _day_iso(n: int) -> str:
    return date.fromordinal(date(1970, 1, 1).toordinal() + int(n)).isoformat()


# ─────────────────────────────────────────────────────────────────────
# room, the copy
# ─────────────────────────────────────────────────────────────────────
def room_needed_gb(path, rep: Dict, folder: Path) -> float:
    """Room all the steps need: the smaller copy beside the old candles and one rewrite of
    the file (compact_store's own figure), and the copy of the file as it is now when that
    copy is kept on the same disk."""
    need = float(rep.get("need_free_gb") or 0.0)
    try:
        probe = folder
        while not probe.exists() and probe != probe.parent:
            probe = probe.parent
        same_disk = os.stat(probe).st_dev == os.stat(str(path)).st_dev
    except OSError:
        same_disk = True
    return round(need + (float(rep.get("size_gb") or 0.0) if same_disk else 0.0), 1)


def keep_copy(path, folder: Path, day: date) -> Path:
    """A whole, consistent copy of the file as it is now (SQLite's own backup), written
    under a temporary name and renamed when complete. A copy of the same day that a run
    which was killed left behind is replaced: the file it was made from is still here."""
    folder.mkdir(parents=True, exist_ok=True)
    dst = folder / f"{RD.UNDERLYING}_before_smaller_format_{day.isoformat()}.db"
    tmp = folder / f".{dst.name}.tmp"
    if tmp.exists():
        tmp.unlink()
    src = sqlite3.connect(RD._uri(Path(str(path))), uri=True, timeout=60)
    try:
        out = sqlite3.connect(str(tmp))
        try:
            src.backup(out)
        finally:
            out.close()
    finally:
        src.close()
    os.replace(tmp, dst)
    return dst


def _drop(p: Path) -> None:
    for x in (p, p.with_name(p.name + "-wal"), p.with_name(p.name + "-shm")):
        try:
            x.unlink()
        except OSError:
            pass


# ─────────────────────────────────────────────────────────────────────
# the change
# ─────────────────────────────────────────────────────────────────────
def make_smaller(path=None, *, progress_cb: Optional[Callable[[Dict], None]] = None,
                 cancel_cb: Optional[Callable[[], bool]] = None, folder=None, day: Optional[date] = None) -> Dict:
    """Change a recorder file to the smaller format (the five steps at the top of this
    file). Raises compact_store.CompactError with a plain sentence when it will not start
    or the last check does not pass; returns {"already": True, …} for a file that is in the
    smaller format, {"cancelled": True, …} after a stop, else the figures."""
    p = Path(str(path)) if path else RD.db_path()
    if not _LOCK.acquire(blocking=False):
        raise _cs.CompactError("The recorder's file is already being made smaller.")
    STATE["running"] = True
    try:
        return _make_smaller(p, progress_cb or (lambda x: None), cancel_cb or (lambda: False),
                             Path(str(folder)) if folder else backup_folder(),
                             day or datetime.now(RD.IST).date())
    finally:
        STATE["running"] = False
        _LOCK.release()


def _make_smaller(p: Path, say, stop, folder: Path, day: date) -> Dict:
    t0 = time.time()
    rep = _cs.size_report(str(p))
    if not rep["exists"]:
        raise _cs.CompactError("There is no recorder file on this machine.")
    if rep["format"] == "compact":
        _SEEN_COMPACT.add(str(p))
        return {"already": True, **rep}
    if rep["format"] is None:
        raise _cs.CompactError("This file has no candles in it.")
    need = room_needed_gb(p, rep, folder)
    if rep["free_gb"] < need:
        raise _cs.CompactError(
            f"Not enough room: {rep['free_gb']} GB is free and this needs about {need} GB while it runs "
            "(a copy of the file as it is now, the smaller copy beside the old one, and one rewrite). "
            "Nothing was changed.")
    total = int(rep["candles"])
    before_bytes = os.path.getsize(p)
    say({"phase": "backup", "done": 0, "planned": total})
    try:
        kept = keep_copy(p, folder, day)
    except Exception as e:
        raise _cs.CompactError(f"The copy of the file as it is now could not be written to {folder} "
                               f"({type(e).__name__}: {str(e)[:120]}). Nothing was changed.")
    try:
        sums0 = day_sums(kept, lambda n: say({"phase": "backup", "done": n, "planned": total}))
        if stop():
            _drop(kept)
            return {"cancelled": True, **rep}
        res = _cs.convert(str(p), progress_cb=say, cancel_cb=stop)
    except BaseException:
        if file_format(p) != "compact":                    # nothing changed: the copy is not needed
            _drop(kept)
        raise
    if not res.get("converted"):                           # stopped (or changed by someone else meanwhile)
        _drop(kept)
        return res
    _SEEN_COMPACT.add(str(p))
    say({"phase": "days", "done": 0, "planned": total})
    sums1 = day_sums(p, lambda n: say({"phase": "days", "done": n, "planned": total}))
    differ = sorted(_day_iso(d) for d in set(sums0) | set(sums1) if sums0.get(d) != sums1.get(d))
    rec = {"at": _now(), "ok": not differ, "candles": int(res["candles"]), "days": len(sums1),
           "before_bytes": int(before_bytes), "after_bytes": int(os.path.getsize(p)), "shrunk": bool(res.get("shrunk")),
           "kept": str(kept), "seconds": round(time.time() - t0), "differ": differ[:40], "fence": FENCE}
    try:
        c = RD.connect(p)
        try:
            RD.set_meta(c, META_KEY, json.dumps(rec))
        finally:
            c.close()
    except Exception as e:                                  # the change is done; only the note about it is not
        _audit(f"could not store the note about the change: {e!r}")
    if differ:
        raise _cs.CompactError(
            f"The file is in the smaller format, but {len(differ)} of its {len(sums1)} days do not add up to the "
            f"copy made before ({', '.join(differ[:5])}{'…' if len(differ) > 5 else ''}). Nothing is lost: the "
            f"copy of the file as it was is kept at {kept}. Do not remove it, and tell support.")
    return {**res, "days": len(sums1), "kept": str(kept), "before_gb": round(before_bytes / 1e9, 2),
            "seconds": rec["seconds"], "checked_days": True}


# ─────────────────────────────────────────────────────────────────────
# by itself, after a pass
# ─────────────────────────────────────────────────────────────────────
def quiet(now: Optional[int] = None) -> bool:
    """No recording is due: a non-trading day, or a trading day after 15:45 with the day's
    final pull stored (from 16:45 whatever its state). Never in the morning of a trading day:
    the first pull is at 09:45 and the change must not still be running then."""
    from app.recorder import rec_jobs as RJ
    from app.recorder import rec_pull as RP
    now = RP.now_ts() if now is None else int(now)
    today, mod = RP.ist_date(now), RP.mod_of(now)
    if not RJ.is_trading_day(today):
        return True
    if mod < RJ.AWAKE_UNTIL:
        return False
    if mod >= RJ.AWAKE_UNTIL + 60:
        return True
    try:
        c = RD.connect()
        try:
            return bool(RP.day_status(c, today).get("final_at"))
        finally:
            c.close()
    except Exception:
        return False


def blocker(now: Optional[int] = None) -> Optional[str]:
    """Why the button must wait, as a whole sentence, or None. Only a machine that is
    recording has to wait for the close; with the recorder off nothing writes to the file."""
    from app.recorder import rec_jobs as RJ
    if STATE["running"]:
        return None                                        # the card shows the run itself
    try:
        if RJ.busy():
            return "The recorder is storing candles right now. Press again in a minute."
        if RJ.active() and not quiet(now):
            return "The recorder is recording today. This can be done after the market closes at 15:45."
    except Exception:
        return None
    return None


def auto(now: Optional[int] = None) -> Optional[Dict]:
    """Called by the recorder's worker after each pass. Does nothing unless the file is in
    the usual format and no recording is due; then changes it, once. Never raises."""
    try:
        from app.recorder import rec_pull as RP
        p = RD.db_path()
        key = str(p)
        now = RP.now_ts() if now is None else int(now)
        if key in _SEEN_COMPACT or now < int(STATE["next_try"] or 0) or not p.exists():
            return None
        fmt = file_format(p)
        if fmt == "compact":
            _SEEN_COMPACT.add(key)
            return None
        if fmt != "usual" or not quiet(now) or other_work():
            return None                                    # a backtest or a backfill is running: next minute
        try:
            res = make_smaller(p, day=RP.ist_date(now))
        except _cs.CompactError as e:
            STATE.update(next_try=now + RETRY_S, error=str(e), error_at=now)
            _audit(f"not changed (tried again in {RETRY_S // 3600} h): {e}")
            return {"error": str(e)}
        STATE.update(error=None, error_at=None)
        if res.get("converted"):
            _audit(f"the recorder's file is in the smaller format: {res.get('before_gb')} GB is now {res.get('after_gb')} GB, "
                   f"{res.get('candles'):,} candles identical, {res.get('days')} days checked against the copy kept at "
                   f"{res.get('kept')} ({res.get('seconds')} s)")
        return res
    except Exception as e:                                  # pragma: no cover - reported, never raised
        try:
            STATE.update(next_try=_now() + RETRY_S, error=f"{type(e).__name__}: {str(e)[:200]}", error_at=_now())
            _audit(f"stopped on an error (tried again in {RETRY_S // 3600} h): {e!r}")
        except Exception:
            pass
        return {"error": str(e)[:200]}


# ─────────────────────────────────────────────────────────────────────
# what the page and the status say
# ─────────────────────────────────────────────────────────────────────
def record(path=None) -> Optional[Dict]:
    """The note written when the file was changed (None when it never was, e.g. a file that
    started in the smaller format)."""
    p = Path(str(path)) if path else RD.db_path()
    if not p.exists():
        return None
    try:
        c = sqlite3.connect(RD._uri(p), uri=True, timeout=10)
        try:
            v = c.execute("SELECT value FROM meta WHERE key=?", (META_KEY,)).fetchone()
        finally:
            c.close()
        return json.loads(v[0]) if v else None
    except Exception:
        return None


def note(fmt: Optional[str], path=None, now: Optional[int] = None) -> Optional[str]:
    """One sentence for the file's row on the card."""
    if fmt == "compact":
        r = record(path)
        if not r:
            return None
        when = datetime.fromtimestamp(int(r["at"]), RD.IST).strftime("%-d %b %Y")
        if not r.get("ok"):
            return (f"Changed on {when}, but {len(r.get('differ') or [])} days did not add up to the copy made before. "
                    f"Keep that copy: {r.get('kept')}")
        return (f"Changed on {when} from {r['before_bytes'] / 1e9:.2f} GB; all {r['days']} recorded days were checked "
                f"against a copy of the file as it was, kept at {r.get('kept')}")
    if fmt != "usual":
        return None
    try:
        from app.recorder import rec_jobs as RJ
        on = RJ.active()
    except Exception:
        on = False
    keep = f"A copy of the file as it is now is kept first, in {backup_folder()}."
    if STATE.get("error"):
        return f"The recorder tried by itself and could not: {STATE['error']} It tries again later. {keep}"
    if on:
        return f"The recorder does this by itself after the market closes; the button does it now. {keep}"
    return keep


def status(path=None) -> Dict:
    p = Path(str(path)) if path else RD.db_path()
    fmt = None
    try:
        fmt = file_format(p)
    except Exception:
        pass
    return {"format": fmt, "running": bool(STATE["running"]), "record": record(p), "error": STATE.get("error"),
            "error_at": STATE.get("error_at")}
