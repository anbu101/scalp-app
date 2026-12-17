#!/usr/bin/env python3
# apply_trust_tsg2.py — fence TRUST_TSG2_20261218 (parents: TRUST_WIDEN_20261217, TRUST_PARITY_20261217, SLIP_SOURCE_20261217)
# 18 Dec 2026 (TD-284, backtest-trust design TD-273): Tigris 2 (TSG_V2) joins the bridge before it trades LIVE.
#   * trust_core: family TSG (TSG_V2 only); every rule-priced side is the close of the minute before the booked
#     one (checked on the 17 Dec paper day and on a replay of Oct–Dec 2026: basket and noon entries, EOD,
#     NOON_TIME, adjustment entries and ADJ_TRAIL all equal that close); MTM_SL, IV_SL, IV_SL_HEDGE and the
#     noon buy's stop (NOON_SL, NOON_BE) are triggers; KILL / MANUAL human; roles: L1/L2 and re-entered
#     shorts main, L3/L4 wings, the adjustment and noon buys adjustments.
#   * trust_live.SIDS + TSG_V2: its LIVE legs (shared trades table) are read, replayed at each session's
#     settings and bridged; it is no longer named "not measured yet". Harbor still is.
#   * parity: TSG_V2 "Tigris 2" is a supported strategy (same runner and settings translation as Tigris).
#   * Slippage tab: a Tigris 2 adjustment or noon buy is labelled ADJ, not WING.
# Not verified on data (no such trade in the checked window): MTM_BANK, MTM_TARGET, ADJ_SL, ADJ_TP as rule exits.
# Tests: backend/app/trust/test_trust_tsg2.py TC-TRUST-0106..0111.
# Run: python3 apply_trust_tsg2.py   Undo: --rollback   Flags: --repo PATH, --skip-tests, --force
import os, shutil, signal, subprocess, sys, tempfile
FENCE = "TRUST_TSG2_20261218"
PARENTS = {"backend/app/trust/trust_live.py": "TRUST_WIDEN_20261217",
           "backend/app/trust/trust_core.py": "TRUST_BRIDGE_20261217",
           "backend/app/parity/parity_core.py": "TRUST_PARITY_20261217",
           "backend/app/slippage/slip_resolve.py": "SLIP_SOURCE_20261217",
           "frontend/src/components/analytics/TrustPanel.jsx": "TRUST_WIDEN_20261217"}
BUILD = {"backend/": "desktop/src-tauri/backend/", "frontend/": "desktop/src-tauri/frontend/"}
args = sys.argv[1:]
USAGE = "usage: python3 apply_trust_tsg2.py [--rollback] [--skip-tests] [--force] [--repo PATH]"
if "-h" in args or "--help" in args: print(USAGE); sys.exit(0)
_known = {"--rollback", "--skip-tests", "--force", "--repo"}
_bad = [a for i, a in enumerate(args) if a not in _known and not (i > 0 and args[i - 1] == "--repo")]
if _bad or (args and args[-1] == "--repo"):
    print("x unknown or incomplete argument: " + " ".join(_bad or ["--repo"]) + " (nothing was changed)"); print(USAGE); sys.exit(2)
repo = os.path.abspath(args[args.index("--repo") + 1]) if "--repo" in args else os.getcwd()
def die(m): print("x " + m); sys.exit(1)
if not os.path.isdir(os.path.join(repo, "backend", "app")): die("not the scalp-app repo")
TESTS = ["backend/app/trust", "backend/app/parity", "backend/app/slippage"]
EDITS = {
 "backend/app/trust/trust_core.py": [
  [
   "#           XOVER, MTM_CUT, model EOD (booked 15:14) .......... close of the candle stamped t\n",
   "#           XOVER, MTM_CUT, model EOD (booked 15:14) .......... close of the candle stamped t\n#   TSG_V2  every rule-priced side (basket, re-entered short, adjustment and noon buy entries; EOD,\n#           MTM_TARGET, MTM_BANK, ADJ_SL / ADJ_TP / ADJ_TRAIL, NOON_TIME) close of the candle stamped t-1\n#           (── TRUST_TSG2_20261218 ── the engine decides on a 1-minute close and books the minute the order goes out)\n"
  ],
  [
   "TRIGGER_REASONS = {\"SL\", \"TP\", \"MTC_COST\", \"MTC_MARKET_OUT\", \"IV_SL\", \"IV_SL_HEDGE\", \"MTM_SL\", \"GTT_SL\"}\n",
   "TRIGGER_REASONS = {\"SL\", \"TP\", \"MTC_COST\", \"MTC_MARKET_OUT\", \"IV_SL\", \"IV_SL_HEDGE\", \"MTM_SL\", \"GTT_SL\",\n                   \"NOON_SL\", \"NOON_BE\"}                   # ── TRUST_TSG2_20261218 ── the Tigris 2 noon buy's resting stop\n"
  ],
  [
   "    \"TMA\": {\"XOVER\", \"MTM_CUT\", \"EOD\", \"KICK_TIME\"},\n",
   "    \"TMA\": {\"XOVER\", \"MTM_CUT\", \"EOD\", \"KICK_TIME\"},\n    # ── TRUST_TSG2_20261218 ── Tigris 2: closes decided on a 1-minute close\n    \"TSG\": {\"EOD\", \"MTM_TARGET\", \"MTM_TRAIL\", \"MTM_BANK\", \"BANK\", \"ADJ_SL\", \"ADJ_TP\", \"ADJ_TRAIL\", \"NOON_TIME\"},\n"
  ],
  [
   "    if s.startswith(\"TMA\"):\n        return \"TMA\"\n    return None\n",
   "    if s.startswith(\"TMA\"):\n        return \"TMA\"\n    if s == \"TSG_V2\":                                      # ── TRUST_TSG2_20261218 ── Tigris 2 only; Tigris (V1) is not bridged\n        return \"TSG\"\n    return None\n"
  ],
  [
   "WING_LABELS = {\"IC\": {\"L3\", \"L4\"}, \"VET\": {\"LONG\", \"L2\"}}\n",
   "WING_LABELS = {\"IC\": {\"L3\", \"L4\"}, \"VET\": {\"LONG\", \"L2\"}, \"TSG\": {\"L3\", \"L4\"}}\n"
  ],
  [
   "    if fam == \"IC\" and (\"ADJ\" in cond or re.fullmatch(r\"L\\dA\", lab)):\n        return \"ADJ\"\n",
   "    if fam == \"IC\" and (\"ADJ\" in cond or re.fullmatch(r\"L\\dA\", lab)):\n        return \"ADJ\"\n    if fam == \"TSG\" and (\"ADJ\" in lab or \"ADJ\" in cond or \"NOON\" in (lab, cond.split(\"·\")[0])):\n        return \"ADJ\"                                       # ── TRUST_TSG2_20261218 ── the adjustment buys and the noon buy\n"
  ],
  [
   "    if fam == \"IC\" and cond.split(\"·\")[0] in (\"L3\", \"L4\"):\n        return \"WING\"\n",
   "    if fam in (\"IC\", \"TSG\") and cond.split(\"·\")[0] in (\"L3\", \"L4\"):\n        return \"WING\"\n"
  ],
  [
   "    if fam == \"TMA\":\n        return (\"C\", -1) if which == \"entry\" else (\"C\", 0)\n",
   "    if fam == \"TMA\":\n        return (\"C\", -1) if which == \"entry\" else (\"C\", 0)\n    if fam == \"TSG\":                                       # ── TRUST_TSG2_20261218 ──\n        return (\"C\", -1)\n"
  ]
 ],
 "backend/app/trust/trust_live.py": [
  [
   "SIDS = (\"VET_V1\", \"IC_V2\", \"IC_V4\", \"TMA_V2\")",
   "SIDS = (\"VET_V1\", \"IC_V2\", \"IC_V4\", \"TMA_V2\", \"TSG_V2\")   # ── TRUST_TSG2_20261218 ── + Tigris 2 ·"
  ]
 ],
 "backend/app/trust/trust_job.py": [
  [
   "    lines = [f\"🔎 Backtest trust · {label} · to {day}\"]\n    names = {\"VET_V1\": \"Velvet\", \"IC_V2\": \"Icarus\", \"IC_V4\": \"Icefield\", \"TMA_V2\": \"Timberwolf\"}\n",
   "    lines = [f\"🔎 Backtest trust · {label} · to {day}\"]\n    names = {\"VET_V1\": \"Velvet\", \"IC_V2\": \"Icarus\", \"IC_V4\": \"Icefield\", \"TMA_V2\": \"Timberwolf\", \"TSG_V2\": \"Tigris 2\"}\n"
  ],
  [
   "    mon = today - timedelta(days=today.weekday())\n    names = {\"VET_V1\": \"Velvet\", \"IC_V2\": \"Icarus\", \"IC_V4\": \"Icefield\", \"TMA_V2\": \"Timberwolf\"}\n",
   "    mon = today - timedelta(days=today.weekday())\n    names = {\"VET_V1\": \"Velvet\", \"IC_V2\": \"Icarus\", \"IC_V4\": \"Icefield\", \"TMA_V2\": \"Timberwolf\", \"TSG_V2\": \"Tigris 2\"}\n"
  ]
 ],
 "backend/app/parity/parity_core.py": [
  [
   "        if sid == \"TSG_V1\":\n            lots = int(out.get(\"lots\") or 0)\n",
   "        if sid in (\"TSG_V1\", \"TSG_V2\"):                    # ── TRUST_TSG2_20261218 ── Tigris 2: same runner, same shape\n            lots = int(out.get(\"lots\") or 0)\n"
  ],
  [
   "SUPPORTED.update({\"IC_V4\": \"Icefield\"})   # ── IC4_ICEFIELD_20261211 ──\n",
   "SUPPORTED.update({\"IC_V4\": \"Icefield\"})   # ── IC4_ICEFIELD_20261211 ──\nSUPPORTED.update({\"TSG_V2\": \"Tigris 2\"})  # ── TRUST_TSG2_20261218 ──\n"
  ]
 ],
 "backend/app/slippage/slip_resolve.py": [
  [
   "    if r in (\"MAIN\", \"WING\"):\n        return r\n",
   "    if r in (\"MAIN\", \"WING\"):\n        return r\n    if sid == \"TSG_V2\" and not short and (\"ADJ\" in r or r == \"NOON\"):\n        return \"ADJ\"                                       # ── TRUST_TSG2_20261218 ── an adjustment or noon buy, not a hedge\n"
  ]
 ],
 "frontend/src/components/analytics/TrustPanel.jsx": [
  [
   "const NAMES = { VET_V1: \"Velvet\", IC_V2: \"Icarus\", IC_V4: \"Icefield\", TMA_V2: \"Timberwolf\" };",
   "const NAMES = { VET_V1: \"Velvet\", IC_V2: \"Icarus\", IC_V4: \"Icefield\", TMA_V2: \"Timberwolf\", TSG_V2: \"Tigris 2\" };   // ── TRUST_TSG2_20261218 ──"
  ]
 ],
 "backend/app/parity/test_parity.py": [
  [
   "== [\"TSG_V1\", \"EMC_V1\", \"VET_V1\", \"IC_V2\", \"TMA_V2\", \"IC_V4\"], b_[:200])",
   "== [\"TSG_V1\", \"EMC_V1\", \"VET_V1\", \"IC_V2\", \"TMA_V2\", \"IC_V4\", \"TSG_V2\"], b_[:200])"
  ]
 ],
 "backend/app/trust/test_trust_widen.py": [
  [
   "    (\"a\", \"TSG_V2\", ts(\"2026-12-16\", \"10:00:00\")), (\"b\", \"TSG_V2\", ts(\"2026-12-17\", \"10:00:00\")),\n    (\"c\", \"HA_V1\", ts(\"2026-12-17\", \"11:00:00\")), (\"d\", \"TSG_V2\", ts(\"2026-12-10\", \"10:00:00\")),\n",
   "    (\"a\", \"EMC_V1\", ts(\"2026-12-16\", \"10:00:00\")), (\"b\", \"EMC_V1\", ts(\"2026-12-17\", \"10:00:00\")),\n    (\"c\", \"HA_V1\", ts(\"2026-12-17\", \"11:00:00\")), (\"d\", \"EMC_V1\", ts(\"2026-12-10\", \"10:00:00\")),\n"
  ],
  [
   "      u == {\"TSG_V2\": 2, \"HA_V1\": 1}, u)\ncheck(\"TC-TRUST-0102\", \"no start day counts them all\", TL.uncovered(kit / \"db\" / \"app.db\")[\"TSG_V2\"] == 3)\n",
   "      u == {\"EMC_V1\": 2, \"HA_V1\": 1}, u)\ncheck(\"TC-TRUST-0102\", \"no start day counts them all\", TL.uncovered(kit / \"db\" / \"app.db\")[\"EMC_V1\"] == 3)\n"
  ],
  [
   "line = TJ.line_for(dict(base, uncovered={\"TSG_V2\": 2, \"HA_V1\": 1}))",
   "line = TJ.line_for(dict(base, uncovered={\"EMC_V1\": 2, \"HA_V1\": 1}))"
  ],
  [
   "got[\"kit-t\"][\"summary\"].get(\"uncovered\") == {\"TSG_V2\": 2, \"HA_V1\": 1}",
   "got[\"kit-t\"][\"summary\"].get(\"uncovered\") == {\"EMC_V1\": 2, \"HA_V1\": 1}"
  ]
 ]
}
NEW = {
 "backend/app/trust/test_trust_tsg2.py": "#!/usr/bin/env python3\n# backend/app/trust/test_trust_tsg2.py — ── TRUST_TSG2_20261218 ── (TD-284) TC-TRUST-0106…0111\n#\n# Tigris 2 (TSG_V2) inside the backtest-trust bridge: its price rule, leg roles and exit classes, its LIVE\n# legs read from the shared table, S / W / G on one session (the 17 Dec 2026 paper day's contracts and\n# minutes), its place in parity, and the role its orders get on the Slippage tab.\n# Throw-away folder; no network.\n#\n#   python3 backend/app/trust/test_trust_tsg2.py\nimport os\nimport shutil\nimport sqlite3\nimport sys\nimport tempfile\nfrom datetime import date, datetime, timedelta, timezone\nfrom pathlib import Path\n\nROOT = Path(tempfile.mkdtemp(prefix=\"trust_tsg2_test_\"))\nos.environ[\"HOME\"] = str(ROOT / \"home\")\nos.environ[\"USERPROFILE\"] = str(ROOT / \"home\")\n(ROOT / \"home\").mkdir()\nfor _v in (\"SCALP_APP_HOME\", \"DB_PATH\", \"SCALP_DATA_DIR\", \"SCALP_SUPERVISED\"):\n    os.environ.pop(_v, None)\nsys.path.insert(0, str(Path(__file__).resolve().parents[2]))\n\nfrom app.trust import trust_core as TC, trust_job as TJ, trust_live as TL, trust_replay as TR  # noqa: E402\nfrom app.parity import parity_core as PC  # noqa: E402\nfrom app.slippage import slip_resolve as SR  # noqa: E402\n\nIST = timezone(timedelta(hours=5, minutes=30))\nFAILS, PASSES = [], [0]\n\n\ndef check(tc, name, cond, detail=\"\"):\n    if cond:\n        PASSES[0] += 1\n        print(f\"  ok   {tc} {name}\")\n    else:\n        FAILS.append(f\"{tc} {name}\")\n        print(f\"  FAIL {tc} {name}  -> {str(detail)[:400]}\")\n\n\ndef ts(day, hms):\n    return int(datetime.fromisoformat(f\"{day} {hms}\").replace(tzinfo=IST).timestamp())\n\n\ndef dt(day, hm):\n    return datetime.fromisoformat(f\"{day} {hm}:00\")\n\n\nD = \"2026-12-17\"\nCE, PE, WCE, WPE, NOON = (\"NIFTY26D2225700CE\", \"NIFTY26D2225400PE\", \"NIFTY26D2226900CE\", \"NIFTY26D2224350PE\",\n                          \"NIFTY26D2225750CE\")\n\n\ndef leg(label, direction, sym=\"X\", reason=\"EOD\", cond=\"\", sid=\"TSG_V2\"):\n    return {\"strategy\": sid, \"leg\": label, \"condition\": cond, \"direction\": direction, \"symbol\": sym,\n            \"reason\": reason, \"entry_px\": 50.0, \"exit_px\": 40.0, \"entry_dt\": dt(D, \"09:16\"),\n            \"exit_dt\": dt(D, \"15:29\")}\n\n\n# ── TC-TRUST-0106: family, roles, price rule ──\nprint(\"rules\")\ncheck(\"TC-TRUST-0106\", \"Tigris 2 is a family of its own; Tigris (V1) stays outside the bridge\",\n      TC.family(\"TSG_V2\") == \"TSG\" and TC.family(\"TSG_V1\") is None and TC.family(\"IC_V4\") == \"IC\")\nroles = [TC.leg_role(leg(*a)) for a in ((\"L1\", \"SHORT\"), (\"L2\", \"SHORT\"), (\"L3\", \"LONG\"), (\"L4\", \"LONG\"),\n                                        (\"L1#1\", \"SHORT\"), (\"L1ADJ0\", \"LONG\"), (\"NOON\", \"LONG\"))]\ncheck(\"TC-TRUST-0106\", \"LIVE labels: L1/L2 and a re-entered short are main, L3/L4 wings, the buys adjustments\",\n      roles == [\"MAIN\", \"MAIN\", \"WING\", \"WING\", \"MAIN\", \"ADJ\", \"ADJ\"], roles)\nroles = [TC.leg_role(leg(\"\", d, cond=c)) for d, c in ((\"SHORT\", \"L1\"), (\"LONG\", \"L3·SYN\"), (\"LONG\", \"L4\"),\n                                                      (\"LONG\", \"L2ADJ1\"), (\"LONG\", \"NOON\"), (\"SHORT\", \"L2#2\"))]\ncheck(\"TC-TRUST-0106\", \"the replay's own tags give the same roles\",\n      roles == [\"MAIN\", \"WING\", \"WING\", \"ADJ\", \"ADJ\", \"MAIN\"], roles)\ncheck(\"TC-TRUST-0106\", \"every rule-priced side is the close of the minute before the booked one\",\n      all(TC.rule_for(leg(\"L1\", \"SHORT\", reason=r), w) == (\"C\", -1)\n          for r in (\"EOD\", \"MTM_TARGET\", \"NOON_TIME\") for w in (\"entry\", \"exit\")))\ncheck(\"TC-TRUST-0106\", \"Icarus keeps its own rules (adjustment at the open, NEXT_OPEN at the open)\",\n      TC.rule_for(leg(\"L1A\", \"SHORT\", sid=\"IC_V2\"), \"entry\") == (\"O\", 0)\n      and TC.rule_for(leg(\"L1\", \"SHORT\", reason=\"NEXT_OPEN\", sid=\"IC_V2\"), \"exit\") == (\"O\", 0))\n\n# ── TC-TRUST-0107: exit classes ──\nprint(\"classes\")\nwant = {\"EOD\": \"RULE\", \"MTM_TARGET\": \"RULE\", \"MTM_BANK\": \"RULE\", \"ADJ_SL\": \"RULE\", \"ADJ_TP\": \"RULE\",\n        \"ADJ_TRAIL\": \"RULE\", \"NOON_TIME\": \"RULE\", \"MTM_SL\": \"TRIGGER\", \"IV_SL\": \"TRIGGER\",\n        \"IV_SL_HEDGE\": \"TRIGGER\", \"NOON_SL\": \"TRIGGER\", \"NOON_BE\": \"TRIGGER\", \"KILL\": \"HUMAN\",\n        \"MANUAL\": \"HUMAN\", \"UNWIND\": \"OPS\", \"SOMETHING_NEW\": \"UNPRICED\"}\ngot = {r: TC.classify(leg(\"L1\", \"SHORT\", reason=r), \"exit\")[0] for r in want}\ncheck(\"TC-TRUST-0107\", \"closes on a 1-minute close are rule-priced; stops are triggers; the kill button is human\",\n      got == want, {k: v for k, v in got.items() if want[k] != v})\ncheck(\"TC-TRUST-0107\", \"an entry is rule-priced\", TC.classify(leg(\"L1\", \"SHORT\"), \"entry\") == (\"RULE\", \"\"))\ncheck(\"TC-TRUST-0107\", \"a Tigris (V1) leg is still not priced\",\n      TC.classify(leg(\"L1\", \"SHORT\", sid=\"TSG_V1\"), \"entry\")[0] == \"UNPRICED\")\n\n# ── TC-TRUST-0108: LIVE legs from the shared table ──\nprint(\"LIVE legs\")\n(ROOT / \"db\").mkdir()\nAPP = ROOT / \"db\" / \"app.db\"\nc = sqlite3.connect(APP)\nc.execute(\"\"\"CREATE TABLE trades (trade_id TEXT, strategy_id TEXT, slot TEXT, symbol TEXT, token INT, entry_time INT,\n  entry_price REAL, qty INT, buy_order_id TEXT, sl_price REAL, sl_order_id TEXT, tp_price REAL, tp_mode TEXT,\n  state TEXT, exit_time INT, exit_price REAL, exit_order_id TEXT, exit_reason TEXT, created_at INT,\n  trade_direction TEXT, group_id TEXT, trade_class TEXT)\"\"\")\nLIVE = [(\"L1\", CE, \"SHORT\", \"09:16:05\", 105.95, \"15:29:00\", 134.9, \"EOD\"),\n        (\"L2\", PE, \"SHORT\", \"09:16:05\", 114.3, \"15:29:00\", 47.45, \"EOD\"),\n        (\"L3\", WCE, \"LONG\", \"09:16:05\", 3.4, \"15:29:00\", 1.7, \"EOD\"),\n        (\"L4\", WPE, \"LONG\", \"09:16:05\", 3.3, \"15:29:00\", 1.55, \"EOD\"),\n        (\"NOON\", NOON, \"LONG\", \"12:00:03\", 114.0, \"13:30:02\", 105.35, \"NOON_TIME\")]\nfor i, (lab, sym, dr, t1, p1, t2, p2, why) in enumerate(LIVE):\n    c.execute(\"INSERT INTO trades VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)\",\n              (f\"t{i}\", \"TSG_V2\", f\"TSG_V2_{lab}\", sym, 1, ts(D, t1), p1, 650, f\"E{i}\", 0, None, 0, \"MANUAL\",\n               \"CLOSED\", ts(D, t2), p2, f\"X{i}\", why, ts(D, t1), dr, f\"TSG_V2_{D}\", lab))\nc.execute(\"INSERT INTO trades VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)\",\n          (\"h1\", \"HA_V1\", \"HA_V1_L1\", \"NIFTY26D2225500CE\", 1, ts(D, \"10:00:00\"), 80.0, 65, \"HE\", 0, None, 0, \"MANUAL\",\n           \"CLOSED\", ts(D, \"11:00:00\"), 70.0, \"HX\", \"TP\", ts(D, \"10:00:00\"), \"LONG\", \"g\", \"L1\"))\nc.commit()\nc.close()\ncheck(\"TC-TRUST-0108\", \"Tigris 2 is one of the strategies the bridge covers\", \"TSG_V2\" in TL.SIDS)\nlegs, notes = TL.read_legs(APP, d_from=D)\ncheck(\"TC-TRUST-0108\", \"its five closed LIVE legs are read with their labels and booked minutes\",\n      [(x[\"strategy\"], x[\"leg\"], x[\"direction\"], x[\"entry_dt\"].strftime(\"%H:%M\"), x[\"exit_dt\"].strftime(\"%H:%M\"))\n       for x in sorted(legs, key=lambda x: x[\"leg\"])]\n      == [(\"TSG_V2\", \"L1\", \"SHORT\", \"09:16\", \"15:29\"), (\"TSG_V2\", \"L2\", \"SHORT\", \"09:16\", \"15:29\"),\n          (\"TSG_V2\", \"L3\", \"LONG\", \"09:16\", \"15:29\"), (\"TSG_V2\", \"L4\", \"LONG\", \"09:16\", \"15:29\"),\n          (\"TSG_V2\", \"NOON\", \"LONG\", \"12:00\", \"13:30\")], legs)\nu = TL.uncovered(APP, D)\ncheck(\"TC-TRUST-0108\", \"it is no longer named as not measured; Harbor still is\", u == {\"HA_V1\": 1}, u)\ncheck(\"TC-TRUST-0108\", \"the evening line and the Friday line know its name\",\n      \"Tigris 2\" in TJ.line_for({\"window\": {\"from\": D, \"to\": D}, \"G\": {},\n                                 \"S\": {\"TSG_V2\": {\"ALL\": {\"S\": {\"value\": 0.3, \"n\": 6, \"sessions\": 1, \"read\": \"x\"}}}}}),\n      TJ.line_for({\"window\": {\"from\": D, \"to\": D}, \"G\": {},\n                   \"S\": {\"TSG_V2\": {\"ALL\": {\"S\": {\"value\": 0.3, \"n\": 6, \"sessions\": 1, \"read\": \"x\"}}}}}))\n\n# ── TC-TRUST-0109: S, W and G on the session ──\nprint(\"S, W and G\")\nREC = ROOT / \"rec.db\"\nc = sqlite3.connect(REC)\nc.execute(\"CREATE TABLE backtest_candles_1m (tradingsymbol TEXT, ts INT, open REAL, high REAL, low REAL, close REAL, expiry TEXT)\")\nBT = [(\"L1\", CE, \"SHORT\", \"09:16\", 110.9, \"15:29\", 135.2, \"EOD\"), (\"L2\", PE, \"SHORT\", \"09:16\", 110.8, \"15:29\", 47.25, \"EOD\"),\n      (\"L3\", WCE, \"LONG\", \"09:16\", 3.35, \"15:29\", 1.75, \"EOD\"), (\"L4\", WPE, \"LONG\", \"09:16\", 3.2, \"15:29\", 1.55, \"EOD\"),\n      (\"NOON\", NOON, \"LONG\", \"12:00\", 112.1, \"13:30\", 103.95, \"NOON_TIME\")]\nfor lab, sym, dr, t1, p1, t2, p2, why in BT:                # the candle stamped one minute before holds the rule price\n    for hm, px in ((t1, p1), (t2, p2)):\n        c.execute(\"INSERT INTO backtest_candles_1m VALUES (?,?,?,?,?,?,?)\",\n                  (sym, ts(D, hm + \":00\") - 60, px + 1, px + 2, px - 2, px, \"2026-12-22\"))\n        c.execute(\"INSERT INTO backtest_candles_1m VALUES (?,?,?,?,?,?,?)\",\n                  (sym, ts(D, hm + \":00\"), px + 9, px + 9, px + 9, px + 9, \"2026-12-22\"))\nc.commit()\nc.close()\nbt = [{\"strategy\": \"TSG_V2\", \"symbol\": sym, \"direction\": dr, \"qty\": 65, \"entry_px\": p1, \"exit_px\": p2,\n       \"entry_dt\": dt(D, t1), \"exit_dt\": dt(D, t2), \"reason\": why, \"gross\": None, \"charges\": None, \"condition\": lab}\n      for lab, sym, dr, t1, p1, t2, p2, why in BT]\nout = TC.compute(legs, [], {}, {}, {\"TSG_V2\": bt}, REC, {})\nsv = out[\"summary\"][\"S\"][\"TSG_V2\"][\"ALL\"]\ncheck(\"TC-TRUST-0109\", \"S is the six main and adjustment sides against the previous minute's close: +0.308\",\n      sv[\"S\"][\"n\"] == 6 and abs(sv[\"S\"][\"value\"] - 1.85 / 6) < 0.001, sv[\"S\"])\ncheck(\"TC-TRUST-0109\", \"W is the four wing sides: +0.05\", sv[\"W\"][\"n\"] == 4 and abs(sv[\"W\"][\"value\"] - 0.05) < 0.001, sv[\"W\"])\ncheck(\"TC-TRUST-0109\", \"no side is left without a reference price or a rule\",\n      sv[\"no_ref\"] == 0 and sv[\"excluded\"] == {\"TRIGGER\": 0, \"HUMAN\": 0, \"OPS\": 0, \"UNPRICED\": 0, \"OPEN\": 0}, sv)\nday = [r for r in out[\"days\"] if r[\"strategy\"] == \"TSG_V2\"]\npairs = out[\"pairs\"]\ncheck(\"TC-TRUST-0109\", \"all five legs pair with the replay's; nothing missed, extra or on another contract\",\n      len(pairs) == 5 and len(day) == 1 and all(day[0][k] == 0 for k in (\"missed\", \"extra\", \"contract\", \"timing\", \"path\")),\n      (len(pairs), day))\nwant_px = -sum(650 * x for x in (4.95, -0.3, -3.5, 0.2, 1.9, -1.4, 0.05, 0.05, 0.1, 0.0))\ncheck(\"TC-TRUST-0109\", \"the gap is the price lines plus charges and adds up exactly\",\n      abs(day[0][\"entry_px\"] + day[0][\"exit_px\"] - want_px) < 0.05 and abs(day[0][\"unexplained\"]) < 0.01\n      and abs(day[0][\"G\"] - (day[0][\"live_net\"] - day[0][\"bt_net\"])) < 0.01, day)\ngt = out[\"summary\"][\"G\"].get(\"TSG_V2\")\ncheck(\"TC-TRUST-0109\", \"the summary carries a gap for Tigris 2\", bool(gt), out[\"summary\"][\"G\"])\n\n# ── TC-TRUST-0110: parity and the replay's settings ──\nprint(\"parity and replay settings\")\ncheck(\"TC-TRUST-0110\", \"parity lists Tigris 2\", PC.SUPPORTED.get(\"TSG_V2\") == \"Tigris 2\" and PC.SUPPORTED.get(\"TSG_V1\") == \"Tigris\")\ncfg = {\"lots\": 10, \"expiry_lots\": 4, \"legs\": [{\"id\": \"L1\"}, {\"id\": \"L2\", \"lots\": 3}], \"noon_buy\": True}\nrc, _n = PC.to_runner_config(\"TSG_V2\", cfg, date(2026, 12, 17))\ncheck(\"TC-TRUST-0110\", \"a leg without its own lots gets the top-level lots, as for Tigris\",\n      [x.get(\"lots\") for x in rc[\"legs\"]] == [10, 3] and rc[\"noon_buy\"] is True, rc)\nrc, n2 = PC.to_runner_config(\"TSG_V2\", cfg, date(2026, 12, 22))\ncheck(\"TC-TRUST-0110\", \"on expiry day the expiry lots are used and said\", [x.get(\"lots\") for x in rc[\"legs\"]] == [4, 3]\n      and any(\"expiry_lots\" in x for x in n2), (rc, n2))\none = TR.with_lots(\"TSG_V2\", dict(cfg, paper_lots=2), 1)\ncheck(\"TC-TRUST-0110\", \"the trust replay runs it at one lot on every leg\",\n      one[\"lots\"] == 1 and [x[\"lots\"] for x in one[\"legs\"]] == [1, 1] and \"paper_lots\" not in one, one)\n\n# ── TC-TRUST-0111: the role on the Slippage tab ──\nprint(\"order roles\")\ngot = [SR._role(\"TSG_V2\", lab, short) for lab, short in ((\"L1\", True), (\"L3\", False), (\"L1ADJ0\", False),\n                                                         (\"NOON\", False), (\"L1#1\", True))]\ncheck(\"TC-TRUST-0111\", \"Tigris 2 buys are adjustments, not wings\", got == [\"MAIN\", \"WING\", \"ADJ\", \"ADJ\", \"MAIN\"], got)\ncheck(\"TC-TRUST-0111\", \"other strategies keep their roles\",\n      [SR._role(\"IC_V2\", \"L3\", False), SR._role(\"VET_V1\", \"WING\", False), SR._role(\"TMA_V2\", None, True),\n       SR._role(\"IC_V2\", \"L1A\", True)] == [\"WING\", \"WING\", \"SELL\", \"MAIN\"])\n\nshutil.rmtree(ROOT, ignore_errors=True)\nprint(f\"\\n{PASSES[0]} passed, {len(FAILS)} failed\")\nif FAILS:\n    for x in FAILS:\n        print(\"  FAILED:\", x)\n    sys.exit(1)\nprint(\"ALL PASSED\")\n"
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
    home = tempfile.mkdtemp(prefix="trust_tsg2_")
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
print(f"ok {FENCE} applied. Commit backend/app/trust/, backend/app/parity/, backend/app/slippage/slip_resolve.py, "
      "frontend/src/components/analytics/TrustPanel.jsx, REPO_MAP.md and scripts/regression/MASTER_SUITE.md.")
