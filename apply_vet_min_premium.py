#!/usr/bin/env python3
# apply_vet_min_premium.py — fence VET_MIN_PREMIUM_20261222 (TD-324)
# 22 Dec 2026, Dhivakar's VPS, LIVE: Velvet sold 25350PE at ₹11.15 at 14:00 on expiry day, about ₹390 a lot to gain and
# ₹2,857 a lot to lose. Velvet now takes no option under ₹30 (Anbu: "Build ₹30 only"; default ON).
#   1. strategy_loader.py: VET_V1 default premium_min 30 (was 0 = off). Every saved VET_V1.json carries 0 from a key the
#      Settings page never showed: such a file reads ₹30 when it sells options (file untouched). The next save writes
#      premium_min_set, after which the file's own value is followed, 0 too. live_replay.py reads the same value.
#   2. vet_manager.py: the log says "under the ₹30 minimum". The skip itself is the existing rule: no order, no entry
#      counted, asked again at the next 5-minute bar until the entry cutoff; a flip still closes the open position.
#   3. vet_selection_loop.py: a change in Settings reaches the running engine for the next entry.
#   4. Settings field "Minimum Premium ₹", Velvet panel footer, Backtest form first-run value 30 (a browser's saved form
#      keeps its own). The Fleet Monitor's Settings tables and the licence template are regenerated to match.
# The backtest runner is unchanged: it already had the rule. Study, 2020-01-01..2026-12-21, 10 lots, ₹0.25 slippage:
# ₹107.9L / max DD ₹4.05L vs ₹106.2L / ₹4.07L without it. ₹50: ₹107.8L / ₹4.59L.
# Tests: engine/vet/test_vet_min_premium.py (TC-VET-0415..0422); the Velvet suites run as well.
# Run: python3 apply_vet_min_premium.py   Undo: --rollback   Flags: --repo PATH, --skip-tests, --force
import os, shutil, signal, subprocess, sys, tempfile
FENCE = "VET_MIN_PREMIUM_20261222"
PARENTS = {"backend/app/config/strategy_loader.py": "VET_ED31_20261213",
           "backend/app/engine/vet/vet_selection_loop.py": "VET_STRIKE_DTE_20261210",
           "frontend/src/pages/Settings.jsx": "VET_ED31_20261213",
           "frontend/src/pages/Backtest.jsx": "VET_ED31_20261213"}
BUILD = {"backend/": "desktop/src-tauri/backend/", "frontend/": "desktop/src-tauri/frontend/"}
args = sys.argv[1:]
USAGE = "usage: python3 apply_vet_min_premium.py [--rollback] [--skip-tests] [--force] [--repo PATH]"
if "-h" in args or "--help" in args: print(USAGE); sys.exit(0)
_known = {"--rollback", "--skip-tests", "--force", "--repo"}
_bad = [a for i, a in enumerate(args) if a not in _known and not (i > 0 and args[i - 1] == "--repo")]
if _bad or (args and args[-1] == "--repo"):
    print("x unknown or incomplete argument: " + " ".join(_bad or ["--repo"]) + " (nothing was changed)"); print(USAGE); sys.exit(2)
repo = os.path.abspath(args[args.index("--repo") + 1]) if "--repo" in args else os.getcwd()
def die(m): print("x " + m); sys.exit(1)
if not os.path.isdir(os.path.join(repo, "backend", "app")): die("not the scalp-app repo")
TESTS = ["backend/app/engine/vet", "backend/app/backtest/vet"]
EDITS = {
 'backend/app/config/strategy_loader.py': [('    #    (TD-207). The signal, the strikes and the wing are unchanged.\n    "VET_V1": {\n', '    #    (TD-207). The signal, the strikes and the wing are unchanged.\n    #    ── VET_MIN_PREMIUM_20261222 ── (TD-324) no entry in an option under ₹30. On 22 Dec 2026\n    #    LIVE sold 25350PE at ₹11.15 at 14:00 on expiry day: about ₹390 a lot to gain after\n    #    charges, ₹2,857 a lot to lose. 2020-01-01..2026-12-21 at 10 lots, ₹0.25 slippage a leg:\n    #    ₹107.9L / max DD ₹4.05L vs ₹106.2L / ₹4.07L without it. A risk rule, not a profit rule.\n    "VET_V1": {\n'), ('a 2nd flip exits and stays flat till the next session)\n\n        # ── selection filters (0 = off) ──\n        "premium_min": 0,\n', 'a 2nd flip exits and stays flat till the next session)\n\n        # ── selection filters (0 = off) ──\n        # ── VET_MIN_PREMIUM_20261222 ── (was 0) a cheaper pick is skipped and asked again at the\n        # next 5m bar, as the backtest. premium_min_set marks a file whose value was seen on the\n        # Settings page: see _vet_min_premium_move for one saved before this.\n        "premium_min": 30,\n        "premium_min_set": True,\n'), ('def _get_strategy_path(strategy_id: str) -> Path:\n', '# ── VET_MIN_PREMIUM_20261222 ── (TD-324) until this release every VET_V1.json was saved with\n# premium_min 0, a key the Settings page never showed, so nobody chose it. A file without\n# premium_min_set that sells options gets the ₹30 default. Read-time only (file untouched). The\n# next save writes premium_min_set, and from then on the file\'s value is followed, 0 (off) too.\ndef _vet_min_premium_move(saved, merged: dict) -> None:\n    if not isinstance(saved, dict) or "premium_min_set" in saved:\n        return\n    try:\n        if float(saved.get("premium_min") or 0) == 0:\n            sells = str(merged.get("leg_action") or "").upper() == "SELL"\n            merged["premium_min"] = DEFAULT_STRATEGY_CONFIGS["VET_V1"]["premium_min"] if sells else 0\n    except (TypeError, ValueError) as e:\n        write_audit_log(f"[CONFIG][VET_MIN_PREMIUM] skipped: {e!r}")\n\n\ndef _get_strategy_path(strategy_id: str) -> Path:\n'), ('    # BACKTEST override (no-op when unset) — LAST step so it wins over disk.\n    return _apply_bt_override(strategy_id, merged), False\n', '    if strategy_id == "VET_V1":   # ── VET_MIN_PREMIUM_20261222 ──\n        _vet_min_premium_move(cfg, merged)\n\n    # BACKTEST override (no-op when unset) — LAST step so it wins over disk.\n    return _apply_bt_override(strategy_id, merged), False\n')],
 'backend/app/backtest/replay/live_replay.py': [('                SL.deep_update(cfg, json.load(f) or {})\n            src = "settings"\n', '                saved = json.load(f) or {}\n            SL.deep_update(cfg, saved)\n            if sid == "VET_V1":   # ── VET_MIN_PREMIUM_20261222 ── the value the live engine reads\n                SL._vet_min_premium_move(saved, cfg)\n            src = "settings"\n')],
 'backend/app/engine/vet/vet_manager.py': [('            write_audit_log(f"[VET][MGR] {pick[\'tradingsymbol\']} premium {px} "\n                            f"outside [{pmin},{pmax}] — no entry")\n', '            why = f"under the ₹{pmin:g} minimum" if pmin > 0 and px < pmin else f"over the ₹{pmax:g} maximum"\n            write_audit_log(f"[VET][MGR] {pick[\'tradingsymbol\']} premium ₹{px:g} is {why} — "   # ── VET_MIN_PREMIUM_20261222 ──\n                            f"no entry")\n')],
 'backend/app/engine/vet/vet_selection_loop.py': [('    new = {"atm_offset": cfg.get("atm_offset", old["atm_offset"]),\n           "atm_offset_by_dte": cfg.get("atm_offset_by_dte") or {}}\n    if (int(old["atm_offset"] or 0) == int(new["atm_offset"] or 0)\n            and (old["atm_offset_by_dte"] or {}) == new["atm_offset_by_dte"]):\n        return None\n    was = _strike_label(old)\n    manager.cfg.update(new)\n    return f"{was} → {_strike_label(new)}"\n', '    new = {"atm_offset": cfg.get("atm_offset", old["atm_offset"]),\n           "atm_offset_by_dte": cfg.get("atm_offset_by_dte") or {}}\n    said = []\n    # ── VET_MIN_PREMIUM_20261222 ── the minimum premium follows Settings the same way\n    try:\n        p_old = float(manager.cfg.get("premium_min") or 0)\n        p_new = float(cfg.get("premium_min", p_old) or 0)\n        if p_new != p_old:\n            manager.cfg["premium_min"] = p_new\n            said.append(f"minimum premium ₹{p_old:g} → " + (f"₹{p_new:g}" if p_new > 0 else "off"))\n    except (TypeError, ValueError) as e:\n        write_audit_log(f"[VET][MGR] minimum premium not read ({e!r}) — unchanged")\n    if not (int(old["atm_offset"] or 0) == int(new["atm_offset"] or 0)\n            and (old["atm_offset_by_dte"] or {}) == new["atm_offset_by_dte"]):\n        manager.cfg.update(new)\n        said.insert(0, f"{_strike_label(old)} → {_strike_label(new)}")\n    return "; ".join(said) or None\n')],
 'backend/app/api/vet_state_routes.py': [('        "hedge_max_premium": cfg.get("hedge_max_premium"),\n    }\n', '        "hedge_max_premium": cfg.get("hedge_max_premium"),\n        "premium_min": cfg.get("premium_min"),   # ── VET_MIN_PREMIUM_20261222 ──\n    }\n')],
 'frontend/src/strategies/vet/VETPanel.jsx': [('        {cfg.hedge_enabled ? ` · wing ≤ ₹${cfg.hedge_max_premium}` : ""} · today', '        {cfg.hedge_enabled ? ` · wing ≤ ₹${cfg.hedge_max_premium}` : ""}{Number(cfg.premium_min) > 0 ? ` · min premium ₹${cfg.premium_min}` : ""} · today')],
 'frontend/src/pages/Settings.jsx': [('  max_trades_per_day: 2,   // ── VET_ED31_20261213 ── (was 0; Bible Ed. 3.1: the opening entry + one flip)\n', "  max_trades_per_day: 2,   // ── VET_ED31_20261213 ── (was 0; Bible Ed. 3.1: the opening entry + one flip)\n  premium_min: 30,         // ── VET_MIN_PREMIUM_20261222 ── (was 0 = off, and not shown)\n  premium_min_set: true,   // saved with it: the loader then follows the file's value, 0 too\n"), ('                {/* ── VET_SLTP_LIVE_20261015 ── SL/TP now applied live (backtest parity) */}\n', '                {/* ── VET_MIN_PREMIUM_20261222 ── (TD-324) */}\n                <Field label="Minimum Premium ₹ (0 = off)" helper="Default ₹30 (22 Dec 2026; was off). The chosen strike is not traded while its price is under this: there is little left to earn and the loss stays large. Velvet looks again at every 5-minute bar until the Entry Cutoff, and trades if the price is high enough by then. A flip still closes the open position. Study 2020 – 21 Dec 2026 at 10 lots with ₹0.25 slippage: ₹107.9L / max DD ₹4.05L against ₹106.2L / ₹4.07L without it; ₹50 earned the same with a larger drawdown (₹4.59L). Applies to the next entry, also mid-session.">\n                  <Input type="number" min="0" value={vetConfig.premium_min ?? 30}\n                    onChange={(e) => updateVET(["premium_min"], Math.max(0, Number(e.target.value) || 0))}\n                    style={{ maxWidth: 90 }} />\n                </Field>\n                {/* ── VET_SLTP_LIVE_20261015 ── SL/TP now applied live (backtest parity) */}\n'), ('plan ≈ ₹6L) ← defaults</div>\n                  <div style={{ marginTop: 4 }}>Edition 3 (no cap', "plan ≈ ₹6L) ← defaults</div>\n                  <div style={{ marginTop: 4 }}>Since 22 Dec 2026 also a minimum premium of ₹30 (TD-324), a risk rule: the study's result is about the same with and without it.</div>\n                  <div style={{ marginTop: 4 }}>Edition 3 (no cap")],
 'frontend/src/pages/Backtest.jsx': [('useState(vetSaved.premMin ?? 0);\n  const [vetPremMax,', 'useState(vetSaved.premMin ?? 30);   // ── VET_MIN_PREMIUM_20261222 ── (was 0; TD-324, = the live default)\n  const [vetPremMax,'), ('is skipped (diag premium_veto_entries). Ignored in premium mode."', 'is skipped (diag premium_veto_entries) and asked again at the next bar. Default 30, as live (Settings → VET → Minimum Premium). Ignored in premium mode."')],
 'license_server/strategy_defaults.json': [('    "min_entry_dte": 0,\n    "min_entry_volume": 0,\n    "premium_max": 0,\n    "premium_min": 0,\n    "quantity": {\n      "lot_size": 65\n    },\n    "range_len": 0.618,', '    "min_entry_dte": 0,\n    "min_entry_volume": 0,\n    "premium_max": 0,\n    "premium_min": 30,\n    "premium_min_set": true,\n    "quantity": {\n      "lot_size": 65\n    },\n    "range_len": 0.618,')],
 'monitor_server/support_labels.py': [('        "atm_offset_by_dte": "ATM offset by days to expiry",\n', '        "atm_offset_by_dte": "ATM offset by days to expiry",\n        "premium_min": "Minimum Premium ₹ (0 = off)",\n')],
 'monitor_server/support_schema.py': [("                        'ctls': [{'ctl': 'json', 'hint': 'DAYS:OFFSET pairs', 'path': 'atm_offset_by_dte'}]},\n", "                        'ctls': [{'ctl': 'json', 'hint': 'DAYS:OFFSET pairs', 'path': 'atm_offset_by_dte'}]},\n                       {'kind': 'field',\n                        'label': 'Minimum Premium ₹ (0 = off)',\n                        'helper': 'Default ₹30 (22 Dec 2026; was off). The chosen strike is not traded while its price is under '\n                                  'this: there is little left to earn and the loss stays large. Velvet looks again at every '\n                                  '5-minute bar until the Entry Cutoff, and trades if the price is high enough by then. A flip '\n                                  'still closes the open position. Study 2020 – 21 Dec 2026 at 10 lots with ₹0.25 slippage: '\n                                  '₹107.9L / max DD ₹4.05L against ₹106.2L / ₹4.07L without it; ₹50 earned the same with a '\n                                  'larger drawdown (₹4.59L). Applies to the next entry, also mid-session.',\n                        'ctls': [{'ctl': 'number', 'min': 0, 'path': 'premium_min', 'default': 30}]},\n")],
}
NEW = {
 'backend/app/engine/vet/test_vet_min_premium.py': '# backend/app/engine/vet/test_vet_min_premium.py\n#\n# ── VET_MIN_PREMIUM_20261222 ── Velvet takes no option under ₹30 (TD-324). 22 Dec 2026, LIVE:\n# NIFTY26D2225350PE sold at ₹11.15 at 14:00 on expiry day.\n#\n#   TC-VET-0415  live default: premium_min 30, with premium_min_set\n#   TC-VET-0416  manager: an ₹11.15 pick is not traded and the log says why; the same signal trades at the\n#                next bar once the price is ₹30; exactly ₹30 is allowed; 0 = off trades the ₹11.15 one\n#   TC-VET-0417  manager: a refused pick uses none of the day\'s 2 entries; a flip whose new side is too\n#                cheap still closes the open position\n#   TC-VET-0418  loader: a file saved before this (premium_min 0, no premium_min_set) reads ₹30 and stays\n#                untouched on disk; a BUY config and a typed value keep theirs\n#   TC-VET-0419  loader: once saved from Settings the file\'s value is followed, 0 (off) too\n#   TC-VET-0420  loop: a Settings change reaches the running manager, alone or with the strike keys; a\n#                degraded or unreadable value changes nothing\n#   TC-VET-0421  the live-replay view reads the same value as the live engine\n#   TC-VET-0422  backtest runner: with 30 every trade entered at ₹30 or more, the skips are counted, and a\n#                skipped signal is taken at a later bar; the runner\'s own default stays 0 (old runs repeat)\n#\n# Run from backend/:  python app/engine/vet/test_vet_min_premium.py\n\nfrom __future__ import annotations\n\nimport json\nimport os\nimport sys\nimport tempfile\nfrom datetime import date\nfrom pathlib import Path\n\nHOME = tempfile.mkdtemp(prefix="vet_min_prem_home_")   # throw-away HOME (DEF-113)\nos.environ["HOME"] = os.environ["USERPROFILE"] = HOME\nfor _v in ("SCALP_APP_HOME", "DB_PATH", "SCALP_DATA_DIR"):\n    os.environ.pop(_v, None)\nBACKEND = Path(__file__).resolve().parents[3]\nsys.path.insert(0, str(BACKEND))\nsys.path.insert(0, str(BACKEND / "app" / "backtest" / "vet"))\n\nfrom app.backtest.replay import live_replay as LR  # noqa: E402\nfrom app.config import strategy_loader as SL  # noqa: E402\nfrom app.engine.vet import vet_manager as VM, vet_selection_loop as LOOP  # noqa: E402\nfrom app.engine.vet.vet_common import VetRepo  # noqa: E402\nfrom app.engine.vet.vet_live_core import FLIP  # noqa: E402\n\nN, FAILS = [0], []\n\n\ndef chk(name, cond, detail=""):\n    N[0] += 1\n    print(("  PASS  " if cond else "  FAIL  ") + name + ("" if cond else f"  {detail}"))\n    if not cond:\n        FAILS.append(name)\n\n\nD = SL.DEFAULT_STRATEGY_CONFIGS["VET_V1"]\nprint("── default ──")\nchk("TC-VET-0415 default is ₹30, marked as seen", D["premium_min"] == 30 and D["premium_min_set"] is True)\n\nprint("── manager ──")\nLOG = []\n_real_log = VM.write_audit_log\nVM.write_audit_log = lambda m, *a, **k: (LOG.append(str(m)), _real_log(m, *a, **k))\nPX = {"CE": 11.15, "PE": 11.15}\nSPOT = 25373.0\n\n\ndef chain(side, ts):\n    """ATM costs PX[side]; far strikes fall to wing prices."""\n    out = []\n    for k in range(24500, 26300, 50):\n        otm = (k - 25350) if side == "CE" else (25350 - k)\n        px = PX[side] - otm * 0.05 if otm >= 0 else PX[side] - otm\n        out.append({"tradingsymbol": f"NIFTY26D22{k}{side}", "token": k, "strike": float(k), "expiry": "2026-12-22",\n                    "instrument_type": side, "ltp": round(max(0.05, px), 2)})\n    return out\n\n\ndef mk(**extra):\n    cfg = {**json.loads(json.dumps(D)), "_spot": SPOT, "atm_offset": 0, "atm_offset_by_dte": {}, **extra}\n    repo = VetRepo(os.path.join(tempfile.mkdtemp(prefix="vet_mp_"), "v.db"))\n    repo.ensure_schema()\n    return VM.VetManager(cfg, repo=repo, chain_fn=chain, quote_fn=lambda s: 20.0, executor=None, mode="PAPER")\n\n\nT0 = 1797928200    # 22 Dec 2026, 14:00 IST\nm = mk()\np = m.open_position("PE", ts=T0, bar_ts=T0, condition=1)\nchk("TC-VET-0416 ₹11.15 is not traded", p is None and m.pos is None, p)\nchk("TC-VET-0416 …and the log says why", any("11.15 is under the ₹30 minimum" in x for x in LOG), LOG[-3:])\nchk("TC-VET-0417 a refused pick uses none of the day\'s entries", m._day_entries == 0, m._day_entries)\nPX["PE"] = 29.95\nchk("TC-VET-0416 ₹29.95 is not traded", m.open_position("PE", ts=T0 + 300, bar_ts=T0 + 300, condition=1) is None)\nPX["PE"] = 30.0\np = m.open_position("PE", ts=T0 + 600, bar_ts=T0 + 600, condition=1)\nchk("TC-VET-0416 exactly ₹30 trades at a later bar, with its wing",\n    p is not None and p["main"]["strike"] == 25350 and p["wing"] is not None, p)\nr = m.on_decision({"action": FLIP, "side": "CE", "bar_ts": T0 + 900, "condition": -1, "reason": "FLIP"}, ts=T0 + 900)\nchk("TC-VET-0417 a flip into an ₹11.15 option closes the open one and stays flat",\n    r and r["flip"] and r["closed"] and not r["opened"] and m.pos is None, r)\nPX["PE"] = 11.15\nm0 = mk(premium_min=0)\nchk("TC-VET-0416 0 = off trades the ₹11.15 one", m0.open_position("PE", ts=T0, bar_ts=T0, condition=1) is not None)\n\nprint("── loader ──")\npath = SL._get_strategy_path("VET_V1")\nchk("the suite writes only under its own HOME", str(path).startswith(HOME) or str(path).startswith(os.path.realpath(HOME)), path)\npath.parent.mkdir(parents=True, exist_ok=True)\nOLD = {k: v for k, v in D.items() if k != "premium_min_set"}\n\n\ndef saved(**kw):\n    path.write_text(json.dumps({**OLD, "premium_min": 0, **kw}))\n    return SL.load_strategy_config("VET_V1")\n\n\nc = saved(trade_execution_mode="LIVE", quantity={"lot_size": 65, "lots": 1})\nchk("TC-VET-0418 a file saved before this reads ₹30; its other values stay",\n    c["premium_min"] == 30 and c["trade_execution_mode"] == "LIVE" and c["quantity"]["lots"] == 1, c)\nraw = json.loads(path.read_text())\nchk("TC-VET-0418 …and the file is untouched", raw["premium_min"] == 0 and "premium_min_set" not in raw)\nchk("TC-VET-0421 the replay view reads ₹30 too", LR.live_cfg("VET_V1")[0].get("premium_min") == 30)\nchk("TC-VET-0418 a BUY config keeps 0", saved(leg_action="BUY")["premium_min"] == 0)\nchk("TC-VET-0418 a typed value stays", saved(premium_min=45)["premium_min"] == 45)\nraw = {k: v for k, v in OLD.items() if k != "premium_min"}\npath.write_text(json.dumps(raw))\nchk("TC-VET-0418 a file without the key reads ₹30", SL.load_strategy_config("VET_V1")["premium_min"] == 30)\nc = saved()\nSL.save_strategy_config("VET_V1", {**c, "premium_min": 0})\nchk("TC-VET-0419 0 saved from Settings is followed", SL.load_strategy_config("VET_V1")["premium_min"] == 0\n    and LR.live_cfg("VET_V1")[0].get("premium_min") == 0)\nSL.save_strategy_config("VET_V1", {**c, "premium_min": 40})\nchk("TC-VET-0419 40 saved from Settings is followed", SL.load_strategy_config("VET_V1")["premium_min"] == 40)\n\nprint("── Settings change while running ──")\nm = mk()\nkeep = {"atm_offset": 0, "atm_offset_by_dte": {}}\nsync = LOOP.sync_strike_offsets\nchk("TC-VET-0420 nothing changed → None", sync(m, lambda: ({**keep, "premium_min": 30}, False)) is None)\nch = sync(m, lambda: ({**keep, "premium_min": 45}, False))\nchk("TC-VET-0420 45 is followed", ch == "minimum premium ₹30 → ₹45" and m.cfg["premium_min"] == 45, ch)\nch = sync(m, lambda: ({"atm_offset": -1, "atm_offset_by_dte": {}, "premium_min": 0}, False))\nchk("TC-VET-0420 off, together with a strike change", ch == "offset +0 every day → offset -1 every day; minimum premium ₹45 → off"\n    and m.cfg["premium_min"] == 0 and m.cfg["atm_offset"] == -1, ch)\nchk("TC-VET-0420 a degraded read changes nothing", sync(m, lambda: ({"premium_min": 30}, True)) is None and m.cfg["premium_min"] == 0)\nm.cfg["premium_min"] = 30\nchk("TC-VET-0420 an unreadable value changes nothing",\n    sync(m, lambda: ({"atm_offset": -1, "atm_offset_by_dte": {}, "premium_min": "x"}, False)) is None and m.cfg["premium_min"] == 30)\n\nprint("── backtest runner ──")\nfrom app.backtest.vet import backtest_vet_runner as RUN  # noqa: E402\nfrom test_vet_dte_lots import build_corpus  # noqa: E402\ndb = os.path.join(tempfile.mkdtemp(prefix="vet_mp_bt_"), "c.db")\nbuild_corpus(db)\n\n\ndef bt(**kw):\n    return RUN.run_vet_backtest(db_path=db, strategy_id="VET_V1", underlying="NIFTY", date_from=date(2024, 1, 22),\n                                date_to=date(2024, 3, 22),\n                                config_override={"timeframe_minutes": 5, "lots": 10, "underlying": "NIFTY", "leg_action": "SELL",\n                                                 "atm_offset": 0, "hedge_enabled": True, "hedge_max_premium": 4, "eod_square": False,\n                                                 "rollover_enabled": False, "entry_cutoff_time": "15:00", **kw})\n\n\na, b = bt(), bt(premium_min=30)\nea, eb = [t.entry_price for t in a["trades"]], [t.entry_price for t in b["trades"]]\nchk("TC-VET-0422 the corpus has entries under ₹30 to refuse", len(ea) > 10 and min(ea) < 30, (len(ea), ea and min(ea)))\nchk("TC-VET-0422 with 30 none is under ₹30", eb and min(eb) >= 30, eb and min(eb))\nchk("TC-VET-0422 the skips are counted", b["summary"]["diag_vet"]["premium_veto_entries"] > 0\n    and a["summary"]["diag_vet"]["premium_veto_entries"] == 0)\nta, tb = {t.entry_ts for t in a["trades"]}, {t.entry_ts for t in b["trades"]}\nlow = [t for t in a["trades"] if t.entry_price < 30]\nchk("TC-VET-0422 a skipped signal is taken at a later bar", any(any(t.entry_ts < x <= t.entry_ts + 6 * 3600 for x in tb - ta) for t in low))\nchk("TC-VET-0422 the runner\'s own default stays 0", float(RUN.DEFAULT_VET_CONFIG["premium_min"]) == 0.0)\n\nif FAILS:\n    print(f"\\n{len(FAILS)} of {N[0]} FAILED")\n    sys.exit(1)\nprint(f"\\nALL {N[0]} VET MINIMUM PREMIUM CHECKS PASSED")\n',
}
def copies(rel):
    yield os.path.join(repo, rel)
    for a, b in BUILD.items():
        if rel.startswith(a) and os.path.isdir(os.path.join(repo, b)):
            yield os.path.join(repo, b + rel[len(a):])
def rd(p): return open(p, encoding="utf-8").read()
def wr(p, s): open(p, "w", encoding="utf-8").write(s)
def repo_map():
    for gen, a_ in (("scripts/gen_repo_map.py", []), ("scripts/regression/master_suite.py", ["refresh"])):
        g = os.path.join(repo, gen)
        if os.path.exists(g):
            r = subprocess.run([sys.executable, g] + a_, cwd=repo, capture_output=True, text=True)
            if r.returncode: print(f"  !! {gen} {' '.join(a_)} failed - pre-commit will refresh it")
def applied(cur, rel): return all(nw in cur for _, nw in EDITS[rel])
if "--rollback" in args:
    n = 0
    for rel in EDITS:
        for p in copies(rel):
            if not os.path.exists(p): continue
            cur, bak = rd(p), p + ".bak-" + FENCE
            if not applied(cur, rel):
                if os.path.exists(bak): print("  not applied here, backup left:", os.path.relpath(bak, repo))
                continue
            back = cur                     # take out exactly what was put in: a later edit elsewhere in the file stays
            for old, nw in reversed(EDITS[rel]): back = back.replace(nw, old)
            wr(p, back); n += 1
            if os.path.exists(bak): os.remove(bak)
    for rel, body in NEW.items():
        for p in copies(rel):
            if not os.path.exists(p): continue
            if rd(p) != body: print("  changed since apply, left as is:", os.path.relpath(p, repo)); continue
            os.remove(p); n += 1
            d = os.path.dirname(p)
            if os.path.isdir(os.path.join(d, "__pycache__")) and not [x for x in os.listdir(d) if x != "__pycache__"]:
                shutil.rmtree(os.path.join(d, "__pycache__"), ignore_errors=True)
            if os.path.isdir(d) and not os.listdir(d): os.rmdir(d)
    repo_map(); print(f"rolled back {n} file(s)"); sys.exit(0)
for _pf, _fence in PARENTS.items():
    if not os.path.exists(os.path.join(repo, _pf)): die(f"{_pf} missing")
    if _fence not in rd(os.path.join(repo, _pf)): die(f"parent fence {_fence} missing in {_pf}")
plan = []
for rel in EDITS:
    for p in copies(rel):
        if not os.path.exists(p): die(f"{os.path.relpath(p, repo)} missing")
        cur = rd(p)
        if applied(cur, rel): print("  already applied:", os.path.relpath(p, repo)); continue
        if FENCE in cur: die(f"{os.path.relpath(p, repo)} carries {FENCE} but not this change: half applied or edited; --rollback first")
        new = cur
        for old, nw in EDITS[rel]:
            if new.count(old) != 1: die(f"{os.path.relpath(p, repo)}: expected 1 match, found {new.count(old)}: {old[:80]!r}")
            new = new.replace(old, nw)
        plan.append((p, cur, new))
for rel, body in NEW.items():
    for p in copies(rel):
        if os.path.exists(p) and rd(p) == body: print("  already applied:", os.path.relpath(p, repo)); continue
        if os.path.exists(p): die(f"{os.path.relpath(p, repo)} exists with other content")
        plan.append((p, None, body))
if not plan: print("ok already applied"); sys.exit(0)
st = subprocess.run(["git", "status", "--porcelain", "--"] + [os.path.relpath(p, repo) for p, _, _ in plan], cwd=repo, capture_output=True, text=True).stdout
if st.strip() and "--force" not in args: die("uncommitted changes on a target:\n" + st)
def _term(*_): raise KeyboardInterrupt   # a kill (SIGTERM) restores like Ctrl-C
signal.signal(signal.SIGTERM, _term)
done, made = [], []
def undo():
    for p, cur in reversed(done):
        if cur is None:
            if os.path.exists(p): os.remove(p)
        else:
            wr(p, cur)
            if os.path.exists(p + ".bak-" + FENCE): os.remove(p + ".bak-" + FENCE)
    for d in reversed(made):
        shutil.rmtree(os.path.join(d, "__pycache__"), ignore_errors=True)
        if os.path.isdir(d) and not os.listdir(d): os.rmdir(d)
    repo_map()
try:
    for p, cur, new in plan:
        d = os.path.dirname(p)
        if not os.path.isdir(d): os.makedirs(d); made.append(d)
        if cur is not None: wr(p + ".bak-" + FENCE, cur)
        done.append((p, cur)); wr(p, new)
        print("  " + ("wrote" if cur is None else "patched"), os.path.relpath(p, repo))
except BaseException as e:
    undo(); die(f"write failed {e!r} - restored")
repo_map()
if "--skip-tests" not in args:
    rs = os.path.join(repo, "scripts", "run_suites.py")   # every suite gets a throw-away HOME (DEF-094, DEF-113)
    home = tempfile.mkdtemp(prefix="vet_min_premium_")
    env = dict(os.environ, HOME=home, TMPDIR=home)
    try:
        r = subprocess.run([sys.executable, rs] + TESTS, cwd=repo, env=env, capture_output=True, text=True)
    except BaseException:   # Ctrl-C or a kill mid-test: never leave the change applied but untested
        undo(); shutil.rmtree(home, ignore_errors=True); die("interrupted during the tests - restored")
    shutil.rmtree(home, ignore_errors=True)
    print("  " + ((r.stdout.strip().splitlines() or [""])[-1] or r.stderr.strip()[-300:]))
    if r.returncode or "No such file" in r.stdout:
        print(r.stdout[-3000:])
        undo(); die("suites failed - restored")
print(f"ok {FENCE} applied. Velvet takes no option under ₹30. Commit the changed files and this script.")
