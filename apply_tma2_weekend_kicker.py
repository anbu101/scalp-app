#!/usr/bin/env python3
# =====================================================================
#  apply_tma2_weekend_kicker.py  —  fence TMA2_WEEKEND_KICKER_20261214
#  (on top of TMA2_DEFAULTS_TR_20261211 — the Timberwolf trend-rule defaults must be applied)
#
#  TD-216 (14 Dec 2026, Anbu: "They are happy with it. Apply this change, then rebuild my
#  local app, make this setting as default, push the code to production.")
#
#  Timberwolf (TMA_V2) weekend kicker — the Dec 2026 "carry kicker" study, round 4:
#    On a FRIDAY, when a short spread entered that day is still open after the 15:15 candle
#    and is not at a loss (the sold leg's last close before 15:15 is at or under its entry),
#    the OTHER side's option (a CE when a PE is sold, a PE when a CE is sold) priced at or
#    under Prem ≤ ₹ (default 120) is bought at the close of the 15:16 candle — same expiry,
#    same quantity as the sold leg. It is sold at the close of the 09:20 candle of the next
#    session, whatever the spread does meanwhile. No stop. SELL spread + POSITIONAL only.
#    Backtest 2020-01…2026-08, 10 lots: Net ₹90.46L / DD ₹2.74L vs ₹72.78L / ₹2.90L
#    (77 buys, 67.5 % winners, +₹17.68L). The spread's own trades are unchanged, leg for leg.
#
#   backend/app/backtest/tma/tma_v2_engine.py             parser + pure helpers (shared with live)
#   backend/app/backtest/tma/backtest_tma_v2_runner.py    the kicker in the backtest (row condition WK)
#   backend/app/engine/tma2/tma2_trade_manager.py         the kicker live: stage 15:15, buy 15:16, sell 09:20
#   backend/app/engine/tma2/tma2_selection_loop.py        boot: the kicker's row is adopted and its contract subscribed
#   backend/app/config/strategy_loader.py                 default ON (cap ₹120); a file with trend rules off keeps it off
#   backend/app/api/tma2_state_routes.py                  /api/tma2/status reports the kicker
#   backend/app/execution/kill_switch.py                  KILL counts and closes the kicker too
#   frontend/src/pages/Settings.jsx                       Settings → Timberwolf → Weekend kicker (On / Off, Prem ≤ ₹)
#   frontend/src/pages/Backtest.jsx                       Backtest form: Weekend kicker (On / Off, Prem ≤ ₹)
#   frontend/src/strategies/tma2/TMA2Panel.jsx            the panel shows the kicker
#   backend/app/backtest/tma/test_tma2_weekend_kicker_bt.py     (new)  TC-TMA2-0175 … 0181
#   backend/app/engine/tma2/test_tma2_weekend_kicker_live.py    (new)  TC-TMA2-0182 … 0198
#
#  Run ONLY this script:  cd ~/dev/scalp-app && python3 apply_tma2_weekend_kicker.py
#  Undo:                  python3 apply_tma2_weekend_kicker.py --rollback
#  Flags: --repo PATH, --skip-tests, --force
# =====================================================================
import os
import shutil
import subprocess
import sys
import tempfile

FENCE = "TMA2_WEEKEND_KICKER_20261214"
PARENT = "TMA2_DEFAULTS_TR_20261211"
BUILD_COPIES = {"backend/": "desktop/src-tauri/backend/", "frontend/": "desktop/src-tauri/frontend/"}
TESTS = ["app/backtest/tma/test_tma2_weekend_kicker_bt.py",
         "app/engine/tma2/test_tma2_weekend_kicker_live.py",
         "app/engine/tma2/test_tma2_trend_rules_live.py",
         "app/engine/tma2/test_tma2_e2e.py",
         "app/engine/tma2/test_tma2_exit_paths.py",
         "app/engine/tma2/test_tma2_entry_paths.py",
         "app/backtest/tma/test_tma2_trend_rules_bt.py",
         "app/backtest/tma/test_tma2_entry_fill.py"]

args = sys.argv[1:]
HERE = os.path.dirname(os.path.abspath(__file__))


def say(m):
    print(m, flush=True)


def die(m):
    say("✗ " + m)
    sys.exit(1)


repo = os.getcwd()
if "--repo" in args:
    repo = os.path.abspath(args[args.index("--repo") + 1])
if not os.path.isdir(os.path.join(repo, "backend", "app")):
    die(f"{repo} is not the scalp-app repo (no backend/app) — pass --repo PATH")
say(f"repo: {repo}\nfence: {FENCE}")

# ─────────────────────────────────────────────────────────────────────
# the edits: path → [(old, new, count)]  (old must occur exactly `count` times)
# NEW: path → whole file (created; --rollback removes it)
# ─────────────────────────────────────────────────────────────────────
EDITS = {}
NEW = {}

# ═════════════════════════════════════════════════════════════════════
# 1. backtest engine — parser + pure helpers, shared with the live manager
# ═════════════════════════════════════════════════════════════════════
EDITS["backend/app/backtest/tma/tma_v2_engine.py"] = [
    (
        '''# ── TMA2_TREND_RULES_20261211 END ──
''',
        '''# ── TMA2_TREND_RULES_20261211 END ──


# ── TMA2_WEEKEND_KICKER_20261214 BEGIN ── weekend kicker (TD-216, Dec 2026
# study). One parser and one set of pure helpers for the runner and the live
# manager (engine/tma2/tma2_trade_manager.py).
#   On a FRIDAY, when a short spread entered that day is still open after the
#   candle before buy_time and is not at a loss, the OTHER side's option (a CE
#   when a PE is sold) priced <= premium_max — picked on that candle's close —
#   is bought at the close of the buy_time candle: same expiry, same quantity
#   as the sold leg. It is sold at the close of the sell_time candle of the
#   next session, whatever the spread does meanwhile. No stop.
#   SELL mode + POSITIONAL only (what the study ran).
WK_COND = "WK"                 # the kicker row's condition label
WK_REASON = "KICK_TIME"        # its exit reason
WK_BUY_MIN = 15 * 60 + 16
WK_SELL_MIN = 9 * 60 + 20


def _wk_hm(v, default: int) -> int:
    s = str(v if v is not None else "").strip()
    if not s:
        return default
    h, m = s.split(":")
    return int(h) * 60 + int(m)


def parse_weekend_kicker(cfg: Optional[Dict], mode: str = "SELL",
                         positional: bool = True) -> Dict:
    """cfg["weekend_kicker"] → {"on", "cap", "buy_min", "sell_min", "error"}.
    Off unless enabled, SELL mode and positional. A value that cannot be used
    sets "error" (the runner aborts on it; live logs it and stays off)."""
    out = {"on": False, "cap": 0.0, "buy_min": WK_BUY_MIN, "sell_min": WK_SELL_MIN,
           "error": None}
    wk = (cfg or {}).get("weekend_kicker")
    if not isinstance(wk, dict) or not wk.get("enabled"):
        return out
    if str(mode).upper() != "SELL" or not positional:
        return out
    try:
        cap = float(wk.get("premium_max", 0) or 0)
        bm = _wk_hm(wk.get("buy_time"), WK_BUY_MIN)
        sm = _wk_hm(wk.get("sell_time"), WK_SELL_MIN)
    except (TypeError, ValueError):
        out["error"] = "weekend kicker: Prem ≤ ₹, buy time or sell time cannot be read"
        return out
    if cap <= 0:
        out["error"] = "weekend kicker: Prem ≤ ₹ must be above 0"
    elif not (9 * 60 + 17 <= bm <= 15 * 60 + 29):
        out["error"] = "weekend kicker: buy time must be 09:17–15:29"
    elif not (9 * 60 + 15 <= sm <= 15 * 60 + 29):
        out["error"] = "weekend kicker: sell time must be 09:15–15:29"
    else:
        out.update(on=True, cap=cap, buy_min=bm, sell_min=sm)
    return out


def is_friday(day_start: int) -> bool:
    """day_start = epoch seconds of 00:00 IST."""
    return ((int(day_start) + 19800) // 86400 + 3) % 7 == 4


def kicker_spread_in_loss(sold_candles: List[dict], entry_ts: int,
                          entry_price: float, buy_ts: int) -> bool:
    """True when the sold leg's last close BEFORE the selection candle
    (buy_ts − 60) is above its entry — the short is losing, no kicker. With
    the 15:15 loser cut on (exit 15:15) such a trade is closed anyway; this
    keeps the same rule when the cut is off. No candle → not a loss."""
    mark = None
    for c in sold_candles or []:
        t = int(c["ts"])
        if int(entry_ts) <= t <= int(buy_ts) - 120:
            mark = float(c["close"])
    return mark is not None and mark > float(entry_price)


def kicker_exit(candles: List[Tuple[int, float]], sell_ts: int) -> Optional[Tuple[int, float]]:
    """candles: [(ts, close)] of the kicker's contract on the next session,
    ascending. Sold at the close of the candle at/before sell_ts (the
    sell_time candle); no candle yet by then → the session's first one."""
    if not candles:
        return None
    before = [c for c in candles if int(c[0]) <= int(sell_ts)]
    if before:
        return int(sell_ts), float(before[-1][1])
    return int(candles[0][0]), float(candles[0][1])
# ── TMA2_WEEKEND_KICKER_20261214 END ──
''', 1),
]

# ═════════════════════════════════════════════════════════════════════
# 2. backtest runner
# ═════════════════════════════════════════════════════════════════════
EDITS["backend/app/backtest/tma/backtest_tma_v2_runner.py"] = [
    (
        '''#   broker GTT at the stop still fills in it. Entry days are unchanged.
''',
        '''#   broker GTT at the stop still fills in it. Entry days are unchanged.
#
# ── TMA2_WEEKEND_KICKER_20261214 ── (TD-216) cfg["weekend_kicker"] = {enabled,
#   premium_max, buy_time 15:16, sell_time 09:20}; SELL + POSITIONAL only;
#   absent / off = byte-identical to before. On a Friday, a spread entered that
#   day, still open at the buy_time candle and not at a loss on the candle
#   before the selection candle, gets one extra BUY row (condition "WK"): the
#   other side's option priced <= premium_max on the candle before buy_time,
#   bought at the buy_time candle's close, same expiry and quantity, sold at
#   the close of the sell_time candle of the next session (reason KICK_TIME).
#   The spread's own rows are unchanged. Diag: weekend_kicker, kick_bought,
#   kick_skipped_loss, kick_no_strike, kick_nofill.
''', 1),
    (
        '''    from app.backtest.tma.tma_v1_engine import monitor_carried_day   # ── TMA_CARRY_OPEN_TP_20261211 ── (DEF-150)
''',
        '''    from app.backtest.tma.tma_v1_engine import monitor_carried_day   # ── TMA_CARRY_OPEN_TP_20261211 ── (DEF-150)
    from app.backtest.tma.tma_v2_engine import (   # ── TMA2_WEEKEND_KICKER_20261214 ──
        WK_COND, WK_REASON, is_friday, kicker_exit, kicker_spread_in_loss, parse_weekend_kicker)
''', 1),
    (
        '''    from tma_v1_engine import monitor_carried_day  # type: ignore   # ── TMA_CARRY_OPEN_TP_20261211 ──
''',
        '''    from tma_v1_engine import monitor_carried_day  # type: ignore   # ── TMA_CARRY_OPEN_TP_20261211 ──
    from tma_v2_engine import (  # type: ignore   # ── TMA2_WEEKEND_KICKER_20261214 ──
        WK_COND, WK_REASON, is_friday, kicker_exit, kicker_spread_in_loss, parse_weekend_kicker)
''', 1),
    (
        '''    _tr = parse_trend_rules(cfg, mode)
    tr_weak, tr_hold, tr_step = _tr["weak"], _tr["hold"], _tr["step"]
''',
        '''    _tr = parse_trend_rules(cfg, mode)
    tr_weak, tr_hold, tr_step = _tr["weak"], _tr["hold"], _tr["step"]
    # ── TMA2_WEEKEND_KICKER_20261214 ── off unless enabled (SELL + POSITIONAL);
    # a value that cannot be used never runs as "off"
    _wk = parse_weekend_kicker(cfg, mode, positional)
    if _wk["error"]:
        return {"run_id": None, "aborted": True,
                "reason": f"TMA_V2 {_wk['error']}",
                "trades": [], "summary": _empty_summary(),
                "config": cfg, "strategy_id": strategy_id}
''', 1),
    (
        '''    diag["max_loss_per_trade"] = max_loss_rs if max_loss_rs > 0 else "OFF"
''',
        '''    diag["max_loss_per_trade"] = max_loss_rs if max_loss_rs > 0 else "OFF"
    if _wk["on"]:                                        # ── TMA2_WEEKEND_KICKER_20261214 ── keys only when on
        diag["weekend_kicker"] = (f"Fri <= {_wk['cap']:g} buy {_wk['buy_min'] // 60:02d}:{_wk['buy_min'] % 60:02d}"
                                  f" sell {_wk['sell_min'] // 60:02d}:{_wk['sell_min'] % 60:02d}")
        diag["kick_bought"] = diag["kick_skipped_loss"] = diag["kick_no_strike"] = diag["kick_nofill"] = 0
''', 1),
    (
        '''    # ── hedge sourcing + exit pricing (SELL mode only; V1 SPREAD verbatim) ─
''',
        '''    # ── TMA2_WEEKEND_KICKER_20261214 BEGIN ── the kicker's own row (header)
    def _weekend_kicker(pos: dict, sold_cands: List[dict], kb: int,
                        day_start: int, by_side: dict, meta: dict) -> None:
        if kicker_spread_in_loss(sold_cands, pos["entry_ts"], pos["entry_price"], kb):
            diag["kick_skipped_loss"] += 1
            return
        opp = "CE" if pos["side"] == "PE" else "PE"
        cands = []
        for ks in by_side.get(opp, []):
            kp = next((float(x.close) for x in src.candles_1m_for_symbol_day(ks, day_start)
                       if x.ts == kb - 60), None)
            if kp:
                cands.append((ks, kp))
        pk = select_strike(cands, _wk["cap"])
        if pk is None:
            diag["kick_no_strike"] += 1
            return
        fill = next(
            (float(x.close) for x in src.candles_1m_for_symbol_day(pk[0], day_start) if x.ts == kb), None)
        out = None
        if fill:
            for i in range(1, 8):                    # the next session that prices the contract
                nd = day_start + i * 86400
                cs = src.candles_1m_for_symbol_day(pk[0], nd)
                if cs:
                    out = kicker_exit([(int(x.ts), float(x.close)) for x in cs], nd + _wk["sell_min"] * 60)
                    break
        if not fill or out is None:
            diag["kick_nofill"] += 1
            return
        _keep = pos_cond_ref["v"]
        pos_cond_ref["v"] = WK_COND
        _one_row(symbol=pk[0], side=opp, strike=(meta.get(pk[0]) or {}).get("strike"),
                 expiry=pos.get("expiry"), direction="BUY",
                 entry_ts=kb - _fill_off, entry_price=fill, sl=None, tp=None,   # the row's stamp is the buy candle (_one_row adds _fill_off)
                 exit_ts=out[0], exit_price=out[1], reason=WK_REASON,
                 qty=int(pos["lots"]) * LOT_SIZE, ambiguous=False)
        pos_cond_ref["v"] = _keep
        diag["kick_bought"] += 1
    # ── TMA2_WEEKEND_KICKER_20261214 END ──

    # ── hedge sourcing + exit pricing (SELL mode only; V1 SPREAD verbatim) ─
''', 1),
    (
        '''            taken_today += 1
            diag["signals_taken"] += 1
            if res is not None:
                _emit_pos_trade(res, pos)
''',
        '''            taken_today += 1
            diag["signals_taken"] += 1
            # ── TMA2_WEEKEND_KICKER_20261214 ── Friday, entered today, still open at the buy candle
            if _wk["on"] and is_friday(day_start) and pos.get("expiry") != d.isoformat():
                _kb = day_start + _wk["buy_min"] * 60
                if sig["ts"] + _fill_off < _kb - 60 and (res is None or res["exit_ts"] >= _kb):
                    _weekend_kicker(pos, sel["candles"], _kb, day_start, by_side, meta)
            if res is not None:
                _emit_pos_trade(res, pos)
''', 1),
]

# ═════════════════════════════════════════════════════════════════════
# 3. live trade manager
# ═════════════════════════════════════════════════════════════════════
_TM_BLOCK = r'''    # ── TMA2_WEEKEND_KICKER_20261214 BEGIN ── weekend kicker (TD-216) ──────
    # The backtest runner's cfg["weekend_kicker"] mirrored live (same parser,
    # same pure helpers). Minute by minute, on a Friday:
    #   on_minute(buy_time − 1 min, i.e. the 15:15 candle), after the spread's
    #     own exits: a spread entered TODAY, POSITIONAL, not on its expiry day,
    #     still open and not at a loss (sold leg's last close before this
    #     candle <= its entry) → the other side's option priced <= premium_max
    #     on this candle's close is STAGED (self.kick_pending);
    #   on_minute(buy_time, the 15:16 candle): it is BOUGHT — PAPER at that
    #     candle's close, LIVE by a real limit order (LTP + 1 %, re-pegged off
    #     the ask, 45 s cap) — same expiry, same quantity as the sold leg, mode
    #     as stamped on the spread. Its own row in tma2_trades: direction BUY,
    #     condition "WK", its own group_id (TMAK-…).
    # On the next session, on_minute(sell_time, the 09:20 candle), BEFORE the
    # spread's own work: it is SOLD (PAPER at the last close; LIVE through the
    # same driven sell the hedge uses, retried every minute until flat),
    # whatever the spread did meanwhile. No stop. KILL sells it too.
    # A fault here never reaches the spread's own minute (_wk_step).
    def _wk_cfg(self) -> Optional[dict]:
        """Fresh config → the parsed kicker settings (+ exec_mode); None on a
        degraded read (nothing new is bought on one)."""
        try:
            from app.config.strategy_loader import load_strategy_config_ex
            cfg, degraded = load_strategy_config_ex(self._sid)
            if degraded:
                return None
        except ImportError:
            cfg = self._boot_cfg          # harness / standalone
        except Exception:
            return None
        cfg = cfg or self._boot_cfg
        wk = parse_weekend_kicker(
            cfg, "SELL", str(cfg.get("trade_mode", "INTRADAY")).upper() == "POSITIONAL")
        if wk["error"] and self._wk_warned != wk["error"]:
            self._wk_warned = wk["error"]
            write_audit_log(f"[{self._sid}][KICKER] {wk['error']} — kicker off until fixed in Settings")
        wk["exec_mode"] = _xm.normalize(str(cfg.get("trade_execution_mode", "PAPER")).upper())
        return wk

    def _wk_page(self, code: str, msg: str, severity: str = "error", symbol: str = "") -> None:
        write_audit_log(f"[{self._sid}][KICKER][{code}] {msg}")
        try:
            record_alert(code, msg, severity=severity, strategy_id=self._sid,
                         mode="live", symbol=symbol)
        except Exception:
            pass
        if severity == "error":
            try:
                notify_critical({"message": msg, "severity": "error"})
            except Exception:
                pass

    def _wk_step(self, what: str, ts: int, chain) -> None:
        """One kicker step, fenced off from the spread's own minute."""
        if self.disabled:
            return
        try:
            if what == "kill":
                self._wk_kill(int(ts), chain)
                return
            day = ist_day_start(ts)
            mins = (ts - day) // 60
            weekday = datetime.utcfromtimestamp(ts + 5 * 3600 + 30 * 60).weekday() < 5
            if not (weekday and (9 * 60 + 15) <= mins <= (15 * 60 + 30)):
                return                      # same session gate as on_minute
            if what == "exit":
                self._wk_exit_tick(ts, day, mins, chain)
            else:
                self._wk_entry_tick(ts, day, mins, chain)
        except Exception as e:
            write_audit_log(f"[{self._sid}][KICKER][ERR] {what}: {e!r}")
            k = self.kick or self.kick_pending
            if k and k.get("mode") == "LIVE" and self._wk_err_day != ist_day_start(ts):
                self._wk_err_day = ist_day_start(ts)
                self._wk_page("TMA2_KICKER_ERR",
                              f"{self._sid}: weekend kicker step '{what}' failed ({e!r}) — check "
                              f"{k.get('symbol')} in Kite Positions and Orders.", symbol=str(k.get("symbol") or ""))

    # ── stage (15:15 candle) and buy (15:16 candle) ──────────────────
    def _wk_entry_tick(self, ts: int, day: int, mins: int, chain) -> None:
        p = self.kick_pending
        if p is not None:
            if ts >= p["fill_ts"]:
                self.kick_pending = None
                if ist_day_start(p["fill_ts"]) == day and self.kick is None:
                    self._wk_buy(p, ts, chain)
            return
        g = self.group
        if self.kick is not None or not g or g.get("exit_state") or self._exiting:
            return
        if not is_friday(day) or g.get("trade_mode") != "POSITIONAL":
            return
        if ist_day_start(g["sig_ts"]) != day or g.get("expiry") == self._today_iso(ts):
            return                          # entered today; never an option that expires today
        wk = self._wk_cfg()
        if not wk or not wk["on"] or mins != wk["buy_min"] - 1:
            return
        if int(g["sig_ts"]) + 60 >= ts:     # runner: the spread's fill is before this candle
            return
        if wk["exec_mode"] == "OFF":
            write_audit_log(f"[{self._sid}][KICKER] mode OFF — no new entries, no kicker")
            return
        sell = g["sell"]
        mark = None
        try:
            mark = chain.last_close_at_or_before(sell["symbol"], ts - 60)
        except Exception:
            mark = None
        if mark is not None and float(mark) > float(g["pos"]["entry_price"]):
            self.diag["kick_skipped_loss"] = self.diag.get("kick_skipped_loss", 0) + 1
            write_audit_log(f"[{self._sid}][KICKER] not bought — {sell['symbol']} is at a loss "
                            f"({float(mark):.2f} > entry {float(g['pos']['entry_price']):.2f})")
            return
        side = "CE" if sell["side"] == "PE" else "PE"
        live = g["mode"] == "LIVE"
        cands = []
        for sym in chain.symbols(side):
            c = chain.candle(sym, ts)
            if not c or float(c["close"]) <= 0:
                continue
            try:
                _exp = (chain.meta(sym) or {}).get("expiry")
            except Exception:
                _exp = None
            if _exp and g.get("expiry") and str(_exp) != str(g["expiry"]):
                continue
            if live and _BT.LEDGER.opposite(sym, self._sid, "BUY"):
                continue                    # another strategy is short this contract
            cands.append((sym, float(c["close"])))
        pick = select_strike(cands, wk["cap"])
        if pick is None:
            self.diag["kick_no_strike"] = self.diag.get("kick_no_strike", 0) + 1
            write_audit_log(f"[{self._sid}][KICKER] not bought — no {side} priced ≤ ₹{wk['cap']:g}")
            return
        self.kick_pending = {"fill_ts": ts + 60, "symbol": pick[0], "model": float(pick[1]),
                             "side": side, "mode": g["mode"], "qty": int(sell["qty"]),
                             "trend_side": g["trend_side"], "expiry": g.get("expiry"),
                             "sell_min": int(wk["sell_min"]), "spread": g["group_id"]}
        write_audit_log(f"[{self._sid}][KICKER] staged BUY {pick[0]} @{pick[1]:g} x{int(sell['qty'])} "
                        f"({g['mode']}) beside spread {g['group_id']} — fills on the next candle")

    def _wk_buy(self, p: dict, ts: int, chain) -> None:
        sym = p["symbol"]
        c = chain.candle(sym, ts)
        if c is None:                       # runner: no fill candle → no kicker
            self.diag["kick_nofill"] = self.diag.get("kick_nofill", 0) + 1
            write_audit_log(f"[{self._sid}][KICKER] {sym}: fill candle missing — not bought (backtest parity)")
            return
        try:
            meta = chain.meta(sym) or {}
        except Exception:
            meta = {}
        qty, entry, oid = int(p["qty"]), float(c["close"]), None
        if p["mode"] == "LIVE":
            got = self._wk_buy_live(sym, meta, qty)
            if got is None:
                return
            qty, px, oid = got
            entry = px if px > 0 else entry
        k = {"group_id": f"TMAK-{datetime.now().strftime('%Y%m%d')}-{uuid.uuid4().hex[:8]}",
             "mode": p["mode"], "symbol": sym, "token": meta.get("token"),
             "strike": meta.get("strike"), "side": p["side"], "trend_side": p["trend_side"],
             "expiry": p.get("expiry") or meta.get("expiry"), "qty": qty, "entry": entry,
             "entry_ts": ts, "entry_day": ist_day_start(ts), "order_id": oid,
             "sell_min": p.get("sell_min"), "db_id": None, "exit_state": None}
        self.kick = k                       # tracked from here on, whatever the DB says
        k["db_id"] = self.repo.insert_leg({
            "group_id": k["group_id"], "mode": k["mode"], "direction": "BUY",
            "tradingsymbol": sym, "token": k["token"], "instrument_type": k["side"],
            "trend_side": k["trend_side"], "strike": k["strike"], "expiry": k["expiry"],
            "qty": qty, "entry_ts": k["entry_ts"], "entry_price": round(entry, 2),
            "sl": None, "tp": None, "entry_order_id": oid, "condition": WK_COND})
        self.diag["kick_bought"] = self.diag.get("kick_bought", 0) + 1
        write_audit_log(f"[{self._sid}][KICKER][ENTER][{k['mode']}] {k['group_id']} BUY {sym} "
                        f"@{entry:.2f} x{qty} — sold on the next session's sell-time candle")
        if k["db_id"] is None and k["mode"] == "LIVE":
            self._wk_page("TMA2_KICKER_DB",
                          f"{self._sid}: weekend kicker {sym} x{qty} was BOUGHT but could not be saved. "
                          f"The app still holds it until it restarts — if it restarts before the next "
                          f"session, sell {sym} manually.", symbol=sym)
        try:
            notify_trade_entry({
                "strategy_id": self._sid, "mode": k["mode"].lower(), "symbol": sym,
                "side": k["side"], "entry_price": round(entry, 2), "quantity": qty,
                "sl": None, "tp": None, "trade_direction": "LONG",
                "note": "weekend kicker · no stop · sold on the next session (09:20 candle)"})
        except Exception:
            pass

    def _wk_buy_live(self, sym: str, meta: dict, qty: int):
        """(filled qty, average price, order id) or None. Never raises."""
        if self.executor is None:
            self._wk_page("TMA_NO_EXECUTOR", f"{self._sid}: weekend kicker not bought — "
                          f"LIVE mode but the broker executor is missing", symbol=sym)
            return None
        try:
            _BT.LEDGER.reserve(self._sid, {sym: int(qty)})
        except Exception:
            pass
        try:
            try:
                out = self.executor.place_buy(sym, int(meta.get("token") or 0), qty)
            except Exception as e:
                self._wk_page("TMA2_KICKER_FAIL",
                              f"{self._sid}: weekend kicker {sym} x{qty} NOT bought — the order was "
                              f"refused ({str(e)[:160]}). Nothing is open; the spread is unaffected.",
                              severity="warning", symbol=sym)
                return None
            oid = out[0] if isinstance(out, (tuple, list)) else out
            if oid is None or str(oid) in ("", "None"):
                write_audit_log(f"[{self._sid}][KICKER] {sym}: buy not placed (no order id)")
                return None
            oid = str(oid)
            try:
                r = drive_exit_order(self.executor, oid, symbol=sym, side="BUY",
                                     chase_s=_ENTRY_FILL_CAP_S, repeg_every_s=2.0,
                                     step_pct=0.0, max_extra_pct=0.0,
                                     poll_s=_ENTRY_FILL_POLL_S, repeg=True,
                                     log=write_audit_log, sleep=self._sleep, clock=self._clock,
                                     fresh_fn=getattr(self.executor, "fresh_buy_entry_limit", None))
            except Exception as e:
                self._wk_page("TMA2_KICKER_UNRESOLVED",
                              f"{self._sid}: weekend kicker buy order {oid} on {sym} could not be "
                              f"followed ({e!r}) — it may have filled. Check Kite Orders and Positions; "
                              f"a filled {sym} x{qty} is NOT tracked by the app: sell it manually.",
                              symbol=sym)
                return None
            if r.outcome == "FILLED":
                return (int(r.filled_qty) if 0 < int(r.filled_qty or 0) <= qty else qty,
                        float(r.avg_price or 0.0), oid)
            if r.outcome == "DEAD" and int(r.filled_qty or 0) > 0:
                write_audit_log(f"[{self._sid}][KICKER][PARTIAL] {sym} {r.filled_qty}/{qty} — tracking the fill")
                return int(r.filled_qty), float(r.avg_price or 0.0), oid
            if r.outcome == "UNRESOLVED":
                self._wk_page("TMA2_KICKER_UNRESOLVED",
                              f"{self._sid}: weekend kicker buy order {oid} on {sym} could not be "
                              f"confirmed filled OR cancelled — it may still be working. Check Kite "
                              f"Orders → Open and Positions; a filled {sym} is NOT tracked by the app.",
                              symbol=sym)
                return None
            self._wk_page("TMA2_KICKER_FAIL",
                          f"{self._sid}: weekend kicker {sym} x{qty} NOT bought — order {oid} "
                          f"{r.status or 'did not fill'} {(r.message or '')[:120]}. Nothing is open.",
                          severity="warning", symbol=sym)
            return None
        finally:
            try:
                _BT.LEDGER.release(self._sid, {sym: int(qty)})
            except Exception:
                pass

    # ── sell (next session, sell_time candle) ─────────────────────────
    def _wk_exit_tick(self, ts: int, day: int, mins: int, chain) -> None:
        k = self.kick
        if not k or day <= int(k["entry_day"]):
            return
        sm = k.get("sell_min")
        if sm is None:                      # adopted after a restart: Settings, else 09:20
            wk = self._wk_cfg()
            sm = k["sell_min"] = int((wk or {}).get("sell_min") or (9 * 60 + 20))
        if mins < int(sm):
            return
        self._wk_sell(k, ts, chain, WK_REASON)

    def _wk_sell(self, k: dict, ts: int, chain, reason: str) -> None:
        sym = k["symbol"]
        model = None
        try:
            model = chain.last_close_at_or_before(sym, ts) if chain is not None else None
        except Exception:
            model = None
        if k["mode"] != "LIVE":
            if model is None:               # no price yet today: wait for one
                if k.get("_noprice_day") != ist_day_start(ts):
                    k["_noprice_day"] = ist_day_start(ts)
                    write_audit_log(f"[{self._sid}][KICKER] {sym}: no candle yet — sale waits for a price")
                return
            self._wk_book(k, ts, float(model), reason)
            return
        if self.executor is None:
            if not k.get("_noexec"):
                k["_noexec"] = True
                self._wk_page("TMA_NO_EXECUTOR", f"{self._sid}: weekend kicker {sym} x{k['qty']} "
                              f"cannot be sold — broker executor missing. SELL it manually in Kite.",
                              symbol=sym)
            return
        st = k.get("exit_state")
        if st is None:
            st = k["exit_state"] = {"working": {}, "hedge_fills": [], "sell_fills": [],
                                    "hedge_done": False, "hedge_px": None, "exit_ts": ts,
                                    "reason": reason, "attempts": 0, "alerted": False}
            write_audit_log(f"[{self._sid}][KICKER][EXIT][START] {k['group_id']} {reason} SELL {sym} x{k['qty']}")
        st["attempts"] += 1
        st["exit_ts"] = ts
        # the hedge's own driven sell (order truth first, broker position
        # second, re-peg, cancel + confirm, sent once across a restart)
        leg = {"group_id": k["group_id"], "mode": "LIVE", "sig_ts": int(k["entry_ts"]) - 60,
               "hedge": {"symbol": sym, "qty": int(k["qty"]), "entry": float(k["entry"]),
                         "last_close": model},
               "_chain_ref": chain}
        if not self._exit_hedge_leg(leg, st):
            self._wk_stuck(k, st)
            return
        self._closed_live_syms.add(sym)
        if st["attempts"] > 1 or st.get("alerted"):
            try:
                notify_critical({"message": f"{self._sid}: weekend kicker {sym} SOLD "
                                            f"@{float(st['hedge_px']):.2f} after {st['attempts']} attempts — flat.",
                                 "severity": "warning"})
            except Exception:
                pass
        self._wk_book(k, int(st["exit_ts"]), float(st["hedge_px"]), st["reason"])

    def _wk_stuck(self, k: dict, st: dict) -> None:
        err = st.pop("last_error", "")
        working = st["working"].get("HEDGE")
        write_audit_log(f"[{self._sid}][KICKER][EXIT][STUCK] {k['group_id']} attempt={st['attempts']} "
                        f"working={working} err={err!r} — nothing booked, retrying next minute")
        if st.get("alerted") and st["attempts"] % _EXIT_REALERT_EVERY:
            return
        st["alerted"] = True
        msg = (f"{self._sid}: weekend kicker {k['symbol']} x{k['qty']} — the sell did NOT fill; "
               f"the long is still open. The app retries every minute, or SELL it manually in Kite.")
        if working:
            msg += (f" Order {working} could not be confirmed cancelled — CANCEL IT in Kite "
                    f"(Orders → Open) before acting.")
        if err:
            msg += f" Broker: {err[:160]}"
        self._wk_page("TMA2_KICKER_STUCK", msg, symbol=k["symbol"])

    def _wk_book(self, k: dict, exit_ts: int, px: float, reason: str) -> None:
        gross, charges, net = leg_net("BUY", float(k["entry"]), float(px),
                                      max(1, int(k["qty"]) // 65))
        if k.get("db_id") is not None:
            self.repo.close_leg(k["db_id"], exit_ts=int(exit_ts), exit_price=float(px),
                                exit_reason=reason, ambiguous=False, pnl=gross,
                                charges=charges, net_pnl=net)
        self.kick = None
        write_audit_log(f"[{self._sid}][KICKER][EXIT][{k['mode']}] {k['group_id']} {reason} "
                        f"{k['symbol']} {float(k['entry']):.2f} → {float(px):.2f} net={net:.0f}")
        try:
            notify_manual_exit({
                "strategy_id": self._sid, "mode": k["mode"].lower(), "symbol": k["symbol"],
                "side": k["side"], "entry_price": round(float(k["entry"]), 2),
                "exit_price": round(float(px), 2), "pnl": round(net, 2),
                "note": f"{reason} · weekend kicker"})
        except Exception:
            pass

    def _wk_kill(self, ts: int, chain) -> None:
        self.kick_pending = None
        k = self.kick
        if not k:
            return
        mts = ts // 60 * 60
        if k["mode"] != "LIVE":
            px = None
            try:
                px = chain.last_close_at_or_before(k["symbol"], mts) if chain is not None else None
            except Exception:
                px = None
            if px is None:
                px = float(k["entry"])
                write_audit_log(f"[{self._sid}][KICKER][KILL] {k['symbol']}: no price — booked at entry")
            self._wk_book(k, mts, float(px), "KILL")
            return
        self._wk_sell(k, mts, chain, "KILL")

    def _wk_adopt(self, rows: List[dict]) -> None:
        """Restart: the kicker's OPEN row (condition WK) is held again. No
        broker cross-check here — the driven sell reads the broker itself
        (already flat → booked at the broker fill, nothing sent)."""
        rows = sorted(rows, key=lambda r: int(r["id"]))
        r = rows[0]
        if len(rows) > 1:
            self._wk_page("TMA_MULTI_GROUP",
                          f"{self._sid}: {len(rows)} open weekend-kicker rows in tma2_trades — "
                          f"holding {r['tradingsymbol']}, review the rest manually",
                          symbol=str(r["tradingsymbol"]))
        self.kick = {"group_id": r["group_id"], "mode": str(r.get("mode") or "PAPER").upper(),
                     "symbol": r["tradingsymbol"], "token": r.get("token"),
                     "strike": r.get("strike"), "side": r.get("instrument_type"),
                     "trend_side": r.get("trend_side"), "expiry": r.get("expiry"),
                     "qty": int(r["qty"]), "entry": float(r["entry_price"]),
                     "entry_ts": int(r["entry_ts"]),
                     "entry_day": ist_day_start(int(r["entry_ts"])),
                     "order_id": r.get("entry_order_id"), "sell_min": None,
                     "db_id": r["id"], "exit_state": None}
        write_audit_log(f"[{self._sid}][KICKER][ADOPT] {r['group_id']} {r['tradingsymbol']} "
                        f"x{r['qty']} ({self.kick['mode']}) held again")
    # ── TMA2_WEEKEND_KICKER_20261214 END ──

'''

EDITS["backend/app/engine/tma2/tma2_trade_manager.py"] = [
    (
        '''# ── TMA_TG_NOTIFY ── best-effort trade notifications (never break trading)
''',
        '''try:   # ── TMA2_WEEKEND_KICKER_20261214 ── the backtest's parser + day test (parity)
    from app.backtest.tma.tma_v2_engine import (WK_COND, WK_REASON, is_friday,
                                                parse_weekend_kicker)
except ImportError:
    from tma_v2_engine import (WK_COND, WK_REASON, is_friday,  # type: ignore
                               parse_weekend_kicker)

# ── TMA_TG_NOTIFY ── best-effort trade notifications (never break trading)
''', 1),
    (
        '''        self._sold_gap_streak = 0
        self._gap_alerted = False
        self.diag = {"signals_taken": 0,''',
        '''        self._sold_gap_streak = 0
        self._gap_alerted = False
        # ── TMA2_WEEKEND_KICKER_20261214 ── the kicker's long (own row, own life)
        self.kick: Optional[Dict] = None
        self.kick_pending: Optional[dict] = None
        self._wk_chain = None
        self._wk_warned = None
        self._wk_err_day = None
        self.diag = {"signals_taken": 0,''', 1),
    (
        '''        mode = snap["mode"]
        lot = snap["lot_size"]
        sell_qty = snap["sell_lots"] * lot
''',
        '''        mode = snap["mode"]
        # ── TMA2_WEEKEND_KICKER_20261214 ── a LIVE kicker whose sale has not
        # finished: its contract is never traded from the other side meanwhile
        _k = self.kick
        if (mode == "LIVE" and _k and _k.get("mode") == "LIVE"
                and _k.get("symbol") in (sell_sym, hedge_sym)):
            self.diag["skipped_select"] += 1
            write_audit_log(f"[{self._sid}] signal dropped — {_k['symbol']} is still held by the "
                            f"weekend kicker (its sell has not filled)")
            record_alert("TMA2_KICKER_BLOCK",
                         f"{self._sid}: signal SKIPPED — {_k['symbol']} is still held by the weekend "
                         f"kicker, whose sell has not filled",
                         severity="warning", strategy_id=self._sid, mode="live")
            return
        lot = snap["lot_size"]
        sell_qty = snap["sell_lots"] * lot
''', 1),
    (
        '''        g = self.group
        if not g or g.get("mode") != "LIVE":
            return {}
        out: Dict[str, int] = {}
        sq = int((g.get("sell") or {}).get("qty") or 0)
''',
        '''        out: Dict[str, int] = {}
        _k = getattr(self, "kick", None)   # ── TMA2_WEEKEND_KICKER_20261214 ── the kicker's long
        if _k and _k.get("mode") == "LIVE":
            out[_k["symbol"]] = int(_k["qty"])
        g = self.group
        if not g or g.get("mode") != "LIVE":
            return out
        sq = int((g.get("sell") or {}).get("qty") or 0)
''', 1),
    (
        '''    def on_minute(self, ts: int, spot_candle: Optional[dict], chain,
                  xover_fn=None) -> None:
        """xover_fn(trend_side, after_ts)->ts|None is injected by the
''',
        '''    def on_minute(self, ts: int, spot_candle: Optional[dict], chain,
                  xover_fn=None) -> None:
        """── TMA2_WEEKEND_KICKER_20261214 ── the minute, in order: the weekend
        kicker's sale (so its contract is flat before any new entry), the
        spread's own minute (_on_minute_core — unchanged), then the kicker's
        staging / buy, which reads the spread as that minute left it."""
        if self.disabled:
            return
        self._wk_chain = chain
        self._wk_step("exit", ts, chain)
        self._on_minute_core(ts, spot_candle, chain, xover_fn=xover_fn)
        self._wk_step("entry", ts, chain)

    def _on_minute_core(self, ts: int, spot_candle: Optional[dict], chain,
                        xover_fn=None) -> None:
        """xover_fn(trend_side, after_ts)->ts|None is injected by the
''', 1),
    (
        '''        if not watch:
            return
        try:
            pos = self.executor.get_open_positions_or_none()
''',
        '''        _k = getattr(self, "kick", None)   # ── TMA2_WEEKEND_KICKER_20261214 ── its long is expected
        if _k and _k.get("mode") == "LIVE":
            if _k.get("exit_state"):
                watch.pop(_k["symbol"], None)
            else:
                watch[_k["symbol"]] = watch.get(_k["symbol"], 0) + int(_k["qty"])
        if not watch:
            return
        try:
            pos = self.executor.get_open_positions_or_none()
''', 1),
    (
        '''    # ── EOD safety net (cron + coordinator belt-and-braces) ──────────
''',
        _TM_BLOCK + '''    # ── EOD safety net (cron + coordinator belt-and-braces) ──────────
''', 1),
    (
        '''    def kill_close(self, ts: int) -> None:
        g = self.group
''',
        '''    def kill_close(self, ts: int) -> None:
        self._wk_step("kill", ts, self._wk_chain)   # ── TMA2_WEEKEND_KICKER_20261214 ── its long too
        g = self.group
''', 1),
    (
        '''        if not rows:
            return
        by_gid: Dict[str, List[dict]] = {}
''',
        '''        if not rows:
            return
        # ── TMA2_WEEKEND_KICKER_20261214 ── the kicker's own row is not a spread
        _wk = [r for r in rows if str(r.get("condition") or "") == WK_COND]
        if _wk:
            self._wk_adopt(_wk)
            rows = [r for r in rows if str(r.get("condition") or "") != WK_COND]
            if not rows:
                return
        by_gid: Dict[str, List[dict]] = {}
''', 1),
]

# ═════════════════════════════════════════════════════════════════════
# 4. selection loop — boot: adopt the kicker's row, subscribe its contract
# ═════════════════════════════════════════════════════════════════════
EDITS["backend/app/engine/tma2/tma2_selection_loop.py"] = [
    (
        '''    prior = [r for r in rows if int(r["entry_ts"]) < day_start]
    todays = [r for r in rows if int(r["entry_ts"]) >= day_start]
''',
        '''    # ── TMA2_WEEKEND_KICKER_20261214 ── the weekend kicker's own row (condition
    # WK) is a carry by design: adopted whatever the trade mode, never STALE
    _wk_rows = [r for r in rows if str(r.get("condition") or "") == "WK"]
    rows = [r for r in rows if str(r.get("condition") or "") != "WK"]
    prior = [r for r in rows if int(r["entry_ts"]) < day_start]
    todays = [r for r in rows if int(r["entry_ts"]) >= day_start]
''', 1),
    (
        '''    if adoptable:
        manager.adopt_rows(adoptable, kite=kite)
    if manager.disabled:
''',
        '''    if adoptable or _wk_rows:
        manager.adopt_rows(adoptable + _wk_rows, kite=kite)
    if manager.disabled:
        _k = getattr(manager, "kick", None)   # ── TMA2_WEEKEND_KICKER_20261214 ── nobody will sell it now
        if _k:
            write_audit_log(f"[TMA2][KICKER] manager disabled while the weekend kicker "
                            f"{_k.get('symbol')} x{_k.get('qty')} ({_k.get('mode')}) is open")
            if notify and str(_k.get("mode")) == "LIVE":
                try:
                    notify(f"TMA2 is disabled by reconciliation while the weekend kicker "
                           f"{_k.get('symbol')} x{_k.get('qty')} is open — SELL it manually in Kite.",
                           severity="error")
                except Exception:
                    pass
''', 1),
    (
        '''        _carry = [(_g.get(k) or {}).get("symbol") for k in ("sell", "hedge")]
''',
        '''        _carry = [(_g.get(k) or {}).get("symbol") for k in ("sell", "hedge")]
        _carry.append((getattr(manager, "kick", None) or {}).get("symbol"))   # ── TMA2_WEEKEND_KICKER_20261214 ──
''', 1),
]

# ═════════════════════════════════════════════════════════════════════
# 5. defaults
# ═════════════════════════════════════════════════════════════════════
EDITS["backend/app/config/strategy_loader.py"] = [
    (
        '''        "trend_rules": {"enabled": True, "weak_open_pct": 0.15,
                        "xover_hold_pct": 20, "expiry_strike_step": 1},
''',
        '''        "trend_rules": {"enabled": True, "weak_open_pct": 0.15,
                        "xover_hold_pct": 20, "expiry_strike_step": 1},
        # ── TMA2_WEEKEND_KICKER_20261214 ── weekend kicker (TD-216): on a Friday,
        # a spread entered that day, still open at 15:15 and not at a loss, gets
        # the other side's option priced <= premium_max bought at the 15:16
        # candle (same expiry, same quantity) and sold at the 09:20 candle of
        # the next session. ON by default since the release after v12.0.69; a
        # saved config whose trend rules are off keeps it OFF (load migration).
        # buy_time / sell_time are the study's values (not on the Settings page).
        "weekend_kicker": {"enabled": True, "premium_max": 120,
                           "buy_time": "15:16", "sell_time": "09:20"},
''', 1),
    (
        '''    if strategy_id == "TMA_V2" and isinstance(cfg, dict) and "trend_rules" not in cfg:
        merged["trend_rules"] = {**merged.get("trend_rules", {}), "enabled": False}
''',
        '''    if strategy_id == "TMA_V2" and isinstance(cfg, dict) and "trend_rules" not in cfg:
        merged["trend_rules"] = {**merged.get("trend_rules", {}), "enabled": False}

    # ── TMA2_WEEKEND_KICKER_20261214 ── the weekend kicker became a default in
    # the release after v12.0.69. It was studied on the trend-rule setup: a file
    # saved before it (no weekend_kicker key) gets it ON when its trend rules
    # are on, and OFF when they are off — a setup on its own values never
    # switches on a study add-on by itself. A saved switch is always followed.
    if strategy_id == "TMA_V2" and isinstance(cfg, dict) and "weekend_kicker" not in cfg \\
            and not (merged.get("trend_rules") or {}).get("enabled"):
        merged["weekend_kicker"] = {**merged.get("weekend_kicker", {}), "enabled": False}
''', 1),
]

# ═════════════════════════════════════════════════════════════════════
# 6. state API + kill switch
# ═════════════════════════════════════════════════════════════════════
EDITS["backend/app/api/tma2_state_routes.py"] = [
    (
        '''            p = getattr(m, "pending", None)
            if p:
''',
        '''            k = getattr(m, "kick", None)   # ── TMA2_WEEKEND_KICKER_20261214 ──
            if k:
                out["kicker"] = {x: k.get(x) for x in
                                 ("symbol", "qty", "entry", "mode", "side", "entry_ts", "group_id")}
            kp = getattr(m, "kick_pending", None)
            if kp:
                out["kicker_pending"] = {"symbol": kp.get("symbol"), "fill_ts": kp.get("fill_ts")}
            p = getattr(m, "pending", None)
            if p:
''', 1),
]

EDITS["backend/app/execution/kill_switch.py"] = [
    (
        '''    had = 1 if getattr(m, "group", None) else 0
    try:
        m.kill_close(int(time.time()))
    except Exception as ex:
        write_audit_log(f"[KILL][TMA_V2][MGR_ERR] {ex!r}")
        return {"closed": 0, "remaining": had,
                "detail": [f"kill_close ERROR {ex!r}"]}
    still = 1 if getattr(m, "group", None) else 0
    detail = []
    if still:
''',
        '''    # ── TMA2_WEEKEND_KICKER_20261214 ── the weekend kicker's long counts too
    had = (1 if getattr(m, "group", None) else 0) + (1 if getattr(m, "kick", None) else 0)
    try:
        m.kill_close(int(time.time()))
    except Exception as ex:
        write_audit_log(f"[KILL][TMA_V2][MGR_ERR] {ex!r}")
        return {"closed": 0, "remaining": had,
                "detail": [f"kill_close ERROR {ex!r}"]}
    _grp = 1 if getattr(m, "group", None) else 0
    _kick = 1 if getattr(m, "kick", None) else 0
    still = _grp + _kick
    detail = []
    if _kick:
        detail.append("weekend kicker still open — its sell is being retried; "
                      "retry KILL or sell it in Kite")
    if _grp:
''', 1),
]

# ═════════════════════════════════════════════════════════════════════
# 7. frontend
# ═════════════════════════════════════════════════════════════════════
_SET_HELP = ("On a Friday, when a spread sold that day is still open at 15:15 and not at a loss, the other side's "
             "option (a CE when a PE is sold, a PE when a CE is sold) priced at or under Prem ≤ ₹ is bought at the "
             "15:16 candle — same expiry, same quantity as the sold leg — and sold at the 09:20 candle of the next "
             "trading day, whatever the spread does meanwhile. No stop. The spread's margin is unchanged; the buy "
             "needs funds for the premium (up to about ₹7,800 a lot at ₹120). Positional mode only. On in a new setup since "
             "v12.0.70; a setup saved with the trend rules off keeps it off. Backtest 2020–26 at 10 lots: "
             "+₹17.7L on top of the spread (77 buys, 67 % winners); the two Fridays in the "
             "unseen Sep–Dec 2026 data both lost. Applies from the next Friday 15:15.")

EDITS["frontend/src/pages/Settings.jsx"] = [
    (
        '''  trend_rules: { enabled: true, weak_open_pct: 0.15, xover_hold_pct: 20, expiry_strike_step: 1 },   // ── TMA2_TREND_RULES_20261211 ──
''',
        '''  trend_rules: { enabled: true, weak_open_pct: 0.15, xover_hold_pct: 20, expiry_strike_step: 1 },   // ── TMA2_TREND_RULES_20261211 ──
  weekend_kicker: { enabled: true, premium_max: 120 },   // ── TMA2_WEEKEND_KICKER_20261214 ── (TD-216)
''', 1),
    (
        '''function tma2TrendRulesError(c) {''',
        '''// ── TMA2_WEEKEND_KICKER_20261214 ── Friday buy of the other side's option, sold next session (TD-216)
function tma2KickerError(c) {
  const k = c?.weekend_kicker || {};
  if (!k.enabled) return "";
  const p = Number(k.premium_max);
  if (!(p >= 1 && p <= 1000)) return "Prem ≤ ₹ must be 1–1000";
  return "";
}
function tma2TrendRulesError(c) {''', 1),
    (
        '''        trend_rules: { ...DEFAULT_TMA2_CONFIG.trend_rules, ...(d?.trend_rules || {}) },   // ── TMA2_TREND_RULES_20261211 ──
''',
        '''        trend_rules: { ...DEFAULT_TMA2_CONFIG.trend_rules, ...(d?.trend_rules || {}) },   // ── TMA2_TREND_RULES_20261211 ──
        weekend_kicker: { ...DEFAULT_TMA2_CONFIG.weekend_kicker, ...(d?.weekend_kicker || {}) },   // ── TMA2_WEEKEND_KICKER_20261214 ──
''', 1),
    (
        '''    if (tma2TrendRulesError(tma2Config)) { setTma2Status("error");''',
        '''    if (tma2TrendRulesError(tma2Config) || tma2KickerError(tma2Config)) { setTma2Status("error");''', 1),
    (
        '''                    </button>
                  </div>
                </Field>
              </Group>

              <Group title="Legs (sell = monitored · hedge = follows)">''',
        '''                    </button>
                  </div>
                </Field>
              </Group>

              {/* ── TMA2_WEEKEND_KICKER_20261214 ── weekend kicker (TD-216) */}
              <Group title="Weekend kicker">
                <Field label="Weekend kicker (Friday → next trading day)"
                  helper={"''' + _SET_HELP + '''"}
                  error={tma2KickerError(tma2Config) ? `${tma2KickerError(tma2Config)} — not saved` : ""}>
                  <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
                    <Select value={tma2Config.weekend_kicker?.enabled ? "ON" : "OFF"}
                      onChange={(e) => updateTMA2(["weekend_kicker", "enabled"], e.target.value === "ON")}
                      style={{ maxWidth: 90 }}>
                      <option value="OFF">Off</option>
                      <option value="ON">On</option>
                    </Select>
                    <span style={{ fontSize: 11, opacity: 0.75 }}>Prem ≤ ₹</span>
                    <Input type="number" min="1" step="5" value={tma2Config.weekend_kicker?.premium_max ?? 120}
                      disabled={!tma2Config.weekend_kicker?.enabled}
                      onChange={(e) => updateTMA2(["weekend_kicker", "premium_max"], Math.max(0, Number(e.target.value)))}
                      style={{ maxWidth: 80 }} />
                    {tma2Config.weekend_kicker?.enabled && tma2Config.trade_mode !== "POSITIONAL" && (
                      <span style={{ fontSize: 11, color: colors.text.muted }}>needs Positional mode — off while Intraday</span>
                    )}
                  </div>
                </Field>
              </Group>

              <Group title="Legs (sell = monitored · hedge = follows)">''', 1),
]

_BT_TITLE = ("SELL mode + POSITIONAL only. On a Friday, a spread entered that day, still open at 15:15 and not at a "
             "loss, gets the other side's option (CE when a PE is sold) priced at or under Prem ≤ ₹ bought at the "
             "15:16 candle — same expiry, same quantity — and sold at the 09:20 candle of the next session. "
             "No stop. Its rows carry condition WK, exit reason KICK_TIME. 2020-01…2026-08, 10 lots, cut losers: "
             "Net ₹90.5L / max DD ₹2.74L vs ₹72.8L / ₹2.90L. Diag: kick_bought, kick_skipped_loss, kick_no_strike, kick_nofill.")

EDITS["frontend/src/pages/Backtest.jsx"] = [
    (
        '''  const [tma2SessStart, setTma2SessStart] = useState(tma2Saved.sessStart ?? "09:15");
''',
        '''  const [tma2Kick, setTma2Kick] = useState({ enabled: true, premium_max: 120, ...(tma2Saved.kick || {}) });   // ── TMA2_WEEKEND_KICKER_20261214 ── (TD-216)
  const [tma2SessStart, setTma2SessStart] = useState(tma2Saved.sessStart ?? "09:15");
''', 1),
    (
        '''rules: tma2Rules, sessStart: tma2SessStart,''',
        '''rules: tma2Rules, kick: tma2Kick, sessStart: tma2SessStart,''', 1),
    (
        '''tma2MtmCut, tma2Rules, tma2SessStart,''',
        '''tma2MtmCut, tma2Rules, tma2Kick, tma2SessStart,''', 2),
    (
        '''        session_start: tma2SessStart,
        session_end: tma2SessEnd,
''',
        '''        // ── TMA2_WEEKEND_KICKER_20261214 ── key only when on (SELL + POSITIONAL): an off run keeps its original shape
        ...(tma2Kick.enabled && tma2Mode === "SELL" && tma2TradeMode === "POSITIONAL" ? { weekend_kicker: { enabled: true, premium_max: Number(tma2Kick.premium_max) || 0 } } : {}),
        session_start: tma2SessStart,
        session_end: tma2SessEnd,
''', 1),
    (
        '''                <div style={{ alignSelf: "flex-end", fontSize: 11, color: colors.text.tertiary, paddingBottom: 8, maxWidth: 440, lineHeight: 1.45 }}>
                  All OFF by default (original V2).''',
        '''                {/* ── TMA2_WEEKEND_KICKER_20261214 ── Friday buy of the other side, sold next session (TD-216) */}
                <Field label="Weekend kicker (Fri → next session)">
                  <div style={{ display: "flex", gap: 4, alignItems: "center" }}>
                    <select style={{ ...inputStyle, width: 70 }} value={tma2Kick.enabled ? "ON" : "OFF"} onChange={(e) => setTma2Kick({ ...tma2Kick, enabled: e.target.value === "ON" })}
                      title="''' + _BT_TITLE + '''">
                      <option value="OFF">OFF</option><option value="ON">ON</option>
                    </select>
                    <input type="number" step="5" min="1" style={{ ...inputStyle, width: 62 }} value={tma2Kick.premium_max} disabled={!tma2Kick.enabled} onChange={(e) => setTma2Kick({ ...tma2Kick, premium_max: Number(e.target.value) })} title="Prem ≤ ₹ — the kicker is the highest-priced option of the other side at or under this (study: 120)" />
                    {tma2Kick.enabled && (tma2Mode !== "SELL" || tma2TradeMode !== "POSITIONAL") && <span style={{ fontSize: 11, color: colors.text.tertiary }}>SELL + Positional only</span>}
                  </div>
                </Field>
                <div style={{ alignSelf: "flex-end", fontSize: 11, color: colors.text.tertiary, paddingBottom: 8, maxWidth: 440, lineHeight: 1.45 }}>
                  All OFF by default (original V2).''', 1),
]

EDITS["frontend/src/strategies/tma2/TMA2Panel.jsx"] = [
    (
        '''      {status.pending && (
        <div style={{ ...card, fontSize: 12, color: colors.text.tertiary }}>
          Entry pending fill at''',
        '''      {/* ── TMA2_WEEKEND_KICKER_20261214 ── the weekend kicker's long (TD-216) */}
      {status.kicker && (() => {
        const k = status.kicker;
        const kLtp = ltpMap?.[normalizeSymbol(k.symbol)] ?? null;
        const kPnl = kLtp != null ? (kLtp - k.entry) * (k.qty || 0) : null;
        return (
          <div style={{ ...card, fontSize: 12, display: "flex", gap: spacing.xl, alignItems: "baseline", flexWrap: "wrap" }}>
            <span style={label}>Weekend kicker</span>
            <b style={{ ...typography.mono, fontSize: 13 }}>{k.symbol}</b>
            <span style={{ fontSize: 10, fontWeight: 700, padding: "1px 6px", borderRadius: 4, background: colors.successBg, color: colors.success }}>
              LONG · qty {k.qty} · {k.mode}
            </span>
            <span style={{ color: colors.text.secondary }}>entry {k.entry != null ? Number(k.entry).toFixed(2) : "—"} · {fmtTs(k.entry_ts)}</span>
            <span style={{ color: colors.text.secondary }}>LTP {kLtp != null ? Number(kLtp).toFixed(2) : "—"}</span>
            <span style={pnlStyle(kPnl ?? 0)}>{kPnl != null ? fmtInr(kPnl) : "—"}</span>
            <span style={{ color: colors.text.tertiary }}>no stop · sold at 09:20 on the next trading day</span>
          </div>
        );
      })()}
      {status.kicker_pending && (
        <div style={{ ...card, fontSize: 12, color: colors.text.tertiary }}>
          Weekend kicker pending fill at {fmtTs(status.kicker_pending.fill_ts + 60)}: BUY {status.kicker_pending.symbol}
        </div>
      )}
      {status.pending && (
        <div style={{ ...card, fontSize: 12, color: colors.text.tertiary }}>
          Entry pending fill at''', 1),
    (
        '''      {open.length > 0 && !status.group && (
        <div style={{ ...card, fontSize: 12, borderColor: colors.loss }}>
          <b style={{ color: colors.loss }}>⚠ {open.length} open leg{open.length === 1 ? "" : "s"} on the book, but the manager holds no position</b>''',
        '''      {orphan.length > 0 && (
        <div style={{ ...card, fontSize: 12, borderColor: colors.loss }}>
          <b style={{ color: colors.loss }}>⚠ {orphan.length} open leg{orphan.length === 1 ? "" : "s"} on the book, but the manager holds no position</b>''', 1),
    (
        '''            {open.map((t) => `${t.direction === "SELL" ? "SHORT" : "HEDGE"} ${t.tradingsymbol}''',
        '''            {orphan.map((t) => `${t.condition === "WK" ? "KICKER" : t.direction === "SELL" ? "SHORT" : "HEDGE"} ${t.tradingsymbol}''', 1),
    (
        '''  const open = trades.filter((t) => t.status === "OPEN");
''',
        '''  const open = trades.filter((t) => t.status === "OPEN");
  // ── TMA2_WEEKEND_KICKER_20261214 ── open rows nobody holds: a spread leg with no group, a kicker row with no kicker
  const orphan = open.filter((t) => (t.condition === "WK" ? !status.kicker : !status.group));
''', 1),
]

# ═════════════════════════════════════════════════════════════════════
# 8. tests (new files, shipped beside this script's edits)
# ═════════════════════════════════════════════════════════════════════
NEW["backend/app/backtest/tma/test_tma2_weekend_kicker_bt.py"] = r'''# backend/app/backtest/tma/test_tma2_weekend_kicker_bt.py
# ── TMA2_WEEKEND_KICKER_20261214 ── (TD-216) Timberwolf's weekend kicker in
# the backtest: the parser and pure helpers in tma_v2_engine, then the runner
# on the synthetic corpus — off / absent is the run it always was, on adds
# only the kicker's own rows (condition WK), each one bought on a Friday at
# the 15:16 candle beside a spread entered that day and sold at the next
# session's 09:20 candle.
#   cd backend && PYTHONPATH=$PWD python3 app/backtest/tma/test_tma2_weekend_kicker_bt.py
import os, sys, tempfile
from datetime import date, datetime, timedelta, timezone
os.environ["HOME"] = tempfile.mkdtemp(prefix="tma2_wk_bt_")
BACKEND = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
sys.path.insert(0, BACKEND)
from app.backtest.tma import tma_v2_engine as V2                          # noqa: E402

OK, FAILS = [0], []
IST = timezone(timedelta(hours=5, minutes=30))


def check(n, c, d=""):
    if c:
        OK[0] += 1; print(f"  PASS  {n}")
    else:
        FAILS.append(n); print(f"  FAIL  {n}  [{str(d)[:300]}]")


ON = {"weekend_kicker": {"enabled": True, "premium_max": 120, "buy_time": "15:16", "sell_time": "09:20"}}
P = V2.parse_weekend_kicker

# TC-TMA2-0175 — config: off unless enabled, SELL and positional; times default to 15:16 / 09:20
check("TC-TMA2-0175 absent = off", P({})["on"] is False and P({})["error"] is None)
check("TC-TMA2-0175b disabled = off", P({"weekend_kicker": dict(ON["weekend_kicker"], enabled=False)})["on"] is False)
r = P(ON)
check("TC-TMA2-0175c enabled = cap 120, buy 15:16, sell 09:20",
      r == {"on": True, "cap": 120.0, "buy_min": 916, "sell_min": 560, "error": None}, r)
check("TC-TMA2-0175d BUY mode = off", P(ON, "BUY")["on"] is False)
check("TC-TMA2-0175e intraday = off", P(ON, "SELL", False)["on"] is False)
r = P({"weekend_kicker": {"enabled": True, "premium_max": 80}})
check("TC-TMA2-0175f times left out = the study's 15:16 / 09:20", r["on"] and r["buy_min"] == 916 and r["sell_min"] == 560, r)

# TC-TMA2-0176 — a value that cannot be used is an error, never a silent "off"
check("TC-TMA2-0176 cap 0 is an error", P({"weekend_kicker": {"enabled": True, "premium_max": 0}})["error"])
check("TC-TMA2-0176b unreadable time is an error",
      P({"weekend_kicker": {"enabled": True, "premium_max": 120, "buy_time": "x"}})["error"])
check("TC-TMA2-0176c buy time outside the session is an error",
      P({"weekend_kicker": {"enabled": True, "premium_max": 120, "buy_time": "15:45"}})["error"])
check("TC-TMA2-0176d an error leaves it off", P({"weekend_kicker": {"enabled": True, "premium_max": -5}})["on"] is False)


def ds(y, m, d):
    return int(datetime(y, m, d, tzinfo=IST).timestamp())


# TC-TMA2-0177 — Friday is told from the IST day start
check("TC-TMA2-0177 Fri 30 Oct 2026 is a Friday", V2.is_friday(ds(2026, 10, 30)))
check("TC-TMA2-0177b Thu and Mon are not", not V2.is_friday(ds(2026, 10, 29)) and not V2.is_friday(ds(2026, 11, 2)))
check("TC-TMA2-0177c every weekday of a week: only one Friday",
      [V2.is_friday(ds(2025, 3, 3) + i * 86400) for i in range(7)] == [False] * 4 + [True, False, False])

# TC-TMA2-0178 — "at a loss": the sold leg's last close before the selection candle is above its entry
KB = ds(2026, 10, 30) + 916 * 60
E = KB - 3600


def c(ts, cl):
    return {"ts": ts, "open": cl, "high": cl, "low": cl, "close": cl}


check("TC-TMA2-0178 last close before 15:15 above the entry = at a loss",
      V2.kicker_spread_in_loss([c(E, 100), c(KB - 120, 101)], E, 100.0, KB))
check("TC-TMA2-0178b at the entry price = not a loss", not V2.kicker_spread_in_loss([c(E, 100), c(KB - 120, 100)], E, 100.0, KB))
check("TC-TMA2-0178c the 15:15 and 15:16 candles are not read",
      not V2.kicker_spread_in_loss([c(KB - 180, 90), c(KB - 60, 150), c(KB, 150)], E, 100.0, KB))
check("TC-TMA2-0178d a candle before the entry is not read", not V2.kicker_spread_in_loss([c(E - 60, 150)], E, 100.0, KB))
check("TC-TMA2-0178e no candle = not a loss", not V2.kicker_spread_in_loss([], E, 100.0, KB))

# TC-TMA2-0179 — the sale: the candle at/before 09:20, else the session's first
T = ds(2026, 11, 2) + 560 * 60
check("TC-TMA2-0179 the 09:20 candle's close", V2.kicker_exit([(T - 120, 50.0), (T - 60, 52.0), (T, 55.0), (T + 60, 60.0)], T) == (T, 55.0))
check("TC-TMA2-0179b no 09:20 candle → the last one before it, stamped 09:20", V2.kicker_exit([(T - 180, 50.0), (T + 60, 60.0)], T) == (T, 50.0))
check("TC-TMA2-0179c nothing by 09:20 → the first candle after", V2.kicker_exit([(T + 300, 61.0), (T + 360, 62.0)], T) == (T + 300, 61.0))
check("TC-TMA2-0179d no candles → no sale", V2.kicker_exit([], T) is None)

# ── the runner on the synthetic corpus ──────────────────────────────────────
from app.backtest.replay.replay_synth import build                    # noqa: E402
from app.backtest.tma import backtest_tma_v2_runner as TR               # noqa: E402
from app.backtest.data.candle_source import CandleSource                # noqa: E402
from app.config.strategy_loader import load_strategy_config             # noqa: E402
from app.parity import parity_core as PC                                # noqa: E402

db = os.path.join(os.environ["HOME"], "corpus.db")
build(db, date(2025, 1, 1), date(2025, 3, 14))
CFG = PC.to_runner_config("TMA_V2", dict(load_strategy_config("TMA_V2")), date(2025, 2, 3))[0]
CFG = dict(CFG, trade_mode="POSITIONAL")
CFG.pop("weekend_kicker", None)


def run(**kw):
    return TR.run_tma_v2_backtest(db_path=db, strategy_id="TMA_V2", underlying="NIFTY", date_from=date(2025, 1, 20),
                                  date_to=date(2025, 3, 14), config_override=dict(CFG, **kw))


def key(ts):
    return sorted((t.symbol, t.direction, t.entry_ts, t.exit_ts, t.entry_price, t.exit_price, t.exit_reason, t.qty)
                  for t in ts)


base = run()
off = run(weekend_kicker={"enabled": False, "premium_max": 120})
check(f"TC-TMA2-0180 switched off = the run without the key ({len(base['trades'])} rows, summary too)",
      key(base["trades"]) == key(off["trades"]) and base["summary"] == off["summary"])
check("TC-TMA2-0180b an off run has no kicker diagnostics", "kick_bought" not in str(base.get("summary")))
bad = run(weekend_kicker={"enabled": True, "premium_max": 0})
check("TC-TMA2-0180c a cap of 0 aborts the run with the reason", bad.get("aborted") and "weekend kicker" in str(bad.get("reason")), bad.get("reason"))
intr = TR.run_tma_v2_backtest(db_path=db, strategy_id="TMA_V2", underlying="NIFTY", date_from=date(2025, 1, 20),
                              date_to=date(2025, 3, 14),
                              config_override=dict(CFG, trade_mode="INTRADAY", weekend_kicker=dict(ON["weekend_kicker"])))
check("TC-TMA2-0180d intraday: switched on changes nothing", not any(t.condition == "WK" for t in intr["trades"]))

CAP = 300.0                            # the synthetic chain's other side starts above ₹120
on = run(weekend_kicker={"enabled": True, "premium_max": CAP})
wk = [t for t in on["trades"] if t.condition == "WK"]
rest = [t for t in on["trades"] if t.condition != "WK"]
dg = on["summary"].get("diag_tma2") or {}
check("TC-TMA2-0181 on: the spread's own rows are unchanged, leg for leg", key(rest) == key(base["trades"]),
      (len(rest), len(base["trades"])))
check(f"TC-TMA2-0181b on: the kicker bought on some Fridays ({len(wk)}) and the count is reported",
      len(wk) > 0 and dg.get("kick_bought") == len(wk), (len(wk), {k: v for k, v in dg.items() if "kick" in k}))
src = CandleSource(db)


def day0(ts):
    return (ts + 19800) // 86400 * 86400 - 19800


ok_fri = ok_buy = ok_sell = ok_pair = 0
for t in wk:
    d0 = day0(t.entry_ts)
    ok_fri += V2.is_friday(d0) and t.direction == "BUY" and t.exit_reason == "KICK_TIME"
    kb = d0 + 916 * 60
    cb = next((x for x in src.candles_1m_for_symbol_day(t.symbol, d0) if x.ts == kb), None)
    ok_buy += cb is not None and abs(float(cb.close) - float(t.entry_price)) < 0.011 and t.entry_ts == kb
    nd = next((d0 + i * 86400 for i in range(1, 8) if src.candles_1m_for_symbol_day(t.symbol, d0 + i * 86400)), None)
    if nd is not None:
        cs = [x for x in src.candles_1m_for_symbol_day(t.symbol, nd) if x.ts <= nd + 560 * 60]
        ok_sell += bool(cs) and abs(float(cs[-1].close) - float(t.exit_price)) < 0.011 and t.exit_ts == nd + 560 * 60
    sold = [s for s in rest if s.direction == "SELL" and day0(s.entry_ts) == d0 and s.entry_ts < kb - 60
            and s.exit_ts >= kb and s.instrument_type != t.instrument_type and s.qty == t.qty and s.expiry == t.expiry]
    ok_pair += len(sold) == 1
n = len(wk)
check("TC-TMA2-0181c every kicker row is a Friday BUY that exits KICK_TIME", n > 0 and ok_fri == n, (ok_fri, n))
check("TC-TMA2-0181d bought at the 15:16 candle's close", n > 0 and ok_buy == n, (ok_buy, n))
check("TC-TMA2-0181e sold at the next session's 09:20 candle's close", n > 0 and ok_sell == n, (ok_sell, n))
check("TC-TMA2-0181f beside one spread entered that Friday and still open at 15:16: other side, same quantity, same expiry",
      n > 0 and ok_pair == n, (ok_pair, n))
fri_open = [s for s in rest if s.direction == "SELL" and V2.is_friday(day0(s.entry_ts))
            and s.entry_ts < day0(s.entry_ts) + 915 * 60 and s.exit_ts >= day0(s.entry_ts) + 916 * 60
            and s.expiry != datetime.fromtimestamp(s.entry_ts, IST).date().isoformat()]
check("TC-TMA2-0181g every such Friday spread is either kicked, at a loss, without a strike under the cap, or without a fill candle",
      len(fri_open) == len(wk) + sum(int(dg.get(k) or 0) for k in ("kick_skipped_loss", "kick_no_strike", "kick_nofill")),
      (len(fri_open), len(wk), {k: v for k, v in dg.items() if "kick" in k}))
low = run(weekend_kicker={"enabled": True, "premium_max": 1})
dl = low["summary"].get("diag_tma2") or {}
check("TC-TMA2-0181h nothing at or under the cap: no kicker row, counted as no strike",
      not any(t.condition == "WK" for t in low["trades"]) and int(dl.get("kick_no_strike") or 0) >= 1
      and key(low["trades"]) == key(base["trades"]), {k: v for k, v in dl.items() if "kick" in k})

print(f"\n{OK[0]} passed, {len(FAILS)} failed")
if FAILS:
    sys.exit(1)
print("ALL TMA2 WEEKEND-KICKER BACKTEST CHECKS PASSED")
'''

NEW["backend/app/engine/tma2/test_tma2_weekend_kicker_live.py"] = r'''# backend/app/engine/tma2/test_tma2_weekend_kicker_live.py
#
# ── TMA2_WEEKEND_KICKER_20261214 ── (TD-216) Timberwolf's weekend kicker live,
# through the manager's public API (signal → fill → minute by minute) over the
# testkit's Kite-shaped fake broker: staged on the Friday 15:15 candle, bought
# on the 15:16 candle, sold on the next session's 09:20 candle; when it is NOT
# bought; LIVE orders, a refused buy, a sell that does not fill; restart
# adoption; KILL; and the default (on in a new setup, off beside trend rules
# that are off).
# Run standalone:  python3 test_tma2_weekend_kicker_live.py
from __future__ import annotations

import json
import sqlite3
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from app.config import strategy_loader as SL                     # noqa: E402
from app.engine.tma2 import tma2_trade_manager as TM             # noqa: E402
from app.engine.tma2.tma2_common import TMA2Repo                 # noqa: E402
from app.execution import broker_truth as BT                     # noqa: E402
from app.execution.execution_router import ExecutionRouter       # noqa: E402
from app.execution.testkit_fake_kite import FakeKite, isolate    # noqa: E402

FAILS = []
SELL, HEDGE = "NIFTY26NOV22400CE", "NIFTY26NOV23200CE"
CE_CHAIN = {"NIFTY26NOV22300CE": 210.0, SELL: 160.0, "NIFTY26NOV23000CE": 20.0, HEDGE: 4.5}
KICK, KICK_LOW = "NIFTY26NOV22000PE", "NIFTY26NOV21900PE"
PE_CHAIN = {"NIFTY26NOV22600PE": 150.0, KICK: 110.0, KICK_LOW: 90.0, "NIFTY26NOV21800PE": 4.0}
WK = {"enabled": True, "premium_max": 120, "buy_time": "15:16", "sell_time": "09:20"}
THU, FRI, MON = (10, 29), (10, 30), (11, 2)          # 2026: Thu 29 Oct, Fri 30 Oct, Mon 2 Nov
EXPIRY = "2026-11-03"
ALERTS = []


def check(name, cond, detail=""):
    print(f"[{'ok  ' if cond else 'MISS'}] {name}" + (f" — {detail}" if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


def ist(day, hh, mm):
    return int(datetime(2026, day[0], day[1], hh, mm, tzinfo=timezone.utc).timestamp()) - 19800


class Chain:
    def __init__(self, kite, expiry=EXPIRY):
        self.k, self.expiry, self.gone = kite, expiry, set()

    def symbols(self, side):
        return [s for s in self.k.px if s.endswith(side)]

    def candle(self, sym, ts):
        p = None if sym in self.gone else self.k.px.get(sym)
        return None if p is None else {"ts": ts, "open": p, "high": p, "low": p, "close": p}

    def meta(self, sym):
        return {"token": hash(sym) % 100000, "strike": int(sym[10:15]), "expiry": self.expiry}

    def last_close_at_or_before(self, sym, ts, *a):
        return None if sym in self.gone else self.k.px.get(sym)


CFG = {}
_LOAD_UNCACHED = SL._load_strategy_config_ex_uncached   # setup() stubs the cached loader


def setup(mode="PAPER", wk=WK, trade_mode="POSITIONAL", repo=None):
    isolate()
    ALERTS.clear()
    TM.record_alert = lambda code, msg="", **k: ALERTS.append((code, msg))
    TM.notify_critical = lambda d: ALERTS.append(("CRIT", d.get("message")))
    for fn in ("notify_trade_entry", "notify_tp_exit", "notify_sl_exit", "notify_manual_exit"):
        setattr(TM, fn, lambda d: None)
    TM.write_audit_log = lambda m: None
    BT.LEDGER.clear()
    CFG.clear()
    CFG.update({"s1": {"main": {"premium_max": 170, "lots": 1, "sl_pct": 30, "tp_pct": 5,
                                "sl_unit": "PCT", "tp_unit": "ABS"},
                       "hedge": {"premium_max": 5, "lots": 1}, "max_trades_per_day": 0},
                "trade_mode": trade_mode, "trade_execution_mode": mode, "exit_time": "15:15",
                "session_end": "15:10", "margin_guard": False,
                "trend_rules": {"enabled": False}})
    if wk is not None:
        CFG["weekend_kicker"] = dict(wk)
    SL.load_strategy_config_ex = lambda sid: (CFG, False)
    kite = FakeKite({**CE_CHAIN, **PE_CHAIN})
    m = TM.TMA2TradeManager({}, repo or TMA2Repo(db_path=tempfile.mktemp(suffix=".db")),
                            executor=ExecutionRouter(kite))
    m._sleep, m._clock = kite.clock.sleep, kite.clock
    return m, kite, Chain(kite)


def enter(m, ch, day=FRI, at=(14, 0)):
    """A bearish signal: sells the CE (₹160) + its hedge; the kicker side is PE."""
    t = ist(day, *at)
    m.on_signal({"ts": t, "side": "PE", "cond": "E1", "spot": 24100.0, "day_open": 24000.0}, ch)
    m.on_minute(t, None, ch)
    return t


def rows(m, where="1=1"):
    with sqlite3.connect(m.repo.db_path) as c:
        c.row_factory = sqlite3.Row
        return [dict(r) for r in c.execute(f"SELECT * FROM tma2_trades WHERE {where} ORDER BY id")]


def to_buy(m, ch, day=FRI):
    m.on_minute(ist(day, 15, 15), None, ch)
    m.on_minute(ist(day, 15, 16), None, ch)


# ── PAPER: stage 15:15, buy 15:16, sell Monday 09:20 ───────────────────
def t_paper_flow():
    m, k, ch = setup()
    enter(m, ch)
    check("setup: PAPER spread open at ₹160 (sold CE)", m.group is not None and m.group["sell"]["symbol"] == SELL)
    m.on_minute(ist(FRI, 15, 14), None, ch)
    check("TC-TMA2-0182 nothing is staged before the 15:15 candle", m.kick_pending is None and m.kick is None)
    m.on_minute(ist(FRI, 15, 15), None, ch)
    p = m.kick_pending
    check("TC-TMA2-0182b 15:15 candle: the other side's highest option ≤ ₹120 is staged (PE ₹110, not ₹150 / ₹90)",
          p is not None and p["symbol"] == KICK and p["side"] == "PE" and p["qty"] == 65 and m.kick is None, repr(p))
    k.px[KICK] = 112.0
    m.on_minute(ist(FRI, 15, 16), None, ch)
    kk = m.kick
    r = rows(m, "condition='WK'")
    check("TC-TMA2-0183 15:16 candle: bought at that candle's close, same quantity as the sold leg",
          kk is not None and kk["symbol"] == KICK and kk["entry"] == 112.0 and kk["qty"] == 65
          and m.kick_pending is None, repr(kk))
    check("TC-TMA2-0183b its own row: BUY, condition WK, PAPER, own group id, the spread's expiry, no stop / target",
          len(r) == 1 and r[0]["direction"] == "BUY" and r[0]["mode"] == "PAPER" and r[0]["status"] == "OPEN"
          and r[0]["group_id"].startswith("TMAK-") and r[0]["group_id"] != m.group["group_id"]
          and r[0]["expiry"] == EXPIRY and r[0]["sl"] is None and r[0]["tp"] is None
          and r[0]["entry_ts"] == ist(FRI, 15, 16), repr(r))
    check("TC-TMA2-0183c the spread is untouched", m.group is not None and len(rows(m, "status='OPEN'")) == 3)
    m.on_minute(ist(FRI, 15, 20), None, ch)
    m.on_minute(ist(MON, 9, 15), None, ch)
    m.on_minute(ist(MON, 9, 19), None, ch)
    check("TC-TMA2-0184 held over the weekend and through Monday 09:19", m.kick is not None)
    k.px[KICK] = 140.0
    m.on_minute(ist(MON, 9, 20), None, ch)
    r = rows(m, "condition='WK'")[0]
    check("TC-TMA2-0184b Monday 09:20 candle: sold at its close, reason KICK_TIME, P&L booked",
          m.kick is None and r["status"] == "CLOSED" and r["exit_price"] == 140.0 and r["exit_reason"] == "KICK_TIME"
          and r["exit_ts"] == ist(MON, 9, 20) and abs(r["pnl"] - (140.0 - 112.0) * 65) < 0.01 and r["net_pnl"] < r["pnl"],
          repr(r))
    check("TC-TMA2-0184c the spread is still open — the kicker's sale does not close it",
          m.group is not None and len(rows(m, "status='OPEN'")) == 2)
    m.on_minute(ist(MON, 9, 21), None, ch)
    check("TC-TMA2-0184d sold once", len(rows(m, "condition='WK'")) == 1 and m.kick is None)


def t_spread_exit_does_not_take_kicker():
    m, k, ch = setup()
    enter(m, ch)
    m.on_minute(ist(FRI, 15, 15), None, ch)
    k.px[SELL] = 230.0                                   # the stop (30 %) fires on the 15:16 candle
    m.on_minute(ist(FRI, 15, 16), None, ch)
    check("TC-TMA2-0185 spread stops out on the 15:16 candle: the staged kicker is still bought (as the backtest)",
          m.group is None and m.kick is not None and m.kick["symbol"] == KICK)
    m.on_minute(ist(MON, 9, 20), None, ch)
    check("TC-TMA2-0185b …and is sold on Monday 09:20 with no spread open", m.kick is None
          and rows(m, "condition='WK'")[0]["status"] == "CLOSED")


# ── when it is NOT bought ─────────────────────────────────────────────
def _none(name, **kw):
    day = kw.pop("day", FRI)
    pre = kw.pop("pre", None)
    m, k, ch = setup(**kw)
    enter(m, ch, day=day)
    if pre:
        pre(m, k, ch)
    to_buy(m, ch, day=day)
    check(name, m.kick is None and m.kick_pending is None and not rows(m, "condition='WK'"), repr(m.kick))
    return m


def t_not_bought():
    _none("TC-TMA2-0186 Thursday: no kicker", day=THU)
    _none("TC-TMA2-0186b switched off: no kicker", wk=dict(WK, enabled=False))
    _none("TC-TMA2-0186c no weekend_kicker key in the config: no kicker", wk=None)
    m = _none("TC-TMA2-0187 the spread is at a loss before 15:15 (₹165 > entry ₹160): no kicker",
              pre=lambda m, k, ch: k.px.__setitem__(SELL, 165.0))
    check("TC-TMA2-0187b …and it is counted", m.diag.get("kick_skipped_loss") == 1, str(m.diag))
    m = _none("TC-TMA2-0188 nothing on the other side at or under the cap (cap ₹3): no kicker", wk=dict(WK, premium_max=3))
    check("TC-TMA2-0188b …and it is counted", m.diag.get("kick_no_strike") == 1, str(m.diag))
    _none("TC-TMA2-0189 mode switched to OFF before 15:15: no new entry, no kicker",
          pre=lambda m, k, ch: CFG.__setitem__("trade_execution_mode", "OFF"))
    _none("TC-TMA2-0189b intraday: the spread closes at 15:15, no kicker", trade_mode="INTRADAY")
    _none("TC-TMA2-0189c a cap that cannot be used (0) leaves it off", wk=dict(WK, premium_max=0))

    m, k, ch = setup()
    enter(m, ch, day=THU)                                 # carried into Friday
    m.on_minute(ist(FRI, 9, 16), None, ch)
    to_buy(m, ch)
    check("TC-TMA2-0190 a spread carried in from Thursday gets no kicker on Friday",
          m.group is not None and m.kick is None and m.kick_pending is None)

    m, k, ch = setup()
    enter(m, ch)
    m.on_minute(ist(FRI, 15, 15), None, ch)
    ch.gone.add(KICK)                                     # no 15:16 candle for the staged contract
    m.on_minute(ist(FRI, 15, 16), None, ch)
    check("TC-TMA2-0190b no fill candle at 15:16: not bought (as the backtest)",
          m.kick is None and m.kick_pending is None and m.diag.get("kick_nofill") == 1)

    m, k, ch = setup()
    SL.load_strategy_config_ex = lambda sid: (CFG, False)
    enter(m, ch)
    SL.load_strategy_config_ex = lambda sid: (None, True)  # degraded read at 15:15
    to_buy(m, ch)
    check("TC-TMA2-0190c a degraded config read at 15:15: nothing new is bought", m.kick is None and m.kick_pending is None)


# ── LIVE ──────────────────────────────────────────────────────────────
def t_live_flow():
    m, k, ch = setup(mode="LIVE")
    enter(m, ch)
    check("setup: LIVE spread open (short CE, long hedge)",
          m.group is not None and m.group["mode"] == "LIVE" and k.net.get(SELL) == -65 and k.net.get(HEDGE) == 65)
    to_buy(m, ch)
    kk = m.kick
    check("TC-TMA2-0191 LIVE: one real BUY order, the fill tracked, a LIVE row",
          kk is not None and kk["mode"] == "LIVE" and k.net.get(KICK) == 65 and kk["order_id"]
          and k.kinds(KICK) == [("BUY", KICK)] and rows(m, "condition='WK'")[0]["mode"] == "LIVE", repr(kk))
    check("TC-TMA2-0191b the ledger shows the kicker's long beside the spread",
          m._ledger_view() == {KICK: 65, SELL: -65, HEDGE: 65}, repr(m._ledger_view()))
    m.on_minute(ist(MON, 9, 19), None, ch)
    k.px[KICK] = 131.0
    m.on_minute(ist(MON, 9, 20), None, ch)
    r = rows(m, "condition='WK'")[0]
    check("TC-TMA2-0192 LIVE: Monday 09:20 one SELL order, flat at the broker, booked at the broker fill",
          m.kick is None and k.net.get(KICK) == 0 and k.kinds(KICK) == [("BUY", KICK), ("SELL", KICK)]
          and r["status"] == "CLOSED" and r["exit_reason"] == "KICK_TIME" and r["exit_price"] == 131.0, repr(r))
    check("TC-TMA2-0192b the spread's legs are untouched by the kicker's sale",
          m.group is not None and k.net.get(SELL) == -65 and k.net.get(HEDGE) == 65)


def t_live_buy_refused():
    m, k, ch = setup(mode="LIVE")
    enter(m, ch)
    m.on_minute(ist(FRI, 15, 15), None, ch)
    k.reject[KICK] = "Insufficient funds"
    m.on_minute(ist(FRI, 15, 16), None, ch)
    check("TC-TMA2-0193 LIVE: a refused buy leaves nothing open, no row, and says so",
          m.kick is None and not k.net.get(KICK) and not rows(m, "condition='WK'")
          and any(c == "TMA2_KICKER_FAIL" for c, _ in ALERTS), repr(ALERTS))
    check("TC-TMA2-0193b …and the spread is unaffected", m.group is not None and k.net.get(SELL) == -65)
    m, k, ch = setup(mode="LIVE")
    enter(m, ch)
    m.on_minute(ist(FRI, 15, 15), None, ch)
    k.place_raises[KICK] = "relay down"
    m.on_minute(ist(FRI, 15, 16), None, ch)
    check("TC-TMA2-0193c LIVE: a buy the broker call throws on is not tracked and never reaches the spread's minute",
          m.kick is None and m.group is not None and not rows(m, "condition='WK'"))


def t_live_sell_stuck():
    m, k, ch = setup(mode="LIVE")
    enter(m, ch)
    to_buy(m, ch)
    k.reject[KICK] = "RMS: blocked"
    m.on_minute(ist(MON, 9, 20), None, ch)
    check("TC-TMA2-0194 LIVE: a sell that does not fill books nothing, keeps the long, pages once",
          m.kick is not None and k.net.get(KICK) == 65 and rows(m, "condition='WK'")[0]["status"] == "OPEN"
          and sum(1 for c, _ in ALERTS if c == "TMA2_KICKER_STUCK") == 1, repr(ALERTS))
    k.reject.pop(KICK)
    m.on_minute(ist(MON, 9, 21), None, ch)
    r = rows(m, "condition='WK'")[0]
    check("TC-TMA2-0194b …retried the next minute and sold",
          m.kick is None and k.net.get(KICK) == 0 and r["status"] == "CLOSED" and r["exit_ts"] == ist(MON, 9, 21), repr(r))


def t_live_already_flat():
    m, k, ch = setup(mode="LIVE")
    enter(m, ch)
    to_buy(m, ch)
    k.place_market_sell(KICK, 65)                         # sold by hand in Kite before 09:20
    n = len(k.orders)
    m.on_minute(ist(MON, 9, 20), None, ch)
    check("TC-TMA2-0195 LIVE: already sold by hand — no second sell, the row is closed",
          m.kick is None and len(k.orders) == n and k.net.get(KICK) == 0
          and rows(m, "condition='WK'")[0]["status"] == "CLOSED")


def t_same_contract_block():
    m, k, ch = setup(mode="LIVE")
    m.kick = {"group_id": "TMAK-X", "mode": "LIVE", "symbol": SELL, "qty": 65, "entry": 100.0,
              "entry_ts": ist(FRI, 15, 16), "entry_day": TM.ist_day_start(ist(FRI, 15, 16)),
              "side": "CE", "db_id": None, "exit_state": {"working": {}}, "sell_min": 15 * 60 + 29}
    t = ist(MON, 9, 25)
    m.on_signal({"ts": t, "side": "PE", "cond": "E1", "spot": 24100.0, "day_open": 24000.0}, ch)
    m._complete_pending(ch)
    check("TC-TMA2-0196 LIVE: a signal that would sell the contract a stuck kicker still holds is dropped and alerted",
          m.group is None and not k.orders and any(c == "TMA2_KICKER_BLOCK" for c, _ in ALERTS), repr(ALERTS))


# ── restart, KILL ─────────────────────────────────────────────────────
def t_adopt_and_kill():
    m, k, ch = setup()
    enter(m, ch)
    to_buy(m, ch)
    repo = m.repo
    m2, k2, ch2 = setup(repo=repo)
    m2.adopt_rows(repo.open_legs())
    check("TC-TMA2-0197 restart: the kicker's row is held again and the spread is adopted beside it",
          m2.kick is not None and m2.kick["symbol"] == KICK and m2.kick["qty"] == 65
          and m2.group is not None and m2.group["sell"]["symbol"] == SELL, repr(m2.kick))
    k2.px[KICK] = 95.0
    m2.on_minute(ist(MON, 9, 20), None, ch2)
    r = rows(m2, "condition='WK'")[0]
    check("TC-TMA2-0197b …and sold on Monday 09:20 after the restart",
          m2.kick is None and r["status"] == "CLOSED" and r["exit_price"] == 95.0 and r["pnl"] < 0, repr(r))

    m3, k3, ch3 = setup(repo=TMA2Repo(db_path=tempfile.mktemp(suffix=".db")))
    enter(m3, ch3)
    to_buy(m3, ch3)
    only = [r for r in m3.repo.open_legs() if r["condition"] == "WK"]
    m4, k4, ch4 = setup(repo=m3.repo)
    m4.adopt_rows(only)
    check("TC-TMA2-0197c a kicker row alone (the spread already closed) is held with no spread",
          m4.kick is not None and m4.group is None)

    m, k, ch = setup()
    enter(m, ch)
    to_buy(m, ch)
    m.kill_close(ist(FRI, 15, 20))
    r = rows(m, "condition='WK'")[0]
    check("TC-TMA2-0198 KILL closes the kicker with the spread (reason KILL)",
          m.kick is None and m.group is None and r["status"] == "CLOSED" and r["exit_reason"] == "KILL", repr(r))
    m, k, ch = setup(mode="LIVE")
    enter(m, ch)
    to_buy(m, ch)
    m.kill_close(ist(FRI, 15, 20))
    check("TC-TMA2-0198b KILL, LIVE: the kicker's long is sold at the broker too",
          m.kick is None and k.net.get(KICK) == 0 and k.net.get(SELL) == 0 and k.net.get(HEDGE) == 0, repr(k.net))


# ── defaults ──────────────────────────────────────────────────────────
def t_defaults():
    isolate()
    d = Path(tempfile.mkdtemp(prefix="tma2_wk_defaults_"))
    path = d / "TMA_V2.json"
    orig_path = SL._get_strategy_path
    SL._get_strategy_path = lambda sid: path
    try:
        cfg, deg = _LOAD_UNCACHED("TMA_V2")
        check("TC-TMA2-0199 new setup: weekend kicker on, Prem ≤ ₹120, buy 15:16, sell 09:20",
              not deg and cfg["weekend_kicker"] == WK, repr(cfg.get("weekend_kicker")))
        own = {"trade_execution_mode": "LIVE", "trade_mode": "POSITIONAL",
               "trend_rules": {"enabled": True, "weak_open_pct": 0.15, "xover_hold_pct": 20, "expiry_strike_step": 1},
               "s1": {"main": {"premium_max": 200, "lots": 1, "sl_pct": 12, "tp_pct": 5, "sl_unit": "PCT", "tp_unit": "ABS"},
                      "hedge": {"premium_max": 3, "lots": 1}, "max_trades_per_day": 0}}
        path.write_text(json.dumps(own))
        c2, _ = _LOAD_UNCACHED("TMA_V2")
        check("TC-TMA2-0199b a setup saved with the trend rules on gets the kicker on (its own lots and mode kept)",
              c2["weekend_kicker"]["enabled"] is True and c2["weekend_kicker"]["premium_max"] == 120
              and c2["s1"]["main"]["lots"] == 1 and c2["trade_execution_mode"] == "LIVE", repr(c2.get("weekend_kicker")))
        path.write_text(json.dumps({**own, "trend_rules": {**own["trend_rules"], "enabled": False}}))
        c3, _ = _LOAD_UNCACHED("TMA_V2")
        no_rules = dict(own)
        no_rules.pop("trend_rules")
        path.write_text(json.dumps(no_rules))
        c4, _ = _LOAD_UNCACHED("TMA_V2")
        check("TC-TMA2-0200 a setup saved with the trend rules off (or from before them) keeps the kicker off",
              c3["weekend_kicker"]["enabled"] is False and c4["weekend_kicker"]["enabled"] is False,
              repr((c3.get("weekend_kicker"), c4.get("weekend_kicker"))))
        path.write_text(json.dumps({**own, "weekend_kicker": {"enabled": False, "premium_max": 80}}))
        c5, _ = _LOAD_UNCACHED("TMA_V2")
        path.write_text(json.dumps({**no_rules, "weekend_kicker": {"enabled": True, "premium_max": 80}}))
        c6, _ = _LOAD_UNCACHED("TMA_V2")
        check("TC-TMA2-0200b a saved kicker switch is followed either way, with its own cap",
              c5["weekend_kicker"]["enabled"] is False and c5["weekend_kicker"]["premium_max"] == 80
              and c6["weekend_kicker"]["enabled"] is True and c6["weekend_kicker"]["premium_max"] == 80
              and c6["weekend_kicker"]["sell_time"] == "09:20")
    finally:
        SL._get_strategy_path = orig_path


if __name__ == "__main__":
    t_defaults()
    t_paper_flow()
    t_spread_exit_does_not_take_kicker()
    t_not_bought()
    t_live_flow()
    t_live_buy_refused()
    t_live_sell_stuck()
    t_live_already_flat()
    t_same_contract_block()
    t_adopt_and_kill()
    print(f"\n{len(FAILS)} failed" if FAILS else "\nall passed")
    sys.exit(1 if FAILS else 0)
'''


# ─────────────────────────────────────────────────────────────────────
def targets():
    out = []
    for rel in list(EDITS) + list(NEW):
        out.append((rel, os.path.join(repo, rel), False))
        for a, b in BUILD_COPIES.items():
            if rel.startswith(a) and os.path.isdir(os.path.join(repo, b)):
                out.append((rel, os.path.join(repo, b + rel[len(a):]), True))
    return out


def apply_edits(rel, text):
    for old, new, cnt in EDITS[rel]:
        n = text.count(old)
        if n != cnt:
            return None, f"expected {cnt} match(es), found {n}: {old.strip().splitlines()[0][:90]!r}"
        text = text.replace(old, new)
    return text, None


# ── rollback ──────────────────────────────────────────────────────────
if "--rollback" in args:
    n = 0
    for rel, p, _b in targets():
        bak = p + ".bak-" + FENCE
        if rel in NEW:
            if os.path.exists(p) and FENCE in open(p, encoding="utf-8").read():
                os.remove(p)
                n += 1
        elif os.path.exists(bak):
            shutil.copy2(bak, p)
            os.remove(bak)
            n += 1
    say(f"rolled back {n} file(s)")
    sys.exit(0)

# ── 1. parent fence ───────────────────────────────────────────────────
_lp = os.path.join(repo, "backend", "app", "config", "strategy_loader.py")
if PARENT not in open(_lp, encoding="utf-8").read():
    die(f"strategy_loader.py lacks {PARENT} — the Timberwolf trend-rule defaults (v12.0.62) must be applied first")

# ── 2. git status: an uncommitted change on a target is a stop sign ──
try:
    st = subprocess.run(["git", "status", "--porcelain", "--"] + list(EDITS) + list(NEW), cwd=repo,
                        capture_output=True, text=True, timeout=60).stdout
except Exception:
    st = ""
dirty = [l for l in st.splitlines() if l.strip() and not l.endswith(".bak-" + FENCE)]
if dirty and "--force" not in args:
    die("uncommitted changes on a target (commit or stash first, or --force):\n  " + "\n  ".join(dirty))

# ── 3. plan: every edit must match before anything is written ─────────
plan, skipped, done = [], [], []
for rel, p, build in targets():
    if rel in NEW:
        if os.path.exists(p):
            cur = open(p, encoding="utf-8").read()
            if FENCE in cur:
                done.append(os.path.relpath(p, repo))
                continue
            die(f"{rel} already exists and is not this script's file")
        if not os.path.isdir(os.path.dirname(p)):
            if build:
                skipped.append(os.path.relpath(p, repo))
                continue
            die(f"missing folder for {rel}")
        plan.append((rel, p, None, NEW[rel], build))
        continue
    if not os.path.exists(p):
        if build:
            skipped.append(os.path.relpath(p, repo))
            continue
        die(f"missing target {rel}")
    cur = open(p, encoding="utf-8").read()
    if FENCE in cur:
        done.append(os.path.relpath(p, repo))
        continue
    new, err = apply_edits(rel, cur)
    if new is None:
        if build:
            skipped.append(f"{os.path.relpath(p, repo)} ({err})")
            continue
        die(f"{rel}: {err}")
    plan.append((rel, p, cur, new, build))
for rel, p, cur, new, build in plan:
    if rel.endswith(".py"):
        try:
            compile(new, rel, "exec")
        except SyntaxError as e:
            die(f"{rel} would not compile after the edit: {e}")
for d in done:
    say(f"  already applied: {d}")
if not plan:
    say(f"✓ {FENCE} already applied everywhere — nothing to do")
    sys.exit(0)

# ── 4. write, all or nothing ──────────────────────────────────────────
written = []


def restore():
    for p, old in reversed(written):
        try:
            if old is None:
                if os.path.exists(p):
                    os.remove(p)
                continue
            open(p, "w", encoding="utf-8").write(old)
            bak = p + ".bak-" + FENCE
            if os.path.exists(bak):
                os.remove(bak)
        except Exception as e:
            say(f"  !! could not restore {p}: {e}")


try:
    for rel, p, cur, new, build in plan:
        if cur is not None:
            open(p + ".bak-" + FENCE, "w", encoding="utf-8").write(cur)
        t = p + ".tmp-" + FENCE
        open(t, "w", encoding="utf-8").write(new)
        os.replace(t, p)
        written.append((p, cur))
        say(f"  {'wrote' if cur is not None else 'created'} {os.path.relpath(p, repo)}{'  (build copy)' if build else ''}")
except Exception as e:
    restore()
    die(f"write failed ({e!r}) — everything restored")
for s_ in skipped:
    say(f"  skipped stale build copy {s_} (the next build re-syncs it)")

# ── 5. tests (throw-away HOME: a suite never sees ~/.scalp-app) ─────────
backend = os.path.join(repo, "backend")
py = next((c for c in (os.path.join(backend, "venv", "bin", "python"), os.path.join(backend, ".venv", "bin", "python"),
                       os.path.join(repo, "venv", "bin", "python"), os.path.join(repo, ".venv", "bin", "python"))
           if os.path.exists(c)), sys.executable)
if "--skip-tests" in args:
    say("tests skipped (--skip-tests)")
else:
    say(f"running tests with {py}")
    env = dict(os.environ, PYTHONPATH=backend, SCALP_TEST_MODE="1")
    env["HOME"] = tempfile.mkdtemp(prefix="tma2_wk_home_")
    env["TMPDIR"] = env["HOME"]
    failed, envmiss = [], []
    for t in TESTS:
        if not os.path.exists(os.path.join(backend, t)):
            continue
        try:
            r = subprocess.run([py, t], cwd=backend, env=env, capture_output=True, text=True, timeout=1200)
            outp = (r.stdout or "") + (r.stderr or "")
        except subprocess.TimeoutExpired:
            r, outp = None, "timeout"
        last = (outp.strip().splitlines() or [""])[-1]
        if r is not None and r.returncode == 0:
            say(f"  ✓ {t}  {last}")
        elif "ModuleNotFoundError" in outp and "No module named 'app" not in outp:
            envmiss.append(t)
            say(f"  ? {t}  could not run here: {last}")
        else:
            failed.append(t)
            say(f"  ✗ {t}\n" + "\n".join("      " + l for l in outp.strip().splitlines()[-30:]))
    shutil.rmtree(env["HOME"], ignore_errors=True)
    if failed:
        restore()
        die("tests failed: " + ", ".join(failed) + " — every file restored")
    if envmiss:
        say("  note: some suites need the backend's Python packages; re-run them with that Python")

# ── 5b. JSX parse gate (esbuild from frontend/node_modules, if installed) ──
_esb = os.path.join(repo, "frontend", "node_modules", ".bin", "esbuild")
if os.path.exists(_esb) and "--skip-tests" not in args:
    bad = []
    for rel in EDITS:
        if rel.startswith("frontend/src/") and rel.endswith((".jsx", ".js")):
            r = subprocess.run([_esb, os.path.join(repo, rel), "--loader:.js=jsx", "--loader:.jsx=jsx",
                                "--log-level=error"], capture_output=True, text=True)
            if r.returncode != 0:
                bad.append(rel + ": " + (r.stderr or "").strip()[:300])
    if bad:
        restore()
        die("JSX does not parse — every file restored:\n  " + "\n  ".join(bad))
    say("  ✓ esbuild parsed the changed frontend files")
else:
    say("  (esbuild not installed — the build will compile the frontend)")

say(f"\n✓ {FENCE} applied ({len(written)} file(s)). Next: ./desktop/build-scalp.sh both, then restart the app.")
say("  Timberwolf's weekend kicker is ON by default (Prem ≤ ₹120): Settings → Timberwolf → Weekend kicker.")
say("  A setup saved with the trend rules off keeps it off. LIVE: each Friday buy needs funds for the")
say("  premium (up to about ₹7,800 a lot at ₹120); a refused order is alerted and the spread is unaffected.")
