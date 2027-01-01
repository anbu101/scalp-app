# backend/app/engine/vet/vet_manager.py
#
# ── VET_V1 TRADE MANAGER ── position lifecycle, one position at a time
# ============================================================================
# Consumes decisions from vet_live_signal_engine (which are parity-proven
# against the backtest) and turns them into legs. All signal logic lives
# upstream; nothing here re-derives a trend.
#
# ── THE ORDERING RULE THAT ONLY EXISTS IN LIVE (LD5) ────────────────────
# In SELL mode with a wing, the WING IS BOUGHT FIRST and the short is sold
# second. Reverse that order and the account is briefly naked-short and is
# margined as such — a SPAN spike that can reject the second order and leave
# a genuinely unhedged position open. The backtest cannot see this because it
# prices both legs at one timestamp. So:
#     wing BUY fills  →  then short SELL
#     wing BUY fails  →  NO TRADE (nothing to unwind)
#     short SELL fails after the wing filled → the wing is SOLD BACK
#                                              immediately, position abandoned
# On exit the order reverses: close the short FIRST (removing the risk),
# then sell the wing. Never leave a naked short at either boundary.
#
# ── NEVER SYNTHETIC (wing_mode) ─────────────────────────────────────────
# A real listed contract at or under hedge_max_premium, or no trade. The
# backtest's synthetic wing has no live equivalent; the divergence is
# documented in the config, not papered over here.
#
# ── VET_WING_FAR_20261101 ── FAR-WING SEARCH. The armed universe is a fixed
# ±30-strike band around the boot ATM; on 28 Oct every PE <= Rs 3 sat beyond
# it and every re-entry after the 12:00 FLIP was skipped. When the band has
# no real wing, wing_search_fn (injected by the selection loop) looks further
# out on the expiry's instrument list, quotes live, subscribes the pick, and
# the manager re-validates it (side, expiry, OTM of the main, 0 < ltp <= cap).
# Still REAL ONLY: no row → the entry is skipped exactly as before.
# cfg wing_search_max_strikes (default 90, from the main) bounds the reach;
# 0 switches the search off.
#
# ── NO SL/TP, NO GTT (LD3/LD6) ──────────────────────────────────────────
# All sealed configs run sl_pct=0/tp_pct=0. Exits are FLIP, SIGNAL_EXIT,
# EXPIRY_EXIT, EOD and KILL — all decided by the engine at 5m closes or by a
# boundary. There is no GTT layer to race, which is why the kill path is a
# plain flatten.
#
# ── RESTART (mandatory smoke leg) ───────────────────────────────────────
# resume_from_db() rebuilds the in-memory position from vet_trades so a
# mid-session restart does not open a second position alongside a live one.
# A DB row the broker cannot confirm is marked STALE, never silently traded
# around.
#
# ── VET_DTE_LIVE_20261005 ── per-DTE lots / day skip (dte_lot_mult, the
# BRK/ORB live key and resolver). apply_day_lots() runs once per session at
# arm: skip → no NEW entries (open/carried positions are still managed; a
# FLIP degrades to exit-only); scaled → entry orders + rows at the day's
# lots. Exits, P&L and charges use the LEG's stored qty, so a carried
# position always closes exactly what it opened.
# ============================================================================

from __future__ import annotations

import threading
import uuid
from typing import Callable, Dict, List, Optional

try:
    from app.engine.vet.vet_common import VetRepo, now_ts
    from app.engine.vet.vet_live_core import (
        ENTER, EXIT, FLIP, HOLD, R_EOD, R_EXPIRY)
    from app.event_bus.audit_logger import write_audit_log
except ImportError:                                        # standalone tests
    from vet_common import VetRepo, now_ts                  # type: ignore
    from vet_live_core import (                             # type: ignore
        ENTER, EXIT, FLIP, HOLD, R_EOD, R_EXPIRY)

    def write_audit_log(msg: str) -> None:                  # type: ignore
        print(msg)

# ── VET_LIVE_CONFIRM_20261026 ── LIVE orders are confirmed, never assumed.
# Found 2026-10-26 (pre-go-live review after the TMA_V2 incident):
#   * place_buy / place_sell_entry return (order_id, limit, qty) TUPLES; the
#     tuple was stored as entry_order_id → sqlite "type 'tuple' is not
#     supported" → insert_leg FAILED → NO vet_trades row for any LIVE leg
#     (no restart adoption, no EOD card, no shadow twin).
#   * no fill confirmation anywhere: the short was sold without knowing the
#     wing filled (defeating LD5), a REJECTED short was still "held" (the
#     exit would then BUY → an accidental long), exits were fire-and-forget
#     and the wing was sold in the same breath as the buy-back (naked short /
#     margin rejection), and every leg was booked at the chain mark.
# Now: entries wait for fills (cancel + confirm on timeout), exits are
# DRIVEN (re-peg / cancel / confirm — exit_order_driver), the wing is sold
# only once the short is confirmed flat, a stuck exit books nothing and is
# retried every minute (retry_exit), and LIVE bookings use broker fills.
try:
    from app.execution.exit_order_driver import drive_exit_order
except ImportError:                                        # standalone tests
    import importlib.util as _ilu
    import sys as _sys
    from pathlib import Path as _P
    _sp = _ilu.spec_from_file_location(
        "_exit_order_driver",
        _P(__file__).resolve().parents[2] / "execution" / "exit_order_driver.py")
    _m = _ilu.module_from_spec(_sp)
    _sys.modules["_exit_order_driver"] = _m
    _sp.loader.exec_module(_m)
    drive_exit_order = _m.drive_exit_order
# ── WING_FAST_FILL_20261111 ── shared hedge-wing placement + fast confirm
try:
    from app.execution.wing_entry import place_wing, confirm_wing
except ImportError:                                        # standalone tests
    import importlib.util as _ilu2
    import sys as _sys2
    from pathlib import Path as _P2
    _sp2 = _ilu2.spec_from_file_location(
        "_wing_entry", _P2(__file__).resolve().parents[2] / "execution" / "wing_entry.py")
    _m2 = _ilu2.module_from_spec(_sp2)
    _sys2.modules["_wing_entry"] = _m2
    _sp2.loader.exec_module(_m2)
    place_wing, confirm_wing = _m2.place_wing, _m2.confirm_wing
# ── BROKER_TRUTH_20261114 ── shared broker-truth rules (strict reads, ledger)
try:
    from app.execution import broker_truth as _BT
    from app.execution import no_answer as _NA                  # ── NO_ANSWER_20261228 ──
except ImportError:                                        # standalone tests
    import importlib.util as _ilu3
    import sys as _sys3
    from pathlib import Path as _P3
    _BT = _sys3.modules.get("_broker_truth")
    if _BT is None:
        _sp3 = _ilu3.spec_from_file_location(
            "_broker_truth", _P3(__file__).resolve().parents[2] / "execution" / "broker_truth.py")
        _BT = _ilu3.module_from_spec(_sp3)
        _sys3.modules["_broker_truth"] = _BT
        _sp3.loader.exec_module(_BT)
    _sp4 = _ilu3.spec_from_file_location(                       # ── NO_ANSWER_20261228 ──
        "_no_answer", _P3(__file__).resolve().parents[2] / "execution" / "no_answer.py")
    _NA = _sys3.modules["_no_answer"] = _ilu3.module_from_spec(_sp4)
    _sp4.loader.exec_module(_NA)
try:                                                       # ── SAME_STRIKE_20270101 ── (DEF-439)
    from app.engine.scalp_common.live_exit import NOTHING_LEFT_WHY, ONLY_SO_MANY_WHY, closed_by_hand
except ImportError:                                        # standalone tests: as before
    NOTHING_LEFT_WHY, ONLY_SO_MANY_WHY, closed_by_hand = "", "", lambda *a, **k: (0, None, [], None)
try:                                                       # ── ACCOUNT_GUARD_20261224 ──
    from app.risk import account_guard as _AG
except ImportError:                                        # standalone tests: no such state
    _AG = None
# ── MARGIN_CHECK_20261224 ── (TD-341) the whole basket against the account, before the first order
try:
    from app.execution import margin_check as _MC
except ImportError:                                        # standalone tests
    import importlib.util as _ilu4
    from pathlib import Path as _P4
    _sp4 = _ilu4.spec_from_file_location(
        "_margin_check", _P4(__file__).resolve().parents[2] / "execution" / "margin_check.py")
    _MC = _ilu4.module_from_spec(_sp4)
    _sp4.loader.exec_module(_MC)

ENTRY_CONFIRM_S = 20          # main-leg entry: wait this long, then cancel+confirm
ORDER_POLL_S = 0.3            # ── ENTRY_FAST_CONFIRM_20261109 ── order status poll (the driver's default is 1 s): the
                              # wing is confirmed before the short is sold, so each poll delays it
WING_CHASE_S = 15             # wing BUY: re-pegged (protection must fill)
EXIT_CHASE_S = 25             # exits: re-peg window before cancel
EXIT_REPEG_EVERY_S = 4
EXIT_REALERT_EVERY = 5        # stuck exit: re-page every N attempts (≈ minutes)


def _oid(res) -> Optional[str]:
    """Executors return (order_id, limit, qty) for entries and a bare id for
    exits; harness fakes return bare ids. Always a str (or None)."""
    if res is None:
        return None
    if isinstance(res, (tuple, list)):
        return str(res[0]) if res and res[0] is not None else None
    return str(res)


R_KILL = "KILL"
R_SL = "SL"   # ── VET_SLTP_LIVE_20261015 ──
R_TP = "TP"


# ── VET_MODE_FOLLOW_20261125 (DEF-102) ── which book the manager starts in.
def carried_book_mode(repo, settings_mode: str) -> str:
    """A carried open position keeps the mode it was opened in until it
    exits, whatever Settings say now (a LIVE carry must never be orphaned by
    a switch to PAPER, nor a PAPER carry by a switch to LIVE). No open
    position → the Settings book ('LIVE' | 'PAPER').
    VET_ORPHAN_PAPER_20261125 (DEF-103): if BOTH books hold an open group
    (left by an older version), LIVE always wins — real money is managed
    first; the caller closes the PAPER one (close_orphan_paper)."""
    want = "LIVE" if str(settings_mode or "").upper() == "LIVE" else "PAPER"
    try:
        if repo.open_group("LIVE"):
            return "LIVE"
        if repo.open_group("PAPER"):
            return "PAPER"
    except Exception as e:
        write_audit_log(f"[VET][MODE] open-position lookup failed ({e!r}) — "
                        f"starting in the Settings book {want}")
    return want


def _fresh_vet_cfg():
    """── VET_SLTP_LIVE_20261015 ── Settings as saved NOW (SL/TP % for the next entry)."""
    from app.config.strategy_loader import load_strategy_config
    return load_strategy_config("VET_V1")


class VetManager:
    """One open position at a time, in either direction.

    Injected collaborators keep this testable without a broker:
      chain_fn(side, ts)   -> list of {tradingsymbol, token, strike, expiry,
                                       instrument_type, ltp}
      quote_fn(symbol)     -> float | None      (last price)
      executor             -> object with place_buy / place_sell_entry /
                              place_market_sell / place_buy_exit
    """

    def __init__(self, cfg: Dict, *, repo: Optional[VetRepo] = None,
                 chain_fn: Optional[Callable] = None,
                 quote_fn: Optional[Callable] = None,
                 executor=None, mode: str = "PAPER",
                 cfg_reader: Optional[Callable] = None):   # ── VET_SLTP_LIVE_20261015 ──
        self.cfg = dict(cfg or {})
        self.repo = repo or VetRepo()
        self.chain_fn = chain_fn
        self.quote_fn = quote_fn
        self.executor = executor
        self.mode = str(mode or "PAPER").upper()
        self.pos: Optional[Dict] = None        # {group_id, side, main, wing}
        # ── BROKER_TRUTH_20261114 ── tell the other strategies what we hold
        try:
            _BT.LEDGER.register("VET_V1", self._ledger_view)
        except Exception:
            pass
        self.frozen: bool = False
        self.freeze_reason: Optional[str] = None
        self._day_entries: int = 0
        # ── FLEET_MODES_20260923 ── OFF gate, injected by the selection loop (fresh config
        # read per entry); None in harnesses.
        self.entries_gate: Optional[Callable[[], bool]] = None
        # ── VET_DTE_LIVE_20261005 ── set by apply_day_lots(); None/False = base
        self.day_lots: Optional[int] = None
        self.day_skip: bool = False
        self.day_dte: Optional[int] = None
        self.day_dte_tag: str = "base"
        # ── VET_SLTP_LIVE_20261015 ── Settings reader for SL/TP % at entry
        # (None → this manager's own cfg) + the runner's block_target, held as
        # the blocked option side
        # Injected ONLY by the live selection loop; a harness / test manager
        # keeps using its own cfg and never reads the machine's Settings.
        self.cfg_reader: Optional[Callable] = cfg_reader
        self.sltp_block_side: Optional[str] = None
        # ── VET_KILL_BLOCK_20261123 ── after a KILL, no re-entry on the killed
        # side until the trend changes (DEF-097). kill_block_path is injected
        # by the live loop (state file, survives restarts and the daily
        # re-arm); None in harnesses = in memory only.
        self.kill_block_side: Optional[str] = None
        self.kill_block_path: Optional[str] = None
        self.kill_block_until: Optional[str] = None   # ── VET_KILL_EXPIRY_20261223 ── last day the killed trade could have run
        # ── VET_MODE_FOLLOW_20261125 (DEF-102) ── Settings mode followed at
        # each entry. mode_reader() → 'LIVE' | 'PAPER' (the book Settings
        # ask for); executor_fn() builds the broker executor on demand.
        # Both injected by the live loop; None in harnesses = mode fixed.
        self.mode_reader: Optional[Callable[[], str]] = None
        self.executor_fn: Optional[Callable[[], object]] = None
        self._mode_notice = None
        # ── VET_WING_FAR_20261101 ── fn(side, ts, main, expiry, cap,
        # max_strikes) -> row | None. Injected by the live loop; None in
        # harnesses (identical to the pre-fix manager).
        self.wing_search_fn: Optional[Callable] = None
        self.last_far_wing: Optional[Dict] = None
        import time as _t                     # ── VET_LIVE_CONFIRM_20261026 ──
        self._sleep, self._clock = _t.sleep, _t.time   # test-injectable
        self._close_lock = threading.Lock()    # ── ACCOUNT_GUARD_20261224 ── one LIVE closing at a time

    # ── config helpers ──────────────────────────────────────────────────
    @property
    def is_sell(self) -> bool:
        return str(self.cfg.get("leg_action", "BUY")).upper() == "SELL"

    @property
    def wants_wing(self) -> bool:
        return (self.is_sell and bool(self.cfg.get("hedge_enabled"))
                and float(self.cfg.get("hedge_max_premium") or 0) > 0)

    @property
    def qty(self) -> int:
        q = self.cfg.get("quantity") or {}
        return int(q.get("lots", 10)) * int(q.get("lot_size", 65))

    # ── VET_DTE_LIVE_20261005 ── sizing for NEW entries / existing legs
    @property
    def entry_qty(self) -> int:
        if self.day_lots:
            q = self.cfg.get("quantity") or {}
            return int(self.day_lots) * int(q.get("lot_size", 65))
        return self.qty

    @property
    def entry_lots(self):
        if self.day_lots:
            return int(self.day_lots)
        return (self.cfg.get("quantity") or {}).get("lots")

    def _leg_qty(self, leg: Optional[Dict]) -> int:
        try:
            q = int((leg or {}).get("qty") or 0)
        except (TypeError, ValueError):
            q = 0
        return q if q > 0 else self.qty

    def apply_day_lots(self, day=None) -> str:
        """Resolve today's lots from cfg['dte_lot_mult'] (BRK/ORB resolver).
        Never raises; any failure leaves base lots and entries allowed."""
        self.day_lots, self.day_skip = None, False
        self.day_dte, self.day_dte_tag = None, "base"
        try:
            from app.engine.dte_live import resolve_day_lots
            base = int((self.cfg.get("quantity") or {}).get("lots", 10) or 10)
            lots, dte, tag = resolve_day_lots(self.cfg, base, day, "[VET]")
        except Exception as e:
            write_audit_log(f"[VET][DTE] resolve failed ({e!r}) — base lots")
            return "base"
        self.day_dte, self.day_dte_tag = dte, tag
        if tag == "scaled":
            self.day_lots = int(lots)
        elif tag == "skip":
            self.day_skip = True
            msg = (f"VET_V1: today is {dte}DTE — no new entries "
                   f"(DTE × lots = 0). Open positions are still managed.")
            write_audit_log(f"[VET][DTE_SKIP] {msg}")
            try:
                from app.event_bus.inapp_events import record_alert
                record_alert("DTE_SKIP", msg, severity="info",
                             strategy_id="VET_V1", mode=self.mode.lower())
            except Exception:
                pass
        return tag

    def freeze(self, reason: str) -> None:
        """Stop opening anything. Existing positions still exit — freezing
        entry is a refusal to add risk, not a refusal to remove it."""
        if not self.frozen:
            self.frozen = True
            self.freeze_reason = reason
            write_audit_log(f"[VET][MGR] FROZEN: {reason}")

    # ── contract selection ──────────────────────────────────────────────
    def _select_main(self, side: str, ts: int) -> Optional[Dict]:
        """ATM ± offset on the live chain. Mirrors the backtest's ladder walk:
        nearest strike to spot, then offset steps, positive = OTM-ward."""
        chain = [c for c in (self.chain_fn(side, ts) if self.chain_fn else [])
                 if c.get("instrument_type") == side and c.get("ltp")]
        if not chain:
            return None
        ladder = sorted(chain, key=lambda c: float(c["strike"]))
        spot = self.cfg.get("_spot")
        if spot is None:
            return None
        ai = min(range(len(ladder)),
                 key=lambda i: abs(float(ladder[i]["strike"]) - float(spot)))
        off = self._strike_offset(ladder[ai], ts)    # ── VET_STRIKE_DTE_20261210 ──
        ti = ai + (off if side == "CE" else -off)
        if not (0 <= ti < len(ladder)):
            write_audit_log(f"[VET][MGR] offset {off} walks off the {side} "
                            f"ladder (len {len(ladder)}) — no entry")
            return None
        # ── BROKER_TRUTH_20261114 ── LIVE: never take a contract another
        # strategy holds on the OPPOSITE side (e.g. selling the strike
        # Icarus's adjustment is long) — the two cancel at the broker and the
        # later exit can be refused for margin. Step one strike further OTM
        # (at most 3). The paper book keeps the backtest's pick.
        # ── OPEN_GUARD_20261217 ── open_block(): the same rule, plus VET's own
        # legs, plus claims of a same-instant pick; unreadable holdings → no
        # entry (opposite() let those through).
        if self._live:
            _side = "SELL" if self.is_sell else "BUY"
            _step = 1 if side == "CE" else -1
            for _ in range(3):
                _who = _BT.open_block(ladder[ti]["tradingsymbol"], "VET_V1", _side)
                if not _who:
                    break
                if _BT.is_unknown(_who):
                    _BT.open_refused("VET_V1", _side, ladder[ti]["tradingsymbol"], _who, where="main leg")
                    return None
                write_audit_log(f"[VET][MGR] {ladder[ti]['tradingsymbol']} skipped — {_who} "
                                f"holds the other side of this contract; one strike further OTM")
                if not (0 <= ti + _step < len(ladder)):
                    return None
                ti += _step
            else:
                if _BT.open_block(ladder[ti]["tradingsymbol"], "VET_V1", _side):
                    write_audit_log("[VET][MGR] no strike free of an opposite position — no entry")
                    return None
        pick = ladder[ti]
        pmin = float(self.cfg.get("premium_min") or 0)
        pmax = float(self.cfg.get("premium_max") or 0)
        px = float(pick["ltp"])
        if (pmax > 0 and px > pmax) or (pmin > 0 and px < pmin):
            why = f"under the ₹{pmin:g} minimum" if pmin > 0 and px < pmin else f"over the ₹{pmax:g} maximum"
            write_audit_log(f"[VET][MGR] {pick['tradingsymbol']} premium ₹{px:g} is {why} — "   # ── VET_MIN_PREMIUM_20261222 ──
                            f"no entry")
            return None
        return pick

    # ── VET_STRIKE_DTE_20261210 BEGIN ── strike offset by CALENDAR days to the
    # expiry of the contract entered (TD-179), the backtest's rule
    # (app.backtest.engine.dte_offset). {} / absent = atm_offset every day. A
    # map that does not parse, or a chain row with no expiry, falls back to the
    # plain atm_offset and says so in the log: the sealed offset, never a guess.
    def _strike_offset(self, atm_row: Dict, ts: int) -> int:
        base = int(self.cfg.get("atm_offset") or 0)
        raw = self.cfg.get("atm_offset_by_dte")
        if not raw:
            return base
        try:
            from app.backtest.engine.dte_offset import (
                parse_offset_by_dte, offset_for_dte, describe)
        except ImportError as e:
            write_audit_log(f"[VET][MGR] strike-by-DTE unavailable ({e!r}) — offset {base}")
            return base
        mp, err = parse_offset_by_dte(raw)
        if err:
            write_audit_log(f"[VET][MGR] ATM offset by days to expiry ignored ({err}) "
                            f"— plain offset {base}")
            return base
        exp = str((atm_row or {}).get("expiry") or "")[:10]
        try:
            from datetime import date as _date, timedelta as _td
            day = _date(1970, 1, 1) + _td(days=(int(ts) + 19800) // 86400)
            cal = (_date.fromisoformat(exp) - day).days
        except (TypeError, ValueError):
            write_audit_log(f"[VET][MGR] strike-by-DTE: no expiry on the chain row "
                            f"({exp!r}) — plain offset {base}")
            return base
        off = offset_for_dte(mp, cal, base)
        write_audit_log(f"[VET][MGR] strike offset {off:+d} — {cal} calendar day(s) to "
                        f"{exp} ({describe(mp, base)})")
        return off
    # ── VET_STRIKE_DTE_20261210 END ──

    def _select_wing(self, side: str, ts: int, main_sym: str,
                     expiry: Optional[str]) -> Optional[Dict]:
        """DEAREST REAL contract at or under the cap, same side and expiry.

        Real only. If the chain has nothing cheap enough the caller must skip
        the ENTIRE entry — selling bare because the wing was unavailable is a
        different strategy with a different risk profile.
        """
        cap = float(self.cfg.get("hedge_max_premium") or 0)
        chain = self.chain_fn(side, ts) if self.chain_fn else []
        best = None
        for c in chain:
            if c.get("instrument_type") != side:
                continue
            if c.get("tradingsymbol") == main_sym:
                continue
            if expiry and c.get("expiry") and c["expiry"] != expiry:
                continue
            if self._live and _BT.open_block(c.get("tradingsymbol"), "VET_V1", "BUY"):
                continue                       # ── OPEN_GUARD_20261217 ── short on this account (or unreadable)
            px = c.get("ltp")
            if px is None or float(px) <= 0 or float(px) > cap:
                continue
            if best is None or float(px) > float(best["ltp"]):
                best = c
        return best

    # ── WING_REACH_20261111 BEGIN ── the never-bare skip used to be
    # audit-log only. One bell (+ Telegram when LIVE) per side per day:
    # every 5-minute re-entry can hit it, the log keeps each one.
    def _alert_wing_missing(self, side: str, ts: int) -> None:
        key = (int(ts) + 19800) // 86400, side
        seen = getattr(self, "_wing_alerted", None)
        if seen is None:
            seen = self._wing_alerted = set()
        if key in seen:
            return
        seen.add(key)
        msg = (f"VET_V1: entry SKIPPED — no real {side} wing <= "
               f"₹{self.cfg.get('hedge_max_premium')} (never bare). Further "
               f"{side} skips today go to the log only.")
        try:
            from app.event_bus.inapp_events import record_alert
            record_alert("VET_WING_MISSING", msg, severity="error",
                         strategy_id="VET_V1", mode=self.mode.lower())
        except Exception:
            pass
        try:
            from app.api.telegram_api import notify_critical
            notify_critical({"message": msg, "severity": "error",
                             "strategy_id": "VET_V1", "mode": self.mode.lower()})
        except Exception:
            pass
    # ── WING_REACH_20261111 END ──

    # ── MARGIN_CHECK_20261224 BEGIN ── (TD-341) LIVE, before the first order of
    # a NEW position only: no exit, stuck exit or open position ever asks. On a
    # flip the old side is closed by now, so its margin is free again. Refused =
    # no order at all; the engine asks for the entry again at every completed
    # 5-minute bar, as after a missing wing. One alert a day, the log has each.
    def _margin_refused(self, ts: int, main: Dict, wing: Optional[Dict], qty: int) -> bool:
        if not self._live:
            return False                       # PAPER needs no margin
        try:                                   # the switch as saved now, no restart needed
            cfg = self.cfg_reader() if self.cfg_reader is not None else None
        except Exception:
            cfg = None
        legs = ([(wing, "BUY")] if wing else []) + [(main, "SELL" if self.is_sell else "BUY")]
        short = _MC.shortfall(self.executor, [{"symbol": r["tradingsymbol"], "qty": int(qty),
                                               "transaction_type": side} for r, side in legs],
                              cfg if isinstance(cfg, dict) else self.cfg, tag="[VET][MGR]", log=write_audit_log)
        if short is None:
            return False
        day = (int(ts) + 19800) // 86400
        if getattr(self, "_margin_alert_day", None) == day:
            return True
        self._margin_alert_day = day
        msg = (f"VET_V1: NOT entered, margin is short ({short}). No order was sent. It looks again at "
               f"every 5-minute bar while the signal holds; further refusals today go to the log only.")
        try:
            from app.event_bus.inapp_events import record_alert
            record_alert("VET_MARGIN_SHORT", msg, severity="error",
                         strategy_id="VET_V1", mode=self.mode.lower())
        except Exception:
            pass
        try:
            from app.api.telegram_api import notify_critical
            notify_critical({"message": msg, "severity": "error",
                             "strategy_id": "VET_V1", "mode": self.mode.lower()})
        except Exception:
            pass
        return True
    # ── MARGIN_CHECK_20261224 END ──

    # ── VET_WING_FAR_20261101 BEGIN ───────────────────────────────────────
    @property
    def wing_search_max_strikes(self) -> int:
        try:
            from app.engine.vet.vet_wing_search import \
                WING_SEARCH_MAX_STRIKES_DEFAULT as _D
        except ImportError:                                # standalone tests
            from vet_wing_search import \
                WING_SEARCH_MAX_STRIKES_DEFAULT as _D      # type: ignore
        v = self.cfg.get("wing_search_max_strikes", _D)
        try:
            return max(0, int(_D if v is None else v))
        except (TypeError, ValueError):
            return int(_D)

    @staticmethod
    def _far_wing_invalid(side: str, main: Dict, row: Dict,
                          cap: float) -> Optional[str]:
        """Trust nothing from the collaborator: the same rules _select_wing
        applies, plus OTM-of-the-main (a wing on the wrong side of the short
        is not a hedge)."""
        if not row.get("tradingsymbol"):
            return "no tradingsymbol"
        if row.get("instrument_type") != side:
            return f"side {row.get('instrument_type')} != {side}"
        if row.get("tradingsymbol") == main.get("tradingsymbol"):
            return "same contract as the main leg"
        if (main.get("expiry") and row.get("expiry")
                and str(row["expiry"])[:10] != str(main["expiry"])[:10]):
            return f"expiry {row.get('expiry')} != main {main.get('expiry')}"
        try:
            px = float(row.get("ltp") or 0)
        except (TypeError, ValueError):
            px = 0.0
        if px <= 0 or px > cap:
            return f"ltp {row.get('ltp')} not in (0, {cap:g}]"
        try:
            k, mk = float(row.get("strike") or 0), float(main.get("strike") or 0)
        except (TypeError, ValueError):
            k = mk = 0.0
        if k and mk and ((side == "PE" and k >= mk) or (side == "CE" and k <= mk)):
            return f"strike {k:g} is not OTM of the main {mk:g}"
        return None

    def _search_far_wing(self, side: str, ts: int, main: Dict) -> Optional[Dict]:
        """No REAL wing in the armed universe → ask the loop for one further
        out. Any failure (no fn, off, raised, invalid row) → None, and the
        caller skips the entry: never bare."""
        self.last_far_wing = None
        maxk = self.wing_search_max_strikes
        cap = float(self.cfg.get("hedge_max_premium") or 0)
        if self.wing_search_fn is None or maxk <= 0 or cap <= 0:
            return None
        try:
            row = self.wing_search_fn(side, ts, dict(main), main.get("expiry"),
                                      cap, maxk)
        except Exception as e:
            write_audit_log(f"[VET][WING_FAR] {side}: search raised {e!r} — "
                            f"treated as no wing (never bare)")
            return None
        if not row:
            return None
        why = self._far_wing_invalid(side, main, row, cap)
        if not why and self._live:             # ── OPEN_GUARD_20261217 ── same rule as _select_wing
            _b = _BT.open_block(row.get("tradingsymbol"), "VET_V1", "BUY")
            if _b:
                why = f"held short on this account — {_b}"
        if why:
            write_audit_log(f"[VET][WING_FAR] {side}: rejected "
                            f"{row.get('tradingsymbol')} — {why} (never bare)")
            return None
        far = row.get("_far") or {}
        if far.get("in_band"):
            where = "inside the band (no print in the last 15 min)"
        else:
            where = (f"{far.get('beyond_band_strikes', '?')} strikes "
                     f"({far.get('beyond_band_points', '?')} pts) beyond the "
                     f"universe edge")
        write_audit_log(
            f"[VET][WING_FAR] {side}: no real wing <= {cap:g} in the armed "
            f"universe — found {row['tradingsymbol']} @ {float(row['ltp']):g} "
            f"(strike {float(row.get('strike') or 0):g}), {where}, "
            f"{far.get('strikes_from_main', '?')} strikes from the main "
            f"{main.get('tradingsymbol')}; {far.get('quoted', '?')} quoted"
            + ("" if far.get("subscribed", True) else " — NOT subscribed"))
        self.last_far_wing = {"ts": ts, "side": side,
                              "tradingsymbol": row["tradingsymbol"],
                              "strike": row.get("strike"),
                              "ltp": float(row["ltp"]), **far}
        out = {k: v for k, v in row.items() if k != "_far"}
        return out
    # ── VET_WING_FAR_20261101 END ─────────────────────────────────────────

    # ── order plumbing ──────────────────────────────────────────────────
    def _buy(self, sym: str, token: int, qty: Optional[int] = None) -> Optional[str]:   # ── VET_DTE_LIVE_20261005 ──
        if self.mode != "LIVE" or self.executor is None:
            return f"PAPER-{uuid.uuid4().hex[:8]}"
        try:
            return _oid(self.executor.place_buy(sym, token, self.qty if qty is None else int(qty)))
        except Exception as e:
            write_audit_log(f"[VET][EXEC] BUY {sym} FAILED: {e}")
            return None

    def _buy_wing(self, sym: str, token: int, qty: int):   # ── WING_FAST_FILL_20261111 ──
        """(order_id, limit) — hedge-wing pricing (ask + max(₹1, 20%))."""
        if self.mode != "LIVE" or self.executor is None:
            return f"PAPER-{uuid.uuid4().hex[:8]}", None
        try:
            return place_wing(self.executor, sym, token, int(qty))
        except Exception as e:
            write_audit_log(f"[VET][EXEC] wing BUY {sym} FAILED: {e}")
            return None, None

    def _sell_entry(self, sym: str, token: int, qty: Optional[int] = None) -> Optional[str]:   # ── VET_DTE_LIVE_20261005 ──
        if self.mode != "LIVE" or self.executor is None:
            return f"PAPER-{uuid.uuid4().hex[:8]}"
        try:
            return _oid(self.executor.place_sell_entry(sym, token, self.qty if qty is None else int(qty)))
        except Exception as e:
            write_audit_log(f"[VET][EXEC] SELL {sym} FAILED: {e}")
            return "UNKNOWN" if _NA.unknown(e) else None       # ── NO_ANSWER_20261228 ── (DEF-369)

    def _exit_once(self, ikey, sym, txn, q, reason, place, net_based=False):
        """── EXIT_ONCE_ALL_20261115 ── live exits: noted first, found again after a restart."""
        if not ikey:
            return place()
        if not getattr(self, "_run_id", None):
            self._run_id = uuid.uuid4().hex[:8]
        return _BT.send_exit_once("VET_V1", ikey, self.executor, symbol=sym, txn=txn, qty=q,
                                  reason=reason, place=place, run=self._run_id,
                                  log=write_audit_log, net_based=net_based)

    def _close_long(self, sym: str, qty: Optional[int] = None,
                    ikey: Optional[str] = None, net_based: bool = False) -> Optional[str]:   # ── VET_DTE_LIVE_20261005 ──
        if self.mode != "LIVE" or self.executor is None:
            return f"PAPER-{uuid.uuid4().hex[:8]}"
        try:
            q = self.qty if qty is None else int(qty)
            return _oid(self._exit_once(ikey, sym, "SELL", q, "EXIT",
                                        lambda: self.executor.place_market_sell(sym, q), net_based))
        except Exception as e:
            write_audit_log(f"[VET][EXEC] close-long {sym} FAILED: {e}")
            return None

    def _close_short(self, sym: str, reason: str, qty: Optional[int] = None,
                     ikey: Optional[str] = None, net_based: bool = False) -> Optional[str]:   # ── VET_DTE_LIVE_20261005 ──
        if self.mode != "LIVE" or self.executor is None:
            return f"PAPER-{uuid.uuid4().hex[:8]}"
        try:
            q = self.qty if qty is None else int(qty)
            return _oid(self._exit_once(ikey, sym, "BUY", q, reason,
                                        lambda: self.executor.place_buy_exit(sym, q, reason), net_based))
        except Exception as e:
            write_audit_log(f"[VET][EXEC] close-short {sym} FAILED: {e}")
            return None

    # ── entry ───────────────────────────────────────────────────────────
    # ── BROKER_TRUTH_20261114 BEGIN ──
    def _ledger_view(self) -> Dict[str, int]:
        """LIVE legs held now ({symbol: signed qty}); both legs stay listed
        until the position is closed in our own state (over-reports)."""
        p = self.pos
        if not p or not self._live:
            return {}
        out: Dict[str, int] = {}
        for key in ("main", "wing"):
            leg = p.get(key)
            if not leg:
                continue
            q = self._leg_qty(leg)
            short = str(leg.get("direction") or "").upper() == "SHORT"
            s_ = leg.get("tradingsymbol")
            if s_ and q:
                out[s_] = out.get(s_, 0) + (-q if short else q)
        return out

    def open_position(self, side: str, *, ts: int, bar_ts: int,
                      condition: int) -> Optional[Dict]:
        try:
            return self._open_position_impl(side, ts=ts, bar_ts=bar_ts,
                                            condition=condition)
        finally:
            try:
                _BT.LEDGER.release("VET_V1")
                _BT.LEDGER.unclaim("VET_V1")      # ── OPEN_GUARD_20261217 ── its own legs show them now
            except Exception:
                pass
    # ── BROKER_TRUTH_20261114 END ──

    def _open_position_impl(self, side: str, *, ts: int, bar_ts: int,
                            condition: int) -> Optional[Dict]:
        if self.frozen or self.pos is not None:
            return None
        if self.kill_block_side and side == self.kill_block_side:   # ── VET_KILL_BLOCK_20261123 ──
            write_audit_log(f"[VET][KILL_BLOCK] entry on {side} refused — "
                            f"killed on this side, trend unchanged since")
            return None
        if self.entries_gate is not None and not self.entries_gate():   # ── FLEET_MODES_20260923 ──
            write_audit_log("[VET][MGR] entry suppressed — strategy OFF (no new entries)")
            return None
        if not self.sync_mode():   # ── VET_MODE_FOLLOW_20261125 ── LIVE asked, no broker → no entry
            return None
        if self._live:             # ── OPEN_GUARD_20261217 ── never opened blind
            _og = _BT.open_block("", "VET_V1", "BUY")
            if _BT.is_unknown(_og):
                _BT.open_refused("VET_V1", "OPEN", "", _og, where="entry")
                return None
            if _AG is not None and _AG.refuse("VET_V1", "this trade"):   # ── ACCOUNT_GUARD_20261224 ── (TD-338)
                return None
        if self.day_skip:   # ── VET_DTE_LIVE_20261005 ──
            write_audit_log(f"[VET][MGR] entry suppressed — {self.day_dte}DTE "
                            f"skip day (dte_lot_mult)")
            return None
        _eq, _el = self.entry_qty, self.entry_lots   # ── VET_DTE_LIVE_20261005 ──
        cap = int(self.cfg.get("max_trades_per_day") or 0)
        if cap > 0 and self._day_entries >= cap:
            write_audit_log(f"[VET][MGR] daily entry cap {cap} reached")
            return None
        main = self._select_main(side, ts)
        if main is None:
            return None
        gid = uuid.uuid4().hex[:12]
        wing_row = None
        wing_oid = None
        if self._live:        # ── BROKER_TRUTH_20261114 ── before the first order
            # ── OPEN_GUARD_20261217 ── claimed: a same-instant pick elsewhere sees it
            _og = _BT.open_claim(main["tradingsymbol"], "VET_V1", "SELL" if self.is_sell else "BUY", int(_eq))
            if _og:
                _BT.open_refused("VET_V1", "SELL" if self.is_sell else "BUY", main["tradingsymbol"], _og,
                                 where="main leg")
                return None
            try:
                _BT.LEDGER.reserve("VET_V1", {main["tradingsymbol"]: -int(_eq) if self.is_sell else int(_eq)})
            except Exception:
                pass

        # ── WING FIRST (LD5) ── the account must never be briefly naked.
        if self.wants_wing:
            wing = self._select_wing(side, ts, main["tradingsymbol"],
                                     main.get("expiry"))
            # ── VET_WING_FAR_20261101 ── nothing cheap enough in the ARMED
            # universe → search the expiry's instrument list before skipping.
            _far_on = (self.wing_search_fn is not None
                       and self.wing_search_max_strikes > 0)
            if wing is None and _far_on:
                wing = self._search_far_wing(side, ts, main)
            if wing is None:
                write_audit_log(
                    f"[VET][MGR] no REAL wing <= "
                    f"{self.cfg.get('hedge_max_premium')} on {side} — entry "
                    f"SKIPPED (never bare). "
                    + (f"Far search out to {self.wing_search_max_strikes} "
                       f"strikes OTM of the main found none either."
                       if _far_on else
                       "This is the documented live/backtest divergence."))
                self._alert_wing_missing(side, ts)   # ── WING_REACH_20261111 ──
                return None
            if self._live:    # ── BROKER_TRUTH_20261114 ──
                _og = _BT.open_claim(wing["tradingsymbol"], "VET_V1", "BUY", int(_eq))   # ── OPEN_GUARD_20261217 ──
                if _og:
                    _BT.open_refused("VET_V1", "BUY", wing["tradingsymbol"], _og,
                                     where="hedge wing — entry skipped, never bare")
                    return None
                try:
                    _BT.LEDGER.reserve("VET_V1", {wing["tradingsymbol"]: int(_eq)})
                except Exception:
                    pass
            if self._margin_refused(ts, main, wing, _eq):   # ── MARGIN_CHECK_20261224 ── (TD-341)
                return None
            wing_oid, _wing_lim = self._buy_wing(wing["tradingsymbol"],
                                                 wing.get("token"), _eq)   # ── WING_FAST_FILL_20261111 ──
            if wing_oid is None:
                write_audit_log("[VET][MGR] wing BUY failed — entry abandoned "
                                "before any risk was taken")
                return None
            wing_row = dict(wing)
            wing_row["order_id"] = wing_oid
            if self._live:
                # ── VET_LIVE_CONFIRM_20261026 ── the short is sold ONLY once
                # the wing is CONFIRMED filled (LD5 needs a fill, not an order).
                # ── WING_FAST_FILL_20261111 ── re-priced off a fresh ask every
                # 2 s (was: every 4 s, off ask×1.01 stepped +2%)
                r = confirm_wing(self.executor, wing_oid, wing["tradingsymbol"],
                                 cap_s=WING_CHASE_S, start_px=_wing_lim,
                                 poll_s=ORDER_POLL_S, log=write_audit_log,
                                 sleep=self._sleep, clock=self._clock)
                wq = (r.filled_qty or (_eq if r.filled else 0))
                if r.outcome == "UNRESOLVED":
                    self._page(f"VET_V1: wing BUY order {wing_oid} on "
                               f"{wing['tradingsymbol']} could not be confirmed "
                               f"filled OR cancelled — check Kite Orders → Open. "
                               f"No short placed; entries FROZEN.")
                    self.freeze("wing entry order unresolved")
                    return None
                if wq <= 0:
                    write_audit_log(f"[VET][MGR] wing BUY {wing_oid} not filled — "
                                    f"entry abandoned before any risk was taken")
                    return None
                wing_row["ltp"] = r.avg_price or wing_row["ltp"]
                if wq < _eq:
                    write_audit_log(f"[VET][MGR] wing partial {wq}/{_eq} — sizing "
                                    f"the short to the wing")
                    _eq = wq
        elif self._margin_refused(ts, main, None, _eq):     # ── MARGIN_CHECK_20261224 ── (TD-341)
            return None

        # ── then the main leg ──
        if self.is_sell:
            main_oid = self._sell_entry(main["tradingsymbol"], main.get("token"), _eq)
        else:
            main_oid = self._buy(main["tradingsymbol"], main.get("token"), _eq)
        main_px = float(main["ltp"])
        if main_oid == "UNKNOWN":              # ── NO_ANSWER_20261228 ── (DEF-369) the short may exist: the wing covers it
            self._page(f"VET_V1: nobody can say whether the main entry order on {main['tradingsymbol']} reached Zerodha — "
                       f"the position may EXIST. Check Kite NOW."
                       + (f" Wing {wing_row['tradingsymbol']} KEPT (it covers a possible short)." if wing_row else "")
                       + " Entries FROZEN.")
            self.freeze("main entry order unresolved")
            return None
        if main_oid is not None and self._live:
            r = self._drive(main_oid, main["tradingsymbol"],
                            "SELL" if self.is_sell else "BUY",
                            chase_s=ENTRY_CONFIRM_S, repeg=False)
            mq = (r.filled_qty or (_eq if r.filled else 0))
            if r.outcome == "UNRESOLVED":
                self._page(f"VET_V1: main entry order {main_oid} on "
                           f"{main['tradingsymbol']} could not be confirmed "
                           f"filled OR cancelled — the position may EXIST. Check "
                           f"Kite NOW." + (f" Wing {wing_row['tradingsymbol']} "
                                           f"KEPT (it covers a possible short)."
                                           if wing_row else "")
                           + " Entries FROZEN.")
                self.freeze("main entry order unresolved")
                return None
            if mq <= 0:
                write_audit_log(f"[VET][MGR] main order {main_oid} not filled "
                                f"({r.status} {r.message})")
                main_oid = None
            else:
                main_px = r.avg_price or main_px
                if mq < _eq:
                    write_audit_log(f"[VET][MGR] main partial {mq}/{_eq} — "
                                    f"tracking the filled qty (wing covers it)")
                main["_filled_qty"] = mq
        if main_oid is None:
            if wing_row is not None:
                # unwind the wing rather than sit on a naked long hedge
                ok = self._unwind_long(wing_row["tradingsymbol"], _eq, _oid(wing_oid))
                write_audit_log("[VET][MGR] main leg failed AFTER wing filled "
                                + ("— wing sold back, position abandoned" if ok
                                   else "— wing UNWIND NOT CONFIRMED (paged)"))
            return None

        rows: List[Dict] = []
        if wing_row is not None:
            rows.append({
                "group_id": gid, "leg_role": "WING", "mode": self.mode,
                "direction": "LONG",
                "tradingsymbol": wing_row["tradingsymbol"],
                "token": wing_row.get("token"), "instrument_type": side,
                "strike": wing_row.get("strike"),
                "expiry": wing_row.get("expiry"), "qty": _eq,
                "lots": _el,
                "lot_size": (self.cfg.get("quantity") or {}).get("lot_size"),
                "entry_ts": ts, "entry_price": float(wing_row["ltp"]),
                "entry_order_id": _oid(wing_oid), "signal_bar_ts": bar_ts,
                "condition": condition, "leg_action": "BUY"})
        rows.append({
            "group_id": gid, "leg_role": "MAIN", "mode": self.mode,
            "direction": "SHORT" if self.is_sell else "LONG",
            "tradingsymbol": main["tradingsymbol"], "token": main.get("token"),
            "instrument_type": side, "strike": main.get("strike"),
            "expiry": main.get("expiry"), "qty": int(main.get("_filled_qty") or _eq),
            "lots": _el,
            "lot_size": (self.cfg.get("quantity") or {}).get("lot_size"),
            "entry_ts": ts, "entry_price": float(main_px),
            "entry_order_id": _oid(main_oid), "signal_bar_ts": bar_ts,
            "condition": condition,
            "leg_action": "SELL" if self.is_sell else "BUY"})

        ids = {}
        for r in rows:
            db_id = self.repo.insert_leg(r)
            ids[r["leg_role"]] = db_id
            r["db_id"] = db_id
        self.pos = {"group_id": gid, "side": side,
                    "main": next(r for r in rows if r["leg_role"] == "MAIN"),
                    "wing": next((r for r in rows
                                  if r["leg_role"] == "WING"), None)}
        self._stamp_levels(self.pos["main"], "entry")   # ── VET_SLTP_LIVE_20261015 ──
        self._day_entries += 1
        write_audit_log(
            f"[VET][MGR] OPEN {gid} {side} "
            f"{'SHORT' if self.is_sell else 'LONG'} "
            f"{self.pos['main']['tradingsymbol']} @ "
            f"{self.pos['main']['entry_price']}"
            + (f" + wing {self.pos['wing']['tradingsymbol']} @ "
               f"{self.pos['wing']['entry_price']}" if self.pos["wing"] else ""))
        self._notify_entry(self.pos)   # ── TG_VET_ACTIVITY_20261111 ──
        return self.pos

    # ── TG_VET_ACTIVITY_20261111 BEGIN ── Trade Activity for Velvet.
    # Every other fleet strategy sends its entries/exits to Telegram (the
    # channels' "Trade Activity" toggle); Velvet never did — 2026-11-11 its
    # live entry reached nobody while the same account's Icarus entry did.
    # Same basket messages TSG/IC use. Best-effort: never blocks a trade.
    def _tg_mode(self) -> str:
        return "live" if self._live else "paper"

    @property
    def notify_activity(self) -> bool:
        """Off inside test processes, so suites never post trade cards or
        write in-app events into the user's real feed."""
        v = getattr(self, "_notify_activity", None)
        if v is None:
            try:
                from app.utils.test_guard import outbound_blocked
                v = not outbound_blocked()
            except Exception:
                v = True
            self._notify_activity = v
        return v

    @notify_activity.setter
    def notify_activity(self, v: bool) -> None:
        self._notify_activity = bool(v)

    def _tg_legs(self, pos: Dict) -> List[Dict]:
        legs = []
        for lid, key in (("L1", "main"), ("L2", "wing")):
            r = pos.get(key)
            if not r:
                continue
            legs.append({"leg_id": lid,
                         "action": str(r.get("leg_action") or ("SELL" if r.get("direction") == "SHORT" else "BUY")),
                         "opt_type": r.get("instrument_type"),
                         "symbol": r.get("tradingsymbol"), "strike": r.get("strike"),
                         "qty": self._leg_qty(r), "entry_price": r.get("entry_price")})
        return legs

    def _notify_entry(self, pos: Dict) -> None:
        if not self.notify_activity:
            return
        try:
            from app.api.telegram_api import notify_group_entry
            notify_group_entry({"strategy_id": "VET_V1", "mode": self._tg_mode(),
                                "expiry": str(pos["main"].get("expiry") or "")[:10],
                                "lots": pos["main"].get("lots"),
                                "lot_size": pos["main"].get("lot_size"),
                                "legs": self._tg_legs(pos)})
        except Exception as e:
            write_audit_log(f"[VET][TG_ENTRY_FAIL] {e!r}")

    def _notify_exit(self, pos: Dict, reason: str, main_px, wing_px) -> None:
        if not self.notify_activity:
            return
        try:
            from app.api.telegram_api import notify_group_exit
            legs = self._tg_legs(pos)
            for l in legs:
                l["exit_price"] = main_px if l["leg_id"] == "L1" else wing_px
            notify_group_exit({"strategy_id": "VET_V1", "mode": self._tg_mode(),
                               "expiry": str(pos["main"].get("expiry") or "")[:10],
                               "reason": reason,
                               "legs": [l for l in legs if l.get("exit_price") is not None]})
        except Exception as e:
            write_audit_log(f"[VET][TG_EXIT_FAIL] {e!r}")
    # ── TG_VET_ACTIVITY_20261111 END ──

    # ── exit ────────────────────────────────────────────────────────────
    def close_position(self, reason: str, *, ts: int) -> Optional[Dict]:
        """Close MAIN first, then the wing.

        Order matters: the main leg carries the risk (in SELL mode it IS the
        short). Selling the wing first would leave a naked short for however
        long the second order takes.
        """
        if self.pos is None:
            return None
        if self._live:
            return self._close_live(reason, ts=ts)   # ── VET_LIVE_CONFIRM_20261026 ──
        pos = self.pos
        main, wing = pos["main"], pos["wing"]

        mpx = self._mark(main["tradingsymbol"], main["entry_price"])
        mq = self._leg_qty(main)   # ── VET_DTE_LIVE_20261005 ── close what was opened
        if self.is_sell:
            moid = self._close_short(main["tradingsymbol"], reason, mq)
            gross = (float(main["entry_price"]) - mpx) * mq
        else:
            moid = self._close_long(main["tradingsymbol"], mq)
            gross = (mpx - float(main["entry_price"])) * mq
        # ── FLEET_EOD_ALERT_FIX_20260908 ── persist charges + net_pnl.
        # The EOD card (_merge_tma over vet_trades) sums net_pnl per group
        # and skips groups where it is NULL — Velvet's paper day vanished
        # from the summary on 2026-09-08 for exactly that reason.
        m_ch = self._leg_charges(self.is_sell, main["entry_price"], mpx, mq)
        if main.get("db_id"):
            self.repo.close_leg(main["db_id"], exit_ts=ts, exit_price=mpx,
                                exit_reason=reason, pnl=round(gross, 2),
                                charges=round(m_ch, 2),
                                net_pnl=round(gross - m_ch, 2),
                                exit_order_id=moid)
        total = gross
        total_net = gross - m_ch
        if wing is not None:
            wpx = self._mark(wing["tradingsymbol"], wing["entry_price"])
            wq = self._leg_qty(wing)   # ── VET_DTE_LIVE_20261005 ──
            woid = self._close_long(wing["tradingsymbol"], wq)
            wg = (wpx - float(wing["entry_price"])) * wq
            total += wg
            w_ch = self._leg_charges(False, wing["entry_price"], wpx, wq)   # ── FLEET_EOD_ALERT_FIX_20260908 ──
            total_net += wg - w_ch
            if wing.get("db_id"):
                self.repo.close_leg(wing["db_id"], exit_ts=ts, exit_price=wpx,
                                    exit_reason=reason, pnl=round(wg, 2),
                                    charges=round(w_ch, 2),
                                    net_pnl=round(wg - w_ch, 2),
                                    exit_order_id=woid)
        self._notify_exit(pos, reason, mpx,
                          wpx if wing is not None else None)   # ── TG_VET_ACTIVITY_20261111 ──
        self.pos = None
        write_audit_log(f"[VET][MGR] CLOSE {pos['group_id']} {reason} "
                        f"gross {total:,.0f} net {total_net:,.0f}")
        return {"group_id": pos["group_id"], "reason": reason,
                "gross": round(total, 2), "net": round(total_net, 2)}

    # ── FLEET_EOD_ALERT_FIX_20260908 ── same charges model as the VET
    # backtest runner (charges_for_short_trade for the SELL main leg,
    # charges_for_long_trade otherwise). Best-effort: any failure is logged
    # and charged as 0 so the close is never blocked; net then equals gross
    # (still NOT NULL, so the EOD card counts the trade).
    def _leg_charges(self, is_short: bool, entry: float, exit_px: float,
                     qty: Optional[int] = None) -> float:   # ── VET_DTE_LIVE_20261005 ──
        try:
            from app.backtest.charges.charges_model import (
                charges_for_long_trade, charges_for_short_trade)
            fn = charges_for_short_trade if is_short else charges_for_long_trade
            cr = fn(entry_price=float(entry), exit_price=float(exit_px),
                    qty=int(self.qty if qty is None else qty))
            return float(getattr(cr, "total_charges", 0.0) or 0.0)
        except Exception as e:
            write_audit_log(f"[VET][MGR] charges calc failed ({e!r}) — "
                            f"booking net = gross")
            return 0.0

    def _mark(self, sym: str, fallback: float) -> float:
        if self.quote_fn:
            try:
                q = self.quote_fn(sym)
                if q is not None and float(q) > 0:
                    return float(q)
            except Exception:
                pass
        write_audit_log(f"[VET][MGR] no quote for {sym} — exiting at last "
                        f"known {fallback}")
        return float(fallback)

    # ── VET_SLTP_LIVE_20261015 BEGIN ──────────────────────────────────────
    # The Settings page has always offered "SL % / TP % of entry premium",
    # and the BACKTEST runner honours them (backtest_vet_runner step 1c), but
    # live never did — a configured TP 90% silently did nothing. Live now
    # mirrors the runner exactly:
    #   * levels from the % of the MAIN leg's entry premium (SHORT: stop =
    #     premium RISING, target = premium FALLING), stamped on the leg at
    #     entry (sl / tp columns) from the CURRENT Settings — a later edit
    #     never moves an open position's levels;
    #   * checked at each 5-minute decision close, BEFORE the signal, on the
    #     same mark the exits use (last 1m close, stale-carried); SL wins
    #     over TP; exit at that mark, wing closed with it;
    #   * after an SL/TP exit, no re-entry while the trend target is
    #     unchanged (runner block_target) unless reenter_after_sltp.
    # Both % = 0 (every sealed config) → no levels → behaviour unchanged.
    @property
    def reenter_after_sltp(self) -> bool:
        return bool(self.cfg.get("reenter_after_sltp", False))

    def _sltp_pcts(self):
        src = None
        try:
            src = self.cfg_reader() if self.cfg_reader is not None else None
        except Exception:
            src = None
        if not isinstance(src, dict):
            src = self.cfg

        def _f(k):
            try:
                return abs(float(src.get(k) or 0))
            except (TypeError, ValueError):
                return 0.0
        return _f("sl_pct"), _f("tp_pct")

    def sltp_levels(self, entry, sl_pct=None, tp_pct=None):
        """(sl, tp) price levels for a MAIN-leg entry premium; None = off."""
        if sl_pct is None or tp_pct is None:
            sl_pct, tp_pct = self._sltp_pcts()
        e = float(entry)
        # UNROUNDED on purpose: the runner compares the mark to exactly this
        # float (step 1c); rounding would flip ties at the 0.05 tick grid.
        if self.is_sell:
            sl = e * (1 + sl_pct / 100.0) if sl_pct > 0 else None
            tp = e * (1 - tp_pct / 100.0) if tp_pct > 0 else None
        else:
            sl = e * (1 - sl_pct / 100.0) if sl_pct > 0 else None
            tp = e * (1 + tp_pct / 100.0) if tp_pct > 0 else None
        return sl, tp

    def _stamp_levels(self, main: Dict, why: str) -> None:
        sl, tp = self.sltp_levels(main["entry_price"])
        main["sl"], main["tp"] = sl, tp
        if main.get("db_id"):
            self.repo.set_levels(main["db_id"], sl, tp)
        if sl is not None or tp is not None:
            write_audit_log(f"[VET][SLTP] {main.get('tradingsymbol')} entry "
                            f"{main['entry_price']} → SL {None if sl is None else round(sl, 2)} · "
                            f"TP {None if tp is None else round(tp, 2)} ({why})")

    def check_sltp(self, ts: int) -> Optional[str]:
        """Runner step 1c. Call at a 5m decision close, before decide().
        Returns R_SL / R_TP when it closed the position, else None."""
        p = self.pos
        if p is None:
            return None
        main = p["main"]
        sl, tp = main.get("sl"), main.get("tp")
        if sl is None and tp is None:
            return None
        mark = None
        if self.quote_fn is not None:
            try:
                q = self.quote_fn(main["tradingsymbol"])
                mark = float(q) if q is not None and float(q) > 0 else None
            except Exception:
                mark = None
        if mark is None:
            write_audit_log(f"[VET][SLTP] no mark for {main['tradingsymbol']} at "
                            f"this close — levels not evaluated")
            return None
        if self.is_sell:
            sl_hit = sl is not None and mark >= float(sl)
            tp_hit = tp is not None and mark <= float(tp)
        else:
            sl_hit = sl is not None and mark <= float(sl)
            tp_hit = tp is not None and mark >= float(tp)
        hit = R_SL if sl_hit else (R_TP if tp_hit else None)
        if hit is None:
            return None
        write_audit_log(f"[VET][SLTP] {hit} {main['tradingsymbol']} mark {mark} "
                        f"(SL {sl} · TP {tp}) — closing")
        self.close_position(hit, ts=ts)
        return hit

    def sltp_gate(self, decision: Dict, hit: Optional[str]) -> bool:
        """Runner block_target parity. False = suppress this decision's
        entry. Call after decide(), with check_sltp()'s result."""
        want = decision.get("side") if decision.get("action") == ENTER else None
        if hit and not self.reenter_after_sltp:
            self.sltp_block_side = want
        if self.pos is None and self.sltp_block_side:
            if want == self.sltp_block_side:
                return False
            write_audit_log(f"[VET][SLTP] trend changed — re-entry block on "
                            f"{self.sltp_block_side} cleared")
            self.sltp_block_side = None
        return True

    def restore_sltp_block(self, now: Optional[int] = None) -> Optional[str]:
        """After a restart: today's last exit was SL/TP and nothing was
        entered since → block that side again (the runner's block survives
        the bar loop; a restart must not erase it)."""
        if self.pos is not None or self.reenter_after_sltp:
            return None
        now = int(now or now_ts())
        d0 = ((now + 19800) // 86400) * 86400 - 19800
        rows = [r for r in self.repo.trades_on(d0 - 10 * 86400, now + 1, self.mode)
                if r.get("leg_role") == "MAIN"]
        if not rows:
            return None
        last = max(rows, key=lambda r: max(int(r.get("entry_ts") or 0),
                                           int(r.get("exit_ts") or 0)))
        if (str(last.get("status") or "") == "CLOSED"
                and str(last.get("exit_reason") or "") in (R_SL, R_TP)
                and int(last.get("exit_ts") or 0) >= d0):
            self.sltp_block_side = last.get("instrument_type")
            write_audit_log(f"[VET][SLTP] restart: today's last exit was "
                            f"{last.get('exit_reason')} — no re-entry on "
                            f"{self.sltp_block_side} until the trend changes")
        return self.sltp_block_side
    # ── VET_SLTP_LIVE_20261015 END ────────────────────────────────────────

    # ── the per-bar entry point ─────────────────────────────────────────
    def on_decision(self, decision: Dict, *, ts: int) -> Optional[Dict]:
        """Apply one engine decision. Returns a summary of what happened."""
        action = decision.get("action", HOLD)
        if action == HOLD:
            return None
        side = decision.get("side")
        bar_ts = decision.get("bar_ts") or ts
        cond = decision.get("condition", 0)
        if action == EXIT:
            return self.close_position(decision.get("reason") or "SIGNAL_EXIT",
                                       ts=ts)
        if action == ENTER:
            return self.open_position(side, ts=ts, bar_ts=bar_ts,
                                      condition=cond)
        if action == FLIP:
            out = self.close_position(decision.get("reason") or "FLIP", ts=ts)
            if self.pos is not None:     # ── VET_LIVE_CONFIRM_20261026 ── close stuck
                return {"flip": True, "closed": None, "opened": False}
            opened = self.open_position(side, ts=ts, bar_ts=bar_ts,
                                        condition=cond)
            # A flip whose re-entry is refused (no wing, no strike, cap hit)
            # correctly leaves the book FLAT — the exit still stands.
            return {"flip": True, "closed": out,
                    "opened": bool(opened)}
        return None

    # ── VET_LIVE_CONFIRM_20261026 BEGIN ── live order confirmation ─────────
    @property
    def _live(self) -> bool:
        return self.mode == "LIVE" and self.executor is not None

    @property
    def exit_pending(self) -> bool:
        return bool(self.pos and self.pos.get("exit_state"))

    def retry_exit(self, ts: int) -> Optional[Dict]:
        """Coordinator hook, every minute: finish a LIVE exit that could not
        complete (the stuck leg is re-driven; nothing new is decided)."""
        pos = self.pos                         # ── ACCOUNT_GUARD_20261224 ── read once: a KILL can finish it right now
        if not (pos and pos.get("exit_state")):
            return None
        return self._close_live(pos["exit_state"]["reason"], ts=ts)

    def _drive(self, oid, sym: str, side: str, *, chase_s: float = EXIT_CHASE_S,
               repeg: bool = True):
        return drive_exit_order(self.executor, str(oid), symbol=sym, side=side,
                                chase_s=chase_s, repeg_every_s=EXIT_REPEG_EVERY_S,
                                poll_s=ORDER_POLL_S,                     # ── ENTRY_FAST_CONFIRM_20261109 ──
                                repeg=repeg, log=write_audit_log,
                                sleep=self._sleep, clock=self._clock)

    def _page(self, msg: str, code: str = "VET_LIVE_ORDER") -> None:
        write_audit_log(f"[VET][PAGE] {msg}")
        try:
            from app.event_bus.inapp_events import record_alert
            record_alert(code, msg, severity="error", strategy_id="VET_V1",
                         mode="live")
        except Exception:
            pass
        try:
            from app.api.telegram_api import notify_critical
            notify_critical({"message": msg, "severity": "error"})
        except Exception:
            pass

    def _net_qty(self, sym: str) -> Optional[int]:
        """── BROKER_TRUTH_20261114 ── broker net qty that is certainly OURS;
        None when unreadable OR another strategy holds the same contract."""
        return _BT.own_net_qty(self.executor, sym, "VET_V1", log=write_audit_log)

    def _flat_proven(self, sym: str, short: bool, leg: Dict) -> bool:
        """── FLAT_NEEDS_PROOF_20261115 ── see broker_truth.flat_proven."""
        return _BT.flat_proven(self.executor, sym, "VET_V1", short,
                               not_before_ts=leg.get("entry_ts"), clock=self._clock,
                               log=write_audit_log)

    def _last_fill(self, sym: str, txn: str) -> Optional[float]:
        try:
            for o in reversed(self.executor.get_orders() or []):
                if (o.get("tradingsymbol") == sym and o.get("transaction_type") == txn
                        and (o.get("status") or "").upper() == "COMPLETE"
                        and float(o.get("average_price") or 0) > 0):
                    return float(o["average_price"])
        except Exception:
            pass
        return None

    def _unwind_long(self, sym: str, qty: int, bought: Optional[str] = None) -> bool:
        # ── SAME_STRIKE_20270101 ── (DEF-439) the user may have sold this wing in Kite while the short was being tried: where another
        # strategy holds the contract too, the app then sold that one's lots.
        for look in (1, 2, 3):
            n, _, _, room = closed_by_hand("VET_V1", self.executor, sym, False, qty, qty, entry_ts=int(self._clock()) - 300,
                                           entry_order_id=bought, sleep=self._sleep)
            if n >= qty:
                return True
            if room != 0:
                qty = qty - n if room is None else min(qty - n, room)
                break
            if look < 3:                       # (bought a moment ago: the positions may not show it yet)
                self._sleep(2.0)
        else:
            self._page(f"VET_V1: wing unwind of {sym} x{qty} NOT confirmed — {NOTHING_LEFT_WHY.split('. NOT booked')[0]}. The app sends no order for it, because that would "
                       f"open a new position. Look at Positions in Kite, and sell there only what is still open.")
            return False
        with _NA.last_try() as t:              # ── NO_ANSWER_20261228 ── nobody tries this sale again
            oid = self._close_long(sym, qty)
        if t.gone:                             # (sold by hand while the app waited for the answer)
            return True
        if oid is not None:
            r = self._drive(oid, sym, "SELL")
            if r.filled:
                return True
            n = self._net_qty(sym)
            if n is not None and n <= 0:
                return True
        if t.unsure:                           # ── NO_ANSWER_20261228 ── never "sell it" when some of it may be sold
            self._page(f"VET_V1: wing unwind of {sym} x{qty} NOT confirmed — the LONG may still be open, all of it or a part. Look under Orders "
                       f"and Positions in Kite, and sell there only what is still open.")
            return False
        self._page(f"VET_V1: wing unwind of {sym} x{qty} NOT confirmed — the "
                   f"LONG may still be open. SELL it manually in Kite (check "
                   f"Orders → Open first).")
        return False

    def _count_by_hand(self, st: Dict, key: str, leg: Dict, short: bool, fills: list) -> Optional[int]:
        """── SAME_STRIKE_20270101 ── (DEF-439) Another strategy holds the contract too: what the user has closed of this leg in Kite is
        put to its fills. → how many may be sent now, None = no limit known."""
        sym, qty, seen = leg["tradingsymbol"], self._leg_qty(leg), st.setdefault(key + "_ids", [])
        n, px, ids, room = closed_by_hand("VET_V1", self.executor, sym, short, qty - sum(f[0] for f in fills), qty, entry_ts=leg.get("entry_ts"),
                                          entry_order_id=leg.get("entry_order_id"), own_ids=seen, sleep=self._sleep)
        if n:
            fills.append((n, px))
            seen += ids
        return room

    def _exit_leg(self, st: Dict, key: str, leg: Dict, reason: str) -> bool:
        """Close one leg, confirmed. True = flat (price in st[key+'_px'])."""
        sym = leg["tradingsymbol"]
        short = str(leg.get("direction") or "").upper() == "SHORT"
        side = "BUY" if short else "SELL"
        qty = self._leg_qty(leg)
        fills = st.setdefault(key + "_fills", [])
        oid = st["working"].get(key)
        if oid:                                  # a previous attempt's order
            r = self._drive(oid, sym, side)
            if r.outcome == "UNRESOLVED":
                st["why"] = f"order {oid} could not be confirmed filled OR cancelled — CANCEL IT in Kite"
                return False
            st["working"].pop(key, None)
            if r.avg_price > 0 and (r.filled_qty or r.filled):
                fills.append((r.filled_qty or qty, r.avg_price))
        # ── BROKER_TRUTH_20261114 ── ORDER TRUTH FIRST. 13 Nov 15:20: our
        # buy-back of 25050 CE filled (COMPLETE, 130) but Timberwolf was short
        # the same strike, the net position still read −130, the leg was
        # called "not confirmed", and the next minute bought 130 MORE —
        # closing Timberwolf's short. Our own fills for the whole leg ARE
        # the exit; the net position is consulted only when it is ours alone.
        room, _ik = None, f"{(self.pos or {}).get('group_id')}:{key}"      # ── EXIT_ONCE_ALL_20261115 ──
        if fills and sum(f[0] for f in fills) >= qty:
            flat, obs = True, None
        else:
            obs = self._net_qty(sym)
            flat = obs is not None and ((obs >= 0) if short else (obs <= 0))
            # ── FLAT_NEEDS_PROOF_20261115 ── flat with no fill of ours: one
            # reading books nothing and sends nothing until it is proven.
            if flat and not fills and not self._flat_proven(sym, short, leg):
                st["why"] = _BT.FLAT_UNPROVEN_WHY
                return False
            # ── SAME_STRIKE_20270101 ── (DEF-439) a shared contract: our own quantity went out also when the user had closed this leg
            # in Kite already, and that closed the other strategy's lots or opened a naked position. (An order that an earlier run of
            # the app has sent is taken up first, below: what it closed is not by hand.)
            if obs is None:
                rec = _BT.exit_intents("VET_V1").get(_ik) or {}
                if rec.get("run") in (None, getattr(self, "_run_id", None)) or _BT.find_tagged(self.executor, rec.get("tag"))[0] is None:
                    room = self._count_by_hand(st, key, leg, short, fills)
                if room == 0 and sum(f[0] for f in fills) < qty:
                    # (also after a part of ours has filled: one empty answer of Kite booked the whole leg, and the rest stayed open)
                    if not _BT.flat_proven(self.executor, sym, "VET_V1", short, not_before_ts=_BT.NO_ORDER_PROVES, clock=self._clock,
                                           log=write_audit_log):      # (no order of the list is proof: it may be the other strategy's)
                        st["why"] = NOTHING_LEFT_WHY
                        return False
                    flat = True
        if not flat:
            if obs is None and fills and sum(f[0] for f in fills) >= qty:
                flat = True
            else:
                # ── BROKER_TRUTH_20261114 ── without a usable net position the
                # remaining quantity is OUR quantity minus OUR fills so far
                # (a partly filled earlier attempt must not be bought twice).
                done_q = sum(f[0] for f in fills)
                left = max(0, qty - done_q) if obs is None else min(qty, abs(obs))
                if left <= 0:
                    left = qty
                short_of = room is not None and room < left   # ── SAME_STRIKE_20270101 ── never more than Kite still shows
                left = room if short_of else left
                oid = (self._close_short(sym, reason, left, ikey=_ik, net_based=obs is not None) if short
                       else self._close_long(sym, left, ikey=_ik, net_based=obs is not None))
                if oid is None:
                    st["why"] = "exit order was rejected at placement"
                    return False
                st["working"][key] = oid
                r = self._drive(oid, sym, side)
                if r.outcome == "UNRESOLVED":
                    st["why"] = f"order {oid} could not be confirmed filled OR cancelled — CANCEL IT in Kite"
                    return False
                st["working"].pop(key, None)
                if r.avg_price > 0 and (r.filled_qty or r.filled):
                    fills.append((r.filled_qty or left, r.avg_price))
                if sum(f[0] for f in fills) >= qty:   # ── BROKER_TRUTH_20261114 ── our fills cover the leg
                    flat = True
                else:
                    obs = self._net_qty(sym)
                    if obs is None and r.filled:       # ── SAME_STRIKE_20270101 ── (an order of before a restart, next to lots closed by hand)
                        self._count_by_hand(st, key, leg, short, fills)
                    flat = (obs is not None and ((obs >= 0) if short else (obs <= 0))) \
                        or (obs is None and r.filled and (not short_of or sum(f[0] for f in fills) >= qty))
                    if (flat and obs is not None and not fills
                            and not self._flat_proven(sym, short, leg)):   # ── FLAT_NEEDS_PROOF_20261115 ──
                        st["why"] = _BT.FLAT_UNPROVEN_WHY
                        return False
                if not flat:
                    st["why"] = ONLY_SO_MANY_WHY.format(left) if short_of and r.filled else f"exit did not fill ({r.status})"      # ── SAME_STRIKE_20270101 ──
                    return False
        q = sum(f[0] for f in fills)
        px = (sum(f[0] * f[1] for f in fills) / q) if q else \
            (self._last_fill(sym, side) or self._mark(sym, leg["entry_price"]))
        st[key + "_px"] = float(px)
        st[key + "_oid"] = oid
        return True

    def _close_live(self, reason: str, *, ts: int) -> Optional[Dict]:
        # ── ACCOUNT_GUARD_20261224 ── KILL and the strategy's own minute closed the same trade at the same time, and
        # each sent its orders (a naked short hedge was left). As in Timberwolf: whoever comes second leaves it alone.
        if not self._close_lock.acquire(blocking=False):
            write_audit_log(f"[VET][MGR] {reason}: a closing is already running")
            return None
        try:
            return self._close_live_inner(reason, ts=ts) if self.pos is not None else None
        finally:
            self._close_lock.release()

    def _close_live_inner(self, reason: str, *, ts: int) -> Optional[Dict]:
        pos = self.pos
        main, wing = pos["main"], pos["wing"]
        st = pos.get("exit_state")
        if st is None:
            st = pos["exit_state"] = {"reason": reason, "ts": ts, "working": {},
                                      "main_done": False, "wing_done": wing is None,
                                      "attempts": 0, "alerted": False}
            write_audit_log(f"[VET][MGR] EXIT START {pos['group_id']} {reason}")
        st["attempts"] += 1
        if not st["main_done"]:
            st["main_done"] = self._exit_leg(st, "main", main, st["reason"])
        if st["main_done"] and not st["wing_done"]:
            st["wing_done"] = self._exit_leg(st, "wing", wing, st["reason"])
        if not (st["main_done"] and st["wing_done"]):
            stuck = "main" if not st["main_done"] else "wing"
            write_audit_log(f"[VET][MGR] EXIT STUCK {pos['group_id']} leg={stuck} "
                            f"attempt={st['attempts']} {st.get('why')} — nothing "
                            f"booked, retrying next minute")
            if not st["alerted"] or st["attempts"] % EXIT_REALERT_EVERY == 0:
                st["alerted"] = True
                if str(st.get("why")).startswith(("Kite shows nothing", "Kite showed only")):   # ── SAME_STRIKE_20270101 ── (never "buy it back" when Kite shows none)
                    msg = (f"VET_V1 {st['reason']}: exit of {(main if stuck == 'main' else wing)['tradingsymbol']} NOT CONFIRMED — {st['why']}."
                           + (f" Wing {wing['tradingsymbol']} KEPT." if wing and stuck == "main" else "") + " App retries every minute.")
                elif stuck == "main":
                    msg = (f"VET_V1 {st['reason']}: exit of {main['tradingsymbol']} "
                           f"NOT CONFIRMED ({st.get('why')}) — "
                           f"{main.get('direction')} STILL OPEN."
                           + (f" Wing {wing['tradingsymbol']} KEPT. To flatten "
                              f"manually: BUY {main['tradingsymbol']} FIRST, then "
                              f"SELL {wing['tradingsymbol']}." if wing else "")
                           + " App retries every minute.")
                else:
                    msg = (f"VET_V1 {st['reason']}: main leg closed, but the wing "
                           f"{wing['tradingsymbol']} sell is NOT CONFIRMED "
                           f"({st.get('why')}) — long wing still open. App retries "
                           f"every minute, or SELL it manually.")
                self._page(msg, code="VET_EXIT_STUCK")
            return None
        # ── book from fills ──
        mq = self._leg_qty(main)
        mpx = st["main_px"]
        short = str(main.get("direction") or "").upper() == "SHORT"
        gross = ((float(main["entry_price"]) - mpx) if short
                 else (mpx - float(main["entry_price"]))) * mq
        m_ch = self._leg_charges(short, main["entry_price"], mpx, mq)
        if main.get("db_id"):
            self.repo.close_leg(main["db_id"], exit_ts=ts, exit_price=mpx,
                                exit_reason=st["reason"], pnl=round(gross, 2),
                                charges=round(m_ch, 2),
                                net_pnl=round(gross - m_ch, 2),
                                exit_order_id=st.get("main_oid"))
        total, total_net = gross, gross - m_ch
        if wing is not None:
            wq, wpx = self._leg_qty(wing), st["wing_px"]
            wg = (wpx - float(wing["entry_price"])) * wq
            w_ch = self._leg_charges(False, wing["entry_price"], wpx, wq)
            total += wg
            total_net += wg - w_ch
            if wing.get("db_id"):
                self.repo.close_leg(wing["db_id"], exit_ts=ts, exit_price=wpx,
                                    exit_reason=st["reason"], pnl=round(wg, 2),
                                    charges=round(w_ch, 2),
                                    net_pnl=round(wg - w_ch, 2),
                                    exit_order_id=st.get("wing_oid"))
        if st["alerted"]:
            self._page(f"VET_V1: exit of {pos['group_id']} now CONFIRMED after "
                       f"{st['attempts']} attempts — all legs flat.",
                       code="VET_EXIT_RECOVERED")
        self._notify_exit(pos, st["reason"], mpx,
                          st.get("wing_px") if wing is not None else None)   # ── TG_VET_ACTIVITY_20261111 ──
        self.pos = None
        write_audit_log(f"[VET][MGR] CLOSE {pos['group_id']} {st['reason']} "
                        f"gross {total:,.0f} net {total_net:,.0f} (broker fills)")
        return {"group_id": pos["group_id"], "reason": st["reason"],
                "gross": round(total, 2), "net": round(total_net, 2)}
    # ── VET_LIVE_CONFIRM_20261026 END ──────────────────────────────────────

    # ── boundaries ──────────────────────────────────────────────────────
    def eod_square_off(self, ts: int) -> Optional[Dict]:
        """Only meaningful when eod_square is ON; positional mode carries."""
        if not self.cfg.get("eod_square", True):
            return None
        return self.close_position(R_EOD, ts=ts)

    def expiry_exit(self, ts: int) -> Optional[Dict]:
        """A contract is never held past its own expiry, in either mode."""
        return self.close_position(R_EXPIRY, ts=ts)

    def kill(self, ts: Optional[int] = None) -> Optional[Dict]:
        """Kill-switch adapter target: flatten and refuse to reopen."""
        self.freeze("kill switch")
        side = self.pos["side"] if self.pos else None      # ── VET_KILL_BLOCK_20261123 ──
        ts = ts or now_ts()
        # ── VET_KILL_EXPIRY_20261223 ── how long the trade could still have run
        if side and self.cfg.get("eod_square", True):
            until = self._ist_day(ts)
        else:
            until = str(((self.pos or {}).get("main") or {}).get("expiry") or "")[:10] or None
        out = self.close_position(R_KILL, ts=ts)
        if side:
            self.set_kill_block(side, ts, until)
        return out

    # ── VET_KILL_BLOCK_20261123 BEGIN ── (apply KILL_PAPER_FLIP_20261123) ─
    # A KILL leaves VET flat while the trend still points the same way, and
    # the rule "flat + trend → ENTER" would re-open that same side at the next
    # 5m close (23 Nov 09:20: PE short again, no new signal). The block holds
    # the killed option side until a completed bar wants anything else (the
    # opposite side, or neutral); then it clears for good. It holds in every
    # mode and across days. A trend change while the app is closed is not
    # seen: the first bar the app sees on another side clears it.
    # ── VET_KILL_EXPIRY_20261223 ── (DEF-239) the block stands in for the trade
    # VET would still be carrying, so it ends with that trade: after the killed
    # option's expiry day (or the kill day, when VET squares off daily) VET
    # would have been flat and entered anew. 22 Dec: 25350PE killed on its own
    # expiry day; on 23 Dec LIVE skipped the 09:20 PE entry it owed. A block
    # saved without a date (older version) waits for the trend change only.
    @staticmethod
    def _ist_day(ts: int) -> str:
        from datetime import datetime, timedelta, timezone
        return datetime.fromtimestamp(int(ts), timezone(timedelta(hours=5, minutes=30))).date().isoformat()

    def kill_block_text(self) -> str:
        return "until the trend changes" + (
            f" or {self.kill_block_until} has passed" if self.kill_block_until else "")

    def set_kill_block(self, side: str, ts: Optional[int] = None,
                       until: Optional[str] = None) -> None:
        self.kill_block_side = side
        self.kill_block_until = until
        self._save_kill_block(ts)
        write_audit_log(f"[VET][KILL_BLOCK] set: no new {side} entry "
                        f"{self.kill_block_text()}")

    def _save_kill_block(self, ts: Optional[int] = None) -> None:
        p = self.kill_block_path
        if not p:
            return
        import json
        import os
        try:
            if not self.kill_block_side:
                if os.path.exists(p):
                    os.remove(p)
                return
            os.makedirs(os.path.dirname(p) or ".", exist_ok=True)
            tmp = p + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"side": self.kill_block_side,
                           "since_ts": int(ts or now_ts()),
                           "until": self.kill_block_until}, f)   # ── VET_KILL_EXPIRY_20261223 ──
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, p)
        except Exception as e:
            write_audit_log(f"[VET][KILL_BLOCK] save failed: {e!r}")

    def load_kill_block(self) -> Optional[str]:
        """Restore a saved block (restart / next day). An unreadable file is
        logged and restores no block (it never guesses a side)."""
        p = self.kill_block_path
        if not p:
            return self.kill_block_side
        import json
        import os
        if not os.path.exists(p):
            return self.kill_block_side
        try:
            with open(p, encoding="utf-8") as f:
                saved = json.load(f) or {}
            side = str(saved.get("side") or "").upper()
        except Exception as e:
            write_audit_log(f"[VET][KILL_BLOCK] state file unreadable ({e!r}) "
                            f"— no block restored")
            return self.kill_block_side
        if side in ("CE", "PE"):
            self.kill_block_side = side
            self.kill_block_until = str(saved.get("until") or "")[:10] or None   # ── VET_KILL_EXPIRY_20261223 ──
            write_audit_log(f"[VET][KILL_BLOCK] restored: no new {side} entry "
                            f"{self.kill_block_text()} (killed earlier)")
        return self.kill_block_side

    def kill_gate(self, decision: Dict) -> bool:
        """Call at each 5m decision, after decide(). False = suppress this
        decision's entry. Clears the block once a bar wants another side."""
        blocked = self.kill_block_side
        if not blocked or self.pos is not None:
            return True
        want = decision.get("side") if decision.get("action") == ENTER else None
        # ── VET_KILL_EXPIRY_20261223 ──
        over = bool(self.kill_block_until and decision.get("bar_ts")
                    and self._ist_day(decision["bar_ts"]) > self.kill_block_until)
        if want == blocked and not over:
            return False
        write_audit_log(f"[VET][KILL_BLOCK] " + (
            f"the killed trade would have ended by {self.kill_block_until}" if over
            else f"trend changed (now {want or 'neutral'})") + f" — block on {blocked} cleared")
        self.kill_block_side = self.kill_block_until = None
        self._save_kill_block()
        return True
    # ── VET_KILL_BLOCK_20261123 END ─────────────────────────────────────

    # ── VET_MODE_FOLLOW_20261125 BEGIN (DEF-102) ────────────────────────
    # 25 Nov: VET armed at 08:30 as PAPER, Settings went LIVE at 08:46, and
    # the 09:20 entry was booked PAPER — the mode was read once, at arm.
    # Now, like every other strategy, the mode is the one Settings say at
    # the moment of entry. An open position keeps its own mode to its exit;
    # the switch lands on the next entry (a FLIP's re-entry included).
    def _mode_alert(self, key, msg: str, severity: str = "info") -> None:
        if self._mode_notice == key:
            return
        self._mode_notice = key
        write_audit_log(f"[VET][MODE] {msg}")
        try:
            from app.event_bus.inapp_events import record_alert
            record_alert("VET_MODE", msg, severity=severity,
                         strategy_id="VET_V1", mode=self.mode.lower())
        except Exception:
            pass

    def sync_mode(self) -> bool:
        """Follow Settings while flat. Returns False only when the book is
        (or would become) LIVE and no broker executor can be built — the
        caller must not enter (never book a LIVE row with paper fills)."""
        if self.mode_reader is None:
            return True
        try:
            want = "LIVE" if str(self.mode_reader() or "").upper() == "LIVE" else "PAPER"
        except Exception as e:
            write_audit_log(f"[VET][MODE] Settings unreadable ({e!r}) — keeping {self.mode}")
            want = self.mode
        if want != self.mode and self.pos is not None:
            self._mode_alert(("PENDING", want, self.pos.get("group_id")),
                             f"VET_V1: Settings say {want}; the open {self.mode} position "
                             f"keeps {self.mode} until it exits — {want} starts with the next entry.")
            return True
        if want == "LIVE" and self.executor is None and self.executor_fn is not None:
            try:
                self.executor = self.executor_fn()
                if self.executor is not None:
                    write_audit_log("[VET][MODE] broker executor built for LIVE")
            except Exception as e:
                write_audit_log(f"[VET][MODE] executor build failed: {e!r}")
        if want == "LIVE" and self.executor is None:
            self._mode_alert(("NOEXEC",),
                             "VET_V1: Settings say LIVE but the broker executor is not "
                             "available — no entry (fail closed). Check Connections.",
                             severity="error")
            return False
        if want != self.mode:
            prev, self.mode = self.mode, want
            self._mode_notice = None
            self._mode_alert(("SWITCH", want),
                             f"VET_V1 switched {prev} → {want} (Settings) — "
                             f"this and later entries are {want}.")
        return True
    # ── VET_MODE_FOLLOW_20261125 END ────────────────────────────────────

    # ── VET_ORPHAN_PAPER_20261125 BEGIN (DEF-103) ───────────────────────
    # 25 Nov: a restart on the old version opened a LIVE position while a
    # PAPER one was open; the next version adopted the LIVE one and left the
    # PAPER group OPEN with nothing to ever exit it. The manager holds ONE
    # position, so a second (PAPER) group found at arm is closed in the paper
    # book at the current price — no broker order, same P&L and charges
    # maths as a normal paper close — and an alert says so.
    def close_orphan_paper(self, g: Dict, *, ts: int, mark_fn: Callable,
                           reason: str = "MODE_SWITCH") -> Optional[Dict]:
        """Close a PAPER group this manager is not holding. mark_fn(symbol)
        → price or None. Any leg without a price → nothing is written."""
        main, wing = (g or {}).get("main"), (g or {}).get("wing")
        if not main or str(main.get("mode") or "").upper() != "PAPER":
            return None
        if self.pos is not None and self.pos.get("group_id") == g.get("group_id"):
            return None
        legs = [(main, str(main.get("direction") or "").upper() == "SHORT")]
        if wing:
            legs.append((wing, False))
        marks = {}
        for leg, _ in legs:
            try:
                px = mark_fn(leg["tradingsymbol"])
                px = float(px) if px is not None else 0.0
            except Exception:
                px = 0.0
            if px <= 0:
                self._mode_alert(("ORPHAN_NOPRICE", g.get("group_id")),
                                 f"VET_V1: PAPER position {g.get('group_id')} is open beside the "
                                 f"{self.mode} one and could not be closed (no price for "
                                 f"{leg['tradingsymbol']}) — it will be tried again at the next arm.",
                                 severity="warning")
                return None
            marks[leg["tradingsymbol"]] = px
        total = total_net = 0.0
        for leg, short in legs:
            px, q, entry = marks[leg["tradingsymbol"]], self._leg_qty(leg), float(leg["entry_price"])
            gross = (entry - px) * q if short else (px - entry) * q
            ch = self._leg_charges(short, entry, px, q)
            self.repo.close_leg(int(leg["id"]), exit_ts=int(ts), exit_price=px, exit_reason=reason,
                                pnl=round(gross, 2), charges=round(ch, 2),
                                net_pnl=round(gross - ch, 2), exit_order_id=None)
            total += gross
            total_net += gross - ch
        self._mode_alert(("ORPHAN_CLOSED", g.get("group_id")),
                         f"VET_V1: closed the PAPER position {g.get('group_id')} "
                         f"({main.get('tradingsymbol')}) in the paper book — it was open beside the "
                         f"{self.mode} position the strategy now manages. Paper only, no broker order: "
                         f"gross {total:,.0f}, net {total_net:,.0f}.",
                         severity="warning")
        return {"group_id": g.get("group_id"), "reason": reason,
                "gross": round(total, 2), "net": round(total_net, 2)}
    # ── VET_ORPHAN_PAPER_20261125 END ───────────────────────────────────

    # ── restart ─────────────────────────────────────────────────────────
    def resume_from_db(self) -> Optional[Dict]:
        """Rebuild the open position after a restart.

        Without this a mid-session restart opens a SECOND position beside the
        one already in the market — the failure the checklist makes a
        mandatory smoke leg.
        """
        g = self.repo.open_group(self.mode)
        if not g or not g.get("main"):
            self.pos = None
            return None
        main, wing = dict(g["main"]), (dict(g["wing"]) if g.get("wing") else None)
        main["db_id"] = main.get("id")
        if wing:
            wing["db_id"] = wing.get("id")
        self.pos = {"group_id": g["group_id"],
                    "side": main.get("instrument_type"),
                    "main": main, "wing": wing}
        # ── VET_SLTP_LIVE_20261015 ── a position with no levels (opened before
        # this fix, or with both % at 0) takes them from CURRENT Settings once;
        # a stamped position keeps its own.
        if main.get("sl") is None and main.get("tp") is None:
            self._stamp_levels(main, "adopted — levels from current Settings")
        write_audit_log(f"[VET][MGR] resumed {g['group_id']} "
                        f"{main.get('tradingsymbol')} from DB")
        return self.pos

    def state(self) -> Dict:
        p = self.pos
        return {
            "mode": self.mode, "frozen": self.frozen,
            "freeze_reason": self.freeze_reason,
            "kill_block_side": self.kill_block_side,   # ── VET_KILL_BLOCK_20261123 ──
            "leg_action": self.cfg.get("leg_action"),
            "eod_square": self.cfg.get("eod_square"),
            "hedged": self.wants_wing, "qty": self.qty,
            "day_entries": self._day_entries,
            # ── VET_DTE_LIVE_20261005 ──
            "day_lots": self.day_lots, "dte": self.day_dte,
            "dte_tag": self.day_dte_tag, "entry_qty": self.entry_qty,
            "position": None if not p else {
                "group_id": p["group_id"], "side": p["side"],
                "symbol": p["main"].get("tradingsymbol"),
                "entry_price": p["main"].get("entry_price"),
                "direction": p["main"].get("direction"),
                "wing": (p["wing"] or {}).get("tradingsymbol"),
                "wing_entry": (p["wing"] or {}).get("entry_price"),
            }}