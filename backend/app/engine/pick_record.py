# backend/app/engine/pick_record.py
#
# ── PICK_RECORD_20261218 ── (TD-297) what a strike pick saw.
#
# Live / Paper and the backtest choose a strike by the same rule (the dearest premium at or under the
# leg's cap). They read different prices: the backtest the close of the minute before entry, the app
# one quote of the chain at its start (some seconds into it before ENTRY_ON_TIME_20270101). A strike
# sitting right at the cap can fall on either side, and the parity report then shows "different
# strikes" with nothing to say why.
#
# Every pick now leaves one line here: when it was made, the cap, what was picked, and the few
# strikes either side of the cap with the prices the app saw. The parity report reads it back.
#
#   file   ~/.scalp-app/exports/picks/YYYY-MM-DD.jsonl   (exports/ travels in the VPS backup's slim
#          copy, so a LIVE machine's picks are in its mirror on the admin Mac; the parity run of a
#          machine reads its own picks, and can be pointed at another folder with picks_root)
#   rule   log only. Nothing reads this file to trade. Every function here swallows its own errors:
#          a full disk or a bad value can never stop or change an entry.
from __future__ import annotations

import json
import threading
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

FENCE = "PICK_RECORD_20261218"
IST = timezone(timedelta(hours=5, minutes=30))
NEAR_N = 4          # strikes kept on each side of the cap
KEEP_DAYS = 400     # older day files are removed (a few KB a day)
_swept: Dict[str, Optional[str]] = {"day": None}
_LOCK = threading.Lock()   # several strategy threads write the same day file
_READ: Dict[str, float] = {}      # ── ENTRY_ON_TIME_20270101 ── strategy → when the chain of its next basket was read
READ_FRESH_S = 300                # older than this it belongs to a morning that ended before its pick


def root() -> Path:
    from app.utils.app_paths import APP_HOME
    return Path(APP_HOME) / "exports" / "picks"


def _book(b) -> str:
    return "LIVE" if str(b or "").strip().upper() == "LIVE" else "PAPER"


def pairs(cands) -> List[Tuple[str, float]]:
    """[(symbol, price)] with a price above zero, from (symbol, price) or (strike, symbol, price) rows."""
    out: List[Tuple[str, float]] = []
    for c in cands or []:
        try:
            sym, px = (c[1], c[2]) if len(c) >= 3 else (c[0], c[1])
            px = float(px)
            if sym and px > 0:
                out.append((str(sym), px))
        except Exception:
            continue
    return out


def around(cands, cap: float, n: int = NEAR_N) -> List[list]:
    """The n cheapest strikes above the cap and the n dearest at or under it, dearest first."""
    ps = sorted(set(pairs(cands)), key=lambda x: (-x[1], x[0]))
    over = [p for p in ps if p[1] > cap]
    under = [p for p in ps if p[1] <= cap]
    return [[s, round(p, 2)] for s, p in over[-n:] + under[:n]]


def _sweep(d: Path, today: date) -> None:
    if _swept["day"] == today.isoformat():
        return
    _swept["day"] = today.isoformat()
    cut = (today - timedelta(days=KEEP_DAYS)).isoformat()
    for f in d.glob("????-??-??.jsonl"):
        if f.stem < cut:
            try:
                f.unlink()
            except Exception:
                pass


def note(sid, book, kind, leg, action, opt_type, cap, pick, cands, *, px=None, fallback=False, now=None) -> None:
    """One pick. `pick` is the chosen symbol or None (nothing qualified). Never raises."""
    try:
        t = float(now if now is not None else time.time())
        at = datetime.fromtimestamp(t, IST)
        capf = float(cap)
        ps = pairs(cands)
        if px is None and pick:
            px = next((p for s, p in ps if s == pick), None)
        rec = {"t": round(t, 3), "at": at.strftime("%H:%M:%S"), "sid": str(sid), "book": _book(book),
               "kind": str(kind), "leg": str(leg), "action": str(action), "type": str(opt_type), "cap": capf,
               "pick": (str(pick) if pick else None), "px": (round(float(px), 2) if px is not None else None),
               "fallback": bool(fallback), "n": len(ps), "near": around(ps, capf)}
        line = json.dumps(rec, separators=(",", ":")) + "\n"
        d = root()
        with _LOCK:
            d.mkdir(parents=True, exist_ok=True)
            with open(d / f"{at.date().isoformat()}.jsonl", "a", encoding="utf-8") as f:
                f.write(line)
            _sweep(d, at.date())
    except Exception:
        pass


def note_ic(sid, book, kind, legs_cfg, ce, pe, sel, now=None) -> None:
    """Icarus / Icefield: one line per enabled leg of a condor selection (entry, second condor)."""
    try:
        picks = getattr(sel, "picks", None) or {}
        for leg in legs_cfg or []:
            try:
                if int(leg.get("lots", 0)) <= 0:
                    continue
                p = picks.get(leg["id"])
                note(sid, book, kind, leg["id"], leg["action"], leg["opt_type"], leg["premium_max"],
                     getattr(p, "symbol", None), ce if leg["opt_type"] == "CE" else pe,
                     px=getattr(p, "ltp", None), fallback=bool(getattr(p, "fallback", False)), now=now)
            except Exception:
                continue
    except Exception:
        pass


def chain_read(sid, now=None) -> None:
    """── ENTRY_ON_TIME_20270101 ── (TD-298) Tigris says when it read its prices: on LIVE it may then wait for a condor, and the
    record of the pick names the second of the prices."""
    _READ[str(sid)] = float(now if now is not None else time.time())


def note_tsg(sid, book, kind, legs_cfg, ladder, planned, now=None) -> None:
    """Tigris / Tigris 2: one line per leg of the morning basket. `planned` = the legs plan_entry
    returned, or None when the day was skipped (the caps and the chain are still worth keeping)."""
    try:
        read = _READ.pop(str(sid), None)                   # ── ENTRY_ON_TIME_20270101 ──
        if now is None and read is not None and 0 <= time.time() - read < READ_FRESH_S:
            now = read
        by = {getattr(l, "leg_id", None): l for l in (planned or [])}
        for cfg in legs_cfg or []:
            try:
                l = by.get(cfg["id"])
                note(sid, book, kind, cfg["id"], cfg["action"], cfg["opt_type"], cfg["premium_max"],
                     getattr(l, "symbol", None), (ladder or {}).get(cfg["opt_type"]), now=now)
            except Exception:
                continue
    except Exception:
        pass


# ── reading it back (the parity report) ─────────────────────────────────────
def load(day, root_dir=None) -> List[dict]:
    """The picks of one day (ISO string or date). A missing file or a damaged line is left out."""
    out: List[dict] = []
    try:
        d = day.isoformat() if hasattr(day, "isoformat") else str(day)[:10]
        p = (Path(root_dir) if root_dir else root()) / f"{d}.jsonl"
        if not p.is_file():
            return out
        for line in p.read_text(encoding="utf-8").splitlines():
            try:
                r = json.loads(line)
                if isinstance(r, dict):
                    out.append(r)
            except Exception:
                continue
    except Exception:
        pass
    return out


def find(recs, sid, book, symbol, ts, tol_s: int = 300, action=None) -> Optional[dict]:
    """The record of the pick that chose `symbol` for this strategy and book (and side, when given), nearest to `ts`."""
    try:
        bk = _book(book)
        hits = [r for r in recs or [] if r.get("sid") == sid and r.get("book") == bk and r.get("pick") == symbol
                and (action is None or r.get("action") == action)
                and abs(float(r.get("t") or 0) - float(ts)) <= tol_s]
        return min(hits, key=lambda r: abs(float(r["t"]) - float(ts))) if hits else None
    except Exception:
        return None
