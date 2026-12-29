"""
EOD CARD DATA SOURCE — assembles CardData from the live repos.

app/api/telegram_summary_data.py   (proposed location)

Builds the CardData the renderer consumes. All P&L is NET:

  LIVE  (`trades`)        — per-row direction-aware gross, then
                            calculate_option_charges() per row for net.
  PAPER (`paper_trades`)  — net_pnl read straight from DB (already
                            direction-correct + charge-deducted).
  V3    (`scalp_v3_trades`, both modes) — gross realized_pnl minus
                            per-row LONG charges (V3 stores no net).
  V5    (`scalpv5_trades`, both modes) — single-instrument LONG (option
                            BUYING). Gross from entry/exit/qty minus per-row
                            LONG charges (own table, no hedge_* columns).

Win = net >= 0 everywhere (consistent with _send_advanced_paper_summary).

── EOD_CARD_FIX_20261001 ── PRIMARY PATH = THE DASHBOARD'S OWN NUMBERS.
On 01 Oct the card said Paper +₹21,134 / 16 trades / worst −₹78,503 while
the dashboard said Realised +₹23,758 / charges ₹2,623 / TSG 1 trade −₹37,585:
the same money, but the card counted LEGS (a 4-leg strangle = 4 trades, its
worst leg = "worst trade") and printed net where the dashboard prints gross.
_dashboard_card() now reads every strategy through fleet_today_routes
(_legs_for → _row, the same calls /api/fleet/today makes, same marks), so:
  * trades / W / L / best / worst / exit mix are POSITIONS (baskets for
    BASKET_STRATEGIES, exactly the dashboard's Trades column);
  * each book's ledger (realised gross, charges, unrealised, open legs,
    stale-mark time) is the dashboard's, and the tile net = realised −
    charges of that row.
The legacy readers below stay as the FALLBACK: any failure of the dashboard
path is logged and the card is built from them (subtitle says so).

── EOD_CARD_V2_20260929 ── every reader now also carries, per strategy:
charges, best/worst single-trade net and an exit-mix count (target / stop /
other, via _classify_exit) for the card's footer; build_card_data() adds the
weekday subtitle and the day's per-book fleet MTM path read from the Modern
dashboard's fleet_mtm_samples (fleet_today_routes, read-only, fail-open).

Self-contained: only READS. Touches no existing function. Each strategy's
assembly is wrapped so one strategy failing to read cannot blank the card —
it just omits that row and logs.
"""

from __future__ import annotations

import time
from datetime import datetime

from app.db.sqlite import get_conn
from app.event_bus.audit_logger import write_audit_log
from app.config.strategy_display import codename   # ── UI_MASK ──
from app.trading.zerodha_charges_calc import calculate_option_charges, LONG, SHORT
from app.utils.fo_exchange import charge_kw   # ── LIVE_TRADES_TABLE_20261229 ──
from app.db.scalp_v3_repo import get_closed_v3_trades_today_with_prices
from app.db.scalpv5_repo import get_closed_v5_trades_today_with_prices

# Renderer dataclasses
from app.api.telegram_summary_card import CardData, StrategyRow, BookLedger   # ── EOD_CARD_FIX_20261001 ── BookLedger


# ── EOD_ANCHOR ──────────────────────────────────────────────────────
# The day window anchors on EXIT time, not entry time.
#
# Every reader below used `entry_time >= midnight`, which silently drops any
# position OPENED on a previous day and CLOSED today — exactly what a
# positional strategy does. Observed 2026-08-07: IC_V2's two carried paper
# legs (entered 06 Aug, closed 09:16 today) were absent from the EOD card,
# and "Icarus" had no row at all. P&L realizes when a trade CLOSES, so the
# day it belongs to is its exit day. The frontend already agreed with this —
# TMAPanel filters today's rows on exit_ts, and Portfolio.jsx carries an
# explicit comment about booking at exit_ts, not entry_ts. The card was the
# outlier.
#
# COALESCE(exit_*, entry_*) keeps the old behaviour for any CLOSED row whose
# exit stamp is missing: it still gets counted on its entry day rather than
# vanishing from the card entirely.
#
# NOT changed: SCALP_V3 / V5 readers (scalp_v3_repo, scalpv5_repo) still use
# entry_time. Both are intraday-only — entry and exit always land on the same
# day — so the anchor is moot, and those repo functions have other callers.
# ────────────────────────────────────────────────────────────────────

def _today_midnight_ts() -> int:
    t = datetime.now()
    return int(datetime(t.year, t.month, t.day, 0, 0, 0).timestamp())


# ── EOD_CARD_V2_20260929 ── per-strategy accumulator ─────────────────
# One bucket shape for every reader. `gross` is only meaningful for LIVE
# (── GROSS_RECON ──); readers that cannot know it pass gross=net.

_TP_WORDS = ("TP", "TARGET", "PROFIT")
_SL_WORDS = ("SL", "STOP", "LOSS", "MTM")


def _classify_exit(reason) -> str:
    """Fleet exit reasons are heterogeneous (TP/GTT_TP/SIG_TP/MAX_PROFIT,
    SL/GTT_SL/HEDGE_SL/MAX_LOSS/MTM_SL, XOVER/FLIP/EOD/MANUAL/…). Bucket
    by keyword: target → "tp", stop → "sl", anything else → "other"."""
    r = str(reason or "").upper()
    if any(w in r for w in _TP_WORDS):
        return "tp"
    if any(w in r for w in _SL_WORDS):
        return "sl"
    return "other"


def _bucket() -> dict:
    return {"trades": 0, "wins": 0, "losses": 0, "net": 0.0, "gross": 0.0,
            "charges": 0.0, "best": None, "worst": None,
            "tp": 0, "sl": 0, "other": 0}


def _acc(b: dict, *, net: float, gross: float, charges: float, reason) -> None:
    net = float(net); gross = float(gross); charges = float(charges or 0.0)
    b["trades"]  += 1
    b["net"]     += net
    b["gross"]   += gross
    b["charges"] += charges
    if net >= 0: b["wins"]   += 1
    else:        b["losses"] += 1
    b["best"]  = net if b["best"]  is None else max(b["best"],  net)
    b["worst"] = net if b["worst"] is None else min(b["worst"], net)
    b[_classify_exit(reason)] += 1


# ────────────────────────────────────────────────────────────────────
#  LIVE  — `trades` table, per-row net via charges
# ────────────────────────────────────────────────────────────────────

def _live_rows() -> list[StrategyRow]:
    midnight = _today_midnight_ts()
    out: dict[str, dict] = {}
    try:
        conn = get_conn()
        rows = conn.execute(
            """
            SELECT strategy_id, entry_price, exit_price, qty,
                   COALESCE(trade_direction, 'LONG') AS trade_direction,
                   exit_reason,                      -- ── EOD_CARD_V2_20260929 ──
                   symbol                            -- ── LIVE_TRADES_TABLE_20261229 ── a Sensex option pays BSE's charge
            FROM trades
            WHERE state = 'CLOSED'
              AND exit_price IS NOT NULL
              AND COALESCE(exit_time, entry_time) >= ?
            """,
            (midnight,),
        ).fetchall()
    except Exception as e:
        write_audit_log(f"[CARD][LIVE] read failed: {e}")
        return []

    # ── paper-table LIVE union (BRK_V1 fence) ── strategies whose LIVE
    # rows live in generic paper_trades (trade_mode='LIVE'): net_pnl is
    # already charges-net there, so it is used directly.
    try:
        prows = conn.execute(
            """
            SELECT strategy_name, net_pnl,
                   COALESCE(total_charges, 0) AS total_charges,   -- ── EOD_CARD_V2_20260929 ──
                   exit_reason
            FROM paper_trades
            WHERE trade_mode = 'LIVE'
              AND state = 'CLOSED'
              AND exit_price IS NOT NULL
              AND net_pnl IS NOT NULL
              AND COALESCE(exit_time, entry_time) >= ?
            """,
            (midnight,),
        ).fetchall()
        for strat, net, charges, reason in prows:
            net = float(net)
            b = out.setdefault(strat, _bucket())
            # gross unknown; net is charges-net already (pre-V2 behaviour kept)
            _acc(b, net=net, gross=net, charges=charges, reason=reason)
    except Exception as e:
        write_audit_log(f"[CARD][LIVE] paper-table LIVE union failed: {e}")

    for strat, entry, exit_, qty, direction, reason, symbol in rows:
        try:
            entry = float(entry); exit_ = float(exit_); qty = int(qty)
            if direction == "SHORT":
                gross = (entry - exit_) * qty
            else:
                gross = (exit_ - entry) * qty
            ch = calculate_option_charges(
                entry_price=entry, exit_price=exit_, qty=qty,
                direction=SHORT if direction == "SHORT" else LONG,
                **charge_kw(symbol),
            )
            net = gross - ch.total_charges
        except Exception as e:
            write_audit_log(f"[CARD][LIVE] row charge calc failed strat={strat}: {e}")
            continue

        b = out.setdefault(strat, _bucket())
        _acc(b, net=net, gross=gross, charges=ch.total_charges, reason=reason)   # ── GROSS_RECON ── gross

    # V3 live
    _merge_v3(out, paper=False)
    # V5 live
    _merge_v5(out, paper=False)
    _merge_tma(out, paper=False)   # ── TMA ──
    _merge_tma(out, paper=False, table="tma2_trades", sid="TMA_V2")   # ── TMA_V2 ──
    _merge_tma(out, paper=False, table="vet_trades", sid="VET_V1")    # ── VET_V1 ──
    return _to_rows(out, "LIVE")


# ────────────────────────────────────────────────────────────────────
#  PAPER — `paper_trades` table, net_pnl read directly
# ────────────────────────────────────────────────────────────────────

def _paper_rows() -> list[StrategyRow]:
    midnight = _today_midnight_ts()
    out: dict[str, dict] = {}
    try:
        conn = get_conn()
        rows = conn.execute(
            """
            SELECT strategy_name, net_pnl,
                   COALESCE(total_charges, 0) AS total_charges,   -- ── EOD_CARD_V2_20260929 ──
                   exit_reason
            FROM paper_trades
            WHERE state = 'CLOSED'
              AND COALESCE(trade_mode, 'PAPER') = 'PAPER'  -- ── BRK_V1 fence ── LIVE rows belong to the LIVE section
              AND exit_price IS NOT NULL
              AND net_pnl IS NOT NULL
              AND COALESCE(exit_time, entry_time) >= ?
            """,
            (midnight,),
        ).fetchall()
    except Exception as e:
        write_audit_log(f"[CARD][PAPER] read failed: {e}")
        return []

    for strat, net_pnl, charges, reason in rows:
        net = float(net_pnl or 0)
        b = out.setdefault(strat, _bucket())
        # (paper gross is not reconciled anywhere — the caption reconciliation
        #  is LIVE-only — so gross=net here. A blind auto-insert of a gross
        #  accumulator crashed the CARD at 15:30 on 2026-07-15 — "name 'gross'
        #  is not defined" — text fallback saved the summary. _acc takes it
        #  as an explicit argument for that reason.)
        _acc(b, net=net, gross=net, charges=charges, reason=reason)

    # V3 paper
    _merge_v3(out, paper=True)
    # V5 paper
    _merge_v5(out, paper=True)
    _merge_tma(out, paper=True)    # ── TMA ──
    _merge_tma(out, paper=True, table="tma2_trades", sid="TMA_V2")    # ── TMA_V2 ──
    _merge_tma(out, paper=True, table="vet_trades", sid="VET_V1")     # ── VET_V1 ──
    return _to_rows(out, "PAPER")


# ────────────────────────────────────────────────────────────────────
#  V3 — gross realized_pnl minus per-row LONG charges
# ────────────────────────────────────────────────────────────────────

def _merge_v3(out: dict, *, paper: bool):
    try:
        rows = get_closed_v3_trades_today_with_prices(paper=paper)
    except Exception as e:
        write_audit_log(f"[CARD][V3] read failed paper={int(paper)}: {e}")
        return

    for r in rows:
        try:
            entry = float(r["hedge_entry_price"])
            exit_ = float(r["exit_price"])
            qty   = int(r["hedge_qty"])
            gross = (exit_ - entry) * qty  # V3 is LONG
            ch = calculate_option_charges(
                entry_price=entry, exit_price=exit_, qty=qty, direction=LONG,
            )
            net = gross - ch.total_charges
        except Exception as e:
            write_audit_log(f"[CARD][V3] row charge calc failed: {e}")
            continue

        b = out.setdefault("SCALP_V3", _bucket())
        _acc(b, net=net, gross=gross, charges=ch.total_charges,   # ── GROSS_RECON ── gross
             reason=r["exit_reason"] if "exit_reason" in r.keys() else None)


# ────────────────────────────────────────────────────────────────────
#  V5 — single-instrument LONG (option BUYING). Gross from entry/exit/qty
#       minus per-row LONG charges. Own table (scalpv5_trades), no hedge_*.
#       Kept on the NET card for consistency with V3/V4 (the V5 repo stores
#       only gross realized_pnl, so net is recomputed here from raw prices).
# ────────────────────────────────────────────────────────────────────

def _merge_v5(out: dict, *, paper: bool):
    try:
        rows = get_closed_v5_trades_today_with_prices(paper=paper)
    except Exception as e:
        write_audit_log(f"[CARD][V5] read failed paper={int(paper)}: {e}")
        return

    for r in rows:
        try:
            entry = float(r["entry_price"])
            exit_ = float(r["exit_price"])
            qty   = int(r["qty"])
            gross = (exit_ - entry) * qty          # V5 is LONG, single-instrument
            ch = calculate_option_charges(
                entry_price=entry, exit_price=exit_, qty=qty, direction=LONG,
            )
            net = gross - ch.total_charges
        except Exception as e:
            write_audit_log(f"[CARD][V5] row charge calc failed: {e}")
            continue

        b = out.setdefault("SCALP_V5", _bucket())
        _acc(b, net=net, gross=gross, charges=ch.total_charges,   # ── GROSS_RECON ── gross
             reason=r["exit_reason"] if "exit_reason" in r.keys() else None)


# ── PST_REMOVAL_20260909 ── _merge_pst removed (PST_SELL / PST_HEDGE retired).


# ── TMA_TG_SUMMARY BEGIN ──
def _merge_tma(out: dict, *, paper: bool, table: str = "tma_trades",
               sid: str = "TMA_V1"):
    """TMA_V1 daily card numbers from tma_trades. Aggregated PER GROUP
    (one credit spread = one trade), not per leg — counting both legs
    would double the trade count and split every win into a win+loss.
    A group counts once all its legs are CLOSED; net = sum of leg nets."""
    midnight = _today_midnight_ts()
    mode = "PAPER" if paper else "LIVE"
    try:
        conn = get_conn()
        try:
            exists = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' "
                "AND name=?", (table,)).fetchone()
            if not exists:
                return
            rows = conn.execute(
                f"""SELECT group_id,
                          SUM(net_pnl) AS net, SUM(pnl) AS gross,
                          SUM(CASE WHEN status != 'CLOSED' THEN 1 ELSE 0 END)
                              AS not_closed,
                          GROUP_CONCAT(exit_reason, '|') AS reasons   -- ── EOD_CARD_V2_20260929 ──
                   FROM {table}
                   WHERE mode = ? AND status != 'STALE'
                     AND group_id IN (
                         SELECT group_id FROM {table}
                         WHERE mode = ? AND status != 'STALE'
                           AND COALESCE(exit_ts, entry_ts) >= ?)
                   GROUP BY group_id""",
                (mode, mode, midnight)).fetchall()
            for r in rows:
                if int(r["not_closed"] or 0) > 0 or r["net"] is None:
                    continue          # group still open / partial — not booked
                net = float(r["net"])
                gross = float(r["gross"] or 0.0)
                b = out.setdefault(sid, _bucket())
                # charges = gross − net per group (pnl/net_pnl are both stored)
                _acc(b, net=net, gross=gross, charges=gross - net,
                     reason=r["reasons"])
        except Exception as e:
            write_audit_log(f"[CARD][{sid}] read failed paper={int(paper)}: {e}")
    except Exception as e:
        write_audit_log(f"[CARD][{sid}] conn failed: {e}")
# ── TMA_TG_SUMMARY END ──


def _to_rows(agg: dict, mode: str) -> list[StrategyRow]:
    # ── UI_MASK ── `name` is a raw strategy id here and gets DRAWN INTO THE
    # PNG, which send_telegram_message's text scrub can never reach. Mask at
    # the source so the EOD card carries codenames like every other alert.
    rows = [
        StrategyRow(name=codename(name), trades=d["trades"], wins=d["wins"],
                    losses=d["losses"], net=d["net"], mode=mode,
                    gross=d.get("gross", 0.0),
                    # ── EOD_CARD_V2_20260929 ──
                    charges=d.get("charges", 0.0),
                    best=d.get("best"), worst=d.get("worst"),
                    exit_tp=d.get("tp", 0), exit_sl=d.get("sl", 0),
                    exit_other=d.get("other", 0))
        for name, d in agg.items()
    ]
    # stable, readable order: biggest absolute mover first within the table
    rows.sort(key=lambda r: abs(r.net), reverse=True)
    return rows


# ────────────────────────────────────────────────────────────────────
#  PUBLIC
# ────────────────────────────────────────────────────────────────────

# ── EOD_CARD_V2_20260929 ── fleet MTM path (read-only, fail-open) ───

def _fleet_paths(now: int | None = None) -> dict:
    """Today's per-book fleet MTM path, {"LIVE": [[minute, gross], …],
    "PAPER": […]}, built from fleet_mtm_samples exactly as the Modern
    dashboard draws it: _read_paths() for the day, _book_paths() for the
    forward-filled per-book sum over the "<SID>:<BOOK>" row keys. Legacy
    "__LIVE__"/"__PAPER__" keys (no longer written) are ignored. Books with
    no samples are omitted; any failure yields {} and the card renders
    without the chart lines."""
    try:
        from app.api import fleet_today_routes as _fl
        now = int(now or time.time())
        raw = _fl._read_paths(now)
        keys = [k for k in raw if ":" in k and k.rsplit(":", 1)[1] in _fl.BOOKS]
        rows = [{"key": k, "book": k.rsplit(":", 1)[1], "state": "OPEN"} for k in keys]
        paths = _fl._book_paths(raw, rows)
        return {b: p for b, p in paths.items() if p}
    except Exception as e:
        write_audit_log(f"[CARD][MTM] fleet path read failed: {e}")
        return {}


def _subtitle(now: datetime) -> str:
    # "Mon 21 Sep 2026 · 15:30 IST" — the scheduler fires at 15:30 IST; the
    # process clock is the Mac's local clock, which is IST on Anbu's machines.
    return now.strftime("%a %d %b %Y") + " \u00b7 " + now.strftime("%H:%M") + " IST"


# ── EOD_CARD_FIX_20261001 ── dashboard-backed rows (primary path) ──────

_IST_OFF = 5 * 3600 + 30 * 60


def _fl():
    from app.api import fleet_today_routes as f
    return f


def _hhmm_ist(ts) -> str:
    try:
        g = time.gmtime(int(ts) + _IST_OFF)
        return f"{g.tm_hour:02d}:{g.tm_min:02d}"
    except Exception:
        return ""


def _position_groups(fl, sid: str, closed: list) -> list:
    """Closed legs → positions, exactly as the dashboard's closed_trades
    (_positions): baskets for BASKET_STRATEGIES, one leg = one trade otherwise."""
    if not closed:
        return []
    if sid in fl.BASKET_STRATEGIES:
        return fl._cr._baskets(closed)
    return [[l] for l in closed]


def _dashboard_card(now: int) -> tuple:
    """→ (live_rows, paper_rows, ledger, warns). Same read sequence as
    fleet_today_routes._compute: marks loaded, every allowed strategy's legs
    read, never-marked open symbols REST-priced once, then _row() per book on
    the legs that are open or exited today. Raises only if the module itself
    is unusable; one strategy failing is a warning."""
    fl = _fl()
    day0 = fl._cr._day_start(now)
    warns: list = []
    try:
        fl._load_db_marks()
    except Exception as e:
        warns.append(f"marks load: {e!r}")
    read = []
    for sid in fl.FLEET_IDS:
        if not fl._allowed(sid):
            continue
        try:
            read.append((sid, fl._legs_for(sid, warns)))
        except Exception as e:
            warns.append(f"{sid}: {e!r}")
    try:
        fl._rest_fill([l for _, legs in read for l in legs], now)
    except Exception as e:
        warns.append(f"marks rest: {e!r}")

    out = {"LIVE": [], "PAPER": []}
    led = {b: BookLedger() for b in ("LIVE", "PAPER")}
    stale_ts = {"LIVE": None, "PAPER": None}
    for sid, legs in read:
        try:
            mode = fl._mode(sid)
            for book in ("LIVE", "PAPER"):
                mine = [l for l in legs if l["book"] == book and
                        (l["open"] or (l["exit_ts"] and int(l["exit_ts"]) >= day0))]
                row = fl._row(sid, book, mode, mine, now, day0)
                if row["state"] == "IDLE":
                    continue
                lg = led[book]
                lg.realised += row["realised"]
                lg.charges += row["charges"]
                lg.unrealised += row["unrealised"]
                lg.open_legs += row["open_legs"]
                lg.open_strategies += 1 if row["open_legs"] else 0
                lg.approx = lg.approx or bool(row["approx"])
                if row.get("marks_stale") and row.get("mark_asof"):
                    t = row["mark_asof"]
                    stale_ts[book] = t if stale_ts[book] is None else min(stale_ts[book], t)

                groups = _position_groups(fl, sid, [l for l in mine if not l["open"]])
                if not groups:
                    continue                      # open-only today: ledger, no tile
                b = _bucket()
                for g in groups:
                    # ── EOD_REALISED_FIX_20261029 ── a position's P/L is its REALISED
                    # P/L as the app shows it (before charges); W/L, best and worst
                    # follow it. Charges stay a separate line on the card.
                    ggross = sum(float(l["gross"]) for l in g)
                    last = max(g, key=lambda l: int(l["exit_ts"] or 0))
                    _acc(b, net=ggross, gross=ggross,
                         charges=sum(float(l["charges"]) for l in g), reason=last.get("reason"))
                out[book].append(StrategyRow(
                    name=codename(sid), trades=b["trades"], wins=b["wins"], losses=b["losses"],
                    # the row's own figures: tile = the app's Realised for this strategy
                    # (── EOD_REALISED_FIX_20261029 ── was realised − charges)
                    net=round(row["realised"], 2), mode=book,
                    gross=row["realised"], charges=row["charges"],
                    best=b["best"], worst=b["worst"],
                    exit_tp=b["tp"], exit_sl=b["sl"], exit_other=b["other"],
                    open_legs=row["open_legs"], unrealised=row["unrealised"]))
        except Exception as e:
            warns.append(f"{sid}: {e!r}")

    for book in ("LIVE", "PAPER"):
        lg = led[book]
        lg.realised, lg.charges, lg.unrealised = (round(lg.realised, 2), round(lg.charges, 2),
                                                  round(lg.unrealised, 2))
        if stale_ts[book] is not None:
            lg.mark_asof = _hhmm_ist(stale_ts[book])
        out[book].sort(key=lambda r: r.net)
    return out["LIVE"], out["PAPER"], led, warns


def build_card_data() -> CardData:
    now = datetime.now()
    try:
        live, paper, ledger, warns = _dashboard_card(int(time.time()))
        for w in warns:
            write_audit_log(f"[CARD][DASH][WARN] {w}")
        return CardData(
            date_str=now.strftime("%d %b %Y"),
            live_rows=live,
            paper_rows=paper,
            subtitle=_subtitle(now),        # ── EOD_CARD_V2_20260929 ──
            mtm_paths=_fleet_paths(),       # ── EOD_CARD_V2_20260929 ──
            ledger=ledger,                  # ── EOD_CARD_FIX_20261001 ──
            source="dashboard",
        )
    except Exception as e:
        write_audit_log(f"[CARD][DASH] dashboard path failed ({e!r}) \u2014 legacy readers")
    return CardData(
        date_str=now.strftime("%d %b %Y"),
        live_rows=_live_rows(),
        paper_rows=_paper_rows(),
        subtitle=_subtitle(now) + " \u00b7 fallback data",   # ── EOD_CARD_FIX_20261001 ── visible
        mtm_paths=_fleet_paths(),
        source="legacy",
    )