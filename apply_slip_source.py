#!/usr/bin/env python3
# apply_slip_source.py — fence SLIP_SOURCE_20261217 (parents: TRUST_VIEW_20261217, SLIP_VIEW_20261031,
#   SLIP_CAPTURE_20261029)
# 17 Dec 2026 (TD-280, phase P4 of the backtest-trust design TD-273): which strategy sent each order.
# Apply after apply_trust_view.py is committed. Install on a LIVE machine after market hours (it adds three
# columns to the order-stamp database the first time the app opens it).
#   * backend/app/slippage/slip_resolve.py (NEW): labels each order stamp with its strategy from every table
#     that books LIVE legs (the older lookup knew the shared table only, so Velvet and Timberwolf stayed
#     blank): by the booked order id (split ids too), else by the one LIVE leg the order can belong to; plus
#     the leg's role and entry / exit. Re-checks the last 30 days with every fill job. Read-only on app.db.
#   * slip_store.py: three new columns (added to an existing database), the fill job runs the resolver.
#   * slip_report.py / slip_routes.py: median per unit, median reference age, a split by leg role, POST /resolve.
#   * SlippagePanel.jsx / Analytics.jsx: those columns; the Slippage tab is listed for an admin licence only.
# Deliberately not here: stamping the strategy inside the order call and saving order updates as they arrive
# (both sit in the LIVE order path of every engine; see the delivery note).
# Tests: backend/app/slippage/test_slip_source.py TC-TRUST-0095..0101.
# Run: python3 apply_slip_source.py   Undo: --rollback   Flags: --repo PATH, --skip-tests, --force
import os, shutil, signal, subprocess, sys, tempfile
FENCE = "SLIP_SOURCE_20261217"
PARENTS = {"frontend/src/pages/Analytics.jsx": "TRUST_VIEW_20261217",
           "backend/app/slippage/slip_report.py": "SLIP_VIEW_20261031",
           "backend/app/slippage/slip_store.py": "SLIP_CAPTURE_20261029"}
BUILD = {"backend/": "desktop/src-tauri/backend/", "frontend/": "desktop/src-tauri/frontend/"}
args = sys.argv[1:]
USAGE = "usage: python3 apply_slip_source.py [--rollback] [--skip-tests] [--force] [--repo PATH]"
if "-h" in args or "--help" in args: print(USAGE); sys.exit(0)
_known = {"--rollback", "--skip-tests", "--force", "--repo"}
_bad = [a for i, a in enumerate(args) if a not in _known and not (i > 0 and args[i - 1] == "--repo")]
if _bad or (args and args[-1] == "--repo"):
    print("x unknown or incomplete argument: " + " ".join(_bad or ["--repo"]) + " (nothing was changed)"); print(USAGE); sys.exit(2)
repo = os.path.abspath(args[args.index("--repo") + 1]) if "--repo" in args else os.getcwd()
def die(m): print("x " + m); sys.exit(1)
if not os.path.isdir(os.path.join(repo, "backend", "app")): die("not the scalp-app repo")
TESTS = ["backend/app/slippage", "backend/app/trust"]
EDITS = {
 "backend/app/slippage/slip_store.py": [
  [
   "    if str(p) not in _done:\n        c.executescript(_SCHEMA)\n        _done.add(str(p))\n    return c\n",
   "    if str(p) not in _done:\n        c.executescript(_SCHEMA)\n        _add_columns(c)\n        _done.add(str(p))\n    return c\n\n\n# ── SLIP_SOURCE_20261217 ── how the strategy was found, the leg's role, entry / exit (slip_resolve.py)\n_NEW_COLUMNS = (\"strategy_src\", \"leg_role\", \"leg_which\")\n\n\ndef _add_columns(c: sqlite3.Connection) -> None:\n    \"\"\"An existing database gains the new columns once. Never raises (another thread may add them first).\"\"\"\n    try:\n        have = {r[1] for r in c.execute(\"PRAGMA table_info(order_stamps)\")}\n        for col in _NEW_COLUMNS:\n            if col not in have:\n                try:\n                    c.execute(f\"ALTER TABLE order_stamps ADD COLUMN {col} TEXT\")\n                except sqlite3.OperationalError:\n                    pass\n        c.commit()\n    except Exception:\n        pass\n"
  ],
  [
   "def slip_fill_job() -> None:\n    \"\"\"Scheduler entry (15:36 and 15:50, Mon–Fri). Never raises.\"\"\"\n    try:\n        c = connect()\n",
   "def slip_fill_job() -> None:\n    \"\"\"Scheduler entry (15:36 and 15:50, Mon–Fri). Never raises.\"\"\"\n    try:\n        _fill_job()\n    finally:\n        try:                                               # ── SLIP_SOURCE_20261217 ── label the last 30 days\n            from app.slippage import slip_resolve\n            slip_resolve.resolve_job()\n        except Exception:\n            pass\n\n\ndef _fill_job() -> None:\n    try:\n        c = connect()\n"
  ]
 ],
 "backend/app/slippage/slip_report.py": [
  [
   "                         \"status, qty, filled_qty, fill_price, order_ts, fill_ts FROM order_stamps WHERE sent_at >= ? \"\n                         \"ORDER BY sent_at DESC\", (lo,)).fetchall()",
   "                         \"status, qty, filled_qty, fill_price, order_ts, fill_ts, strategy_src, leg_role, leg_which \"\n                         \"FROM order_stamps WHERE sent_at >= ? ORDER BY sent_at DESC\", (lo,)).fetchall()   # ── SLIP_SOURCE_20261217 ──"
  ],
  [
   "    for (oid, op, side, sym, ref, age, sent, ack, err, sid, st, qty, fq, fp, ots, fts) in rows:",
   "    for (oid, op, side, sym, ref, age, sent, ack, err, sid, st, qty, fq, fp, ots, fts, src, role, which) in rows:"
  ],
  [
   "            \"order_id\": oid, \"op\": op, \"side\": side, \"symbol\": sym, \"strategy_id\": sid, \"name\": _name(sid),",
   "            \"order_id\": oid, \"op\": op, \"side\": side, \"symbol\": sym, \"strategy_id\": sid, \"name\": _name(sid),\n            \"strategy_src\": src, \"leg_role\": role, \"leg_which\": which,   # ── SLIP_SOURCE_20261217 ──"
  ],
  [
   "def _agg(rows: List[dict]) -> dict:\n    measured = [r for r in rows if r[\"slip_rs\"] is not None]",
   "def _median(xs) -> Optional[float]:\n    xs = sorted(x for x in xs if x is not None)\n    if not xs:\n        return None\n    m = len(xs) // 2\n    return round(xs[m] if len(xs) % 2 else (xs[m - 1] + xs[m]) / 2, 2)\n\n\ndef _agg(rows: List[dict]) -> dict:\n    measured = [r for r in rows if r[\"slip_rs\"] is not None]"
  ],
  [
   "            \"per_unit\": round(slip / units, 2) if units else None,",
   "            \"per_unit\": round(slip / units, 2) if units else None,\n            # ── SLIP_SOURCE_20261217 ── the usual fill (one bad fill moves the average, not the median)\n            \"median_per_unit\": _median(r[\"slip_per_unit\"] for r in measured),\n            \"median_ref_age_s\": _median(r[\"ref_age_s\"] for r in measured),"
  ],
  [
   "    for r in fs:\n        k = r[\"strategy_id\"] or \"?\"\n        by_sid[k].append(r)",
   "    by_role: Dict[str, Dict[str, list]] = defaultdict(lambda: defaultdict(list))   # ── SLIP_SOURCE_20261217 ──\n    for r in fs:\n        k = r[\"strategy_id\"] or \"?\"\n        if r.get(\"leg_role\"):\n            by_role[k][r[\"leg_role\"]].append(r)\n        by_sid[k].append(r)"
  ],
  [
   "        \"total\": _agg(fs),",
   "        \"total\": _agg(fs),\n        \"by_role\": {k: {role: _agg(v) for role, v in sorted(m.items())} for k, m in by_role.items()},"
  ]
 ],
 "backend/app/slippage/slip_routes.py": [
  [
   "    return {\"ok\": True, **fetch_fills(k)}",
   "    out = {\"ok\": True, **fetch_fills(k)}\n    from app.slippage.slip_resolve import resolve          # ── SLIP_SOURCE_20261217 ──\n    out[\"resolved\"] = resolve()\n    return out\n\n\n@router.post(\"/resolve\")\ndef resolve_now(days: int = 30):\n    \"\"\"── SLIP_SOURCE_20261217 ── label the stamps of the last days with their strategy and leg (no broker call).\"\"\"\n    from app.slippage.slip_resolve import resolve\n    return {\"ok\": True, **resolve(max(1, min(int(days), 90)))}"
  ]
 ],
 "frontend/src/components/analytics/SlippagePanel.jsx": [
  [
   "              <th style={th}>Units</th><th style={th}>Slippage</th><th style={th}>Per unit</th><th style={th}>Adverse</th>",
   "              <th style={th}>Units</th><th style={th}>Slippage</th><th style={th}>Per unit</th><th style={th}>Median</th><th style={th}>LTP age</th><th style={th}>Adverse</th>"
  ],
  [
   "                  <td style={td}>{a.measured ? `${a.adverse}/${a.measured}` : \"—\"}</td>",
   "                  {/* ── SLIP_SOURCE_20261217 ── the usual fill, and how old the LTP was when the order went */}\n                  <td style={{ ...td, color: tone(a.median_per_unit) }}>{a.median_per_unit == null ? \"—\" : `${a.median_per_unit > 0 ? \"−\" : \"+\"}₹${Math.abs(a.median_per_unit).toFixed(2)}`}</td>\n                  <td style={td}>{a.median_ref_age_s == null ? \"—\" : `${a.median_ref_age_s}s`}</td>\n                  <td style={td}>{a.measured ? `${a.adverse}/${a.measured}` : \"—\"}</td>"
  ],
  [
   "      {rows.length > 0 && (\n        <div style={{ overflowX: \"auto\" }}>",
   "      {Object.keys(sum?.by_role || {}).length > 0 && (\n        <div style={{ fontSize: 12, color: colors.text.secondary, marginBottom: spacing.lg }}>\n          {Object.entries(sum.by_role).map(([sid, roles]) => (\n            <div key={sid}>{(sum.strategies[sid] || {}).name || sid}: {Object.entries(roles).map(([role, a]) =>\n              `${role.toLowerCase()} ${a.per_unit == null ? \"—\" : `${a.per_unit > 0 ? \"−\" : \"+\"}₹${Math.abs(a.per_unit).toFixed(2)}`} a unit over ${a.measured} fill(s)`).join(\" · \")}</div>\n          ))}\n        </div>\n      )}\n      {rows.length > 0 && (\n        <div style={{ overflowX: \"auto\" }}>"
  ],
  [
   "              <th style={{ ...th, textAlign: \"left\" }}>Contract</th><th style={th}>Side</th>",
   "              <th style={{ ...th, textAlign: \"left\" }}>Contract</th><th style={{ ...th, textAlign: \"left\" }}>Leg</th><th style={th}>Side</th>"
  ],
  [
   "                  <td style={td}>{r.side}</td><td style={td}>{r.filled_qty ?? r.qty ?? \"—\"}</td>",
   "                  <td style={{ ...td, textAlign: \"left\", color: colors.text.secondary }}>{r.leg_role ? `${r.leg_role.toLowerCase()} ${r.leg_which || \"\"}` : \"—\"}</td>\n                  <td style={td}>{r.side}</td><td style={td}>{r.filled_qty ?? r.qty ?? \"—\"}</td>"
  ]
 ],
 "frontend/src/pages/Analytics.jsx": [
  [
   "              [\"slippage\",  \"💸 Slippage\"],   // ── SLIP_VIEW_20261031 ──\n",
   "              ...(entLoaded && isAdminUi ? [[\"slippage\",  \"💸 Slippage\"]] : []),   // ── SLIP_VIEW_20261031 ── ── SLIP_SOURCE_20261217 ── admin only\n"
  ],
  [
   "          {activeTab === \"slippage\" && <SlippagePanel />}",
   "          {activeTab === \"slippage\" && entLoaded && isAdminUi && <SlippagePanel />}"
  ]
 ]
}
NEW = {
 "backend/app/slippage/slip_resolve.py": "# backend/app/slippage/slip_resolve.py — ── SLIP_SOURCE_20261217 ── (TD-280) which strategy sent each order\n#\n# The order stamps (slip_store) get their strategy after the fact. The older lookup knew the shared trades\n# table only, so Velvet's and Timberwolf's orders stayed without a strategy (283 of 530 stamps in the Mac\n# month). This pass reads every table that books LIVE legs and labels a stamp two ways:\n#   ORDER_ID  the stamp's order id is booked on a leg (entry, stop or exit id; an exit booked as several ids\n#             \"a,b\" counts for each of them);\n#   LEG       no id is booked (a Timberwolf exit, a GTT the broker triggered): one strategy only held a LIVE\n#             leg in that contract, on that side, booked within −60 s … +120 s of the send.\n# It also notes the leg's role (MAIN / WING, Timberwolf SELL / BUY) and whether the order opened or closed\n# it. It never changes a strategy an earlier pass wrote, reads the app's database read-only, and never raises.\n# Runs with the fill job (15:36 / 15:50) over the last 30 days, so legs booked later are picked up.\nfrom __future__ import annotations\n\nimport re\nimport sqlite3\nimport time\nfrom datetime import datetime, timedelta, timezone\nfrom pathlib import Path\nfrom typing import Dict, List, Optional, Tuple\n\nFENCE = \"SLIP_SOURCE_20261217\"\nIST = timezone(timedelta(hours=5, minutes=30))\nDAYS = 30\nEARLY_S, LATE_S = 60, 120                 # a send against the leg's booked time (Mac month: −43 s … +78 s)\n_SPLIT = re.compile(r\"[,;|\\s]+\")\n\n# table, strategy (None = the row's own strategy_id), symbol, direction, entry time, exit time, role column,\n# ((order-id column, entry / exit), …). Columns a database lacks are skipped.\nTABLES = (\n    (\"trades\", None, \"symbol\", \"trade_direction\", \"entry_time\", \"exit_time\", \"trade_class\",\n     ((\"buy_order_id\", \"entry\"), (\"sl_order_id\", \"exit\"), (\"exit_order_id\", \"exit\"))),\n    (\"vet_trades\", \"VET_V1\", \"tradingsymbol\", \"direction\", \"entry_ts\", \"exit_ts\", \"leg_role\",\n     ((\"entry_order_id\", \"entry\"), (\"exit_order_id\", \"exit\"))),\n    (\"tma2_trades\", \"TMA_V2\", \"tradingsymbol\", \"direction\", \"entry_ts\", \"exit_ts\", None,\n     ((\"entry_order_id\", \"entry\"),)),\n    (\"tma_trades\", \"TMA_V1\", \"tradingsymbol\", \"direction\", \"entry_ts\", \"exit_ts\", None,\n     ((\"entry_order_id\", \"entry\"),)),\n    (\"scalp_v3_trades\", \"SCALP_V3\", None, None, None, None, None,\n     ((\"hedge_order_id\", \"entry\"), (\"exit_order_id\", \"exit\"))),\n    (\"scalpv5_trades\", \"SCALP_V5\", None, None, None, None, None,\n     ((\"order_id\", \"entry\"), (\"exit_order_id\", \"exit\"))),\n)\n\n\ndef _epoch(v) -> Optional[float]:\n    if v is None or v == \"\":\n        return None\n    try:\n        return float(v)\n    except (TypeError, ValueError):\n        pass\n    try:\n        d = datetime.fromisoformat(str(v).strip().replace(\"Z\", \"\"))\n        return (d if d.tzinfo else d.replace(tzinfo=IST)).timestamp()\n    except Exception:\n        return None\n\n\ndef _role(sid: str, role, short: bool) -> str:\n    r = str(role or \"\").upper()\n    if sid.startswith(\"TMA\"):\n        return \"SELL\" if short else \"BUY\"\n    if r in (\"MAIN\", \"WING\"):\n        return r\n    return \"WING\" if (r and not short) else \"MAIN\"          # a named long leg beside the shorts is a hedge\n\n\ndef read_book(conn: sqlite3.Connection, since: float) -> Tuple[Dict[str, tuple], List[tuple]]:\n    \"\"\"(ids, legs) from an app database: ids {order id: (strategy, role, entry / exit)}; legs\n    [(strategy, symbol, entry side, entry ts, exit ts, role)] of LIVE legs entered since `since`.\"\"\"\n    ids: Dict[str, tuple] = {}\n    legs: List[tuple] = []\n    have = {r[0] for r in conn.execute(\"SELECT name FROM sqlite_master WHERE type='table'\")}\n    for table, fixed, c_sym, c_dir, c_in, c_out, c_role, id_cols in TABLES:\n        if table not in have:\n            continue\n        cols = {r[1] for r in conn.execute(f\"PRAGMA table_info({table})\")}\n        id_cols = [(c, w) for c, w in id_cols if c in cols]\n        if fixed is None and \"strategy_id\" not in cols:\n            continue\n        timed = bool(c_sym and c_in and {c_sym, c_dir, c_in} <= cols)\n        cur = conn.execute(f\"SELECT * FROM {table}\")\n        names = [d[0] for d in cur.description]\n        for row in cur:\n            r = dict(zip(names, row))\n            sid = str(fixed or r.get(\"strategy_id\") or \"\")\n            if not sid or (\"mode\" in cols and str(r.get(\"mode\") or \"\").upper() != \"LIVE\"):\n                continue\n            short = str(r.get(c_dir) or \"\").upper() in (\"SHORT\", \"SELL\") if c_dir else False\n            role = _role(sid, r.get(c_role) if c_role else None, short)\n            for c, which in id_cols:\n                for oid in _SPLIT.split(str(r.get(c) or \"\")):\n                    if oid:\n                        ids.setdefault(oid, (sid, role, which))\n            if timed:\n                t_in = _epoch(r.get(c_in))\n                if t_in is not None and t_in >= since - 7 * 86400:\n                    legs.append((sid, str(r.get(c_sym) or \"\"), \"SELL\" if short else \"BUY\", t_in,\n                                 _epoch(r.get(c_out)) if c_out in cols else None, role))\n    return ids, legs\n\n\ndef by_leg(legs: List[tuple], symbol: str, side: str, sent: float) -> Optional[tuple]:\n    \"\"\"(strategy, role, entry / exit) when exactly ONE strategy has a leg this order can belong to.\"\"\"\n    hits = []\n    for sid, sym, entry_side, t_in, t_out, role in legs:\n        if sym != symbol:\n            continue\n        if side == entry_side and -EARLY_S <= sent - t_in <= LATE_S:\n            hits.append((abs(sent - t_in), sid, role, \"entry\"))\n        elif side != entry_side and t_out is not None and -EARLY_S <= sent - t_out <= LATE_S:\n            hits.append((abs(sent - t_out), sid, role, \"exit\"))\n    if not hits or len({h[1] for h in hits}) != 1:\n        return None\n    _d, sid, role, which = min(hits)\n    return sid, role, which\n\n\ndef _app_db() -> Path:\n    from app.utils.app_paths import APP_HOME\n    return Path(APP_HOME) / \"data\" / \"app.db\"\n\n\ndef resolve(days: int = DAYS, now: Optional[float] = None, app_db=None) -> dict:\n    \"\"\"Label the stamps of the last `days` days. -> counts; {\"error\": …} when it could not run. Never raises.\"\"\"\n    out = {\"checked\": 0, \"by_order_id\": 0, \"by_leg\": 0, \"role_added\": 0, \"open\": 0}\n    try:\n        from app.slippage.slip_store import connect\n        now = float(now or time.time())\n        since = now - max(1, int(days)) * 86400\n        p = Path(app_db) if app_db else _app_db()\n        if not p.is_file():\n            return {**out, \"error\": \"no app database\"}\n        a = sqlite3.connect(f\"file:{p}?mode=ro\", uri=True, timeout=10)\n        try:\n            ids, legs = read_book(a, since)\n        finally:\n            a.close()\n        c = connect()\n        try:\n            rows = c.execute(\"SELECT id, order_id, side, symbol, sent_at, strategy_id FROM order_stamps \"\n                             \"WHERE sent_at >= ? AND (strategy_id IS NULL OR leg_role IS NULL)\", (since,)).fetchall()\n            for rid, oid, side, sym, sent, sid in rows:\n                out[\"checked\"] += 1\n                hit, src = (ids.get(str(oid)) if oid else None), \"ORDER_ID\"\n                if hit is None:\n                    hit, src = by_leg(legs, str(sym or \"\"), str(side or \"\"), float(sent)), \"LEG\"\n                if hit is None or (sid and sid != hit[0]):          # an earlier label is never overwritten\n                    out[\"open\"] += 1\n                    continue\n                c.execute(\"UPDATE order_stamps SET strategy_id=?, strategy_src=COALESCE(strategy_src, ?), leg_role=?, \"\n                          \"leg_which=? WHERE id=?\", (hit[0], None if sid else src, hit[1], hit[2], rid))\n                out[\"role_added\" if sid else (\"by_order_id\" if src == \"ORDER_ID\" else \"by_leg\")] += 1\n            c.commit()\n        finally:\n            c.close()\n        return out\n    except Exception as e:\n        return {**out, \"error\": type(e).__name__}\n\n\ndef resolve_job() -> Optional[dict]:\n    \"\"\"With the fill job. Writes one audit line when it labelled something.\"\"\"\n    res = resolve()\n    try:\n        if res.get(\"error\") or res.get(\"by_order_id\") or res.get(\"by_leg\") or res.get(\"role_added\"):\n            from app.event_bus.audit_logger import write_audit_log\n            write_audit_log(f\"[SLIP] strategies resolved: {res}\")\n    except Exception:\n        pass\n    return res\n",
 "backend/app/slippage/test_slip_source.py": "#!/usr/bin/env python3\n# backend/app/slippage/test_slip_source.py — ── SLIP_SOURCE_20261217 ── (TD-280) TC-TRUST-0095…0101\n#\n# Which strategy sent each order: by the order id booked on a leg (every LIVE table, split ids), else by the\n# one LIVE leg it can belong to; the leg's role and side of the trade; an older database gains the columns;\n# the report's median, reference age and roles; the wiring. Throw-away HOME; no network.\n#\n#   python3 backend/app/slippage/test_slip_source.py\nimport os\nimport shutil\nimport sqlite3\nimport sys\nimport tempfile\nimport time\nfrom datetime import datetime, timedelta, timezone\nfrom pathlib import Path\n\nROOT = Path(tempfile.mkdtemp(prefix=\"slip_source_test_\"))\nos.environ[\"HOME\"] = str(ROOT / \"home\")\nos.environ[\"USERPROFILE\"] = str(ROOT / \"home\")\n(ROOT / \"home\").mkdir()\nfor _v in (\"SCALP_APP_HOME\", \"DB_PATH\", \"SCALP_DATA_DIR\"):\n    os.environ.pop(_v, None)\nsys.path.insert(0, str(Path(__file__).resolve().parents[2]))\n\nfrom app.slippage import slip_report as SR, slip_resolve as RV, slip_store as SS  # noqa: E402\n\nIST = timezone(timedelta(hours=5, minutes=30))\nFAILS, PASSES = [], [0]\n\n\ndef check(tc, name, cond, detail=\"\"):\n    if cond:\n        PASSES[0] += 1\n        print(f\"  ok   {tc} {name}\")\n    else:\n        FAILS.append(f\"{tc} {name}\")\n        print(f\"  FAIL {tc} {name}  -> {str(detail)[:400]}\")\n\n\nNOW = int(time.time())\nD0 = int(datetime.fromtimestamp(NOW, IST).replace(hour=0, minute=0, second=0, microsecond=0).timestamp())\nT = D0 - 86400 + 36000                       # yesterday 10:00\nPE, CE, WG, TM, OTH = \"NIFTY26D2226000PE\", \"NIFTY26D2226500CE\", \"NIFTY26D2225500PE\", \"NIFTY26D2226100CE\", \"NIFTY26D2227000CE\"\n\n# ── TC-TRUST-0095: an older stamp database gains the columns ──\nprint(\"older database\")\np = SS.db_path()\np.parent.mkdir(parents=True, exist_ok=True)\nold = sqlite3.connect(p)\nold.execute(\"CREATE TABLE order_stamps (id INTEGER PRIMARY KEY AUTOINCREMENT, order_id TEXT, op TEXT NOT NULL, side TEXT NOT NULL, \"\n            \"symbol TEXT NOT NULL, ref_ltp REAL, ref_age_s REAL, sent_at REAL NOT NULL, ack_at REAL, error TEXT, strategy_id TEXT, \"\n            \"status TEXT, qty INTEGER, filled_qty INTEGER, fill_price REAL, order_ts INTEGER, fill_ts INTEGER, fetched_at INTEGER)\")\nold.execute(\"INSERT INTO order_stamps (order_id, op, side, symbol, ref_ltp, sent_at, strategy_id) VALUES ('OLD1','SELL','SELL',?,100,?, 'IC_V2')\", (PE, T))\nold.commit()\nold.close()\nc = SS.connect()\ncols = {r[1] for r in c.execute(\"PRAGMA table_info(order_stamps)\")}\ncheck(\"TC-TRUST-0095\", \"the three columns are added and the old row is kept\",\n      {\"strategy_src\", \"leg_role\", \"leg_which\"} <= cols and c.execute(\"SELECT count(*) FROM order_stamps\").fetchone()[0] == 1, cols)\nc.close()\nSS._done.clear()\nc = SS.connect()\ncheck(\"TC-TRUST-0095\", \"opening it again changes nothing\", len(list(c.execute(\"PRAGMA table_info(order_stamps)\"))) == len(cols))\nSS.record_send(\"SELL\", PE, (101.0, time.time() - 2), time.time(), time.time(), \"NEW1\", None)\nSS.wait()\ncheck(\"TC-TRUST-0095\", \"an order is still stamped the same way\", c.execute(\"SELECT count(*) FROM order_stamps WHERE order_id='NEW1'\").fetchone()[0] == 1)\nc.execute(\"DELETE FROM order_stamps WHERE order_id='NEW1'\")\nc.commit()\n\n# the app's book\napp = ROOT / \"app.db\"\na = sqlite3.connect(app)\na.execute(\"CREATE TABLE trades (trade_id TEXT, strategy_id TEXT, symbol TEXT, trade_direction TEXT, trade_class TEXT, entry_time INT, \"\n          \"exit_time INT, buy_order_id TEXT, sl_order_id TEXT, exit_order_id TEXT)\")\na.execute(\"CREATE TABLE vet_trades (id INTEGER PRIMARY KEY, mode TEXT, leg_role TEXT, direction TEXT, tradingsymbol TEXT, entry_ts INT, \"\n          \"exit_ts INT, entry_order_id TEXT, exit_order_id TEXT)\")\na.execute(\"CREATE TABLE tma2_trades (id INTEGER PRIMARY KEY, mode TEXT, direction TEXT, tradingsymbol TEXT, entry_ts INT, exit_ts INT, entry_order_id TEXT)\")\na.executemany(\"INSERT INTO trades VALUES (?,?,?,?,?,?,?,?,?,?)\", [\n    (\"t1\", \"IC_V2\", PE, \"SHORT\", \"L1\", T, T + 3600, \"I1\", None, \"I2, I3\"),\n    (\"t2\", \"IC_V2\", WG, \"LONG\", \"L3\", T, T + 3600, \"I4\", \"I5\", None)])\na.executemany(\"INSERT INTO vet_trades (mode, leg_role, direction, tradingsymbol, entry_ts, exit_ts, entry_order_id, exit_order_id) VALUES (?,?,?,?,?,?,?,?)\", [\n    (\"LIVE\", \"MAIN\", \"SHORT\", CE, T, T + 1800, \"V1\", \"V2\"), (\"LIVE\", \"WING\", \"LONG\", OTH, T, T + 1800, \"V3\", \"V4\"),\n    (\"PAPER\", \"MAIN\", \"SHORT\", CE, T, T + 1800, \"PAPER-1\", \"PAPER-2\")])\na.executemany(\"INSERT INTO tma2_trades (mode, direction, tradingsymbol, entry_ts, exit_ts, entry_order_id) VALUES (?,?,?,?,?,?)\", [\n    (\"LIVE\", \"SELL\", TM, T, T + 900, \"M1\"), (\"LIVE\", \"SELL\", PE, T + 7200, T + 7500, None), (\"LIVE\", \"SELL\", WG, T + 7200, T + 7500, None)])\na.execute(\"INSERT INTO trades VALUES ('t3','IC_V4',?, 'SHORT','L1',?,?,NULL,NULL,NULL)\", (WG, T + 7200, T + 7500))\na.commit()\na.close()\n\n\ndef stamp(oid, side, sym, sent, sid=None, ref=100.0, age=1.0, fill=100.5, qty=65):\n    c.execute(\"INSERT INTO order_stamps (order_id, op, side, symbol, ref_ltp, ref_age_s, sent_at, strategy_id, status, qty, filled_qty, fill_price, fill_ts) \"\n              \"VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)\", (oid, side, side, sym, ref, age, sent, sid, \"COMPLETE\", qty, qty, fill, int(sent) + 2))\n\n\nfor row in [(\"I1\", \"SELL\", PE, T + 5), (\"I3\", \"BUY\", PE, T + 3605), (\"I5\", \"SELL\", WG, T + 3600), (\"V1\", \"SELL\", CE, T + 4),\n            (\"V4\", \"SELL\", OTH, T + 1803), (\"M1\", \"SELL\", TM, T + 20), (\"PAPER-1\", \"SELL\", CE, T + 500),\n            (\"X1\", \"BUY\", TM, T + 960), (\"X2\", \"BUY\", TM, T + 5000), (\"X3\", \"SELL\", TM, T + 905),\n            (\"X4\", \"SELL\", WG, T + 7210), (\"X5\", \"SELL\", PE, T + 7150), (\"X6\", \"SELL\", PE, T + 7350)]:\n    stamp(*row)\nstamp(\"OLD2\", \"SELL\", CE, T + 6, sid=\"VET_V1\")\nstamp(\"OLD3\", \"SELL\", TM, T + 21, sid=\"IC_V2\")\nstamp(\"FAR\", \"SELL\", PE, NOW - 40 * 86400 + 5)\nc.commit()\nres = RV.resolve(app_db=app, now=NOW)\ngot = {r[0]: r[1:] for r in c.execute(\"SELECT order_id, strategy_id, strategy_src, leg_role, leg_which FROM order_stamps\")}\n\n# ── TC-TRUST-0096: by the booked order id ──\nprint(\"by order id\")\ncheck(\"TC-TRUST-0096\", \"entry, stop and exit ids of the shared table\",\n      got[\"I1\"] == (\"IC_V2\", \"ORDER_ID\", \"MAIN\", \"entry\") and got[\"I5\"] == (\"IC_V2\", \"ORDER_ID\", \"WING\", \"exit\"), (got[\"I1\"], got[\"I5\"]))\ncheck(\"TC-TRUST-0096\", \"an exit booked as several ids counts for each\", got[\"I3\"] == (\"IC_V2\", \"ORDER_ID\", \"MAIN\", \"exit\"), got[\"I3\"])\ncheck(\"TC-TRUST-0096\", \"Velvet's and Timberwolf's own tables are read\",\n      got[\"V1\"] == (\"VET_V1\", \"ORDER_ID\", \"MAIN\", \"entry\") and got[\"V4\"] == (\"VET_V1\", \"ORDER_ID\", \"WING\", \"exit\")\n      and got[\"M1\"] == (\"TMA_V2\", \"ORDER_ID\", \"SELL\", \"entry\"), (got[\"V1\"], got[\"V4\"], got[\"M1\"]))\ncheck(\"TC-TRUST-0096\", \"a PAPER leg's id labels nothing\", got[\"PAPER-1\"] == (None, None, None, None), got[\"PAPER-1\"])\n\n# ── TC-TRUST-0097: by the leg ──\nprint(\"by leg\")\ncheck(\"TC-TRUST-0097\", \"an exit with no booked id is matched to the one leg that closed then\",\n      got[\"X1\"] == (\"TMA_V2\", \"LEG\", \"SELL\", \"exit\"), got[\"X1\"])\ncheck(\"TC-TRUST-0097\", \"the window: 60 s before to 120 s after the booked time\",\n      got[\"X5\"][0] == \"TMA_V2\" and got[\"X6\"][0] is None and got[\"X2\"][0] is None, (got[\"X5\"], got[\"X6\"], got[\"X2\"]))\ncheck(\"TC-TRUST-0097\", \"the side must fit: a sell at a short leg's exit is not its close\", got[\"X3\"][0] is None, got[\"X3\"])\ncheck(\"TC-TRUST-0097\", \"two strategies in the same contract at the same time: left open\", got[\"X4\"][0] is None, got[\"X4\"])\n\n# ── TC-TRUST-0098: what it never does ──\nprint(\"limits\")\ncheck(\"TC-TRUST-0098\", \"an earlier label gains its role and keeps its source\",\n      got[\"OLD2\"] == (\"VET_V1\", None, \"MAIN\", \"entry\"), got[\"OLD2\"])\ncheck(\"TC-TRUST-0098\", \"an earlier label that disagrees is never overwritten\", got[\"OLD3\"] == (\"IC_V2\", None, None, None), got[\"OLD3\"])\ncheck(\"TC-TRUST-0098\", \"stamps older than 30 days are left alone\", got[\"FAR\"][0] is None)\ncheck(\"TC-TRUST-0098\", \"the counts say what happened\",\n      res[\"by_order_id\"] == 6 and res[\"by_leg\"] == 2 and res[\"role_added\"] == 2 and \"error\" not in res, res)\nagain = RV.resolve(app_db=app, now=NOW)\ncheck(\"TC-TRUST-0098\", \"a second pass labels nothing new\", again[\"by_order_id\"] == 0 and again[\"by_leg\"] == 0 and again[\"role_added\"] == 0, again)\ncheck(\"TC-TRUST-0098\", \"no app database: an error value, never an exception\",\n      RV.resolve(app_db=ROOT / \"nope.db\").get(\"error\") == \"no app database\")\nbad = ROOT / \"bad.db\"\nbad.write_text(\"not a database\")\ncheck(\"TC-TRUST-0098\", \"an unreadable database: an error value\", \"error\" in RV.resolve(app_db=bad))\nbefore = os.path.getmtime(app)\nRV.resolve(app_db=app, now=NOW)\ncheck(\"TC-TRUST-0098\", \"the app's database is only read\", os.path.getmtime(app) == before and not Path(str(app) + \"-wal\").exists())\n\n# ── TC-TRUST-0099: the fill job ──\nprint(\"fill job\")\ncalled = []\n_r = RV.resolve\nRV.resolve = lambda *a, **k: called.append(1) or {\"checked\": 0}\nSS.slip_fill_job()\ncheck(\"TC-TRUST-0099\", \"the fill job resolves even on a day with no order of its own\", called == [1], called)\n\n\ndef boom(*a, **k):\n    raise RuntimeError(\"x\")\n\n\nRV.resolve = boom\ntry:\n    SS.slip_fill_job()\n    ok = True\nexcept Exception:\n    ok = False\ncheck(\"TC-TRUST-0099\", \"a resolver that breaks never breaks the fill job\", ok)\nRV.resolve = _r\n\n# ── TC-TRUST-0100: the report ──\nprint(\"report\")\nfor i, (per, age) in enumerate([(0.2, 0.5), (0.4, 1.5), (3.0, 9.0)]):\n    stamp(f\"R{i}\", \"BUY\", OTH, D0 + 36000 + i, sid=\"HA_V1\", ref=100.0, age=age, fill=100.0 + per, qty=65)\nc.commit()\ns = SR.summary(days=5, now=NOW)\nh = s[\"strategies\"][\"HA_V1\"]\ncheck(\"TC-TRUST-0100\", \"the median sits beside the average, so one bad fill does not hide the usual one\",\n      h[\"median_per_unit\"] == 0.4 and h[\"per_unit\"] == 1.2 and h[\"median_ref_age_s\"] == 1.5, h)\nv = s[\"by_role\"].get(\"VET_V1\") or {}\ncheck(\"TC-TRUST-0100\", \"each strategy is split by leg role\", set(v) == {\"MAIN\", \"WING\"} and v[\"WING\"][\"measured\"] == 1, s[\"by_role\"])\nf = {r[\"order_id\"]: r for r in SR.fills(days=5, now=NOW)}\ncheck(\"TC-TRUST-0100\", \"each order carries its role, side of the trade and how it was labelled\",\n      (f[\"X1\"][\"leg_role\"], f[\"X1\"][\"leg_which\"], f[\"X1\"][\"strategy_src\"]) == (\"SELL\", \"exit\", \"LEG\"), f[\"X1\"])\ncheck(\"TC-TRUST-0100\", \"nothing to measure gives no median\", SR._agg([])[\"median_per_unit\"] is None)\nc.close()\n\n# ── TC-TRUST-0101: wiring ──\nprint(\"wiring\")\nrepo = Path(__file__).resolve().parents[3]\nroutes = (Path(__file__).resolve().parent / \"slip_routes.py\").read_text(encoding=\"utf-8\")\ncheck(\"TC-TRUST-0101\", \"the Slippage routes can resolve on request\", '@router.post(\"/resolve\")' in routes)\nan = repo / \"frontend\" / \"src\" / \"pages\" / \"Analytics.jsx\"\nif an.exists():\n    t = an.read_text(encoding=\"utf-8\")\n    check(\"TC-TRUST-0101\", \"the Slippage tab is listed and drawn only once an admin licence is confirmed\",\n          '...(entLoaded && isAdminUi ? [[\"slippage\",  \"💸 Slippage\"]] : [])' in t\n          and 'activeTab === \"slippage\" && entLoaded && isAdminUi && <SlippagePanel />' in t)\n    pn = (repo / \"frontend\" / \"src\" / \"components\" / \"analytics\" / \"SlippagePanel.jsx\").read_text(encoding=\"utf-8\")\n    check(\"TC-TRUST-0101\", \"the panel shows the median, the reference age and the leg\",\n          \"median_per_unit\" in pn and \"median_ref_age_s\" in pn and \"leg_role\" in pn)\nelse:\n    check(\"TC-TRUST-0101\", \"bundled copy: no frontend sources here\", True)\n\nshutil.rmtree(ROOT, ignore_errors=True)\nprint(f\"\\n{PASSES[0]} passed, {len(FAILS)} failed\")\nif FAILS:\n    for x in FAILS:\n        print(\"  FAILED:\", x)\n    sys.exit(1)\nprint(\"ALL PASSED\")\n"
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
    home = tempfile.mkdtemp(prefix="slip_source_")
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
print(f"ok {FENCE} applied. Commit backend/app/slippage/, frontend/src/components/analytics/SlippagePanel.jsx, "
      "frontend/src/pages/Analytics.jsx, REPO_MAP.md and scripts/regression/MASTER_SUITE.md.")
