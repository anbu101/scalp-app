#!/usr/bin/env python3
# =====================================================================
#  apply_ic4_edition2.py  —  fence IC4_ED2_20261213
#  (on top of IC4_PUT_CAP88_20261211 / TD-187 — Icefield Edition 1 must be applied)
#
#  TD-208: Icefield (IC_V4) Edition 2 — the Net study of 13 Dec 2026 (92 runs,
#  same margin: one condor at a time, every short hedged, no sizing).
#
#  T  TRAILING TARGET on the adjustment buys (L1·ADJ / L2·ADJ): once the buy's
#     minute close is trail_arm % above its entry (75), it closes at the first
#     minute close trail_pct % under its best close (25). Replaces the fixed
#     100 % (call) / 90 % (put) target; the 30 % stop is unchanged.
#  C  call-adjustment premium cap ₹120 (was ₹100); the put cap stays ₹88.
#  S  second-condor cutoff 14:30 (was 14:00).
#
#  Real engine 2020-08-03…2026-08-07 (10 lots, ₹4 wing), slippage ₹0 / ₹0.25 / ₹0.50:
#                       Icarus (IC_V2)          Icefield Ed 1           Icefield Ed 2
#    Net (L)            133.0/116.5/101.8       143.8/126.7/111.8       161.9/144.7/129.6
#    Max DD (L)         5.74/6.10/6.96          3.49/3.78/4.34          3.40/3.54/3.78
#    Losing months/73   11/15/17                8/13/15                 8/11/14
#    Worst month (L)    -2.01/-2.25/-2.48       -1.73/-1.99/-2.21       -2.19/-2.44/-2.67
#  Leave-one-out: without T +2.8 L, without C +12.1 L, without S +17.8 L (DD 3.58).
#  Trail plateau: arm 70–80 %, trail 22–25 %; arm ≥ 85 or trail 28 lifts the DD.
#
#   backend/app/backtest/ic/ic_v1_engine.py         norm_adjust trail keys; ·ADJ legs trail (step 2)
#   backend/app/backtest/ic/backtest_ic_runner.py   diag adj_trail_exits
#   backend/app/engine/ic/ic_group_manager.py       live/paper: trail spec on the ·ADJ leg, minute
#                                                   check beside the RSI hold, GTT = stop only,
#                                                   persisted across a restart
#   backend/app/config/strategy_loader.py           IC4_FEATURES = Edition 2; an IC_V4.json still on
#                                                   Edition 1's values moves to Edition 2 in full, a
#                                                   hand-edited one keeps its values with the trail OFF
#   frontend/src/pages/Settings.jsx                 DEFAULT_IC_V4_CONFIG mirrors it; Trail columns
#   frontend/src/pages/Backtest.jsx                 Trail columns, chip, "Icefield Edition 2 values"
#   backend/app/backtest/ic/test_ic4_icefield_bt.py TC-IC4-0109…0111 (new)
#   backend/app/engine/ic/test_ic4_icefield.py      TC-IC4-0014 (new)
#   backend/app/config/test_ic4_icefield_config.py  TC-IC4-0201 / 0202 updated, 0205 / 0206 (new)
#
#  Run ONLY this script:  cd ~/dev/scalp-app && python3 apply_ic4_edition2.py
#  Undo:                  python3 apply_ic4_edition2.py --rollback
#  Flags: --repo PATH, --skip-tests
# =====================================================================
import os
import shutil
import subprocess
import sys
import tempfile

FENCE = "IC4_ED2_20261213"
PARENT = "IC4_PUT_CAP88_20261211"
BUILD_COPIES = {"backend/": "desktop/src-tauri/backend/", "frontend/": "desktop/src-tauri/frontend/"}
TESTS = ["app/config/test_ic4_icefield_config.py", "app/backtest/ic/test_ic4_icefield_bt.py",
         "app/engine/ic/test_ic4_icefield.py", "app/config/test_ic_split_invariants.py"]

args = sys.argv[1:]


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
# ─────────────────────────────────────────────────────────────────────
EDITS = {}

EDITS["backend/app/backtest/ic/ic_v1_engine.py"] = [
    (
        '''        "tp_val": float(raw.get("tp_val") or 0),
        "tp_mode": str(raw.get("tp_mode", "pct")),
    }
# ── IC_V2 END ──''',
        '''        "tp_val": float(raw.get("tp_val") or 0),
        "tp_mode": str(raw.get("tp_mode", "pct")),
        # ── IC4_ED2_20261213 ── T: trailing target (0/0 = off). Armed once the
        # close is trail_arm % over entry; exits at the first close trail_pct %
        # under the best close. Reason TP, like the fixed target.
        "trail_arm": float(raw.get("trail_arm") or 0),
        "trail_pct": float(raw.get("trail_pct") or 0),
    }
# ── IC_V2 END ──''', 1),
    (
        '''                "tp_val": float(acfg.get("tp_val") or 0),
                "tp_mode": str(acfg.get("tp_mode", "pct")),
                "mtc_other_on_sl": False, "mtc_partner": None,
            }
            is_synth_adj = fill_cd is None''',
        '''                "tp_val": float(acfg.get("tp_val") or 0),
                "tp_mode": str(acfg.get("tp_mode", "pct")),
                "trail_arm": float(acfg.get("trail_arm") or 0),   # ── IC4_ED2_20261213 ── T
                "trail_pct": float(acfg.get("trail_pct") or 0),
                "mtc_other_on_sl": False, "mtc_partner": None,
            }
            is_synth_adj = fill_cd is None''', 1),
    (
        '''            "tp_val": float(_acfg.get("tp_val") or 0),
            "tp_mode": str(_acfg.get("tp_mode", "pct")),
            "mtc_other_on_sl": False, "mtc_partner": None,
        }
        _aepx = float(_fp)''',
        '''            "tp_val": float(_acfg.get("tp_val") or 0),
            "tp_mode": str(_acfg.get("tp_mode", "pct")),
            "trail_arm": float(_acfg.get("trail_arm") or 0),   # ── IC4_ED2_20261213 ── T
            "trail_pct": float(_acfg.get("trail_pct") or 0),
            "mtc_other_on_sl": False, "mtc_partner": None,
        }
        _aepx = float(_fp)''', 1),
    (
        '''            if hit_sl:
                reason = "MTC_COST" if st["mtc_applied"] else "SL"
                decisions.append((lid, sl_fill, reason, hit_tp))''',
        '''            # ── IC4_ED2_20261213 ── T: trailing target on an adjustment long.
            # Minute closes only (live watches the same closes). A stop or a
            # fixed target touched in this candle outranks the trail.
            if (st.get("is_adjust") and float(st["leg"].get("trail_pct") or 0) > 0
                    and float(st["leg"].get("trail_arm") or 0) > 0):
                _tc = float(cd["close"])
                st["trail_best"] = max(float(st.get("trail_best") or st["entry_price"]), _tc)
                if (not hit_sl and not hit_tp
                        and st["trail_best"] >= st["entry_price"] * (1 + float(st["leg"]["trail_arm"]) / 100.0)
                        and _tc <= st["trail_best"] * (1 - float(st["leg"]["trail_pct"]) / 100.0)):
                    hit_tp, tp_fill = True, _tc
                    flags["adj_trail_exits"] = flags.get("adj_trail_exits", 0) + 1
            if hit_sl:
                reason = "MTC_COST" if st["mtc_applied"] else "SL"
                decisions.append((lid, sl_fill, reason, hit_tp))''', 1),
]

EDITS["backend/app/backtest/ic/backtest_ic_runner.py"] = [
    (
        '''        diag["adjust_triggered"] += f.get("adjust_triggered", 0)
''',
        '''        diag["adjust_triggered"] += f.get("adjust_triggered", 0)
        if f.get("adj_trail_exits"):   # ── IC4_ED2_20261213 ── T (key only once the trail fired: the diag keys stay as before otherwise)
            diag["adj_trail_exits"] = diag.get("adj_trail_exits", 0) + int(f["adj_trail_exits"])
''', 1),
]

EDITS["backend/app/config/strategy_loader.py"] = [
    (
        '''    "adjust": {"L2": {"premium_max": 88, "tp_val": 90}},   # A  ── IC4_PUT_CAP88_20261211 ──''',
        '''    # ── IC4_ED2_20261213 ── Edition 2 (TD-208): call adjustment cap ₹120, both adjustment
    # buys on a TRAILING target (armed at +75 %, closed 25 % under the best close) in place
    # of the fixed 100 % / 90 % one. Put cap ₹88 stays (── IC4_PUT_CAP88_20261211 ──).
    "adjust": {"L1": {"premium_max": 120, "tp_val": 0, "trail_arm": 75, "trail_pct": 25},
               "L2": {"premium_max": 88, "tp_val": 0, "trail_arm": 75, "trail_pct": 25}},   # A / C / T''', 1),
    (
        '''        "cutoff": "14:00",        # no second condor after this time''',
        '''        "cutoff": "14:30",        # no second condor after this time  ── IC4_ED2_20261213 ── S''', 1),
    (
        '''    merged = deepcopy(default)
    deep_update(merged, cfg)
''',
        '''    merged = deepcopy(default)
    deep_update(merged, cfg)

    # ── IC4_ED2_20261213 ── Icefield Edition 2 became the IC_V4 default in the
    # release after v12.0.67. A file saved before it has no trail_arm key: one
    # still on Edition 1's adjustment values (call cap as Icarus, put 88 / 90,
    # second condor by 14:00) moves to Edition 2 in full — the study picked
    # those values, nobody typed them. A hand-edited one keeps its own values
    # with the trail OFF, so it never runs half of Edition 2.
    if strategy_id == "IC_V4" and isinstance(cfg, dict) and isinstance(cfg.get("adjust"), dict) \\
            and "trail_arm" not in (cfg["adjust"].get("L1") or {}):
        _a1 = cfg["adjust"].get("L1") or {}
        _a2 = cfg["adjust"].get("L2") or {}
        _ic2 = (DEFAULT_STRATEGY_CONFIGS.get("IC_V2") or {}).get("adjust") or {}
        _ed1 = (_a1.get("premium_max") == (_ic2.get("L1") or {}).get("premium_max")
                and _a1.get("tp_val") == (_ic2.get("L1") or {}).get("tp_val")
                and _a2.get("premium_max") == 88 and _a2.get("tp_val") == 90
                and (cfg.get("second_condor") or {}).get("cutoff", "14:00") == "14:00")
        if _ed1:
            for _s in ("L1", "L2"):
                merged["adjust"][_s].update({k: v for k, v in IC4_FEATURES["adjust"][_s].items()})
            merged.setdefault("second_condor", {})["cutoff"] = IC4_FEATURES["second_condor"]["cutoff"]
            write_audit_log("[CONFIG][IC_V4] Edition 2: adjustment buys cap 120/88, trailing target 75/25, "
                            "second condor by 14:30 (file was on Edition 1's values)")
        else:
            for _s in ("L1", "L2"):
                merged["adjust"][_s].update({"trail_arm": 0, "trail_pct": 0})
''', 1),
]

EDITS["backend/app/engine/ic/ic_group_manager.py"] = [
    # minute check beside the RSI hold
    (
        '''        self._rsi_minute_check(now_ts)               # ── IC4_ICEFIELD_20261211 ── R
''',
        '''        self._rsi_minute_check(now_ts)               # ── IC4_ICEFIELD_20261211 ── R
        self._adj_trail_minute_check(now_ts)         # ── IC4_ED2_20261213 ── T
''', 1),
    # helpers, placed before _gtt_stop
    (
        '''    def _gtt_stop(self, leg: LegCore) -> Optional[float]:''',
        '''    # ── IC4_ED2_20261213 BEGIN ── T: trailing target on an adjustment long. The
    # broker GTT covers the STOP only (the fixed target is off in Edition 2);
    # the app watches the minute closes, as the backtest does
    # (ic_v1_engine: trail_arm / trail_pct on ·ADJ legs). Keep the app running.
    @staticmethod
    def _trail_spec(acfg: dict, entry: float) -> Optional[dict]:
        arm = float((acfg or {}).get("trail_arm") or 0)
        pct = float((acfg or {}).get("trail_pct") or 0)
        if arm <= 0 or pct <= 0 or not entry or float(entry) <= 0:
            return None
        return {"arm": arm, "pct": pct, "best": float(entry), "armed": False}

    def _adj_trail_minute_check(self, now_ts: int) -> None:
        """Once per minute for each open ·ADJ long with a trail, on the candle
        that just closed (c): best = max(best, close); armed once best is
        trail_arm % over entry; armed and close <= best × (1 − trail_pct %) →
        close now (reason TP). Backtest: ic_v1_engine step 2."""
        core = self._core
        if core is None or core.state != G_OPEN:
            return
        c = _minute_start(now_ts) - 60
        for leg in list(core.open_legs()):
            rt = self._rt.get(leg.leg_id) or {}
            tr = rt.get("trail")
            if not leg.is_adjust or not tr or leg.state != L_OPEN or leg.carried:
                continue
            if int(rt.get("trail_checked") or 0) >= c:
                continue
            rt["trail_checked"] = c
            close = (rt.get("ltp_by_min") or {}).get(c)
            if close is None:
                close = (rt.get("ltp_by_min") or {}).get(str(c)) or rt.get("last_ltp")
            if close is None:
                continue
            close = float(close)
            entry = float(leg.entry_price or 0)
            if entry <= 0:
                continue
            tr["best"] = max(float(tr.get("best") or entry), close)
            arm_px = entry * (1 + float(tr["arm"]) / 100.0)
            if not tr.get("armed") and tr["best"] >= arm_px:
                tr["armed"] = True
                write_audit_log(f"[IC][{self.strategy_id}][ADJ][TRAIL][ARMED] {leg.leg_id} {leg.symbol} "
                                f"best {tr['best']:.2f} >= {arm_px:.2f} (+{tr['arm']:g}%) — closes "
                                f"{tr['pct']:g}% under the best close")
                self._persist_session()
            floor = tr["best"] * (1 - float(tr["pct"]) / 100.0)
            if tr.get("armed") and close <= floor:
                write_audit_log(f"[IC][{self.strategy_id}][ADJ][TRAIL][EXIT] {leg.leg_id} {leg.symbol} "
                                f"close {close:.2f} <= {floor:.2f} (best {tr['best']:.2f}) — closing")
                record_alert("IC_ADJ_TRAIL",
                             f"{self.strategy_id} {leg.leg_id} {leg.symbol} trailing target: close "
                             f"{close:.2f} after a best of {tr['best']:.2f} — closed",
                             severity="info", strategy_id=self.strategy_id, symbol=leg.symbol,
                             mode="paper" if self._paper else "live")
                if self._close_leg(leg.leg_id, reason="TP", ltp_hint=close):
                    core.finalize_if_done()
                    self._after_close_housekeeping()
    # ── IC4_ED2_20261213 END ──

    def _gtt_stop(self, leg: LegCore) -> Optional[float]:''', 1),
    # the ·ADJ leg's runtime carries its trail spec
    (
        '''            "levels": {"action": "BUY", "sl_val": float(acfg.get("sl_val") or 0),       # ── IC_FILL_ANCHOR_20261102 ──
                       "sl_mode": acfg.get("sl_mode", "pct"), "tp_val": float(acfg.get("tp_val") or 0),
                       "tp_mode": acfg.get("tp_mode", "pct")},
        }
        entry_ts = int(time.time())''',
        '''            "levels": {"action": "BUY", "sl_val": float(acfg.get("sl_val") or 0),       # ── IC_FILL_ANCHOR_20261102 ──
                       "sl_mode": acfg.get("sl_mode", "pct"), "tp_val": float(acfg.get("tp_val") or 0),
                       "tp_mode": acfg.get("tp_mode", "pct")},
            "trail": self._trail_spec(acfg, pick.ltp),   # ── IC4_ED2_20261213 ── T (None = no trail)
        }
        entry_ts = int(time.time())''', 1),
    # the trail's best starts at the confirmed fill
    (
        '''        if rt.get("rsi_hold"):                     # ── IC4_ICEFIELD_20261211 ── backstop off the fill too
            self._arm_rsi_hold(rt, spec["action"], float(leg.entry_price), self._cfg())
''',
        '''        if rt.get("rsi_hold"):                     # ── IC4_ICEFIELD_20261211 ── backstop off the fill too
            self._arm_rsi_hold(rt, spec["action"], float(leg.entry_price), self._cfg())
        if rt.get("trail"):                        # ── IC4_ED2_20261213 ── the trail's best starts at the fill
            rt["trail"]["best"] = float(leg.entry_price)
''', 1),
    # tick: a trailing ·ADJ long records the minute's last price like an RSI-hold short
    (
        '''            else:
                if leg.sl and ltp <= leg.sl:
                    closed = self._close_leg(leg.leg_id, reason="SL", ltp_hint=ltp)''',
        '''            else:
                if rt.get("trail"):                        # ── IC4_ED2_20261213 ── T needs the minute's last price
                    rt["last_ltp"] = ltp
                    _m = _minute_start(self._clock())
                    _bm = rt.setdefault("ltp_by_min", {})
                    _bm[_m] = ltp
                    for _k in [k for k in _bm if isinstance(k, int) and k < _m - 180]:
                        del _bm[_k]
                if leg.sl and ltp <= leg.sl:
                    closed = self._close_leg(leg.leg_id, reason="SL", ltp_hint=ltp)''', 1),
    # persisted across a restart (save + the two restore shapes)
    (
        '''"rsi_held_min": rt.get("rsi_held_min"), "backstop": rt.get("backstop"),''',
        '''"rsi_held_min": rt.get("rsi_held_min"), "backstop": rt.get("backstop"),
                "trail": rt.get("trail"),   # ── IC4_ED2_20261213 ── T''', 1),
    (
        '''"rsi_held_min": r.get("rsi_held_min"), "backstop": r.get("backstop"),''',
        '''"rsi_held_min": r.get("rsi_held_min"), "backstop": r.get("backstop"), "trail": r.get("trail"),   # ── IC4_ED2_20261213 ──''', 2),
]

EDITS["frontend/src/pages/Settings.jsx"] = [
    (
        '''  adjust: {
    L1: { ...DEFAULT_IC_V2_CONFIG.adjust.L1 },
    L2: { ...DEFAULT_IC_V2_CONFIG.adjust.L2, premium_max: 88, tp_val: 90 },   // A  ── IC4_PUT_CAP88_20261211 ── put adj: cap ₹88, target 90%
  },
  second_condor: { enabled: true, delay_min: 30, cutoff: "14:00" },   // H''',
        '''  adjust: {   // ── IC4_ED2_20261213 ── Edition 2: call cap ₹120, both buys on a trailing target (arm +75%, trail 25%, fixed TP off)
    L1: { ...DEFAULT_IC_V2_CONFIG.adjust.L1, premium_max: 120, tp_val: 0, trail_arm: 75, trail_pct: 25 },
    L2: { ...DEFAULT_IC_V2_CONFIG.adjust.L2, premium_max: 88, tp_val: 0, trail_arm: 75, trail_pct: 25 },   // A  ── IC4_PUT_CAP88_20261211 ── put adj: cap ₹88
  },
  second_condor: { enabled: true, delay_min: 30, cutoff: "14:30" },   // H  ── IC4_ED2_20261213 ── S''', 1),
    (
        '''gridTemplateColumns: "72px 62px 1fr 1fr 1fr 1fr", gap: 6, alignItems: "center", fontSize: 11, opacity: icV1Config.adjust_on_sl ? 1 : 0.45 }}>''',
        '''gridTemplateColumns: "72px 62px 1fr 1fr 1fr 1fr 1fr 1fr", gap: 6, alignItems: "center", fontSize: 11, opacity: icV1Config.adjust_on_sl ? 1 : 0.45 }}>''', 1),
    (
        '''                  <span style={{ color: colors.text.muted }}>TP</span>
                  {["L1", "L2"].map((side) => {''',
        '''                  <span style={{ color: colors.text.muted }}>TP</span>
                  <span style={{ color: colors.text.muted }} title="Trailing target arms once the buy is this % above its entry (0 = off)">Trail arm %</span>
                  <span style={{ color: colors.text.muted }} title="Armed, the buy closes at the first minute close this % under its best close">Trail %</span>
                  {["L1", "L2"].map((side) => {''', 1),
    (
        '''                        <Select value={a.tp_mode || "pct"} disabled={dis}
                          onChange={(e) => updateICAdjust(side, "tp_mode", e.target.value)} style={{ width: 58 }}>
                          <option value="pct">%</option><option value="pts">pts</option>
                        </Select>
                      </div>
                    </Fragment>);''',
        '''                        <Select value={a.tp_mode || "pct"} disabled={dis}
                          onChange={(e) => updateICAdjust(side, "tp_mode", e.target.value)} style={{ width: 58 }}>
                          <option value="pct">%</option><option value="pts">pts</option>
                        </Select>
                      </div>
                      {/* ── IC4_ED2_20261213 ── T */}
                      <Input type="number" min="0" disabled={dis} value={a.trail_arm ?? 0}
                        onChange={(e) => updateICAdjust(side, "trail_arm", Math.max(0, Number(e.target.value)))} />
                      <Input type="number" min="0" disabled={dis} value={a.trail_pct ?? 0}
                        onChange={(e) => updateICAdjust(side, "trail_pct", Math.max(0, Number(e.target.value)))} />
                    </Fragment>);''', 1),
    (
        '''                  })}
                </div>
              </Group>
              )}

              {/* ── IC4_ICEFIELD_20261211 ── Icefield only: D + H + R */}''',
        '''                  })}
                </div>
                {/* ── IC4_ED2_20261213 ── */}
                <div style={{ marginTop: 6, fontSize: 11, color: colors.text.muted, lineHeight: 1.5 }}>
                  Trailing target (Icefield Edition 2): once the adjustment buy is <b>Trail arm %</b> above its entry, it closes at the
                  first minute close <b>Trail %</b> under its best close (exit reason TP). Set TP 0 to run on the trail alone; 0 / 0 = no
                  trail. LIVE: the broker GTT covers the stop only and the app watches the closes — keep the app running.
                </div>
              </Group>
              )}

              {/* ── IC4_ICEFIELD_20261211 ── Icefield only: D + H + R */}''', 1),
]

EDITS["frontend/src/pages/Backtest.jsx"] = [
    (
        '''  L1: { enabled: true, lots: 24, premium_max: 85, sl_val: 25, sl_mode: "pct", tp_val: 0, tp_mode: "pct" },
  L2: { enabled: true, lots: 24, premium_max: 85, sl_val: 25, sl_mode: "pct", tp_val: 0, tp_mode: "pct" },
};
// ── IC4_ICEFIELD_20261211 ── Icefield defaults (= loader IC4_FEATURES)
const IC4_SECOND_DEFAULT = { enabled: true, delay_min: 30, cutoff: "14:00" };''',
        '''  L1: { enabled: true, lots: 24, premium_max: 85, sl_val: 25, sl_mode: "pct", tp_val: 0, tp_mode: "pct", trail_arm: 0, trail_pct: 0 },   // ── IC4_ED2_20261213 ── trail 0/0 = off
  L2: { enabled: true, lots: 24, premium_max: 85, sl_val: 25, sl_mode: "pct", tp_val: 0, tp_mode: "pct", trail_arm: 0, trail_pct: 0 },
};
// ── IC4_ICEFIELD_20261211 ── Icefield defaults (= loader IC4_FEATURES)
const IC4_SECOND_DEFAULT = { enabled: true, delay_min: 30, cutoff: "14:30" };   // ── IC4_ED2_20261213 ── S
// ── IC4_ED2_20261213 ── Edition 2 adjustment buys: call cap ₹120, put ₹88, trailing target 75 / 25, fixed TP off
const IC4_ADJ_ED2 = { L1: { premium_max: 120, tp_val: 0, trail_arm: 75, trail_pct: 25 }, L2: { premium_max: 88, tp_val: 0, trail_arm: 75, trail_pct: 25 } };''', 1),
    (
        '''        ? `<${a.premium_max} ${a.lots}L SL${a.sl_val}${a.sl_mode === "pts" ? "p" : "%"}${a.tp_val ? ` TP${a.tp_val}${a.tp_mode === "pts" ? "p" : "%"}` : ""}`''',
        '''        ? `<${a.premium_max} ${a.lots}L SL${a.sl_val}${a.sl_mode === "pts" ? "p" : "%"}${a.tp_val ? ` TP${a.tp_val}${a.tp_mode === "pts" ? "p" : "%"}` : ""}${Number(a.trail_pct) > 0 ? ` trail ${a.trail_arm}/${a.trail_pct}%` : ""}`   // ── IC4_ED2_20261213 ──''', 1),
    (
        '''        tp_val: Number(a.tp_val) || 0,
        tp_mode: a.tp_mode || "pct",
      });''',
        '''        tp_val: Number(a.tp_val) || 0,
        tp_mode: a.tp_mode || "pct",
        trail_arm: Number(a.trail_arm) || 0,   // ── IC4_ED2_20261213 ── T (0 / 0 = off; every saved config reproduces)
        trail_pct: Number(a.trail_pct) || 0,
      });''', 1),
    (
        '''                      <tr>{["On SL of", "Buy", "Lots", "Premium <", "SL", "", "TP (0=off)", ""].map((h, i) => (''',
        '''                      <tr>{["On SL of", "Buy", "Lots", "Premium <", "SL", "", "TP (0=off)", "", "Trail arm %", "Trail %"].map((h, i) => (''', 1),
    (
        '''                              <select style={inputStyle} value={a.tp_mode} disabled={!icAdjustOn} onChange={(e) => setIcAdj(lid, "tp_mode", e.target.value)}>
                                <option value="pct">%</option><option value="pts">pts</option>
                              </select>
                            </td>
                          </tr>''',
        '''                              <select style={inputStyle} value={a.tp_mode} disabled={!icAdjustOn} onChange={(e) => setIcAdj(lid, "tp_mode", e.target.value)}>
                                <option value="pct">%</option><option value="pts">pts</option>
                              </select>
                            </td>
                            {/* ── IC4_ED2_20261213 ── T: trailing target */}
                            <td style={{ padding: "3px 8px" }}><input type="number" min="0" style={{ ...inputStyle, width: 70 }} value={a.trail_arm ?? 0} disabled={!icAdjustOn} onChange={(e) => setIcAdj(lid, "trail_arm", Math.max(0, Number(e.target.value)))} title="Trailing target: arms once the buy's minute close is this % above its entry (0 = no trail). Icefield Edition 2: 75" /></td>
                            <td style={{ padding: "3px 8px" }}><input type="number" min="0" style={{ ...inputStyle, width: 70 }} value={a.trail_pct ?? 0} disabled={!icAdjustOn} onChange={(e) => setIcAdj(lid, "trail_pct", Math.max(0, Number(e.target.value)))} title="Armed, the buy closes at the first minute close this % under its best close (exit reason TP). Icefield Edition 2: 25" /></td>
                          </tr>''', 1),
    (
        '''                      title="Icefield's settings: put adjustment cap ₹88 and target 90%, opening drop 0.2%, second condor 30 min / 14:00, RSI hold 70 / 55% / 09:30 / restore"
                      onClick={() => { setIcAdjustOn(true); setIcAdj("L2", "premium_max", 88); setIcAdj("L2", "tp_val", 90); setIcOpenDrop(0.2);   /* ── IC4_PUT_CAP88_20261211 ── */ setIcSecond(IC4_SECOND_DEFAULT); setIcRsi(IC4_RSI_DEFAULT); }}>
                      Icefield values''',
        '''                      title="Icefield Edition 2: adjustment buys capped at ₹120 (call) / ₹88 (put) on a trailing target (arm +75%, trail 25%, TP off), opening drop 0.2%, second condor 30 min / 14:30, RSI hold 70 / 55% / 09:30 / restore"
                      onClick={() => { setIcAdjustOn(true); Object.entries(IC4_ADJ_ED2).forEach(([lid, v]) => Object.entries(v).forEach(([k, x]) => setIcAdj(lid, k, x))); setIcOpenDrop(0.2);   /* ── IC4_ED2_20261213 ── */ setIcSecond(IC4_SECOND_DEFAULT); setIcRsi(IC4_RSI_DEFAULT); }}>
                      Icefield Edition 2 values''', 1),
    (
        '''                    Icefield = Icarus with the put adjustment buy capped at ₹88 and its target at 90% (L2·ADJ fields above), no adjustments or second condor after an opening drop, a second condor once both shorts are stopped, and the RSI hold on the condor's shorts. Same rules as paper/live (Settings → Iron Condor V4).''',
        '''                    Icefield Edition 2 = Icarus with the adjustment buys capped at ₹120 (call) / ₹88 (put) and run on a trailing target (armed 75% above entry, closed 25% under the best close; fixed TP off — the Trail columns above), no adjustments or second condor after an opening drop, a second condor once both shorts are stopped (by 14:30), and the RSI hold on the condor's shorts. Same rules as paper/live (Settings → Iron Condor V4).''', 1),
]

# ── tests ────────────────────────────────────────────────────────────
EDITS["backend/app/config/test_ic4_icefield_config.py"] = [
    (
        '''    assert d4["adjust_open_drop_pct"] == 0.2 and d4["adjust"]["L2"]["tp_val"] == 90   # IC4_PUT_CAP88_20261211
    assert d4["adjust"]["L2"]["premium_max"] == 88
    assert d4["adjust"]["L1"]["premium_max"] == d2["adjust"]["L1"]["premium_max"]     # call adj keeps Icarus's cap
    assert d4["second_condor"] == {"enabled": True, "delay_min": 30, "cutoff": "14:00"}''',
        '''    # ── IC4_ED2_20261213 ── Edition 2: caps 120 / 88, fixed TP off, trail 75 / 25, second condor by 14:30
    assert d4["adjust_open_drop_pct"] == 0.2 and d4["adjust"]["L2"]["tp_val"] == 0 and d4["adjust"]["L1"]["tp_val"] == 0
    assert d4["adjust"]["L2"]["premium_max"] == 88 and d4["adjust"]["L1"]["premium_max"] == 120
    for _s in ("L1", "L2"):
        assert d4["adjust"][_s]["trail_arm"] == 75 and d4["adjust"][_s]["trail_pct"] == 25
    assert "trail_arm" not in d2["adjust"]["L1"]                                          # Icarus untouched
    assert d4["second_condor"] == {"enabled": True, "delay_min": 30, "cutoff": "14:30"}''', 1),
    (
        '''    assert c["adjust_open_drop_pct"] == 0.2 and c["adjust"]["L2"]["tp_val"] == 90   # IC4_PUT_CAP88_20261211
    assert c["adjust"]["L2"]["premium_max"] == 88 and c["adjust"]["L1"]["premium_max"] == 100''',
        '''    assert c["adjust_open_drop_pct"] == 0.2 and c["adjust"]["L2"]["tp_val"] == 0   # ── IC4_ED2_20261213 ──
    assert c["adjust"]["L2"]["premium_max"] == 88 and c["adjust"]["L1"]["premium_max"] == 120
    assert c["adjust"]["L1"]["trail_arm"] == 75 and c["adjust"]["L2"]["trail_pct"] == 25''', 1),
    (
        '''def test_tc_ic4_0203_own_file_wins(sdir):''',
        '''# ── IC4_ED2_20261213 ── a saved IC_V4.json from before Edition 2 (no trail_arm key)
def _ed1_file(sdir, **edits):
    own = json.loads(json.dumps(L.DEFAULT_STRATEGY_CONFIGS["IC_V4"]))
    own["trade_execution_mode"] = "PAPER"
    ic2 = L.DEFAULT_STRATEGY_CONFIGS["IC_V2"]["adjust"]
    own["adjust"]["L1"] = {k: v for k, v in own["adjust"]["L1"].items() if not k.startswith("trail_")}
    own["adjust"]["L2"] = {k: v for k, v in own["adjust"]["L2"].items() if not k.startswith("trail_")}
    own["adjust"]["L1"].update({"premium_max": ic2["L1"]["premium_max"], "tp_val": ic2["L1"]["tp_val"]})
    own["adjust"]["L2"].update({"premium_max": 88, "tp_val": 90})
    own["second_condor"]["cutoff"] = "14:00"
    for k, v in edits.items():
        own["adjust"]["L1"][k] = v
    (sdir / "IC_V4.json").write_text(json.dumps(own))
    return own


def test_tc_ic4_0205_edition1_file_moves_to_edition2(sdir):
    _ed1_file(sdir)
    c = _load("IC_V4")
    assert c["trade_execution_mode"] == "PAPER"
    assert c["adjust"]["L1"]["premium_max"] == 120 and c["adjust"]["L2"]["premium_max"] == 88
    assert c["adjust"]["L1"]["tp_val"] == 0 and c["adjust"]["L2"]["tp_val"] == 0
    for _s in ("L1", "L2"):
        assert c["adjust"][_s]["trail_arm"] == 75 and c["adjust"][_s]["trail_pct"] == 25
    assert c["second_condor"]["cutoff"] == "14:30"


def test_tc_ic4_0206_hand_edited_file_keeps_values_trail_off(sdir):
    _ed1_file(sdir, premium_max=95, tp_val=150)              # not Edition 1's values
    c = _load("IC_V4")
    assert c["adjust"]["L1"]["premium_max"] == 95 and c["adjust"]["L1"]["tp_val"] == 150
    assert c["adjust"]["L2"]["premium_max"] == 88 and c["adjust"]["L2"]["tp_val"] == 90
    for _s in ("L1", "L2"):
        assert c["adjust"][_s]["trail_arm"] == 0 and c["adjust"][_s]["trail_pct"] == 0
    assert c["second_condor"]["cutoff"] == "14:00"


def test_tc_ic4_0203_own_file_wins(sdir):''', 1),
]

EDITS["backend/app/backtest/ic/test_ic4_icefield_bt.py"] = [
    (
        '''#   TC-IC4-0108  neither switch → the same rows as a call without them''',
        '''#   TC-IC4-0108  neither switch → the same rows as a call without them
#   ── IC4_ED2_20261213 ── T: trailing target on the adjustment buy
#   TC-IC4-0109  armed at +75 % of entry, closed (TP) at the first close 25 % under the best
#   TC-IC4-0110  never armed → no exit; the buy rides on (carried)
#   TC-IC4-0111  trail 0 / 0 → the leg behaves exactly as before (no trail flag, no exit)''', 1),
    (
        '''def off_test():
    print("── off")''',
        '''# ── IC4_ED2_20261213 ── T: trailing target on the adjustment buy
ADJ_TS = T0 + 120          # L1 stops at E (its high 120 ≥ 113.6); adjustment fills a minute later


def t_cands(*closes):
    """L1 stops at E; L1A fills at ADJ_TS (close 50), then one candle per close."""
    cands = base(l1_path((120, 115)))
    adj = [C(ADJ_TS, 50)] + [C(ADJ_TS + 60 * (k + 1), c) for k, c in enumerate(closes)]
    while len(adj) < N - 2:
        adj.append(C(ADJ_TS + 60 * len(adj), closes[-1]))
    return cands, {"L1": {"symbol": "CEA", "strike": 1, "expiry": "2026-01-01", "candles": adj}}


def t_run(closes, **adj_kw):
    cands, picks = t_cands(*closes)
    acfg = {"L1": norm_adjust({"enabled": True, "lots": 1, "premium_max": 100, "sl_val": 30, "sl_mode": "pct",
                               "tp_val": 0, "tp_mode": "pct", **adj_kw})}
    return run(cands, adjust_on_sl=True, adjust_cfg=acfg, adjust_delay_s=60, adjust_picks=picks)


def t_tests():
    print("── T: trailing target")
    # 0109: 50 → 70 → 90 (best 90 ≥ 87.5 armed) → 66 ≤ 67.5 → TP at 66
    r = t_run((70, 90, 66, 66), trail_arm=75, trail_pct=25)
    t = rows(r).get("L1A") or {}
    check("TC-IC4-0109 armed at +75%, closed at the first close 25% under the best",
          t.get("exit_reason") == "TP" and float(t.get("exit_price") or 0) == 66.0
          and t.get("exit_ts") == ADJ_TS + 180 and r["flags"].get("adj_trail_exits") == 1,
          (t.get("exit_reason"), t.get("exit_price"), t.get("exit_ts"), r["flags"].get("adj_trail_exits")))
    check("TC-IC4-0109 entry at the activation minute's close (50)", float(t.get("entry_price") or 0) == 50.0, t.get("entry_price"))
    # 0110: 50 → 70 → 85 (best 85 < 87.5) → 60: never armed, no exit → carried
    r = t_run((70, 85, 60, 60), trail_arm=75, trail_pct=25)
    check("TC-IC4-0110 never armed → rides on (carried), no trail flag",
          "L1A" in r["carry_out"] and "L1A" not in rows(r) and "adj_trail_exits" not in r["flags"],
          (list(r["carry_out"]), r["flags"]))
    # 0111: trail off → same path, no exit, no flag
    a = t_run((70, 90, 66, 66))
    check("TC-IC4-0111 trail 0 / 0 → the buy behaves as before (carried, no flag)",
          "L1A" in a["carry_out"] and "adj_trail_exits" not in a["flags"], (list(a["carry_out"]), a["flags"]))
    # the stop still outranks the trail: 50 → 70 → 90 → low 30 (SL 35)
    cands, picks = t_cands(70, 90, 66)
    picks["L1"]["candles"][3] = C(ADJ_TS + 180, 60, 60, 30, 40)
    acfg = {"L1": norm_adjust({"enabled": True, "lots": 1, "premium_max": 100, "sl_val": 30, "sl_mode": "pct",
                               "tp_val": 0, "tp_mode": "pct", "trail_arm": 75, "trail_pct": 25})}
    r = run(cands, adjust_on_sl=True, adjust_cfg=acfg, adjust_delay_s=60, adjust_picks=picks)
    t = rows(r).get("L1A") or {}
    check("TC-IC4-0109 a stop in the same candle outranks the trail",
          t.get("exit_reason") == "SL" and float(t.get("exit_price") or 0) == 35.0, (t.get("exit_reason"), t.get("exit_price")))


def off_test():
    print("── off")''', 1),
    (
        '''    r_tests()
    h_tests()
    off_test()''',
        '''    r_tests()
    h_tests()
    t_tests()          # ── IC4_ED2_20261213 ──
    off_test()''', 1),
]

EDITS["backend/app/engine/ic/test_ic4_icefield.py"] = [
    (
        '''#   TC-IC4-0013  a tick reaches EVERY open leg on that instrument (not just t''',
        '''#   ── IC4_ED2_20261213 ── T: trailing target on the adjustment buy (paper/live)
#   TC-IC4-0014  the ·ADJ buy has no fixed target, arms at +75 % of entry on a minute
#                close, closes (TP) at the first minute close 25 % under the best;
#                the trail state survives a persist / restore
#   TC-IC4-0013  a tick reaches EVERY open leg on that instrument (not just t''', 1),
    (
        '''def test_tc_ic4_0013_tick_reaches_every_leg_on_the_token(clock):''',
        '''# ── IC4_ED2_20261213 ── T: trailing target on the adjustment buy
def test_tc_ic4_0014_adjustment_trailing_target(clock):
    cfg = _ic4_cfg()
    cfg["adjust"]["L1"].update({"tp_val": 0, "trail_arm": 75, "trail_pct": 25})
    m, ex, g = _mgr(cfg, clock)
    m.on_tick(11, g.legs["L1"].sl + 1)                 # L1 stop → adjustment armed
    ex.ltp["N24100PE"] = 70.0; LTPStore.set("N24100PE", 70.0)
    clock[0] += 61
    m.process_due(int(clock[0]))                       # L1A bought: X24300CE @ 80
    l1a = g.legs["L1A"]
    assert l1a.state == L_OPEN and l1a.tp is None and l1a.sl == pytest.approx(80 * 0.75, abs=0.05)
    tr = m._rt["L1A"]["trail"]
    assert tr == {"arm": 75.0, "pct": 25.0, "best": 80.0, "armed": False}
    tok = m._rt["L1A"]["token"]

    def minute(ltp):
        clock[0] += 30
        m.on_tick(tok, ltp)                            # the minute's last price
        clock[0] = (int(clock[0]) // 60 + 1) * 60 + 5  # 5 s into the next minute
        m.process_due(int(clock[0]))

    minute(100.0)                                      # best 100 < 140: not armed
    assert l1a.state == L_OPEN and not tr["armed"]
    minute(150.0)                                      # best 150 ≥ 140: armed
    assert l1a.state == L_OPEN and tr["armed"] and tr["best"] == 150.0
    # survives a persist / restore
    m._persist_session()
    payload = ic_carry_store.load_session("IC_V2")
    if isinstance(payload, tuple):
        payload = payload[0]
    assert payload["rt"]["L1A"]["trail"]["armed"] is True and payload["rt"]["L1A"]["trail"]["best"] == 150.0
    minute(120.0)                                      # 120 > 112.5: still on
    assert l1a.state == L_OPEN
    minute(110.0)                                      # 110 ≤ 112.5 → closed, reason TP
    assert l1a.state == L_CLOSED and l1a.exit_reason == "TP"
    assert "IC_ADJ_TRAIL" in ALERTS


def test_tc_ic4_0014b_no_trail_keys_no_trail(clock):
    m, ex, g = _mgr(_ic4_cfg(), clock)
    m.on_tick(11, g.legs["L1"].sl + 1)
    ex.ltp["N24100PE"] = 70.0; LTPStore.set("N24100PE", 70.0)
    clock[0] += 61
    m.process_due(int(clock[0]))
    assert g.legs["L1A"].state == L_OPEN and m._rt["L1A"]["trail"] is None


def test_tc_ic4_0013_tick_reaches_every_leg_on_the_token(clock):''', 1),
]


# ─────────────────────────────────────────────────────────────────────
def targets():
    out = []
    for rel in EDITS:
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
        if os.path.exists(bak):
            shutil.copy2(bak, p)
            os.remove(bak)
            n += 1
    say(f"rolled back {n} file(s)")
    sys.exit(0)

# ── 1. parent fence ───────────────────────────────────────────────────
_lp = os.path.join(repo, "backend", "app", "config", "strategy_loader.py")
if PARENT not in open(_lp, encoding="utf-8").read():
    die(f"strategy_loader.py lacks {PARENT} — run apply_ic4_put_cap88.py first")

# ── 2. git status: an uncommitted change on a target is a stop sign ──
try:
    st = subprocess.run(["git", "status", "--porcelain", "--"] + list(EDITS), cwd=repo,
                        capture_output=True, text=True, timeout=60).stdout
except Exception:
    st = ""
dirty = [l for l in st.splitlines() if l.strip() and not l.endswith(".bak-" + FENCE)]
if dirty and "--force" not in args:
    die("uncommitted changes on a target (commit or stash first, or --force):\n  " + "\n  ".join(dirty))

# ── 3. plan: every edit must match before anything is written ─────────
plan, skipped, done = [], [], []
for rel, p, build in targets():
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
    if rel.endswith(".py"):
        try:
            compile(new, rel, "exec")
        except SyntaxError as e:
            die(f"{rel} would not compile after the edit: {e}")
    plan.append((rel, p, cur, new, build))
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
            open(p, "w", encoding="utf-8").write(old)
            bak = p + ".bak-" + FENCE
            if os.path.exists(bak):
                os.remove(bak)
        except Exception as e:
            say(f"  !! could not restore {p}: {e}")


try:
    for rel, p, cur, new, build in plan:
        open(p + ".bak-" + FENCE, "w", encoding="utf-8").write(cur)
        t = p + ".tmp-" + FENCE
        open(t, "w", encoding="utf-8").write(new)
        os.replace(t, p)
        written.append((p, cur))
        say(f"  wrote {os.path.relpath(p, repo)}{'  (build copy)' if build else ''}")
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
    env["HOME"] = tempfile.mkdtemp(prefix="ic4_ed2_home_")
    env["TMPDIR"] = env["HOME"]
    failed, envmiss = [], []
    for t in TESTS:
        if not os.path.exists(os.path.join(backend, t)):
            continue
        try:
            _pyt = t.startswith(("app/engine/ic/", "app/config/"))
            if _pyt:
                _pp = next((c for c in (py, shutil.which("python3") or "") if c and subprocess.run(
                    [c, "-c", "import pytest"], capture_output=True).returncode == 0), None)
                if _pp is None:
                    envmiss.append(t)
                    say(f"  ? {t}  no Python with pytest here — run: python3 scripts/run_suites.py backend/{t}")
                    continue
                _cwd = backend if t.startswith("app/config/") else os.path.join(backend, os.path.dirname(t))
                _arg = t if _cwd == backend else os.path.basename(t)
                r = subprocess.run([_pp, "-m", "pytest", "-q", "-p", "no:cacheprovider", _arg],
                                   cwd=_cwd, env=env, capture_output=True, text=True, timeout=900)
            else:
                r = subprocess.run([py, t], cwd=backend, env=env, capture_output=True, text=True, timeout=900)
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
say("  Icefield (IC_V4) default is now Edition 2: adjustment buys capped at ₹120 (call) / ₹88 (put), both on a")
say("  trailing target (armed +75%, closed 25% under the best close; fixed TP off), second condor by 14:30.")
say("  An IC_V4.json still on Edition 1's values moves to Edition 2 on its next load; a hand-edited one keeps")
say("  its values with the trail off (Settings → Iron Condor V4 → Adjustment → Trail columns). Icarus is untouched.")
