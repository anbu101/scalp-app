#!/usr/bin/env python3
# apply_trust_parity.py — fence TRUST_PARITY_20261217 (parents: TRUST_BRIDGE_20261217, PARITY_RECHECK_20261202,
#   PARITY_CARD_20261031)
# 17 Dec 2026 (TD-278, phase P2 part 3 of the backtest-trust design TD-273): the parity module's part of the
# bridge. Apply after apply_trust_bridge.py is committed.
#   * parity_core.run_day(…, legs_raw=, cfg_provider=): parity can compare trades that did not happen on this
#     machine (a VPS's LIVE book from its mirror) at the settings they ran with. Defaults unchanged.
#   * A closed leg whose exit price the store does not have is "price unknown" (P/L left out, a note says so);
#     it was read as an exit at ₹0. A backtest exit AT ₹0 is a price; it was read as "no exit".
#   * The Velvet runner still writes ONE row per position, and now also says what its folded wing was
#     (wing_symbol, wing_entry_price, wing_exit_price, wing_gross, wing_charges on the trade row; parity's
#     normalised leg carries it as "wing"; the trust replay keeps it).
#   * The daily parity card shows its Live column, the L gap and the slippage column only when this machine's
#     own parity has a LIVE book; without one the card is "Backtest · Paper" (LIVE is in the trust line).
# Tests: backend/app/trust/test_trust_parity.py TC-TRUST-0081..0086; the parity, VET and IC suites unchanged.
# Run: python3 apply_trust_parity.py   Undo: --rollback   Flags: --repo PATH, --skip-tests, --force
import os, shutil, signal, subprocess, sys, tempfile
FENCE = "TRUST_PARITY_20261217"
PARENTS = {"backend/app/trust/trust_replay.py": "TRUST_BRIDGE_20261217",
           "backend/app/parity/parity_core.py": "PARITY_RECHECK_20261202",
           "backend/app/parity/parity_card.py": "PARITY_CARD_20261031"}
BUILD = {"backend/": "desktop/src-tauri/backend/", "frontend/": "desktop/src-tauri/frontend/"}
args = sys.argv[1:]
USAGE = "usage: python3 apply_trust_parity.py [--rollback] [--skip-tests] [--force] [--repo PATH]"
if "-h" in args or "--help" in args: print(USAGE); sys.exit(0)
_known = {"--rollback", "--skip-tests", "--force", "--repo"}
_bad = [a for i, a in enumerate(args) if a not in _known and not (i > 0 and args[i - 1] == "--repo")]
if _bad or (args and args[-1] == "--repo"):
    print("x unknown or incomplete argument: " + " ".join(_bad or ["--repo"]) + " (nothing was changed)"); print(USAGE); sys.exit(2)
repo = os.path.abspath(args[args.index("--repo") + 1]) if "--repo" in args else os.getcwd()
def die(m): print("x " + m); sys.exit(1)
if not os.path.isdir(os.path.join(repo, "backend", "app")): die("not the scalp-app repo")
TESTS = ["backend/app/trust", "backend/app/parity", "backend/app/backtest/vet", "backend/app/backtest/ic"]
EDITS = {
 "backend/app/parity/parity_core.py": [
  [
   "                    \"exit\": None if is_open else float(l.get(\"exit\") or 0), \"reason\": None if is_open else l.get(\"reason\"),",
   "                    # ── TRUST_PARITY_20261217 ── a closed leg the store has no exit price for is \"price unknown\",\n                    # never an exit at ₹0 (a short would read as its whole premium kept)\n                    \"exit\": None if is_open or l.get(\"exit\") in (None, \"\") else float(l[\"exit\"]),\n                    \"reason\": None if is_open else l.get(\"reason\"),"
  ],
  [
   "    if stale:                                              # ── PARITY_STALE_20261107 ──\n        shown",
   "    _nopx = [x for x in out if not x[\"open\"] and x[\"exit\"] is None]   # ── TRUST_PARITY_20261217 ──\n    if _nopx:\n        warns.append(f\"{len(_nopx)} closed leg(s) with no exit price in the app's records \"\n                     f\"({', '.join(x['symbol'] for x in _nopx[:3])}{' …' if len(_nopx) > 3 else ''}): \"\n                     \"their P/L is left out, not counted as an exit at ₹0\")\n    if stale:                                              # ── PARITY_STALE_20261107 ──\n        shown"
  ],
  [
   "\"entry\": float(_g(t, \"entry_price\") or 0), \"exit\": (float(_g(t, \"exit_price\")) if _g(t, \"exit_price\") else None),",
   "\"entry\": float(_g(t, \"entry_price\") or 0),\n            # ── TRUST_PARITY_20261217 ── an exit AT ₹0 (a wing that expired worthless) is a price, not \"no exit\"\n            \"exit\": (float(_g(t, \"exit_price\")) if _g(t, \"exit_price\") is not None else None),"
  ],
  [
   "            \"wing_modelled\": bool(_g(t, \"synthetic\")) and not sym.upper().startswith(\"SYN\")}",
   "            \"wing_modelled\": bool(_g(t, \"synthetic\")) and not sym.upper().startswith(\"SYN\"),\n            # ── TRUST_PARITY_20261217 ── the wing a runner folds into this row (Velvet), when it says so\n            **({\"wing\": {\"symbol\": str(_g(t, \"wing_symbol\")), \"entry\": _g(t, \"wing_entry_price\"),\n                         \"exit\": _g(t, \"wing_exit_price\"), \"gross\": _g(t, \"wing_gross\"),\n                         \"charges\": _g(t, \"wing_charges\")}} if _g(t, \"wing_symbol\") else {})}"
  ],
  [
   "def _day_variants(sid: str, cfg_day: date, d: date, cfg_raw: dict, cfg0: dict,\n                  notes: List[str]) -> Tuple[List[dict], dict]:",
   "def _day_variants(sid: str, cfg_day: date, d: date, cfg_raw: dict, cfg0: dict,\n                  notes: List[str], cfg_provider=None) -> Tuple[List[dict], dict]:"
  ],
  [
   "            got, enotes = config_for(e, sid)\n        except Exception:",
   "            got, enotes = (cfg_provider or config_for)(e, sid)   # ── TRUST_PARITY_20261217 ──\n        except Exception:"
  ],
  [
   "def run_day(sid: str, d: date, book: str = \"PAPER\", main_path=None) -> dict:\n    t0 = time.time()\n    if sid not in SUPPORTED:\n        return {\"ok\": False, \"error\": f\"{sid} has no parity support (backtest runner missing or not wired)\"}\n    legs, anotes = app_legs(sid, d)\n",
   "def run_day(sid: str, d: date, book: str = \"PAPER\", main_path=None, legs_raw: Optional[List[dict]] = None,\n            cfg_provider=None) -> dict:\n    \"\"\"── TRUST_PARITY_20261217 ── (TD-278) `legs_raw`: the app-side legs of this strategy in the store's shape\n    (what fleet_today_routes._legs_for returns), for trades that did not happen on this machine (a VPS's LIVE\n    book read from its mirror). `cfg_provider(day, sid, until=None) -> (settings | None, notes)`: the settings\n    those trades ran with, in place of this machine's recorder. Both default to this machine's own, as before.\"\"\"\n    t0 = time.time()\n    if sid not in SUPPORTED:\n        return {\"ok\": False, \"error\": f\"{sid} has no parity support (backtest runner missing or not wired)\"}\n    legs, anotes = app_legs(sid, d) if legs_raw is None else app_legs(sid, d, raw=legs_raw)\n"
  ],
  [
   "    cfg, cnotes = config_for(cfg_day, sid, until=d)        # ── PARITY_CFG_FALLBACK_20261102 ──",
   "    cfg, cnotes = (cfg_provider or config_for)(cfg_day, sid, until=d)   # ── PARITY_CFG_FALLBACK_20261102 ── ── TRUST_PARITY_20261217 ──"
  ],
  [
   "    variants, day_var = _day_variants(sid, cfg_day, d, cfg_raw, cfg, notes)",
   "    variants, day_var = _day_variants(sid, cfg_day, d, cfg_raw, cfg, notes, cfg_provider=cfg_provider)"
  ]
 ],
 "backend/app/backtest/ic/backtest_ic_runner.py": [
  [
   "    synth_kind: Optional[str] = field(default=None)   # short|wing|adjust|dark\n",
   "    synth_kind: Optional[str] = field(default=None)   # short|wing|adjust|dark\n    # ── TRUST_PARITY_20261217 ── the wing a runner folds into this row (Velvet keeps ONE row per position: pnl,\n    # charges and net_pnl are the pair). Not named hedge_*: backtest_repo switches on hasattr(t, \"hedge_symbol\").\n    wing_symbol: Optional[str] = field(default=None)\n    wing_entry_price: Optional[float] = field(default=None)\n    wing_exit_price: Optional[float] = field(default=None)\n    wing_gross: Optional[float] = field(default=None)\n    wing_charges: Optional[float] = field(default=None)\n"
  ]
 ],
 "backend/app/backtest/vet/backtest_vet_runner.py": [
  [
   "        if pos.hedge_symbol:\n            hx = _mark_hedge(pos, _day_ctx[\"day\"], exit_ts)",
   "        _wing = {}                                         # ── TRUST_PARITY_20261217 ── the folded wing, exposed\n        if pos.hedge_symbol:\n            hx = _mark_hedge(pos, _day_ctx[\"day\"], exit_ts)"
  ],
  [
   "            gross += h_gross\n            charges += h_charges\n            diag[\"hedge_cost_total\"] += round(h_gross - h_charges, 2)",
   "            gross += h_gross\n            charges += h_charges\n            _wing = {\"wing_symbol\": pos.hedge_symbol, \"wing_entry_price\": round(float(pos.hedge_entry_px), 2),\n                     \"wing_exit_price\": round(float(hx), 2), \"wing_gross\": round(h_gross, 2),\n                     \"wing_charges\": round(h_charges, 2)}\n            diag[\"hedge_cost_total\"] += round(h_gross - h_charges, 2)"
  ],
  [
   "            synth_kind=(\"hedge\" if pos.hedge_synth else None),\n        ))",
   "            synth_kind=(\"hedge\" if pos.hedge_synth else None),\n            **_wing,\n        ))"
  ]
 ],
 "backend/app/trust/trust_replay.py": [
  [
   "EXTRA = (\"condition\", \"expiry\", \"sl\", \"tp\")",
   "EXTRA = (\"condition\", \"expiry\", \"sl\", \"tp\", \"wing\")      # ── TRUST_PARITY_20261217 ── + the folded wing"
  ]
 ],
 "backend/app/parity/parity_card.py": [
  [
   "    L, R = 40, W - 40\n    t(L, 42, \"Backtest · Paper · Live\", 15, weight=\"bold\")",
   "    L, R = 40, W - 40\n    # ── TRUST_PARITY_20261217 ── (TD-278) LIVE trades on the VPS, and the trust line reports it. The card keeps\n    # its Live column, the L gap and the slippage column only on a machine whose own parity has a LIVE book.\n    has_live = any(r.get(\"live\") is not None or r.get(\"live_verdict\") for r in today) or any(\n        r.get(\"live\") is not None for r in hist)\n    has_slip = has_live or any(r.get(\"slip_n\") for r in today) or any(r.get(\"slip\") is not None for r in hist)\n    GX = (L + 840) if has_live else ((L + 770) if has_slip else (R - 14))      # where \"vs Backtest\" sits\n    t(L, 42, \"Backtest · Paper · Live\" if has_live else \"Backtest · Paper\", 15, weight=\"bold\")"
  ],
  [
   "            (\"Backtest\", L + 570, \"right\"), (\"Paper\", L + 665, \"right\"), (\"Live\", L + 750, \"right\"),\n            (\"vs Backtest\", L + 840, \"right\"), (\"Slippage\", R - 14, \"right\")]",
   "            (\"Backtest\", L + 570, \"right\"), (\"Paper\", L + 665, \"right\")] + (\n        [(\"Live\", L + 750, \"right\")] if has_live else []) + [(\"vs Backtest\", GX, \"right\")] + (\n        [(\"Slippage\", R - 14, \"right\")] if has_slip else [])"
  ],
  [
   "        t(L + 750, cy, _rs(r[\"live\"]), 8.5, pnl_col(r[\"live\"]), ha=\"right\")\n        gap = (r[\"paper\"] - r[\"bt\"]) if (r[\"paper\"] is not None and r[\"bt\"] is not None) else None\n        lgap = (r[\"live\"] - r[\"bt\"]) if (r[\"live\"] is not None and r[\"bt\"] is not None) else None\n        if lgap is not None:                               # paper on top, live underneath\n            t(L + 840, cy - 7, (\"P \" + _rs(gap)) if gap is not None else \"P —\", 8, pnl_col(gap), ha=\"right\")\n            t(L + 840, cy + 8, \"L \" + _rs(lgap), 7.5, pnl_col(lgap), ha=\"right\")\n        else:\n            t(L + 840, cy, _rs(gap), 8.5, pnl_col(gap), ha=\"right\")\n        sl = r[\"slip\"]\n        t(R - 14, cy,",
   "        if has_live:\n            t(L + 750, cy, _rs(r[\"live\"]), 8.5, pnl_col(r[\"live\"]), ha=\"right\")\n        gap = (r[\"paper\"] - r[\"bt\"]) if (r[\"paper\"] is not None and r[\"bt\"] is not None) else None\n        lgap = (r[\"live\"] - r[\"bt\"]) if (r[\"live\"] is not None and r[\"bt\"] is not None) else None\n        if lgap is not None:                               # paper on top, live underneath\n            t(GX, cy - 7, (\"P \" + _rs(gap)) if gap is not None else \"P —\", 8, pnl_col(gap), ha=\"right\")\n            t(GX, cy + 8, \"L \" + _rs(lgap), 7.5, pnl_col(lgap), ha=\"right\")\n        else:\n            t(GX, cy, _rs(gap), 8.5, pnl_col(gap), ha=\"right\")\n        sl = r[\"slip\"]\n        if has_slip:\n          t(R - 14, cy,"
  ],
  [
   "             (\"Σ Backtest\", L + 535, \"right\"), (\"Σ Paper\", L + 640, \"right\"), (\"Σ Live\", L + 735, \"right\"),\n             (\"vs Backtest\", L + 840, \"right\"), (\"Σ Slippage\", R - 14, \"right\")]",
   "             (\"Σ Backtest\", L + 535, \"right\"), (\"Σ Paper\", L + 640, \"right\")] + (\n        [(\"Σ Live\", L + 735, \"right\")] if has_live else []) + [(\"vs Backtest\", GX, \"right\")] + (\n        [(\"Σ Slippage\", R - 14, \"right\")] if has_slip else [])"
  ],
  [
   "        t(L + 735, cy, _rs(r[\"live\"]), 8.5, pnl_col(r[\"live\"]), ha=\"right\")\n        gap = r.get(\"gap_p\", (r[\"paper\"] - r[\"bt\"]) if r[\"paper\"] is not None else None)\n        lgap = r.get(\"gap_l\", (r[\"live\"] - r[\"bt\"]) if r[\"live\"] is not None else None)\n        if lgap is not None:\n            t(L + 840, cy - 7, (\"P \" + _rs(gap)) if gap is not None else \"P —\", 8, pnl_col(gap), ha=\"right\")\n            t(L + 840, cy + 8, \"L \" + _rs(lgap), 7.5, pnl_col(lgap), ha=\"right\")\n        else:\n            t(L + 840, cy, _rs(gap), 8.5, pnl_col(gap), ha=\"right\")\n        t(R - 14, cy,",
   "        if has_live:\n            t(L + 735, cy, _rs(r[\"live\"]), 8.5, pnl_col(r[\"live\"]), ha=\"right\")\n        gap = r.get(\"gap_p\", (r[\"paper\"] - r[\"bt\"]) if r[\"paper\"] is not None else None)\n        lgap = r.get(\"gap_l\", (r[\"live\"] - r[\"bt\"]) if r[\"live\"] is not None else None)\n        if lgap is not None:\n            t(GX, cy - 7, (\"P \" + _rs(gap)) if gap is not None else \"P —\", 8, pnl_col(gap), ha=\"right\")\n            t(GX, cy + 8, \"L \" + _rs(lgap), 7.5, pnl_col(lgap), ha=\"right\")\n        else:\n            t(GX, cy, _rs(gap), 8.5, pnl_col(gap), ha=\"right\")\n        if has_slip:\n          t(R - 14, cy,"
  ],
  [
   "    t(L, y, \"vs Backtest: P = paper − backtest, L = live − backtest · Slippage = live fill vs the LTP when the order \"\n            \"was sent, GTT exits vs their trigger (− = paid away) · n = measured fills · Δ = mean over paired legs\",   # ── SLIP_GTT_20261031 ──\n      6.8, C.TXT_FAINT)",
   "    t(L, y, (\"vs Backtest: P = paper − backtest, L = live − backtest · Slippage = live fill vs the LTP when the order \"\n             \"was sent, GTT exits vs their trigger (− = paid away) · n = measured fills · Δ = mean over paired legs\"   # ── SLIP_GTT_20261031 ──\n             if has_live else\n             \"vs Backtest = paper − backtest · Δ = mean over paired legs · LIVE is measured in the evening \"\n             \"\\\"Backtest trust\\\" line, not here\"), 6.8, C.TXT_FAINT)"
  ]
 ]
}
NEW = {
 "backend/app/trust/test_trust_parity.py": "#!/usr/bin/env python3\n# backend/app/trust/test_trust_parity.py — ── TRUST_PARITY_20261217 ── (TD-278) TC-TRUST-0081…0086\n#\n# Parity's part of the backtest-trust bridge: a missing exit price is never an exit at ₹0, an exit at ₹0 is a\n# price, the Velvet wing is exposed, run_day takes injected legs and settings, and the daily card shows LIVE\n# columns only where this machine has a LIVE book.\n#\n#   python3 backend/app/trust/test_trust_parity.py\nimport os\nimport sys\nimport tempfile\nfrom datetime import date, datetime, timedelta, timezone\nfrom pathlib import Path\n\nROOT = Path(tempfile.mkdtemp(prefix=\"trust_parity_test_\"))\nos.environ[\"HOME\"] = str(ROOT)\nos.environ[\"USERPROFILE\"] = str(ROOT)\nsys.path.insert(0, str(Path(__file__).resolve().parents[2]))\n\nfrom app.parity import parity_core as PC  # noqa: E402\n\nIST = timezone(timedelta(hours=5, minutes=30))\nFAILS, PASSES = [], [0]\n\n\ndef check(tc, name, cond, detail=\"\"):\n    if cond:\n        PASSES[0] += 1\n        print(f\"  ok   {tc} {name}\")\n    else:\n        FAILS.append(f\"{tc} {name}\")\n        print(f\"  FAIL {tc} {name}  -> {str(detail)[:400]}\")\n\n\nD = date(2026, 12, 16)\n\n\ndef ts(hm):\n    return int(datetime.fromisoformat(f\"2026-12-16 {hm}\").replace(tzinfo=IST).timestamp())\n\n\nSYM = \"NIFTY26D2226000PE\"\nRAW = [\n    {\"book\": \"LIVE\", \"symbol\": SYM, \"short\": True, \"qty\": 65, \"entry\": 100.0, \"exit\": None,\n     \"entry_ts\": ts(\"10:00\"), \"exit_ts\": ts(\"10:30\"), \"reason\": \"SL\", \"open\": False},\n    {\"book\": \"LIVE\", \"symbol\": \"NIFTY26D2225500PE\", \"short\": False, \"qty\": 65, \"entry\": 2.0, \"exit\": 0.0,\n     \"entry_ts\": ts(\"10:00\"), \"exit_ts\": ts(\"10:30\"), \"reason\": \"EOD\", \"open\": False},\n    {\"book\": \"LIVE\", \"symbol\": \"NIFTY26D2226100PE\", \"short\": True, \"qty\": 65, \"entry\": 80.0, \"exit\": None,\n     \"entry_ts\": ts(\"11:00\"), \"exit_ts\": None, \"reason\": None, \"open\": True}]\n\nprint(\"missing exit price\")\nlegs, warns = PC.app_legs(\"TMA_V2\", D, raw=RAW)\nby = {l[\"symbol\"]: l for l in legs}\ncheck(\"TC-TRUST-0081\", \"a closed leg with no exit price has no price and no P/L (it was an exit at ₹0: +₹6,500)\",\n      by[SYM][\"exit\"] is None and PC._pnl(by[SYM]) is None and by[SYM][\"open\"] is False, by[SYM])\ncheck(\"TC-TRUST-0081\", \"a note names the leg and says its P/L is left out\",\n      any(\"no exit price\" in w and SYM in w for w in warns), warns)\ncheck(\"TC-TRUST-0081\", \"an exit the app booked AT ₹0 stays a price\",\n      by[\"NIFTY26D2225500PE\"][\"exit\"] == 0.0 and PC._pnl(by[\"NIFTY26D2225500PE\"]) == -130.0)\ncheck(\"TC-TRUST-0081\", \"an open leg is still open, with no note about it\",\n      by[\"NIFTY26D2226100PE\"][\"open\"] is True and by[\"NIFTY26D2226100PE\"][\"exit\"] is None\n      and not any(\"NIFTY26D2226100PE\" in w for w in warns))\nrows = PC.match([], [l for l in legs if not l[\"open\"]])\nsumm = PC.summarise(rows)\ncheck(\"TC-TRUST-0081\", \"the day's app P/L counts only the legs with a price\", summ[\"app_pnl\"] == -130.0, summ)\n\nprint(\"backtest exit at zero\")\nb0 = PC.norm_bt({\"tradingsymbol\": SYM, \"direction\": \"BUY\", \"qty\": 65, \"entry_ts\": 1, \"exit_ts\": 2,\n                 \"entry_price\": 3.0, \"exit_price\": 0.0, \"exit_reason\": \"EOD\"})\ncheck(\"TC-TRUST-0082\", \"a backtest exit at ₹0 is a price (it was read as no exit)\", b0[\"exit\"] == 0.0 and PC._pnl(b0) == -195.0, b0)\nb1 = PC.norm_bt({\"tradingsymbol\": SYM, \"direction\": \"SELL\", \"qty\": 65, \"entry_ts\": 1, \"entry_price\": 3.0,\n                 \"exit_price\": None})\ncheck(\"TC-TRUST-0082\", \"a backtest leg with no exit has none\", b1[\"exit\"] is None and PC._pnl(b1) is None)\n\nprint(\"the Velvet wing\")\nfrom app.backtest.ic.backtest_ic_runner import ICTrade  # noqa: E402\nimport dataclasses  # noqa: E402\n\nnames = {f.name for f in dataclasses.fields(ICTrade)}\ncheck(\"TC-TRUST-0083\", \"the trade row can carry the folded wing, and has no field named hedge_symbol\",\n      {\"wing_symbol\", \"wing_entry_price\", \"wing_exit_price\", \"wing_gross\", \"wing_charges\"} <= names\n      and \"hedge_symbol\" not in names)\nreq = {f.name: (0 if f.type in (\"int\", \"float\") else \"x\") for f in dataclasses.fields(ICTrade)\n       if f.default is dataclasses.MISSING and f.default_factory is dataclasses.MISSING}\nt_plain = ICTrade(**{**req, \"tradingsymbol\": SYM, \"direction\": \"SELL\", \"entry_ts\": 1, \"exit_ts\": 2,\n                     \"entry_price\": 60.0, \"exit_price\": 80.0, \"qty\": 65})\ncheck(\"TC-TRUST-0083\", \"a row without a wing says nothing about one\",\n      t_plain.wing_symbol is None and \"wing\" not in PC.norm_bt(t_plain))\nt_w = dataclasses.replace(t_plain, wing_symbol=\"NIFTY26D2226300CE\", wing_entry_price=3.9, wing_exit_price=4.35,\n                          wing_gross=29.25, wing_charges=47.86)\nw = PC.norm_bt(t_w).get(\"wing\")\ncheck(\"TC-TRUST-0083\", \"parity's leg carries the wing's contract, prices, gross and charges\",\n      w == {\"symbol\": \"NIFTY26D2226300CE\", \"entry\": 3.9, \"exit\": 4.35, \"gross\": 29.25, \"charges\": 47.86}, w)\nsrc = (Path(PC.__file__).resolve().parents[1] / \"backtest\" / \"vet\" / \"backtest_vet_runner.py\").read_text(encoding=\"utf-8\")\ncheck(\"TC-TRUST-0083\", \"the Velvet runner fills the wing on its one row per position, real or modelled\",\n      src.count(\"**_wing,\") == 1 and '\"wing_symbol\": pos.hedge_symbol' in src and '_wing = {}' in src)\nfrom app.trust import trust_replay as TR  # noqa: E402\ncheck(\"TC-TRUST-0083\", \"the trust replay keeps the wing\", \"wing\" in TR.EXTRA)\n\nprint(\"injected legs and settings\")\nseen = {\"own_cfg\": 0, \"prov\": []}\n_cf, _fl = PC.config_for, None\n\n\ndef _own(*a, **k):\n    seen[\"own_cfg\"] += 1\n    return None, []\n\n\ndef provider(day, sid, until=None):\n    seen[\"prov\"].append((day, sid, until))\n    return None, [\"settings injected\"]\n\n\nPC.config_for = _own\ntry:\n    import app.api.fleet_today_routes as F\n    _fl = F._legs_for\n    F._legs_for = lambda *a, **k: (_ for _ in ()).throw(AssertionError(\"this machine's own store was read\"))\nexcept Exception:\n    F = None\ntry:\n    res = PC.run_day(\"TMA_V2\", D, book=\"LIVE\", legs_raw=RAW, cfg_provider=provider)\n    check(\"TC-TRUST-0084\", \"injected legs are compared; this machine's own trades are not read\",\n          res.get(\"app_fp\") == PC.leg_fp([l for l in PC.app_legs(\"TMA_V2\", D, raw=RAW)[0] if l[\"book\"] == \"LIVE\"]), res)\n    check(\"TC-TRUST-0084\", \"the injected settings are asked for the day, not this machine's recorder\",\n          seen[\"own_cfg\"] == 0 and seen[\"prov\"] and seen[\"prov\"][0][1] == \"TMA_V2\" and seen[\"prov\"][0][2] == D\n          and \"settings injected\" in (res.get(\"notes\") or []), seen)\n    check(\"TC-TRUST-0084\", \"no settings from the provider: the day is not compared, and it says why\",\n          res.get(\"ok\") is False and \"no saved config\" in str(res.get(\"error\")))\n    seen[\"prov\"].clear()\n    _sc, _tr = PC.session_calendar, PC.to_runner_config\n    PC.session_calendar = lambda a, b: [\"2026-12-15\", \"2026-12-16\"]\n    PC.to_runner_config = lambda sid, cfg, d: (dict(cfg), [])\n    try:\n        prov2 = lambda day, sid, until=None: ({\"v\": day.isoformat()}, [])   # noqa: E731\n        variants, day_var = PC._day_variants(\"TMA_V2\", date(2026, 12, 15), D, {\"v\": \"2026-12-15\"},\n                                             {\"v\": \"2026-12-15\"}, [], cfg_provider=prov2)\n        check(\"TC-TRUST-0084\", \"later days of a replay take their settings from the provider too\",\n              len(variants) == 2 and day_var == {\"2026-12-16\": 1} and seen[\"own_cfg\"] == 0, (variants, day_var))\n    finally:\n        PC.session_calendar, PC.to_runner_config = _sc, _tr\n    PC.config_for = lambda *a, **k: (seen.__setitem__(\"own_cfg\", seen[\"own_cfg\"] + 1), (None, []))[1]\n    if F is not None:\n        F._legs_for = lambda sid, warns: []\n    r0 = PC.run_day(\"TMA_V2\", D, book=\"PAPER\")\n    check(\"TC-TRUST-0085\", \"without injection run_day reads this machine's own settings, as before\",\n          seen[\"own_cfg\"] >= 1 and r0.get(\"ok\") is False)\nfinally:\n    PC.config_for = _cf\n    if F is not None and _fl is not None:\n        F._legs_for = _fl\n\nprint(\"the daily card\")\ntry:\n    import matplotlib\n    matplotlib.use(\"Agg\")\n    from matplotlib.axes import Axes\n    from app.parity import parity_card as CARD\n    texts = []\n    _text = Axes.text\n\n    def spy(self, x, y, s, *a, **k):\n        texts.append(str(s))\n        return _text(self, x, y, s, *a, **k)\n\n    Axes.text = spy\n    try:\n        base = {\"name\": \"Velvet\", \"verdict\": \"✓ match\", \"live_verdict\": \"\", \"ok\": True, \"d_entry\": 0.0, \"d_exit\": 0.0,\n                \"bt\": 100.0, \"paper\": 90.0, \"live\": None, \"slip\": None, \"slip_n\": 0}\n        hist = {\"name\": \"Velvet\", \"days\": 3, \"matched\": 3, \"d_entry\": 0.0, \"bt\": 300.0, \"paper\": 280.0, \"live\": None,\n                \"gap_p\": -20.0, \"gap_l\": None, \"slip\": None}\n        png = CARD._render({\"day\": \"2026-12-16\", \"today\": [base], \"hist\": [hist], \"hist_days\": 3})\n        t_no = list(texts)\n        texts.clear()\n        png2 = CARD._render({\"day\": \"2026-12-16\", \"today\": [dict(base, live=80.0, live_verdict=\"✓ match\", slip=12.0, slip_n=2)],\n                             \"hist\": [dict(hist, live=250.0, gap_l=-50.0, slip=30.0)], \"hist_days\": 3})\n        t_live = list(texts)\n    finally:\n        Axes.text = _text\n    check(\"TC-TRUST-0086\", \"no LIVE book on this machine: the card is Backtest · Paper, with no Live or slippage column\",\n          png and \"Backtest · Paper\" in t_no and \"Live\" not in t_no and \"Σ Live\" not in t_no\n          and \"Slippage\" not in t_no and \"Σ Slippage\" not in t_no and \"vs Backtest\" in t_no, t_no)\n    check(\"TC-TRUST-0086\", \"the paper gap is still shown, and the footnote points to the trust line\",\n          any(\"₹\" in s and \"10\" in s for s in t_no) and any(\"Backtest trust\" in s for s in t_no))\n    check(\"TC-TRUST-0086\", \"a machine with a LIVE book keeps every column as before\",\n          png2 and \"Backtest · Paper · Live\" in t_live and \"Live\" in t_live and \"Σ Live\" in t_live\n          and \"Slippage\" in t_live and any(s.startswith(\"L \") for s in t_live), t_live)\nexcept ImportError as e:\n    print(f\"  skip TC-TRUST-0086 (matplotlib not available here: {e})\")\n\nimport shutil  # noqa: E402\nshutil.rmtree(ROOT, ignore_errors=True)\nprint(f\"\\n{PASSES[0]} passed, {len(FAILS)} failed\")\nif FAILS:\n    for f in FAILS:\n        print(\"  FAILED:\", f)\n    sys.exit(1)\nprint(\"ALL PASSED\")\n"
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
    home = tempfile.mkdtemp(prefix="trust_parity_")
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
print(f"ok {FENCE} applied. Commit backend/app/parity/ (parity_core.py, parity_card.py), "
      "backend/app/backtest/ic/backtest_ic_runner.py, backend/app/backtest/vet/backtest_vet_runner.py, "
      "backend/app/trust/ (trust_replay.py, test_trust_parity.py), REPO_MAP.md and scripts/regression/MASTER_SUITE.md.")
